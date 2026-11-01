"""웹 실행기(PRD 9.2절, Step 10 할 일 2). 동기 모드로 작업 순서를 테스트가 정한다. 작업 스레드 모드는 close()로 끝을 기다린다."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.exc import OperationalError

from registry import service
from registry.api import app as app_module
from registry.api.runner import PIPELINE_KINDS, Job, JobKind, QueueFull, Runner, action_result, returned_issues
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext, build_backend
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ops_commands import PROPOSAL_RESET
from registry.ontology.source import FileOntologyHistory, FileOntologySource
from registry.parsing.base import build_parsers
from registry.proposals.records import (
    ERROR_MESSAGES, GenerateFailed, GenerateResult, ProposalDeps, ProposalRecord, ProposalStatus,
)
from registry.service import Graph
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.conftest import TEST_ENV, part_no_format
from tests.fakes import proposal_deps as fake_proposals

SPEC_03 = PROJECT_ROOT / "data" / "specs" / "spec_03_bom_sts.txt"


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[RegistryContext]:
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload),
                          products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                 fmt=part_no_format()),
                          llm=GoldLLM.from_file(PROJECT_ROOT / "data" / "gold" / "spec_03_bom_sts.llm.json"),
                          llm_budget=CallBudget(settings.llm.max_calls_per_invocation))
    ops.close()


def graph_factory(overrides: dict[str, Any] | None = None) -> Callable[[], AbstractContextManager[Graph]]:
    graph = build_graph(overrides).compile(checkpointer=InMemorySaver())
    return lambda: nullcontext(graph)


def upload(ctx: RegistryContext) -> str:
    review_id, _ = service.register_document(ctx, SPEC_03, status="uploaded")
    return review_id


def task(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    assert ctx.ops is not None
    found = ctx.ops.get_review_task(review_id)
    assert found is not None
    return dict(found)


def test_sync_runner_records_stages_and_stops_in_review(ctx: RegistryContext) -> None:
    seen: list[str] = []
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, on_stage=lambda _rid, stage: seen.append(stage),
                    proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    assert task(ctx, review_id)["status"] == "processing" and runner.pending == 1  # 넣는 순간 processing, 아직 돌지 않음
    assert runner.run_pending() == 1
    after = task(ctx, review_id)
    assert after["status"] == "in_review" and after["current_stage"] == "review" and runner.pending == 0
    assert seen[:3] == ["parse", "map_class", "extract"] and "validate" in seen and seen[-1] == "review"
    runner.close()


def test_queue_full_and_unused_slot_is_released(ctx: RegistryContext) -> None:
    runner = Runner(ctx, graph_factory(), max_queue=1, sync=True, proposals=fake_proposals(ctx.ops))
    first = upload(ctx)
    with runner.slot() as submit:
        submit(Job(first, "start"))
    with pytest.raises(QueueFull):
        with runner.slot():
            pass
    runner.run_pending()
    with pytest.raises(ValueError):  # 자리를 잡은 뒤 넣기 전에 실패하면 자리를 돌려준다
        with runner.slot():
            raise ValueError("운영 DB 쓰기 실패")
    assert runner.pending == 0
    with runner.slot() as submit:
        submit(Job(upload(ctx), "start"))
    assert runner.pending == 1
    runner.close()


def test_resume_action_done_and_reject_keeps_discarded_drafts(ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.run_pending()
    ctx.ops.save_draft_edits(review_id, 1, {"material": "SUS304"}, "kim")
    action_id = f"{review_id}-r1"
    decision = {"action": "reject", "reviewer": "kim", "review_round": 1, "reject_reason": "OTHER"}
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="reject", request=decision)
    with runner.slot() as submit:
        submit(Job(review_id, "reject", action_id, decision))
    assert ctx.ops.get_action(action_id)["status"] == "queued"
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] == "done" and action["error"] is None
    assert action["result"] == {"review_status": "rejected", "review_round": 1, "part_no": None, "returned_issues": []}
    assert ctx.ops.list_draft_edits(review_id) == {}
    assert ctx.ops.list_review_actions(review_id)[0]["payload"]["discarded_edits"] == {"material": "SUS304"}
    runner.close()


def test_recheck_job_resumes_to_next_round_and_keeps_drafts(ctx: RegistryContext) -> None:
    """recheck(A-19, CR-004)는 다른 재개처럼 resume_run으로 돌고, 반려·클래스 지정과 달리 저장분을 버리지 않는다."""
    assert ctx.ops is not None
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.run_pending()
    action_id = f"{review_id}-r1"
    decision = {"action": "recheck", "reviewer": "kim", "review_round": 1}
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="recheck", request=decision)
    with runner.slot() as submit:
        submit(Job(review_id, "recheck", action_id, decision))
    assert task(ctx, review_id)["status"] == "processing"
    ctx.ops.save_draft_edits(review_id, 1, {"material": "SUS304"}, "kim")  # 넣은 뒤 실행 전에 저장(A-05 processing)
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] == "done"
    assert action["result"]["review_status"] == "in_review" and action["result"]["review_round"] == 2
    assert [a["action"] for a in ctx.ops.list_review_actions(review_id)] == ["recheck"]
    assert set(ctx.ops.list_draft_edits(review_id)) == {"material"}
    runner.close()


def test_failure_marks_failed_with_stage_then_retry_continues(ctx: RegistryContext) -> None:
    calls = {"n": 0}

    def flaky_dedupe(state: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일부러 실패")
        return {"duplicates": [], "issues_by_stage": {"dedupe": []}}

    runner = Runner(ctx, graph_factory({"dedupe": flaky_dedupe}), max_queue=5, sync=True,
                    proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.run_pending()
    failed = task(ctx, review_id)
    assert failed["status"] == "failed" and failed["current_stage"] == "dedupe" and "일부러 실패" in failed["failed_reason"]
    with runner.slot() as submit:
        submit(Job(review_id, "retry"))
    runner.run_pending()
    assert task(ctx, review_id)["status"] == "in_review" and calls["n"] == 2  # 실패한 노드부터 다시


def test_failed_resume_marks_action_failed(ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    action_id = f"{review_id}-r1"
    decision = {"action": "approve", "reviewer": "kim"}
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve", request=decision)
    with runner.slot() as submit:  # 그래프를 시작하지 않은 검토 건에 재개를 넣으면(잘못된 순서) 작업이 실패로 남는다
        submit(Job(review_id, "approve", action_id, decision))
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] == "failed" and action["error"]
    assert task(ctx, review_id)["status"] == "failed"


def test_thread_runner_drains_on_close(ctx: RegistryContext) -> None:
    runner = Runner(ctx, graph_factory(), max_queue=5, proposals=fake_proposals(ctx.ops))
    runner.start()
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.close()  # 남은 작업을 마저 돌리고 스레드를 닫는다
    assert task(ctx, review_id)["status"] == "in_review"
    with pytest.raises(RuntimeError):
        with runner.slot():
            pass


def test_returned_issues_are_feedback_only() -> None:
    payload = {"review_round": 3, "issues": [
        {"code": "duplicate_unresolved", "stage": "reserve"}, {"code": "missing_required", "stage": "validate"}]}
    assert [i["code"] for i in returned_issues(payload)] == ["duplicate_unresolved"]
    result = service.RunResult(review_id="R", review_no="rv-1", status="in_review", payload=payload, state={})
    assert action_result(result)["review_round"] == 3


# ---------------------------------------------------------------- 온톨로지 제안 작업(propose, CR-003 E21·E36·E38)


class FakeGenerate:
    """ProposalGenerator 대역. 결과를 돌려주거나 예외를 던진다. during은 생성 도중 끼어드는 일(reset 흉내)."""

    def __init__(self, result: GenerateResult | Exception, during: Callable[[ProposalRecord], None] | None = None) -> None:
        self.result = result
        self.during = during
        self.calls: list[ProposalRecord] = []

    def __call__(self, proposal: ProposalRecord) -> GenerateResult:
        self.calls.append(proposal)
        if self.during is not None:
            self.during(proposal)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


DRAFT_RESULT = GenerateResult(status="draft", draft={"target_class": "HexNut", "classes": []},
                              check_result={"errors": [], "warnings": [], "impacts": []}, llm_output={"reason": "x"},
                              new_codes=("Class:Nut", "Class:HexNut"), target_class="HexNut", trace_id="t-1")


def no_graph() -> AbstractContextManager[Graph]:
    raise AssertionError("propose 작업은 그래프(체크포인터)를 열지 않는다")


def queued_proposal(ctx: RegistryContext, store: SqlProposalStore) -> tuple[str, str]:
    """검토 대기 중인 검토 건과 그 건의 queued 제안 행."""
    assert ctx.ops is not None
    review_id = upload(ctx)
    ctx.ops.update_review_task(review_id, status="in_review", current_stage="review")
    record, created = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1", review_id=review_id,
                                    doc_id=task(ctx, review_id)["doc_id"], review_round=1, base_version="0.3.0",
                                    prompt_version="1", requested_by="kim")
    assert created
    return review_id, record.proposal_id


def proposal_deps(ctx: RegistryContext, generate: FakeGenerate) -> ProposalDeps:
    assert isinstance(ctx.ops, SqlOpsRepo)
    return ProposalDeps(store=SqlProposalStore(ctx.ops),
                        history=FileOntologyHistory(FileOntologySource(PROJECT_ROOT / "ontology")), generate=generate)


def propose_runner(ctx: RegistryContext, generate: FakeGenerate) -> tuple[Runner, SqlProposalStore]:
    deps = proposal_deps(ctx, generate)
    assert isinstance(deps.store, SqlProposalStore)
    return Runner(ctx, no_graph, max_queue=5, sync=True, proposals=deps), deps.store


def submit_propose(runner: Runner, review_id: str, proposal_id: str) -> None:
    with runner.slot() as submit:
        submit(Job(review_id, "propose", proposal_id=proposal_id))


def test_propose_job_writes_result_and_never_touches_review_task(ctx: RegistryContext) -> None:
    """F1: 제출·성공 뒤에도 검토 건은 in_review 그대로다. api_action·current_stage도 쓰지 않는다."""
    generate = FakeGenerate(DRAFT_RESULT)
    runner, store = propose_runner(ctx, generate)
    review_id, pid = queued_proposal(ctx, store)
    before = task(ctx, review_id)
    submit_propose(runner, review_id, pid)
    assert task(ctx, review_id) == before and runner.pending == 1  # 넣어도 processing이 되지 않는다
    assert runner.run_pending() == 1
    assert task(ctx, review_id) == before
    assert ctx.ops is not None and ctx.ops.latest_action(review_id) is None
    row = store.get(pid)
    assert row is not None and row.status == "draft"
    assert (row.new_codes, row.target_class, row.trace_id, row.draft) == (
        ("Class:HexNut", "Class:Nut"), "HexNut", "t-1", DRAFT_RESULT.draft)
    assert [c.proposal_id for c in generate.calls] == [pid] and generate.calls[0].status == "running"
    runner.close()


@pytest.mark.parametrize(("error", "code"), [
    (GenerateFailed("llm_error", "C:/secret/path 문서 원문"), "llm_error"),
    (GenerateFailed("no_prepared_response"), "no_prepared_response"),
    (RuntimeError("C:/secret/path 문서 원문"), "internal"),
    (KeyError("<script>secret</script>"), "internal"),  # 보안 검토 R5: GenerateFailed 밖의 모든 예외는 internal
])
def test_propose_failure_keeps_fixed_message_only(ctx: RegistryContext, error: Exception, code: str,
                                                  caplog: pytest.LogCaptureFixture) -> None:
    """실패하면 제안 행만 failed(닫힌 코드 + 고정 문장)이고 예외 원문은 로그에만 남는다(E42). 검토 건은 그대로다."""
    runner, store = propose_runner(ctx, FakeGenerate(error))
    review_id, pid = queued_proposal(ctx, store)
    submit_propose(runner, review_id, pid)
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        runner.run_pending()
    row = store.get(pid)
    assert row is not None and (row.status, row.error_code) == ("failed", code)
    assert row.error == ERROR_MESSAGES[row.error_code]  # type: ignore[index]
    assert task(ctx, review_id)["status"] == "in_review"
    assert "secret" not in (row.error or "")
    assert "secret" in caplog.text or code == "no_prepared_response"
    runner.close()


def test_propose_result_lost_to_reset_only_logs(ctx: RegistryContext, caplog: pytest.LogCaptureFixture) -> None:
    """생성 도중 관리자가 reset하면(running → failed) 결과 전이가 지고 로그만 남는다(2R2 ②, E38)."""
    deps = proposal_deps(ctx, FakeGenerate(DRAFT_RESULT))

    def reset(proposal: ProposalRecord) -> None:
        assert deps.store.transition(proposal.proposal_id, from_={"queued", "running"}, to="failed",
                                     error_code="reset", error=ERROR_MESSAGES["reset"])

    runner = Runner(ctx, no_graph, max_queue=5, sync=True,
                    proposals=ProposalDeps(store=deps.store, history=deps.history,
                                           generate=FakeGenerate(DRAFT_RESULT, during=reset)))
    assert isinstance(deps.store, SqlProposalStore)
    review_id, pid = queued_proposal(ctx, deps.store)
    submit_propose(runner, review_id, pid)
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        runner.run_pending()
    row = deps.store.get(pid)
    assert row is not None and (row.status, row.error_code, row.draft) == ("failed", "reset", None)
    assert "결과를 쓰지 않음" in caplog.text
    runner.close()


def test_propose_not_started_when_reset_while_queued(ctx: RegistryContext, caplog: pytest.LogCaptureFixture) -> None:
    generate = FakeGenerate(DRAFT_RESULT)
    runner, store = propose_runner(ctx, generate)
    review_id, pid = queued_proposal(ctx, store)
    submit_propose(runner, review_id, pid)
    assert store.fail_stale(error_code="reset") == 1  # 대기 중에 reset
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        assert runner.run_pending() == 1
    assert generate.calls == [] and "시작하지 않음" in caplog.text
    row = store.get(pid)
    assert row is not None and (row.status, row.error_code) == ("failed", "reset")
    runner.close()


def test_propose_shares_the_queue_with_pipeline_jobs(ctx: RegistryContext) -> None:
    """propose도 같은 대기열과 max_queue를 쓴다(9절 위험)."""
    deps = proposal_deps(ctx, FakeGenerate(DRAFT_RESULT))
    assert isinstance(deps.store, SqlProposalStore)
    runner = Runner(ctx, graph_factory(), max_queue=1, sync=True, proposals=deps)
    review_id, pid = queued_proposal(ctx, deps.store)
    submit_propose(runner, review_id, pid)
    with pytest.raises(QueueFull):
        with runner.slot():
            pass
    runner.run_pending()
    assert runner.pending == 0
    runner.close()


def test_pipeline_kinds() -> None:
    assert PIPELINE_KINDS == {"start", "retry", "apply", "approve", "reject", "class", "recheck"}
    assert set(get_args(JobKind)) == {*PIPELINE_KINDS, "propose"}


def test_lifespan_fails_stale_proposals_before_runner_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    """E36: 앱 수명 주기 시작에서 queued·running 제안을 failed(server_restarted)로 정리한다. 다른 상태는 그대로다."""
    settings = load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None)
    backend = build_backend(settings)
    store = backend.proposals.store
    rows: dict[str, str] = {}
    for status in ("queued", "running", "draft"):
        review_id, _ = service.register_document(backend.ctx, SPEC_03, status="in_review")
        task_row = backend.ctx.ops.get_review_task(review_id) if backend.ctx.ops else None
        assert task_row is not None
        record, _ = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1", review_id=review_id,
                                  doc_id=task_row["doc_id"], review_round=1, base_version="0.3.0", prompt_version="1",
                                  requested_by="kim")
        if status != "queued":
            assert store.transition(record.proposal_id, from_={"queued"}, to="running")
        if status == "draft":
            assert store.transition(record.proposal_id, from_={"running"}, to="draft")
        rows[status] = record.proposal_id
    monkeypatch.setattr(app_module, "get_settings", lambda: settings)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings: backend)
    with TestClient(app_module.create_app()) as client:
        assert client.get("/api/health").status_code == 200
        after = {status: store.get(pid) for status, pid in rows.items()}
        assert {s: (r.status, r.error_code) for s, r in after.items() if r is not None} == {
            "queued": ("failed", "server_restarted"), "running": ("failed", "server_restarted"), "draft": ("draft", None)}
        queued = after["queued"]
        assert queued is not None and queued.error == ERROR_MESSAGES["server_restarted"]


def test_propose_result_with_non_result_status_fails_internal(ctx: RegistryContext,
                                                              caplog: pytest.LogCaptureFixture) -> None:
    """R6: 생성 함수가 draft·invalid가 아닌 상태를 내면 전이를 시도하지 않고 internal로 실패시킨다(전이 거부를 reset 패배로
    오해하는 로그를 남기지 않는다)."""
    odd = GenerateResult(status="approved", draft=None, check_result={}, llm_output=None,  # type: ignore[arg-type]
                         new_codes=(), target_class=None, trace_id=None)
    runner, store = propose_runner(ctx, FakeGenerate(odd))
    review_id, pid = queued_proposal(ctx, store)
    submit_propose(runner, review_id, pid)
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        runner.run_pending()
    row = store.get(pid)
    assert row is not None and (row.status, row.error_code) == ("failed", "internal")
    assert "결과 상태가 아닌" in caplog.text and "결과를 쓰지 않음" not in caplog.text
    runner.close()


class FailingStore:
    """SqlProposalStore를 감싸 정한 상태로의 전이(fail_to)나 행 읽기(fail_get)만 운영 DB 예외로 실패시킨다(BUG-002)."""

    def __init__(self, inner: SqlProposalStore, fail_to: frozenset[str] = frozenset(), fail_get: bool = False) -> None:
        self.inner = inner
        self.fail_to = fail_to
        self.fail_get = fail_get

    def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus, **values: Any) -> bool:
        if to in self.fail_to:
            raise OperationalError("UPDATE ontology_proposal", {}, Exception("database is locked"))
        return self.inner.transition(proposal_id, from_=from_, to=to, **values)

    def get(self, proposal_id: str) -> ProposalRecord | None:
        if self.fail_get:
            raise OperationalError("SELECT ontology_proposal", {}, Exception("database is locked"))
        return self.inner.get(proposal_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def failing_runner(ctx: RegistryContext, **failing: Any) -> tuple[Runner, SqlProposalStore]:
    deps = proposal_deps(ctx, FakeGenerate(DRAFT_RESULT))
    assert isinstance(deps.store, SqlProposalStore)
    store = FailingStore(deps.store, **failing)
    runner = Runner(ctx, no_graph, max_queue=5, sync=True,
                    proposals=ProposalDeps(store=store, history=deps.history, generate=deps.generate))  # type: ignore[arg-type]
    return runner, deps.store


@pytest.mark.parametrize("failing", [{"fail_to": frozenset({"draft"})}, {"fail_get": True}], ids=["write_result", "read_row"])
def test_propose_record_error_fails_internal_instead_of_staying_running(
        ctx: RegistryContext, failing: dict[str, Any], caplog: pytest.LogCaptureFixture) -> None:
    """BUG-002: running으로 바꾼 뒤 결과 기록·행 읽기가 운영 DB 예외를 내면 행은 running에 남지 않고 failed(internal)다.
    예외 원문은 로그에만 남는다. 검토 건은 그대로다."""
    runner, store = failing_runner(ctx, **failing)
    review_id, pid = queued_proposal(ctx, store)
    submit_propose(runner, review_id, pid)
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        assert runner.run_pending() == 1
    row = store.get(pid)
    assert row is not None and (row.status, row.error_code, row.draft) == ("failed", "internal", None)
    assert row.error == ERROR_MESSAGES["internal"] and "locked" not in row.error
    assert "제안 작업 기록 중 예외" in caplog.text and "database is locked" in caplog.text
    assert task(ctx, review_id)["status"] == "in_review"
    runner.close()


def test_propose_failure_record_error_only_logs_and_leaves_row_for_reset(
        ctx: RegistryContext, caplog: pytest.LogCaptureFixture) -> None:
    """BUG-002: 실패 기록마저 예외를 내면 실행기는 멈추지 않고 로그(reset 명령 안내)만 남긴다. 행은 running이고,
    시작 정리(fail_stale)나 reset이 정리한다."""
    runner, store = failing_runner(ctx, fail_to=frozenset({"draft", "failed"}))
    review_id, pid = queued_proposal(ctx, store)
    submit_propose(runner, review_id, pid)
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        assert runner.run_pending() == 1
    row = store.get(pid)
    assert row is not None and row.status == "running"
    assert PROPOSAL_RESET in caplog.text and "작업 기록 실패" not in caplog.text
    assert store.fail_stale(error_code="server_restarted") == 1  # 시작 정리가 복구한다
    runner.close()
