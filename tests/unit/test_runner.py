"""웹 실행기(PRD 9.2절, Step 10 할 일 2). 동기 모드로 작업 순서를 테스트가 정한다. 작업 스레드 모드는 close()로 끝을 기다린다."""

from __future__ import annotations

import dataclasses
import logging
import re
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from sqlalchemy.exc import OperationalError

from registry import service
from registry.api import app as app_module
from registry.api.runner import (
    PIPELINE_KINDS, Job, JobKind, QueueClosed, QueueFull, Runner, action_result, returned_issues,
)
from registry.config import PROJECT_ROOT, load_settings
from registry.context import Backend, RegistryContext, build_backend
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.lifecycle import RESUME_FROM
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.nodes.stage_review import stage_review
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
    yield RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload, settings.split),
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
        service.claim_review(ctx, review_id, from_={"uploaded"})  # 넣는 쪽(A-02)이 자리 안에서 먼저 진입한다(B2-FIX R2)
        submit(Job(review_id, "start"))
    assert task(ctx, review_id)["status"] == "processing" and runner.pending == 1  # 진입 뒤 넣었고 아직 돌지 않음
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
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="recheck", request=decision,
                          claim=RESUME_FROM)  # 웹 재개처럼 작업 행과 함께 진입한다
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
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve", request=decision,
                          claim={"uploaded"})  # 진입은 넣는 쪽의 일이다(B2-FIX R2). 잘못된 순서를 흉내 내려고 uploaded에서
    with runner.slot() as submit:  # 그래프를 시작하지 않은 검토 건에 재개를 넣으면(잘못된 순서) 작업이 실패로 남는다
        submit(Job(review_id, "approve", action_id, decision))
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] == "failed" and action["error"]
    assert task(ctx, review_id)["status"] == "failed"


def paused_with_approve(ctx: RegistryContext, runner: Runner) -> tuple[str, str]:
    """처리 시작 → 검토 대기, 그리고 웹 승인(A-06)처럼 작업 행과 함께 진입한 승인 작업을 넣는다(아직 돌지 않음)."""
    assert ctx.ops is not None
    review_id = upload(ctx)
    with runner.slot() as submit:
        service.claim_review(ctx, review_id, from_={"uploaded"})
        submit(Job(review_id, "start"))
    runner.run_pending()
    action_id = f"{review_id}-r1"
    decision = {"action": "approve", "reviewer": "kim", "review_round": 1}
    with runner.slot() as submit:
        ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve",
                              request=decision, claim=RESUME_FROM)
        submit(Job(review_id, "approve", action_id, decision))
    return review_id, action_id


def fail_action_write_once(ops: SqlOpsRepo, monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    """api_action을 status로 쓰는 첫 호출이 운영 DB 일시 오류(잠금)로 실패한다."""
    real = ops.update_action
    left = {"n": 1}

    def flaky(action_id: str, **fields: Any) -> None:
        if fields.get("status") == status and left["n"]:
            left["n"] -= 1
            raise OperationalError("UPDATE api_action", {}, Exception("database is locked"))
        real(action_id, **fields)

    monkeypatch.setattr(ops, "update_action", flaky)


def test_first_write_error_fails_the_review_and_the_action_then_retry_continues(
        ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """실행기의 첫 쓰기(api_action running)가 운영 DB 일시 오류로 실패해도 작업 실패로 기록한다(CR-008 P19): 검토 건은
    failed(다시 처리 가능), api_action은 failed. processing·queued에 갇히지 않는다."""
    assert isinstance(ctx.ops, SqlOpsRepo)
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id, action_id = paused_with_approve(ctx, runner)
    fail_action_write_once(ctx.ops, monkeypatch, "running")
    runner.run_pending()
    failed = task(ctx, review_id)
    action = ctx.ops.get_action(action_id)
    assert failed["status"] == "failed" and "database is locked" in failed["failed_reason"]
    assert action is not None and action["status"] == "failed" and "database is locked" in (action["error"] or "")
    with runner.slot() as submit:  # 다시 처리(A-02)
        service.claim_review(ctx, review_id, from_={"failed"})
        submit(Job(review_id, "retry"))
    runner.run_pending()
    assert task(ctx, review_id)["status"] == "in_review"
    runner.close()


def test_result_write_error_does_not_leave_the_action_running(ctx: RegistryContext,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """그래프가 끝난 뒤 api_action done 쓰기가 일시 오류로 실패해도 api_action이 running으로 남지 않는다(재개 결과는
    GET /actions로만 판정한다). 검토 건은 그래프 결과 그대로다."""
    assert isinstance(ctx.ops, SqlOpsRepo)
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id, action_id = paused_with_approve(ctx, runner)
    fail_action_write_once(ctx.ops, monkeypatch, "done")
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] in ("done", "failed")
    assert task(ctx, review_id)["status"] not in ("processing", "failed")
    runner.close()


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


def test_submit_does_not_write_the_review_task(ctx: RegistryContext) -> None:
    """B2-FIX R2(8.4절 규칙 6): submit은 운영 DB에 쓰지 않는다. 진입하지 않고 넣으면 상태·실패 사유가 그대로다."""
    assert ctx.ops is not None
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    ctx.ops.update_review_task(review_id, status="failed", failed_reason="이전 실패")
    before = task(ctx, review_id)
    with runner.slot() as submit:
        submit(Job(review_id, "retry"))
    after = task(ctx, review_id)
    assert (after["status"], after["failed_reason"], after["updated_at"]) == ("failed", "이전 실패", before["updated_at"])
    assert runner.pending == 1
    runner.close()


def test_runner_source_has_no_unconditional_status_write() -> None:
    """실행기의 상태 쓰기는 조건부 전이(실패 기록)뿐이다. update_review_task(status=…)를 다시 넣지 않는다."""
    source = (PROJECT_ROOT / "src" / "registry" / "api" / "runner.py").read_text(encoding="utf-8")
    assert not re.search(r"update_review_task\([^)]*status=", source)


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
    monkeypatch.setattr(app_module, "build_backend", lambda _settings, **_kw: backend)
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


# ---------------------------------------------------------------- 작업 스레드 N개와 대기열(CR-008 U2)
# 스레드 모드의 순서는 Event로 맞춘다. wait·join의 시간 제한은 실패 판정용이다(sleep에 기대지 않는다)

FAIL_AFTER = 30.0
SPEC_01 = PROJECT_ROOT / "data" / "specs" / "spec_01_hexbolt_clean.md"
GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}


@pytest.fixture
def demo() -> Iterator[Backend]:
    """데모 조립(GoldLibrary: 문서마다 gold 응답, 임시 파일 운영 DB, 임시 폴더의 SqliteSaver)."""
    backend = build_backend(load_settings(environ=GOLD_ENV, dotenv_path=None))
    yield backend
    backend.close()


def demo_upload(backend: Backend, spec: Path = SPEC_03) -> str:
    review_id, _ = service.register_document(backend.ctx, spec, status="uploaded")
    return review_id


def demo_task(backend: Backend, review_id: str) -> dict[str, Any]:
    return task(backend.ctx, review_id)


class Gate:
    """on_stage에서 정한 (검토 건, 단계)에 닿으면 reached를 켜고, hold면 release가 켜질 때까지 그 작업을 붙잡는다."""

    def __init__(self) -> None:
        self.reached: dict[tuple[str, str], threading.Event] = {}
        self.hold: set[tuple[str, str]] = set()
        self.release = threading.Event()

    def at(self, review_id: str, stage: str, *, hold: bool = False) -> threading.Event:
        event = self.reached.setdefault((review_id, stage), threading.Event())
        if hold:
            self.hold.add((review_id, stage))
        return event

    def __call__(self, review_id: str, stage: str) -> None:
        key = (review_id, stage)
        if key in self.reached:
            self.reached[key].set()
        if key in self.hold:
            self.release.wait(FAIL_AFTER)


def thread_runner(backend: Backend, gate: Gate, *, workers: int, proposals: ProposalDeps | None = None) -> Runner:
    return Runner(backend.ctx, backend.open_graph, max_queue=20, workers=workers, on_stage=gate,
                  proposals=proposals or backend.proposals)


def test_workers_run_different_reviews_in_parallel(demo: Backend) -> None:
    """A를 extract에서 붙잡은 동안 B가 검토 단계까지 간다(작업 스레드가 하나면 B가 오지 않아 실패한다)."""
    gate = Gate()
    a, b = demo_upload(demo, SPEC_01), demo_upload(demo)
    a_held, b_review = gate.at(a, "extract", hold=True), gate.at(b, "review")
    runner = thread_runner(demo, gate, workers=2)
    runner.start()
    try:
        for review_id in (a, b):
            with runner.slot() as submit:
                submit(Job(review_id, "start"))
        assert a_held.wait(FAIL_AFTER)
        assert b_review.wait(FAIL_AFTER), "A를 붙잡은 동안 B가 돌지 않았다(병렬 아님)"
        assert demo_task(demo, a)["status"] == "processing"
    finally:
        gate.release.set()
        runner.close()
    assert demo_task(demo, a)["status"] == "in_review" and demo_task(demo, b)["status"] == "in_review"


def test_same_review_jobs_never_overlap_and_keep_order(demo: Backend) -> None:
    """A의 처리 시작을 붙잡은 동안 A의 제안 작업은 쉬는 작업 스레드가 있어도 꺼내지 않는다(뒤에 넣은 B는 돈다).
    놓으면 A의 두 작업이 넣은 순서로 끝난다."""
    gate = Gate()
    a, b = demo_upload(demo, SPEC_01), demo_upload(demo)
    a_held, b_review = gate.at(a, "extract", hold=True), gate.at(b, "review")
    seen: list[str] = []
    generate = FakeGenerate(DRAFT_RESULT, during=lambda _p: seen.append(demo_task(demo, a)["status"]))
    deps = proposal_deps(demo.ctx, generate)
    assert isinstance(deps.store, SqlProposalStore)
    record, _ = deps.store.request(proposal_id=new_ulid(), proposal_key=f"{a}|r1|0.3.0|1", review_id=a,
                                   doc_id=demo_task(demo, a)["doc_id"], review_round=1, base_version="0.3.0",
                                   prompt_version="1", requested_by="kim")
    runner = thread_runner(demo, gate, workers=2, proposals=deps)
    runner.start()
    try:
        with runner.slot() as submit:
            submit(Job(a, "start"))
        assert a_held.wait(FAIL_AFTER)
        for job in (Job(a, "propose", proposal_id=record.proposal_id), Job(b, "start")):
            with runner.slot() as submit:
                submit(job)
        assert b_review.wait(FAIL_AFTER)  # 둘째 작업 스레드가 A의 제안을 건너뛰고 B를 꺼냈다
        assert generate.calls == [] and runner.pending == 1
    finally:
        gate.release.set()
        runner.close()
    assert seen == ["in_review"]  # 제안은 A의 처리 시작이 끝난 뒤에 돌았다
    row = deps.store.get(record.proposal_id)
    assert row is not None and row.status == "draft"


class OpenCounter:
    """open_graph 대역: 연 횟수와 닫힌 횟수를 센다. fail이면 열 때 예외."""

    def __init__(self, inner: Callable[[], AbstractContextManager[Graph]], fail: bool = False) -> None:
        self.inner, self.fail = inner, fail
        self.opened = self.closed = 0

    @contextmanager
    def __call__(self) -> Iterator[Graph]:
        if self.fail:
            raise OSError("체크포인터 파일을 열 수 없다")
        self.opened += 1
        try:
            with self.inner() as graph:
                yield graph
        finally:
            self.closed += 1


def test_graph_is_opened_once_and_shared_by_all_workers(demo: Backend) -> None:
    opener = OpenCounter(demo.open_graph)
    runner = Runner(demo.ctx, opener, max_queue=20, workers=3, proposals=demo.proposals)
    runner.start()
    assert opener.opened == 1
    assert runner.worker_names == ("registry-runner-1", "registry-runner-2", "registry-runner-3")
    reviews = [demo_upload(demo, spec) for spec in (SPEC_01, SPEC_03, SPEC_01, SPEC_03)]
    for review_id in reviews:
        with runner.slot() as submit:
            submit(Job(review_id, "start"))
    runner.close()  # 남은 작업을 모두 돌린 뒤 끝난다
    assert (opener.opened, opener.closed) == (1, 1) and runner.worker_names == ()
    assert [demo_task(demo, r)["status"] for r in reviews] == ["in_review"] * 4


def test_graph_open_failure_fails_start(demo: Backend) -> None:
    """D8: 그래프 열기 실패가 작업 스레드 안에서 조용히 죽지 않고 start()가 예외를 올린다. 스레드는 뜨지 않는다."""
    runner = Runner(demo.ctx, OpenCounter(demo.open_graph, fail=True), max_queue=20, workers=2,
                    proposals=demo.proposals)
    with pytest.raises(OSError, match="체크포인터"):
        runner.start()
    assert runner.worker_names == ()
    runner.close()


def test_workers_must_be_positive(ctx: RegistryContext) -> None:
    with pytest.raises(ValueError):
        Runner(ctx, graph_factory(), max_queue=5, workers=0, proposals=fake_proposals(ctx.ops))


def test_close_drains_all_jobs_with_two_workers(demo: Backend) -> None:
    runner = Runner(demo.ctx, demo.open_graph, max_queue=20, workers=2, proposals=demo.proposals)
    runner.start()
    reviews = [demo_upload(demo, spec) for spec in (SPEC_01, SPEC_03, SPEC_01)]
    for review_id in reviews:
        with runner.slot() as submit:
            submit(Job(review_id, "start"))
    runner.close()
    assert [demo_task(demo, r)["status"] for r in reviews] == ["in_review"] * 3
    with pytest.raises(QueueClosed):
        with runner.slot():
            pass


def test_done_runs_even_when_execute_raises(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """execute가 예외를 밖으로 내도(기록 단계 밖의 결함) 그 검토 건이 '도는 중'에 갇히지 않고 다음 작업이 돈다."""
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    real = runner.execute
    calls: list[str] = []

    def boom_once(graph: Graph | None, job: Job) -> None:
        calls.append(job.kind)
        if len(calls) == 1:
            raise RuntimeError("실행기 결함")
        real(graph, job)

    monkeypatch.setattr(runner, "execute", boom_once)
    for _ in range(2):
        with runner.slot() as submit:
            submit(Job(review_id, "start"))
    with pytest.raises(RuntimeError, match="실행기 결함"):
        runner.run_pending()
    assert runner.run_pending() == 1  # 같은 검토 건의 두 번째 작업이 꺼내진다
    assert calls == ["start", "start"] and task(ctx, review_id)["status"] == "in_review"
    runner.close()


def test_failure_after_other_side_finished_does_not_overwrite(ctx: RegistryContext,
                                                              caplog: pytest.LogCaptureFixture) -> None:
    """P19: 작업이 도는 동안 다른 쪽이 검토 건을 in_review로 끝낸 뒤 이 작업이 실패하면 상태를 덮지 않고 경고만 남긴다.
    service._drive도 같은 조건(processing 또는 이 실행의 노드가 쓴 상태)으로만 failed를 쓴다."""
    assert ctx.ops is not None
    ops = ctx.ops

    def other_side_then_fail(state: dict[str, Any]) -> dict[str, Any]:
        ops.update_review_task(state["review_id"], status="in_review")  # 다른 쪽(이 실행 밖의 운영 DB 쓰기)
        raise ValueError("일부러 실패")

    runner = Runner(ctx, graph_factory({"dedupe": other_side_then_fail}), max_queue=5, sync=True,
                    proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        runner.run_pending()
    after = task(ctx, review_id)
    assert after["status"] == "in_review" and after["failed_reason"] is None
    assert "작업 실패를 상태에 쓰지 않음(이미 다른 상태 in_review)" in caplog.text
    runner.close()


def test_failure_of_own_written_status_is_recorded(ctx: RegistryContext,
                                                   caplog: pytest.LogCaptureFixture) -> None:
    """이 실행의 노드가 상태를 쓴 뒤(stage_review → in_review) 죽으면 failed로 남는다(자기가 쥔 상태). 경고는 없다."""

    def stage_then_fail(state: Any, runtime: Any) -> dict[str, Any]:
        stage_review(state, runtime)
        raise ValueError("검토 대기 기록 뒤 죽음")

    runner = Runner(ctx, graph_factory({"stage_review": stage_then_fail}), max_queue=5, sync=True,
                    proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        runner.run_pending()
    after = task(ctx, review_id)
    assert after["status"] == "failed" and "검토 대기 기록 뒤 죽음" in after["failed_reason"]
    assert "작업 실패를 상태에 쓰지 않음" not in caplog.text
    runner.close()


def test_double_start_does_not_overwrite_finished_review(ctx: RegistryContext,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    """D2 흉내: 같은 검토 건의 처리 시작이 둘 들어가면 첫 작업은 in_review로 끝나고, 둘째 작업의 RunAlreadyStarted는
    상태를 failed로 덮지 않는다(P19)."""
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    for _ in range(2):
        with runner.slot() as submit:
            submit(Job(review_id, "start"))
    with caplog.at_level(logging.WARNING, logger="registry.api.runner"):
        assert runner.run_pending() == 2
    after = task(ctx, review_id)
    assert after["status"] == "in_review" and after["failed_reason"] is None
    assert "RunAlreadyStarted" in caplog.text and "이미 다른 상태 in_review" in caplog.text
    runner.close()


def test_job_end_log_has_kind_review_thread_and_times(ctx: RegistryContext, caplog: pytest.LogCaptureFixture) -> None:
    """P12: 작업 끝 로그에 종류·review_id·작업 스레드·대기·실행 시간·결과가 있다."""
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, proposals=fake_proposals(ctx.ops))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    with caplog.at_level(logging.INFO, logger="registry.api.runner"):
        runner.run_pending()
    ends = [r.getMessage() for r in caplog.records if r.getMessage().startswith("작업 끝")]
    assert len(ends) == 1
    pattern = (rf"작업 끝: start {review_id} 스레드 {re.escape(threading.current_thread().name)} "
               r"대기 \d+\.\d{3}초 실행 \d+\.\d{3}초 결과 in_review")
    assert re.fullmatch(pattern, ends[0]), ends[0]
    runner.close()


class CountingLock:
    """threading.Lock 대역: 잡은 횟수와 지금 쥐고 있는지를 기록한다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.acquired = 0
        self.held = False

    def __enter__(self) -> CountingLock:
        self._lock.acquire()
        self.acquired += 1
        self.held = True
        return self

    def __exit__(self, *_exc: object) -> None:
        self.held = False
        self._lock.release()


class GuardedConn:
    """sqlite3 연결 대역: 저장기 잠금을 쥐지 않은 채 연결을 쓰면 기록한다."""

    GUARDED = frozenset({"cursor", "execute", "executescript", "commit"})

    def __init__(self, inner: sqlite3.Connection, lock: CountingLock) -> None:
        self.inner, self.lock = inner, lock
        self.unguarded: list[str] = []

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.inner, name)
        if name not in self.GUARDED:
            return attr

        def guarded(*args: Any, **kwargs: Any) -> Any:
            if not self.lock.held:
                self.unguarded.append(name)
            return attr(*args, **kwargs)

        return guarded


def test_sqlite_saver_cursor_runs_under_its_lock(tmp_path: Path) -> None:
    """체크포인터 잠금 회귀([25] R1, CR-008 P5). 작업 스레드가 SqliteSaver 하나를 같이 쓰는 판단의 근거:
    put·put_writes·get_tuple이 매번 저장기 잠금을 지나고, 연결은 잠금 안에서만 쓰이며, 다른 스레드에서도 쓸 수 있다.
    langgraph-checkpoint-sqlite를 올렸을 때 이 테스트가 깨지면 P5를 다시 판단한다."""
    with SqliteSaver.from_conn_string(str(tmp_path / "checkpoints.sqlite")) as saver:
        lock = CountingLock()
        conn = GuardedConn(saver.conn, lock)
        saver.lock = lock  # type: ignore[assignment]
        saver.conn = conn  # type: ignore[assignment]
        config: Any = {"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}
        saved = saver.put(config, empty_checkpoint(), {"source": "input", "step": -1, "parents": {}}, {})
        assert lock.acquired == 1
        saver.put_writes(saved, [("status", "processing")], task_id="task-1")
        assert lock.acquired == 2
        found: list[Any] = []
        other = threading.Thread(target=lambda: found.append(saver.get_tuple(saved)))  # 다른 스레드(check_same_thread=False)
        other.start()
        other.join(FAIL_AFTER)
        assert found and found[0] is not None and found[0].pending_writes
        assert lock.acquired == 3 and conn.unguarded == [] and not lock.held


def test_lifespan_starts_runner_with_configured_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """수명 주기가 Runner에 workers=settings.api.runner_workers를 넘긴다. 끝나면 작업 스레드가 모두 닫힌다."""
    base = load_settings(environ=GOLD_ENV, dotenv_path=None)
    settings = base.model_copy(update={"api": base.api.model_copy(update={"runner_workers": 2})})
    backend = build_backend(settings)
    monkeypatch.setattr(app_module, "get_settings", lambda: settings)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings, **_kw: backend)
    app = app_module.create_app()
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        runner = app.state.services.runner
        assert runner.workers == 2 and len(runner.worker_names) == 2
    assert runner.worker_names == () and app.state.services is None


def test_lifespan_fails_when_graph_cannot_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """D8: 그래프(체크포인터)를 열지 못하면 앱 시작이 실패하고 조립을 닫는다."""
    settings = load_settings(environ=GOLD_ENV, dotenv_path=None)
    backend = build_backend(settings)
    closed: list[bool] = []

    def close() -> None:
        closed.append(True)
        backend.close()

    broken = dataclasses.replace(backend, open_graph=OpenCounter(backend.open_graph, fail=True), close=close)
    monkeypatch.setattr(app_module, "get_settings", lambda: settings)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings, **_kw: broken)
    with pytest.raises(OSError, match="체크포인터"):
        with TestClient(app_module.create_app()):
            pass
    assert closed == [True]
