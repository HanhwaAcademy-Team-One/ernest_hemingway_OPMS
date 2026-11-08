"""애매한 분할의 자동 해소 흐름(사용자 결정 11/09): 서비스(plan_document)·CLI·웹 API·자동 시작·reconcile 검사 15.

설정 split.auto_confirm.enabled와 resolve_ambiguous를 켜고 돌린다(테스트의 기본 설정은 둘 다 꺼서 수동 확인 경로를 본다.
tests/conftest.with_auto_confirm). 경합·실패는 호출 순서와 monkeypatch로 정한다(sleep·스레드 없음).
판단 함수 자체(auto_decision)는 test_split_auto_decision.py가, 애매함 없는 분할의 자동 확정은 test_split_auto_confirm_flow.py가 본다.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, planning, service
from registry.api.auto_start import AutoStarter
from registry.config import AutoStartSettings, Settings
from registry.contracts import REVIEWER_MAX_LEN, SplitProposalView
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.jobs import LeaseLost
from registry.parsing.base import build_parsers
from registry.planning import AUTO_SPLIT_AMBIGUOUS_REVIEWER, AUTO_SPLIT_REVIEWER
from registry.split import DocPlan, SplitDecision
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.api_util import Api, ApiFactory, api_factory
from tests.conftest import with_auto_confirm
from tests.fakes import FakeLLM, proposal_deps
from tests.unit.test_planning import MIXED_TABLE, has_thread, task_of, tasks, upload
from tests.unit.test_split_auto_confirm import CLASS_ROWS, HIDDEN_HEADING, NO_SHARED, TABLE_AND_SECTIONS, TWO_TABLES, UNNAMED

UNNAMED_CSV = "내역,수량,단가\n육각볼트 M10x50,100,120\n스프링와셔 M8,200,20\n"
NO_SPLIT_DECISION = {"action": "no_split", "use": "proposal", "exclude": [], "reviewer": AUTO_SPLIT_AMBIGUOUS_REVIEWER}
SPLIT_DECISION = {"action": "split", "use": "proposal", "exclude": [], "reviewer": AUTO_SPLIT_AMBIGUOUS_REVIEWER}
DOCS = "/api/v1/documents"


@pytest.fixture
def graph() -> service.Graph:
    return build_graph().compile(checkpointer=InMemorySaver())


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def ctx(ctx: RegistryContext, ops: SqlOpsRepo, settings: Settings) -> RegistryContext:
    """애매함 자동 해소를 켠 설정과 운영 파서의 context(루트 ctx의 설정은 수동 확인 경로다)."""
    auto = with_auto_confirm(settings, enabled=True, resolve_ambiguous=True)
    return dataclasses.replace(ctx, settings=auto, ops=ops, parsers=build_parsers(auto.upload, auto.split))


def with_auto(ctx: RegistryContext, **changes: Any) -> RegistryContext:
    enabled = changes.pop("enabled", True)
    return dataclasses.replace(ctx, settings=with_auto_confirm(require(ctx.settings, "settings"), enabled, **changes))


def plan_row(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    plan = require(ctx.ops, "ops").doc_plan(task_of(ctx, review_id)["doc_id"])
    assert plan is not None
    return dict(plan)


def start(graph: service.Graph, ctx: RegistryContext, content: str | bytes, name: str) -> tuple[str, service.RunResult]:
    review_id = upload(ctx, content, name)
    return review_id, service.start_document(graph, ctx, review_id)


def xlsx_unnamed() -> bytes:
    import io

    book = openpyxl.Workbook()
    for row in (["내역", "수량", "단가"], ["육각볼트 M10x50", 100, 120], ["스프링와셔 M8", 200, 20]):
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def force_reasons(monkeypatch: pytest.MonkeyPatch, reasons: list[str]) -> None:
    """실제 규칙이 아직 내지 않는 모양(나눔 권고 + 다른 이유가 섞임)을 분할안 단계에서 만든다."""
    real = planning._propose
    monkeypatch.setattr(planning, "_propose", lambda c, d: dataclasses.replace(real(c, d), reasons=reasons))


# ---------------------------------------------------------------- 서비스: 나누지 않기(규칙의 추천이 single)


@pytest.mark.parametrize(("name", "content", "reason"), [
    ("unnamed.md", UNNAMED, "unclassified_table_rows"),
    ("unnamed.csv", UNNAMED_CSV, "unclassified_table_rows"),
    ("unnamed.xlsx", xlsx_unnamed(), "unclassified_table_rows"),
    ("two_tables.md", TWO_TABLES, "multiple_part_tables"),
    ("table_and_sections.md", TABLE_AND_SECTIONS, "table_and_sections"),
    ("hidden.md", HIDDEN_HEADING, "hidden_headings"),
    ("no_shared.md", NO_SHARED, "no_shared_property"),
    ("class_rows.md", CLASS_ROWS, "class_rows_without_item_column"),
])
def test_an_ambiguous_document_becomes_one_candidate_without_a_person(graph: service.Graph, ctx: RegistryContext, name: str,
                                                                      content: str | bytes, reason: str) -> None:
    review_id, result = start(graph, ctx, content, name)
    assert (result.status, result.payload, result.state) == ("uploaded", None, {})
    assert result.plan_pending and result.plan_auto_confirmed
    assert not has_thread(graph, review_id)  # 이 작업은 그래프를 돌리지 않았다
    plan = plan_row(ctx, review_id)
    assert (plan["plan_status"], plan["plan_method"], plan["candidate_count"]) == ("confirmed", "single", 1)
    assert plan["plan_decided_by"] == AUTO_SPLIT_AMBIGUOUS_REVIEWER and plan["plan_decided_at"]
    assert plan["plan_proposal"]["decision"] == NO_SPLIT_DECISION
    assert plan["plan_proposal"]["reasons"] == [reason]  # 애매함의 이유가 분할안에 그대로 남는다
    assert plan["plan_proposal"]["recommended"] == "single" and plan["plan_signals"]["ambiguous"] is True
    assert plan["supplier_part_no_withheld"] is False  # 후보가 하나라 협력사 품번을 보류하지 않는다(M9)
    [only] = tasks(ctx, review_id)
    assert only["review_id"] == review_id and only["status"] == "uploaded"
    # single의 후보 열은 비어 있다(M8): 후보 번호만 1이고 블록·표시 이름은 null
    assert (only["candidate_no"], only["candidate_block_ids"], only["common_block_ids"], only["candidate_label"]) == (1, None, None, None)


def test_the_alternative_stays_in_the_proposal_but_is_not_chosen(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id, result = start(graph, ctx, TABLE_AND_SECTIONS, "mixed.md")
    assert result.plan_auto_confirmed
    stored = plan_row(ctx, review_id)["plan_proposal"]
    assert stored["alternative"] is not None and stored["split"] is None  # 표 행으로 나누는 안은 기록에 남고
    assert stored["decision"]["use"] == "proposal" and len(tasks(ctx, review_id)) == 1  # 고르지 않았다


def test_the_single_candidate_is_processed_by_the_normal_start_afterwards(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id, _ = start(graph, ctx, UNNAMED, "unnamed.md")
    before = plan_row(ctx, review_id)
    result = service.start_document(graph, ctx, review_id)  # 자동 시작이 uploaded 후보 1을 다시 시작한다(claim은 시작 쪽 몫)
    assert not result.plan_pending and result.status in {"in_review", "needs_review"}
    assert has_thread(graph, review_id)
    assert plan_row(ctx, review_id) == before and len(tasks(ctx, review_id)) == 1  # 계획은 다시 쓰이지 않는다
    [only] = tasks(ctx, review_id)
    assert (only["candidate_no"], only["candidate_block_ids"]) == (1, None)


def test_second_attempt_reads_the_recorded_single_plan_and_writes_nothing(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id, _ = start(graph, ctx, UNNAMED, "unnamed.md")
    before_plan, before_tasks = plan_row(ctx, review_id), tasks(ctx, review_id)
    again = planning.plan_document(ctx, task_of(ctx, review_id))
    assert isinstance(again, DocPlan) and again.method == "single" and len(again.candidates) == 1
    assert plan_row(ctx, review_id) == before_plan and tasks(ctx, review_id) == before_tasks  # 결정 시각 그대로


def test_the_reviewer_constants_fit_the_contract_and_differ() -> None:
    assert AUTO_SPLIT_AMBIGUOUS_REVIEWER != AUTO_SPLIT_REVIEWER
    assert AUTO_SPLIT_AMBIGUOUS_REVIEWER.startswith(AUTO_SPLIT_REVIEWER)
    assert 1 <= len(AUTO_SPLIT_AMBIGUOUS_REVIEWER) <= REVIEWER_MAX_LEN


# ---------------------------------------------------------------- 서비스: 나눔 권고에 다른 이유가 섞임


def test_a_recommended_split_with_mixed_reasons_is_split_and_recorded_as_resolved_ambiguity(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    force_reasons(monkeypatch, ["multiple_candidates", "hidden_headings"])
    review_id, result = start(graph, ctx, MIXED_TABLE, "mixed.md")
    assert result.plan_pending and result.plan_auto_confirmed
    plan = plan_row(ctx, review_id)
    assert (plan["plan_status"], plan["plan_method"], plan["candidate_count"]) == ("confirmed", "table_rows", 4)
    assert plan["plan_decided_by"] == AUTO_SPLIT_AMBIGUOUS_REVIEWER
    assert plan["plan_proposal"]["decision"] == SPLIT_DECISION
    assert plan["plan_proposal"]["reasons"] == ["multiple_candidates", "hidden_headings"]
    assert [t["status"] for t in tasks(ctx, review_id)] == ["uploaded"] * 4


def test_without_the_extension_a_mixed_reasons_split_waits_for_a_person(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    force_reasons(monkeypatch, ["multiple_candidates", "hidden_headings"])
    review_id, result = start(graph, with_auto(ctx, resolve_ambiguous=False), MIXED_TABLE, "mixed.md")
    assert result.plan_pending and not result.plan_auto_confirmed
    assert plan_row(ctx, review_id)["plan_status"] == "proposed" and len(tasks(ctx, review_id)) == 1


# ---------------------------------------------------------------- 서비스: 사람에게 남기는 경우, 중단, 경합


def test_resolve_ambiguous_off_and_disabled_leave_ambiguous_documents_to_a_person(graph: service.Graph, ctx: RegistryContext) -> None:
    off, result = start(graph, with_auto(ctx, resolve_ambiguous=False), UNNAMED, "off.md")  # 이전 단계 동작
    assert result.plan_pending and not result.plan_auto_confirmed and plan_row(ctx, off)["plan_status"] == "proposed"
    disabled, result = start(graph, with_auto(ctx, enabled=False, resolve_ambiguous=True), UNNAMED, "disabled.md")
    assert result.plan_pending and not result.plan_auto_confirmed and plan_row(ctx, disabled)["plan_status"] == "proposed"
    for review_id in (off, disabled):
        plan = plan_row(ctx, review_id)
        assert plan["plan_decided_by"] is None and "decision" not in plan["plan_proposal"] and len(tasks(ctx, review_id)) == 1


def test_resolve_ambiguous_off_still_confirms_a_clean_split(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id, result = start(graph, with_auto(ctx, resolve_ambiguous=False), MIXED_TABLE, "mixed.md")
    assert result.plan_auto_confirmed and plan_row(ctx, review_id)["plan_decided_by"] == AUTO_SPLIT_REVIEWER


def test_a_split_over_the_candidate_limit_is_left_to_a_person_even_when_ambiguous(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    force_reasons(monkeypatch, ["multiple_candidates", "hidden_headings"])
    review_id, result = start(graph, with_auto(ctx, max_candidates=3, resolve_ambiguous=True), MIXED_TABLE, "mixed.md")  # 후보 4개 > 3
    assert result.plan_pending and not result.plan_auto_confirmed
    assert plan_row(ctx, review_id)["plan_status"] == "proposed" and len(tasks(ctx, review_id)) == 1


def test_a_crash_between_the_two_writes_leaves_a_proposal_a_person_can_confirm(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    review_id = upload(ctx, UNNAMED, "unnamed.md")

    def crash(*args: object, **kwargs: object) -> None:
        raise RuntimeError("운영 DB 연결 끊김")

    monkeypatch.setattr(planning, "confirm_split", crash)
    with pytest.raises(RuntimeError, match="연결 끊김"):
        service.start_document(graph, ctx, review_id)
    plan, task = plan_row(ctx, review_id), task_of(ctx, review_id)
    assert (plan["plan_status"], plan["plan_decided_by"]) == ("proposed", None)
    assert plan["plan_proposal"]["reasons"] == ["unclassified_table_rows"]
    assert (task["status"], task["failed_reason"]) == ("uploaded", None)  # 실패가 아니라 확인 대기다
    monkeypatch.undo()
    service.confirm_split(ctx, task["doc_id"], SplitDecision(action="split", use="alternative"), decided_by="김담당")
    assert plan_row(ctx, review_id)["plan_decided_by"] == "김담당" and len(tasks(ctx, review_id)) == 2


def test_losing_the_lease_before_the_second_write_leaves_a_proposal(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, UNNAMED, "unnamed.md")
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


def test_a_person_who_confirms_between_the_two_writes_keeps_their_decision(
        graph: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    review_id = upload(ctx, UNNAMED, "unnamed.md")
    real = planning.confirm_split

    def person_first(ctx_: RegistryContext, doc_id: str, decision: SplitDecision, *, decided_by: str) -> DocPlan:
        real(ctx_, doc_id, SplitDecision(action="split", use="alternative"), decided_by="김담당")
        return real(ctx_, doc_id, decision, decided_by=decided_by)  # 진다: SplitNotPending

    monkeypatch.setattr(planning, "confirm_split", person_first)
    result = service.start_document(graph, ctx, review_id)
    assert result.plan_pending and not result.plan_auto_confirmed and result.status == "uploaded"
    plan = plan_row(ctx, review_id)
    assert (plan["plan_status"], plan["plan_decided_by"], plan["candidate_count"]) == ("confirmed", "김담당", 2)
    assert plan["plan_proposal"]["decision"]["action"] == "split" and len(tasks(ctx, review_id)) == 2


# ---------------------------------------------------------------- reconcile 검사 15


def test_resolved_ambiguity_documents_are_clean_plans_for_check_15(graph: service.Graph, ctx: RegistryContext,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    start(graph, ctx, UNNAMED, "unnamed.md")  # 나누지 않기: 후보 1개 single
    force_reasons(monkeypatch, ["multiple_candidates", "hidden_headings"])
    start(graph, ctx, MIXED_TABLE, "mixed.md")  # 이유가 섞인 채 나눔
    monkeypatch.undo()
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


def test_cli_run_says_it_was_ambiguous_but_passed_on_and_exits_zero(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    path = tmp_path / "unnamed.md"
    path.write_text(UNNAMED, encoding="utf-8")
    result = runner.invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "분할 자동 확정: 애매했지만(이유: unclassified_table_rows)" in out and "후보 1개로 넘겼습니다" in out
    assert "분할 확인 대기" not in out and "registry split confirm" not in out
    assert "분할 확인됨" in out and "결정: 나누지 않기" in out and AUTO_SPLIT_AMBIGUOUS_REVIEWER in out
    assert "후보 | review_no | 표시 이름 | 상태 | 클래스" in out and "registry split run doc-0001" in out
    assert "표에 데이터 행이 여럿 있지만" in out  # 이유 문구도 분할안 출력에 그대로 보인다
    [only] = [dict(t) for t in require(ctx.ops, "ops").tasks_of_doc(require(ctx.ops, "ops").resolve_doc_id("doc-0001") or "")]
    assert only["status"] == "uploaded" and only["review_no"] in out


def test_cli_run_with_mixed_reasons_says_the_recommendation_was_followed(
        runner: CliRunner, ctx: RegistryContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    force_reasons(monkeypatch, ["multiple_candidates", "hidden_headings"])
    path = tmp_path / "mixed.md"
    path.write_text(MIXED_TABLE, encoding="utf-8")
    result = runner.invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 0, result.output
    assert "애매했지만(이유: multiple_candidates, hidden_headings) 규칙의 추천대로 후보 4개를 만들었습니다" in result.output


def test_cli_split_show_and_split_run_work_on_a_resolved_ambiguity_document(
        runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    path = tmp_path / "unnamed.md"
    path.write_text(UNNAMED, encoding="utf-8")
    assert runner.invoke(cli.app, ["run", str(path)]).exit_code == 0
    shown = runner.invoke(cli.app, ["split", "show", "doc-0001"])
    assert shown.exit_code == 0 and AUTO_SPLIT_AMBIGUOUS_REVIEWER in shown.output and "나누지 않기" in shown.output
    ran = runner.invoke(cli.app, ["split", "run", "doc-0001"])
    assert ran.exit_code == 0, ran.output
    [only] = [dict(t) for t in require(ctx.ops, "ops").tasks_of_doc(require(ctx.ops, "ops").resolve_doc_id("doc-0001") or "")]
    assert only["status"] in {"in_review", "needs_review"}


def test_cli_run_with_the_extension_off_waits_as_before(runner: CliRunner, ctx: RegistryContext, tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    ctx_off = with_auto(ctx, resolve_ambiguous=False)

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield build_graph().compile(checkpointer=InMemorySaver()), ctx_off

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    path = tmp_path / "unnamed.md"
    path.write_text(UNNAMED, encoding="utf-8")
    result = runner.invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 0 and "분할 확인 대기" in result.output and "registry split confirm" in result.output


# ---------------------------------------------------------------- 웹 API·자동 시작


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def starter(api: Api, max_waiting: int = 2) -> AutoStarter:
    return AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=max_waiting, retry_seconds=30))


def uploaded(api: Api, name: str, data: bytes) -> dict[str, Any]:
    res = api.upload(name, data=data)
    assert res.status_code == 201, res.text
    return dict(res.json())


def test_auto_start_continues_with_the_single_candidate_after_an_ambiguity_is_resolved(make: ApiFactory) -> None:
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"), auto_confirm=True, resolve_ambiguous=True)
    doc = uploaded(api, "unnamed.md", UNNAMED.encode())
    assert starter(api).feed_once() == 1 and api.run() == 1  # 후보 1의 작업이 계획 단계에서 확정하고 끝난다
    [only] = api.ops.tasks_of_doc(doc["doc_id"])
    assert only["status"] == "uploaded" and only["review_id"] == doc["review_id"]
    assert api.ops.get_source_doc(doc["doc_id"])["plan_status"] == "confirmed"  # type: ignore[index]
    assert starter(api).feed_once() == 1 and api.run() == 1  # 자동 시작이 이어 처리한다
    assert api.ops.get_review_task(doc["review_id"])["status"] in {"in_review", "needs_review"}  # type: ignore[index]


def test_a36_shows_that_the_ambiguity_was_resolved_automatically_from_server_values(make: ApiFactory) -> None:
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"), auto_confirm=True, resolve_ambiguous=True)
    doc = uploaded(api, "unnamed.md", UNNAMED.encode())
    assert api.process(doc["doc_id"]).status_code == 202 and api.run() == 1
    got = SplitProposalView.model_validate(api.client.get(f"{DOCS}/{doc['doc_id']}/split").json())
    assert got.plan_state == "confirmed" and got.recommended == "single" and [r.code for r in got.reasons] == ["unclassified_table_rows"]
    assert got.decision is not None
    assert (got.decision.action, got.decision.use, got.decision.exclude, got.decision.reviewer) == (
        "no_split", "proposal", [], AUTO_SPLIT_AMBIGUOUS_REVIEWER)
    assert got.allowed == []
    again = api.client.post(f"{DOCS}/{doc['doc_id']}/split", json={"action": "split", "reviewer": "kim"})
    assert again.status_code == 409  # 자동으로 넘긴 분할은 사람이 다시 확정할 수 없다


def test_the_extension_off_keeps_a02_blocked_with_split_confirm_required(make: ApiFactory) -> None:
    api = make(auto_confirm=True, resolve_ambiguous=False)
    doc = uploaded(api, "unnamed.md", UNNAMED.encode())
    assert api.process(doc["doc_id"]).status_code == 202 and api.run() == 1
    assert api.ops.get_source_doc(doc["doc_id"])["plan_status"] == "proposed"  # type: ignore[index]
    assert api.process(doc["doc_id"]).status_code == 409
