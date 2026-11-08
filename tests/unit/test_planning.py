"""문서 계획과 분할 확인의 서비스 계층(CR-012 U2a service·U2c, 7.1절 '계획·분할 확인·협력사 품번').

plan_document / confirm_split / _drive(prepare)를 실제 파서·분할 규칙·SQLite 운영 DB·그래프(가짜 모델)로 본다.
사양서는 tmp 내용(spec_09·10 모양)으로 올리고 data/는 건드리지 않는다. 경합은 호출 순서로 정한다(sleep·스레드 없음).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import job_recovery, service
from registry.api.runner import RECOVERED_FROM
from registry.config import Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.jobs import LeaseLost
from registry.parsing.base import ParseError, build_parsers
from registry.planning import planned_input
from registry.split import InvalidSplitDecision, SplitDecision, SplitTooFew
from registry.stores.ops_repo import ReviewTaskRow, SqlOpsRepo

# 품명 칸이 있는 견적 표: 후보 4개(육각볼트, 육각플랜지볼트, 스프링와셔, 합계), 품명이 빈 비고 행은 공통 블록
MIXED_TABLE = """협력사: 한빛정밀

| 품명 | 규격 | 길이 | 재질 |
| --- | --- | --- | --- |
| 육각볼트 | M10 | 50 | SUS304 |
| 육각플랜지볼트 | M8 | 30 | SUS304 |
| 스프링와셔 | M8 |  | SUS304 |
|  | 비고 |  | 전 품목 SUS304 |
| 합계 | 3종 |  |  |
"""
# 품명 칸이 없는 표에 클래스 표기 행이 둘 이상: single + ambiguous(나눠 보기 안이 있다)
CLASS_ROWS = "| 구분 | 내용 | 수량 |\n| --- | --- | --- |\n| 1 | 육각볼트 M10 | 100 |\n| 2 | 육각플랜지볼트 M8 | 50 |\n| 3 | 비고 | 1 |\n"
SPEC_03 = Path(__file__).parents[2] / "data" / "specs" / "spec_03_bom_sts.txt"  # 애매함 없는 하나짜리 사양서


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def ctx(ctx: RegistryContext, ops: SqlOpsRepo, settings: Settings) -> RegistryContext:
    """conftest의 ctx에 파일 SQLite 운영 DB와 품명 단어를 읽는 운영 파서를 끼운다."""
    return dataclasses.replace(ctx, ops=ops, parsers=build_parsers(settings.upload, settings.split))


@pytest.fixture
def graph() -> service.Graph:
    return build_graph().compile(checkpointer=InMemorySaver())


def upload(ctx: RegistryContext, content: str | bytes, name: str = "mixed.md", **kwargs: Any) -> str:
    data = content.encode() if isinstance(content, str) else content
    review_id, _ = service.register_upload(ctx, data, ext=name.rsplit(".", 1)[1], filename=name, status="uploaded",
                                           supplier=kwargs.get("supplier"), supplier_part_no=kwargs.get("supplier_part_no"))
    return review_id


def task_of(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    task = require(ctx.ops, "ops").get_review_task(review_id)
    assert task is not None
    return dict(task)


def doc_of(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    """문서 행 + 분할안. 분할안(plan_proposal)은 get_source_doc에 실리지 않아 doc_plan으로 읽어 덧붙인다."""
    ops = require(ctx.ops, "ops")
    doc_id = task_of(ctx, review_id)["doc_id"]
    doc = ops.get_source_doc(doc_id)
    assert doc is not None and "plan_proposal" not in doc
    plan = ops.doc_plan(doc_id)
    return {**doc, "plan_proposal": plan["plan_proposal"] if plan else None}


def tasks(ctx: RegistryContext, review_id: str) -> list[dict[str, Any]]:
    return [dict(t) for t in require(ctx.ops, "ops").tasks_of_doc(task_of(ctx, review_id)["doc_id"])]


def pending(graph: service.Graph, ctx: RegistryContext, content: str = MIXED_TABLE, name: str = "mixed.md",
            **kwargs: Any) -> str:
    """올린 문서를 시작해 분할 확인 대기까지 보낸다. 후보 1의 review_id."""
    review_id = upload(ctx, content, name, **kwargs)
    result = service.start_document(graph, ctx, review_id)
    assert result.plan_pending
    return review_id


def confirm(ctx: RegistryContext, review_id: str, decision: SplitDecision | None = None, by: str = "김담당") -> service.RunResult | Any:
    return service.confirm_split(ctx, task_of(ctx, review_id)["doc_id"], decision or SplitDecision(action="split"), decided_by=by)


def has_thread(graph: service.Graph, review_id: str) -> bool:
    return graph.get_state({"configurable": {"thread_id": review_id}}).created_at is not None


def graph_values(graph: service.Graph, review_id: str) -> dict[str, Any]:
    return dict(graph.get_state({"configurable": {"thread_id": review_id}}).values)


# ---------------------------------------------------------------- 분할 확인 대기(M17)


def test_multiple_candidates_end_the_job_as_plan_pending_without_running_the_graph(
        graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, MIXED_TABLE)
    result = service.start_document(graph, ctx, review_id)
    assert (result.status, result.payload, result.state, result.plan_pending) == ("uploaded", None, {}, True)
    assert not has_thread(graph, review_id)  # 그래프를 돌리지 않았다
    task, doc = task_of(ctx, review_id), doc_of(ctx, review_id)
    assert (task["status"], task["current_stage"], task["candidate_no"]) == ("uploaded", None, None)
    assert (doc["plan_status"], doc["plan_method"], doc["candidate_count"]) == ("proposed", None, None)
    assert doc["plan_proposal"]["recommended"] == "table_rows"
    assert len(tasks(ctx, review_id)) == 1  # 형제 없음


def test_single_but_ambiguous_also_waits_for_confirmation(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, CLASS_ROWS, "bom.md")
    assert service.start_document(graph, ctx, review_id).plan_pending
    proposal = doc_of(ctx, review_id)["plan_proposal"]
    assert proposal["recommended"] == "single" and proposal["alternative"] is not None
    assert task_of(ctx, review_id)["status"] == "uploaded"


def test_unambiguous_single_goes_to_the_graph_without_confirmation(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, SPEC_03.read_bytes(), "spec_03.txt")
    result = service.start_document(graph, ctx, review_id)
    assert not result.plan_pending and result.status == "in_review" and result.payload is not None
    doc, task = doc_of(ctx, review_id), task_of(ctx, review_id)
    assert (doc["plan_status"], doc["plan_method"], doc["candidate_count"]) == ("confirmed", "single", 1)
    assert doc["plan_proposal"] is None and not doc["supplier_part_no_withheld"]
    assert (task["candidate_no"], task["candidate_block_ids"], task["common_block_ids"]) == (1, None, None)  # M8
    values = graph_values(graph, review_id)
    assert not {"candidate_no", "candidate_block_ids", "common_block_ids"} & values.keys()  # 입력이 지금과 같다


def test_split_disabled_plans_every_document_as_single(graph: service.Graph, ctx: RegistryContext) -> None:
    off = ctx.settings.model_copy(update={"split": ctx.settings.split.model_copy(update={"enabled": False})})
    ctx = dataclasses.replace(ctx, settings=off)
    review_id = upload(ctx, MIXED_TABLE)
    assert not service.start_document(graph, ctx, review_id).plan_pending  # M10
    assert doc_of(ctx, review_id)["plan_method"] == "single"


# ---------------------------------------------------------------- 확인: 이대로 나누기


def test_split_creates_siblings_in_order_and_records_the_decision(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    plan = confirm(ctx, review_id, by="김담당")
    assert plan.method == "table_rows" and [c.candidate_no for c in plan.candidates] == [1, 2, 3, 4]
    rows = tasks(ctx, review_id)
    assert [r["candidate_no"] for r in rows] == [1, 2, 3, 4]
    assert [r["status"] for r in rows] == ["uploaded"] * 4
    assert rows[0]["review_id"] == review_id  # 후보 1은 업로드 때 만든 검토 건이다
    assert ["육각볼트", "육각플랜지볼트", "스프링와셔", "합계"] == [r["candidate_label"].split("=")[1].split(" |")[0] for r in rows]
    assert all(r["candidate_block_ids"] and r["common_block_ids"] == rows[0]["common_block_ids"] for r in rows)
    assert len({r["review_id"] for r in rows}) == 4 and len({r["review_no"] for r in rows}) == 4
    doc = doc_of(ctx, review_id)
    assert (doc["plan_status"], doc["plan_method"], doc["candidate_count"], doc["supplier_part_no_withheld"]) == (
        "confirmed", "table_rows", 4, True)
    assert doc["plan_version"] == plan.version
    assert (doc["plan_decided_by"], doc["plan_proposal"]["decision"]) == (
        "김담당", {"action": "split", "use": "proposal", "exclude": [], "reviewer": "김담당"})
    assert doc["plan_proposal"]["recommended"] == "table_rows"  # 분할안은 남는다


def test_sibling_langsmith_thread_follows_the_review_id(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    confirm(ctx, review_id)
    with ctx.ops.read_session() as s:  # type: ignore[union-attr]
        threads = {r.review_id: r.langsmith_thread for r in s.query(ReviewTaskRow).all()}
    siblings = tasks(ctx, review_id)[1:]
    assert len(siblings) == 3
    assert all(threads[r["review_id"]] == service.langsmith_thread(ctx, r["review_id"]) for r in siblings)


def test_exclude_turns_the_candidate_into_a_common_block_and_renumbers(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    plan = confirm(ctx, review_id, SplitDecision(action="split", exclude=(2, 4)))
    assert [c.candidate_no for c in plan.candidates] == [1, 2]
    rows = tasks(ctx, review_id)
    assert [r["candidate_no"] for r in rows] == [1, 2]
    assert ["육각볼트" in rows[0]["candidate_label"], "스프링와셔" in rows[1]["candidate_label"]] == [True, True]
    blocks = {b["block_id"]: b["text"] for b in doc_of(ctx, review_id)["plan_proposal"]["blocks"]}
    commons = [blocks[i] for i in rows[0]["common_block_ids"]]
    assert any("육각플랜지볼트" in t for t in commons) and any("합계" in t for t in commons)  # 뺀 후보의 블록이 공통 블록이 됐다
    assert rows[0]["common_block_ids"] == rows[1]["common_block_ids"]
    assert doc_of(ctx, review_id)["plan_proposal"]["decision"]["exclude"] == [2, 4]


def test_too_few_remaining_candidates_write_nothing(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    with pytest.raises(SplitTooFew):
        confirm(ctx, review_id, SplitDecision(action="split", exclude=(2, 3, 4)))
    assert doc_of(ctx, review_id)["plan_status"] == "proposed" and len(tasks(ctx, review_id)) == 1


def test_unknown_candidate_or_unavailable_option_is_invalid(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    with pytest.raises(InvalidSplitDecision):
        confirm(ctx, review_id, SplitDecision(action="split", exclude=(9,)))
    with pytest.raises(InvalidSplitDecision):
        confirm(ctx, review_id, SplitDecision(action="split", use="alternative"))  # 규칙이 물러난 안이 없다
    assert doc_of(ctx, review_id)["plan_status"] == "proposed"


def test_alternative_option_can_be_chosen_for_ambiguous_single(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx, CLASS_ROWS, "bom.md")
    with pytest.raises(InvalidSplitDecision):
        confirm(ctx, review_id, SplitDecision(action="split"))  # 권고가 single이라 proposal 안이 없다
    plan = confirm(ctx, review_id, SplitDecision(action="split", use="alternative"))
    assert plan.method == "table_rows" and len(plan.candidates) == 2
    assert [r["candidate_no"] for r in tasks(ctx, review_id)] == [1, 2]


# ---------------------------------------------------------------- 확인: 나누지 않기(M8)


def test_no_split_confirms_single_and_the_first_input_is_unchanged(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx, supplier="SupplierB", supplier_part_no="HB-0830")
    plan = confirm(ctx, review_id, SplitDecision(action="no_split"))
    assert plan.method == "single" and len(plan.candidates) == 1
    task, doc = task_of(ctx, review_id), doc_of(ctx, review_id)
    assert (task["candidate_no"], task["candidate_block_ids"]) == (1, None)
    assert (doc["plan_status"], doc["plan_method"], doc["candidate_count"], doc["supplier_part_no_withheld"]) == (
        "confirmed", "single", 1, False)
    assert doc["plan_proposal"]["decision"]["action"] == "no_split"
    base = service._document_input(ctx, review_id)
    assert planned_input(ctx, base) == base  # 후보 1의 그래프 입력이 지금과 같다
    assert base["supplier_part_no"] == "HB-0830"


def test_second_confirmation_loses_and_adds_no_rows(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    confirm(ctx, review_id)
    with pytest.raises(service.SplitNotPending):
        confirm(ctx, review_id, SplitDecision(action="no_split"))
    assert len(tasks(ctx, review_id)) == 4 and doc_of(ctx, review_id)["plan_method"] == "table_rows"


def test_confirmation_is_refused_while_the_first_candidate_is_processing(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    service.claim_review(ctx, review_id, from_={"uploaded"})  # 자동 시작이 후보 1을 잡았다
    with pytest.raises(service.SplitNotPending):
        confirm(ctx, review_id)
    assert doc_of(ctx, review_id)["plan_status"] == "proposed" and len(tasks(ctx, review_id)) == 1


def test_confirmation_needs_a_pending_proposal(graph: service.Graph, ctx: RegistryContext) -> None:
    done = upload(ctx, SPEC_03.read_bytes(), "spec_03.txt")
    service.start_document(graph, ctx, done)  # 확인이 필요 없던 문서(single 확정)
    with pytest.raises(service.SplitNotPending):
        confirm(ctx, done)
    with pytest.raises(service.SplitNotPending):
        service.confirm_split(ctx, "01JNOSUCHDOC00000000000000", SplitDecision(action="split"), decided_by="김담당")


def test_confirm_split_reads_no_checkpointer_and_no_file(graph: service.Graph, ctx: RegistryContext,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """API 요청 스레드에서 불러도 된다: 원본 파일을 다시 읽지 않고(저장된 분할안만 쓴다) 그래프·체크포인터를 받지 않는다."""
    review_id = pending(graph, ctx)
    parsers = require(ctx.parsers, "parsers")
    monkeypatch.setattr(type(parsers), "layout", lambda *a, **k: pytest.fail("원본을 다시 읽었다"))
    monkeypatch.setattr(type(parsers), "parse", lambda *a, **k: pytest.fail("원본을 다시 읽었다"))
    assert confirm(ctx, review_id).method == "table_rows"


# ---------------------------------------------------------------- 확인 뒤 후보 1의 시작과 그래프 입력


def test_first_candidate_runs_the_graph_through_the_recorded_plan(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx, supplier="SupplierB", supplier_part_no="HB-0830")
    plan = confirm(ctx, review_id)
    result = service.start_document(graph, ctx, review_id)  # 확인 뒤 후보 1: 계획 단계를 지나 기록된 계획을 읽는다
    assert not result.plan_pending and result.status in {"in_review", "needs_review"}
    first = plan.candidates[0]
    values = graph_values(graph, review_id)
    assert values["candidate_no"] == 1 and values["candidate_block_ids"] == first.block_ids
    assert values["common_block_ids"] == first.common_block_ids and values["ontology_version"] == plan.version
    assert {b["block_id"] for b in values["blocks"]} == set(first.block_ids) | set(first.common_block_ids)  # parse가 거른다
    assert tasks(ctx, review_id)[0]["status"] == result.status


def test_siblings_start_with_their_own_blocks_in_the_planned_version(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    plan = confirm(ctx, review_id)
    sibling = tasks(ctx, review_id)[2]
    result = service.start_document(graph, ctx, sibling["review_id"])
    assert not result.plan_pending
    values = graph_values(graph, sibling["review_id"])
    assert values["candidate_no"] == 3 and values["candidate_block_ids"] == plan.candidates[2].block_ids
    assert doc_of(ctx, review_id)["plan_status"] == "confirmed"  # 형제의 계획 단계는 다시 쓰지 않는다


def test_multi_candidate_input_withholds_the_supplier_part_no_but_keeps_the_supplier(
        graph: service.Graph, ctx: RegistryContext) -> None:
    """M9: 후보가 2개 이상이면 입력 supplier_part_no가 None이고 협력사 코드는 그대로다."""
    review_id = pending(graph, ctx, supplier="SupplierB", supplier_part_no="HB-0830")
    assert doc_of(ctx, review_id)["supplier_part_no"] == "HB-0830"  # 업로드 입력은 문서에 남는다
    confirm(ctx, review_id)
    for row in (tasks(ctx, review_id)[0], tasks(ctx, review_id)[1]):
        base = service._document_input(ctx, row["review_id"])
        assert base["supplier_part_no"] == "HB-0830"
        planned = planned_input(ctx, base)
        assert planned["supplier_part_no"] is None and planned["supplier"] == "SupplierB"
        assert planned["candidate_no"] == row["candidate_no"] and planned["ontology_version"]
    service.start_document(graph, ctx, review_id)
    values = graph_values(graph, review_id)
    assert values["supplier_part_no"] is None and values["supplier"] == "SupplierB" and values["doc_supplier_part_no"] is None


@pytest.mark.parametrize("decision", [SplitDecision(action="split"), SplitDecision(action="split", exclude=(3,)),
                                      SplitDecision(action="no_split")], ids=["all", "one-excluded", "no-split"])
def test_the_two_m9_criteria_always_agree(graph: service.Graph, ctx: RegistryContext, decision: SplitDecision) -> None:
    """M9 판단 기준이 둘이다: 입력 쪽은 계획의 supplier_part_no_withheld 플래그(planned_input), 노드 쪽은 입력에 후보 블록이
    있는가(extract). 확정 계획의 모든 후보에서 둘이 같아야 한다(후보가 2개 이상 ⇔ 둘 다 참)."""
    review_id = pending(graph, ctx, supplier="SupplierB", supplier_part_no="HB-0830")
    plan = confirm(ctx, review_id, decision)
    withheld = doc_of(ctx, review_id)["supplier_part_no_withheld"]
    assert withheld is (len(plan.candidates) >= 2)
    for row in tasks(ctx, review_id):
        planned = planned_input(ctx, service._document_input(ctx, row["review_id"]))
        by_flag = planned["supplier_part_no"] is None
        by_blocks = bool(planned.get("candidate_block_ids"))
        assert by_flag is by_blocks is withheld, row["candidate_no"]


def test_input_and_plan_disagreement_fails_instead_of_guessing(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    confirm(ctx, review_id)
    ctx.ops.update_review_task(review_id, candidate_block_ids=None)  # type: ignore[union-attr]
    with pytest.raises(RuntimeError, match="후보 열이 맞지 않습니다"):
        planned_input(ctx, service._document_input(ctx, review_id))


# ---------------------------------------------------------------- fence, 실패, 다시 처리


def test_lease_lost_before_recording_writes_no_plan_and_does_not_fail_the_review(
        graph: service.Graph, ctx: RegistryContext) -> None:
    def lost() -> None:
        raise LeaseLost("임대를 잃었다")

    for content, name in ((MIXED_TABLE, "mixed.md"), (SPEC_03.read_bytes(), "spec_03.txt")):  # 분할안 기록과 single 기록 둘 다
        review_id = upload(ctx, content, name)
        with pytest.raises(LeaseLost):
            service.start_document(graph, ctx, review_id, fence=lost)
        assert doc_of(ctx, review_id)["plan_status"] is None  # 아무것도 쓰지 않았다
        assert task_of(ctx, review_id)["status"] == "processing"  # 실패로 덮지 않는다(새 소유자의 것)


def test_fence_is_called_right_before_the_plan_write(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, MIXED_TABLE)
    seen: list[str | None] = []
    service.start_document(graph, ctx, review_id, fence=lambda: seen.append(doc_of(ctx, review_id)["plan_status"]))
    assert seen == [None]  # 기록 앞에서 한 번 불렸고 그때는 아직 쓰이지 않았다


def test_plan_failure_fails_that_review_without_siblings_and_retry_plans_again(
        graph: service.Graph, ctx: RegistryContext) -> None:
    tight = ctx.settings.model_copy(update={"split": ctx.settings.split.model_copy(update={"max_candidates": 2})})
    review_id = upload(ctx, MIXED_TABLE)
    with pytest.raises(ParseError, match="상한"):
        service.start_document(graph, dataclasses.replace(ctx, settings=tight), review_id)
    task = task_of(ctx, review_id)
    assert task["status"] == "failed" and "상한" in task["failed_reason"]
    assert doc_of(ctx, review_id)["plan_status"] is None and len(tasks(ctx, review_id)) == 1
    assert not has_thread(graph, review_id)
    service.claim_review(ctx, review_id, from_={"failed"})  # 다시 처리(A-02/retry): thread가 없으니 처음부터, 다시 계획한다
    retried = service.retry_run(graph, ctx, review_id)
    assert retried.plan_pending and doc_of(ctx, review_id)["plan_status"] == "proposed"


def test_parse_error_during_planning_fails_the_review(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = upload(ctx, b"a,b\x00,c\n1,2,3\n", "bad.csv")
    with pytest.raises(ParseError):
        service.start_document(graph, ctx, review_id)
    assert task_of(ctx, review_id)["status"] == "failed" and len(tasks(ctx, review_id)) == 1


def test_start_run_plans_too_but_prepare_run_does_not(graph: service.Graph, ctx: RegistryContext, tmp_path: Path) -> None:
    path = tmp_path / "mixed.md"
    path.write_text(MIXED_TABLE, encoding="utf-8")
    result = service.start_run(graph, ctx, path)  # gold·테스트 경로
    assert result.plan_pending and task_of(ctx, result.review_id)["status"] == "uploaded"
    review_id, graph_input = service.prepare_run(graph, ctx, path)  # 평가 target 경로: 계획을 부르지 않는다
    assert doc_of(ctx, review_id)["plan_status"] is None and "candidate_no" not in graph_input


# ---------------------------------------------------------------- 회수된 작업(job_recovery, 6.3절)


def test_recovered_start_replans_when_it_died_before_recording(graph: service.Graph, ctx: RegistryContext) -> None:
    assert job_recovery.plan("start", job_recovery.RecoveryFacts(has_thread=False)) == "start"
    review_id = upload(ctx, MIXED_TABLE)
    service.claim_review(ctx, review_id, from_={"uploaded"})  # 첫 시도가 processing으로 들어간 뒤 죽었다(계획 기록 전)
    assert service.start_document(graph, ctx, review_id).plan_pending  # 회수된 start 작업이 계획 단계를 다시 지난다
    assert doc_of(ctx, review_id)["plan_status"] == "proposed" and task_of(ctx, review_id)["status"] == "uploaded"


def test_recovered_start_reads_the_recorded_plan(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id = pending(graph, ctx)
    plan = confirm(ctx, review_id)
    service.claim_review(ctx, review_id, from_={"uploaded"})  # 확인 뒤 시작한 작업이 그래프 전에 죽었다
    result = service.start_document(graph, ctx, review_id)  # 회수: 기록된 계획을 읽어 그래프를 돈다(다시 계획하지 않는다)
    assert not result.plan_pending
    assert graph_values(graph, review_id)["candidate_block_ids"] == plan.candidates[0].block_ids


def test_recovered_job_after_the_proposal_was_recorded_cannot_enter(graph: service.Graph, ctx: RegistryContext) -> None:
    """분할안을 기록한 작업이 그 뒤에 죽어 회수되면 후보 1은 이미 uploaded라 enter_recovered(출발 in_review·processing)에 진다."""
    review_id = pending(graph, ctx)
    assert not ctx.ops.transition_review_task(review_id, from_=RECOVERED_FROM, to="processing")  # type: ignore[union-attr]
    assert task_of(ctx, review_id)["status"] == "uploaded"


def test_pending_read_from_an_existing_proposal_returns_the_review_to_uploaded(
        graph: service.Graph, ctx: RegistryContext) -> None:
    """이미 있는 분할안을 읽은 실행(recorded=False)은 자기 processing을 uploaded로 돌려놓는다(processing이 남지 않게)."""
    review_id = pending(graph, ctx)
    service._enter(ctx, review_id, {"uploaded"})  # 시작 가드가 막지 못한 경로(예: CLI 직접 호출)로 processing에 들어갔다
    assert task_of(ctx, review_id)["status"] == "processing"
    result = service._drive(graph, ctx, review_id, service._document_input(ctx, review_id),
                            prepare=service._planned(service._document_input(ctx, review_id)))
    assert result.plan_pending and task_of(ctx, review_id)["status"] == "uploaded"
