"""애매함 없는 분할의 자동 확정 흐름(사용자 결정 11/09): 서비스(plan_document)·CLI·웹 API·자동 시작·reconcile 검사 15.

설정 split.auto_confirm.enabled=true로 돌린다(테스트의 기본 설정은 수동 확인 경로라 tests/conftest.with_auto_confirm으로 켠다).
경합·실패는 호출 순서와 monkeypatch로 정한다(sleep·스레드 없음). 판단 함수 자체(can_auto_confirm)는 test_split_auto_confirm.py가 본다.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, planning, service
from registry.api.auto_start import AutoStarter
from registry.config import AutoStartSettings, Settings
from registry.contracts import DocumentView, SplitProposalView
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.jobs import LeaseLost
from registry.parsing.base import build_parsers
from registry.planning import AUTO_SPLIT_REVIEWER
from registry.split import DocPlan, SplitDecision
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.api_util import Api, ApiFactory, api_factory
from tests.conftest import with_auto_confirm
from tests.fakes import FakeLLM, proposal_deps
from tests.unit.test_planning import MIXED_TABLE, graph, has_thread, task_of, tasks, upload
from tests.unit.test_split_auto_confirm import CLASS_ROWS, HIDDEN_HEADING, NO_SHARED, SECTIONS, TWO_TABLES, UNNAMED

CSV_TABLE = "품명,규격,길이,재질\n육각볼트,M10,50,SUS304\n육각플랜지볼트,M8,30,SUS304\n스프링와셔,M8,,SUS304\n"
PART_TABLE = "| 규격 | 길이 | 재질 |\n| --- | --- | --- |\n| M10 | 50 | SUS304 |\n| M8 | 30 | SUS304 |\n| M6 | 20 | SUS304 |\n"
DECISION = {"action": "split", "use": "proposal", "exclude": [], "reviewer": AUTO_SPLIT_REVIEWER}
DOCS = "/api/v1/documents"


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def ctx(ctx: RegistryContext, ops: SqlOpsRepo, settings: Settings) -> RegistryContext:
    """자동 확정을 켠 설정과 운영 파서의 context(루트 ctx의 설정은 수동 확인 경로다)."""
    auto = with_auto_confirm(settings, enabled=True)
    return dataclasses.replace(ctx, settings=auto, ops=ops, parsers=build_parsers(auto.upload, auto.split))


def with_limit(ctx: RegistryContext, **changes: Any) -> RegistryContext:
    return dataclasses.replace(ctx, settings=with_auto_confirm(require(ctx.settings, "settings"), True, **changes))


def plan_row(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    plan = require(ctx.ops, "ops").doc_plan(task_of(ctx, review_id)["doc_id"])
    assert plan is not None
    return dict(plan)


def start(graph: service.Graph, ctx: RegistryContext, content: str, name: str = "mixed.md") -> tuple[str, service.RunResult]:
    review_id = upload(ctx, content, name)
    return review_id, service.start_document(graph, ctx, review_id)


# ---------------------------------------------------------------- 서비스: 자동 확정


@pytest.mark.parametrize(("name", "content", "method", "count"), [
    ("mixed.md", MIXED_TABLE, "table_rows", 4),        # 품명 칸 표(md). 합계 행도 후보다
    ("parts.csv", CSV_TABLE, "table_rows", 3),         # 품명 칸 표(csv)
    ("sections.md", SECTIONS, "sections", 2),          # 제목 구역
])
def test_unambiguous_split_is_confirmed_without_a_person(graph: service.Graph, ctx: RegistryContext, name: str, content: str,
                                                         method: str, count: int) -> None:
    review_id, result = start(graph, ctx, content, name)
    assert (result.status, result.payload, result.state) == ("uploaded", None, {})
    assert result.plan_pending and result.plan_auto_confirmed
    assert not has_thread(graph, review_id)  # 그래프를 돌리지 않았다
    plan = plan_row(ctx, review_id)
    assert (plan["plan_status"], plan["plan_method"], plan["candidate_count"]) == ("confirmed", method, count)
    assert plan["plan_decided_by"] == AUTO_SPLIT_REVIEWER == "auto-split v1" and plan["plan_decided_at"]
    assert plan["plan_proposal"]["decision"] == DECISION and plan["plan_proposal"]["reasons"] == ["multiple_candidates"]
    rows = tasks(ctx, review_id)
    assert [t["candidate_no"] for t in rows] == list(range(1, count + 1)) and rows[0]["review_id"] == review_id
    assert [t["status"] for t in rows] == ["uploaded"] * count  # 후보 1도 형제도 자동 시작을 기다린다
    assert len({t["review_id"] for t in rows}) == count and all(t["candidate_block_ids"] for t in rows)


def test_second_attempt_reads_the_recorded_plan_and_writes_nothing(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id, _ = start(graph, ctx, MIXED_TABLE)
    before_plan, before_tasks = plan_row(ctx, review_id), tasks(ctx, review_id)
    again = planning.plan_document(ctx, task_of(ctx, review_id))
    assert isinstance(again, DocPlan) and again.method == "table_rows" and len(again.candidates) == 4
    assert plan_row(ctx, review_id) == before_plan and tasks(ctx, review_id) == before_tasks  # 결정 시각·형제 그대로
    # 후보 1의 작업은 확정된 계획으로 그래프를 돈다(다시 확인 대기가 되지 않는다)
    result = service.start_document(graph, ctx, review_id)
    assert not result.plan_pending and result.status in {"in_review", "needs_review"}
    assert len(tasks(ctx, review_id)) == 4 and plan_row(ctx, review_id) == before_plan


def test_a_crash_between_the_two_writes_leaves_a_proposal_a_person_can_confirm(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    review_id = upload(ctx, MIXED_TABLE)

    def crash(*args: object, **kwargs: object) -> None:
        raise RuntimeError("운영 DB 연결 끊김")

    monkeypatch.setattr(planning, "confirm_split", crash)
    with pytest.raises(RuntimeError, match="연결 끊김"):
        service.start_document(graph, ctx, review_id)
    plan, task = plan_row(ctx, review_id), task_of(ctx, review_id)
    assert (plan["plan_status"], plan["plan_decided_by"]) == ("proposed", None)
    assert (task["status"], task["failed_reason"]) == ("uploaded", None)  # 실패가 아니라 확인 대기다
    assert len(tasks(ctx, review_id)) == 1
    monkeypatch.undo()
    service.confirm_split(ctx, task["doc_id"], SplitDecision(action="split"), decided_by="김담당")
    assert plan_row(ctx, review_id)["plan_decided_by"] == "김담당" and len(tasks(ctx, review_id)) == 4


def test_losing_the_lease_before_the_second_write_leaves_a_proposal(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, MIXED_TABLE)
    service.claim_review(ctx, review_id, from_={"uploaded"})
    calls: list[int] = []

    def fence() -> None:  # 분할안 기록 앞은 통과, 확정 앞에서 임대를 잃는다
        calls.append(1)
        if len(calls) == 2:
            raise LeaseLost("임대를 잃었다")

    with pytest.raises(LeaseLost):
        planning.plan_document(ctx, task_of(ctx, review_id), fence)
    assert len(calls) == 2
    assert (plan_row(ctx, review_id)["plan_status"], task_of(ctx, review_id)["status"]) == ("proposed", "uploaded")
    assert len(tasks(ctx, review_id)) == 1


def test_a_person_who_confirms_between_the_two_writes_keeps_their_decision(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    review_id = upload(ctx, MIXED_TABLE)
    real = planning.confirm_split

    def person_first(ctx_: RegistryContext, doc_id: str, decision: SplitDecision, *, decided_by: str) -> DocPlan:
        real(ctx_, doc_id, SplitDecision("split", exclude=(4,)), decided_by="김담당")
        return real(ctx_, doc_id, decision, decided_by=decided_by)  # 진다: SplitNotPending

    monkeypatch.setattr(planning, "confirm_split", person_first)
    result = service.start_document(graph, ctx, review_id)
    assert result.plan_pending and not result.plan_auto_confirmed and result.status == "uploaded"
    plan = plan_row(ctx, review_id)
    assert (plan["plan_status"], plan["plan_decided_by"], plan["candidate_count"]) == ("confirmed", "김담당", 3)
    assert plan["plan_proposal"]["decision"]["exclude"] == [4] and len(tasks(ctx, review_id)) == 3


# ---------------------------------------------------------------- 서비스: 애매하면 그대로 확인 대기


@pytest.mark.parametrize(("name", "content"), [
    ("class_rows.md", CLASS_ROWS),        # class_rows_without_item_column
    ("unnamed.md", UNNAMED),              # unclassified_table_rows
    ("two_tables.md", TWO_TABLES),        # multiple_part_tables
    ("hidden.md", HIDDEN_HEADING),        # hidden_headings
    ("no_shared.md", NO_SHARED),          # no_shared_property
])
def test_ambiguous_documents_still_wait_for_a_person(graph: service.Graph, ctx: RegistryContext, name: str, content: str) -> None:
    review_id, result = start(graph, ctx, content, name)
    assert result.plan_pending and not result.plan_auto_confirmed and result.status == "uploaded"
    plan = plan_row(ctx, review_id)
    assert (plan["plan_status"], plan["plan_decided_by"]) == ("proposed", None) and "decision" not in plan["plan_proposal"]
    assert len(tasks(ctx, review_id)) == 1


def test_candidate_limit_and_disabled_leave_the_confirmation_to_a_person(graph: service.Graph, ctx: RegistryContext) -> None:
    over, result = start(graph, with_limit(ctx, max_candidates=3), MIXED_TABLE, "over.md")  # 후보 4개 > 3
    assert result.plan_pending and not result.plan_auto_confirmed and plan_row(ctx, over)["plan_status"] == "proposed"
    exact, result = start(graph, with_limit(ctx, max_candidates=4), MIXED_TABLE, "exact.md")  # 후보 4개 = 4
    assert result.plan_auto_confirmed and plan_row(ctx, exact)["plan_status"] == "confirmed"
    off = dataclasses.replace(ctx, settings=with_auto_confirm(require(ctx.settings, "settings"), enabled=False))
    manual, result = start(graph, off, MIXED_TABLE, "manual.md")  # 끄면 M17 그대로
    assert result.plan_pending and not result.plan_auto_confirmed and plan_row(ctx, manual)["plan_status"] == "proposed"


# ---------------------------------------------------------------- reconcile 검사 15


def test_auto_confirmed_document_is_a_clean_plan_for_check_15(graph: service.Graph, ctx: RegistryContext) -> None:
    start(graph, ctx, MIXED_TABLE)
    start(graph, ctx, SECTIONS, "sections.md")
    assert isinstance(ctx.products, InMemoryProductRepo)
    report = service.reconcile(graph, ctx, audit=InMemoryRegistryAudit(ctx.products), proposals=proposal_deps(ctx.ops).store,
                               apply=False, now=datetime.now(UTC))
    findings = report.doc_plans
    assert findings.count == 0 and not findings.stale_proposals and report.problems == 0
    assert not (findings.count_mismatch or findings.numbering or findings.missing_blocks or findings.proposed_shape)


# ---------------------------------------------------------------- CLI


@pytest.fixture
def runner(graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield graph, ctx

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    return CliRunner()


def test_cli_run_prints_the_automatic_confirmation_and_exits_zero(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    path = tmp_path / "mixed.md"
    path.write_text(MIXED_TABLE, encoding="utf-8")
    result = runner.invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "분할 자동 확정" in out and "후보 4개를 만들었습니다" in out and "분할 확인 대기" not in out
    assert "분할 확인됨" in out and AUTO_SPLIT_REVIEWER in out and "registry split confirm" not in out
    assert "후보 | review_no | 표시 이름 | 상태 | 클래스" in out and "registry split run doc-0001" in out
    for name in ("육각볼트", "육각플랜지볼트", "스프링와셔", "합계"):
        assert name in out
    rows = [dict(t) for t in require(ctx.ops, "ops").tasks_of_doc(require(ctx.ops, "ops").resolve_doc_id("doc-0001") or "")]
    assert [r["status"] for r in rows] == ["uploaded"] * 4 and all(r["review_no"] in out for r in rows)


def test_cli_split_show_and_split_run_work_on_an_automatically_confirmed_document(
        runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    path = tmp_path / "mixed.md"
    path.write_text(MIXED_TABLE, encoding="utf-8")
    assert runner.invoke(cli.app, ["run", str(path)]).exit_code == 0
    shown = runner.invoke(cli.app, ["split", "show", "doc-0001"])
    assert shown.exit_code == 0 and "분할 확인됨" in shown.output and f"{AUTO_SPLIT_REVIEWER}" in shown.output
    ran = runner.invoke(cli.app, ["split", "run", "doc-0001"])
    assert ran.exit_code == 0, ran.output
    rows = [dict(t) for t in require(ctx.ops, "ops").tasks_of_doc(require(ctx.ops, "ops").resolve_doc_id("doc-0001") or "")]
    assert len(rows) == 4 and all(r["status"] in {"in_review", "needs_review"} for r in rows)


def test_cli_split_run_refuses_a_waiting_or_unknown_document(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    path = tmp_path / "bom.md"
    path.write_text(CLASS_ROWS, encoding="utf-8")
    assert runner.invoke(cli.app, ["run", str(path)]).exit_code == 0  # 확인 대기(자동 확정 대상이 아니다)
    waiting = runner.invoke(cli.app, ["split", "run", "doc-0001"])
    assert waiting.exit_code == 1 and "확정되지 않았습니다" in waiting.output
    assert runner.invoke(cli.app, ["split", "run", "doc-9999"]).exit_code == 1


# ---------------------------------------------------------------- 웹 API·자동 시작


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def starter(api: Api, max_waiting: int = 2) -> AutoStarter:
    return AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=max_waiting, retry_seconds=30))


def uploaded(api: Api, name: str, data: bytes | None = None) -> dict[str, Any]:
    res = api.upload(name, data=data)
    assert res.status_code == 201, res.text
    return dict(res.json())


def test_auto_start_runs_the_candidates_in_number_order_after_an_automatic_confirmation(make: ApiFactory) -> None:
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"), auto_confirm=True)
    first = uploaded(api, "parts.md", PART_TABLE.encode())
    assert starter(api).feed_once() == 1 and api.run() == 1  # 후보 1의 작업이 계획 단계에서 확정하고 끝난다
    rows = api.ops.tasks_of_doc(first["doc_id"])
    assert [t["status"] for t in rows] == ["uploaded"] * 3 and rows[0]["review_id"] == first["review_id"]
    ids = [t["review_id"] for t in rows]
    assert starter(api, max_waiting=2).feed_once() == 2  # 자리 둘: 후보 1, 2 (후보 번호 순)
    assert [api.ops.get_review_task(r)["status"] for r in ids] == ["processing", "processing", "uploaded"]  # type: ignore[index]
    assert api.run() == 2
    assert starter(api, max_waiting=2).feed_once() == 1 and api.run() == 1  # 남은 후보 3
    assert all(api.ops.get_review_task(r)["status"] in {"in_review", "needs_review"} for r in ids)  # type: ignore[index]
    assert [api.ops.get_review_task(r)["candidate_no"] for r in ids] == [1, 2, 3]  # type: ignore[index]


def test_without_auto_start_a02_continues_with_the_candidates(make: ApiFactory) -> None:
    """자동 시작이 꺼진 환경: 자동 확정 뒤 후보는 uploaded로 남고, 사람이 A-02를 부르면 후보 번호 순으로 이어 처리한다."""
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"), auto_confirm=True)
    doc = uploaded(api, "parts.md", PART_TABLE.encode())
    assert api.process(doc["doc_id"]).status_code == 202 and api.run() == 1
    assert api.ops.get_source_doc(doc["doc_id"])["plan_status"] == "confirmed"  # type: ignore[index]
    again = api.process(doc["doc_id"])  # 확인 대기가 아니므로 409가 아니다
    assert again.status_code == 202, again.text
    assert api.run() == 3
    assert all(t["status"] in {"in_review", "needs_review"} for t in api.ops.tasks_of_doc(doc["doc_id"]))


def test_a36_and_a11_show_the_automatic_decision_from_server_values(make: ApiFactory) -> None:
    api = make(auto_confirm=True)
    doc = uploaded(api, "spec_09_mixed_table.csv")
    assert api.process(doc["doc_id"]).status_code == 202 and api.run() == 1
    got = SplitProposalView.model_validate(api.client.get(f"{DOCS}/{doc['doc_id']}/split").json())
    assert got.plan_state == "confirmed" and got.recommended == "table_rows"
    assert got.decision is not None
    assert (got.decision.action, got.decision.use, got.decision.exclude, got.decision.reviewer) == ("split", "proposal", [], AUTO_SPLIT_REVIEWER)
    assert got.decision.decided_at and got.allowed == []  # 확정된 분할안에서는 허용 동작이 없다(서버 값)
    status = DocumentView.model_validate(api.client.get(f"{DOCS}/{doc['doc_id']}/status").json())
    assert status.plan_state == "confirmed" and len(status.candidates) == 5
    again = api.client.post(f"{DOCS}/{doc['doc_id']}/split", json={"action": "split", "reviewer": "kim"})
    assert again.status_code == 409  # 자동 확정된 분할은 사람이 다시 확정할 수 없다
