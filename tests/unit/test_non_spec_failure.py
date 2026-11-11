"""KAN-119: 사양서가 아닌 문서가 문서 단위 흐름에서 실패로 끝나는가(실행기 동기 모드, Neo4j·LLM 없이).

수용 기준 ① 실패로 처리 ② 검토 대기로 넘어가지 않음 ③ 온톨로지 제안이 진행되지 않음. 스위치를 끈 경우는 지금 동작(검토 대기)을 확인한다.
"""

from __future__ import annotations

import dataclasses
from contextlib import nullcontext

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.api.runner import Job, Runner
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.llm.schemas import ClassMappingOutput, Quote
from registry.nodes.map_class import NOT_A_SPEC
from registry.service import Graph
from tests.conftest import PROJECT_ROOT
from tests.fakes import FakeLLM, proposal_deps

SPEC_07 = PROJECT_ROOT / "data" / "specs" / "spec_07_not_a_part.txt"
SPEC_11 = PROJECT_ROOT / "data" / "specs" / "spec_11_spring_pin.md"


def mapping(*, states: bool, value: list[tuple[str, str]] = (), reason: str) -> ClassMappingOutput:
    return ClassMappingOutput(evidence=[], value_evidence=[Quote(block_id=b, quote=q) for b, q in value], reason=reason,
                              states_part_values=states, class_code=None, distinguishing_found=[], competing=[])


def node_path(graph: Graph, review_id: str) -> list[str]:
    history = list(graph.get_state_history({"configurable": {"thread_id": review_id}}))
    return [snap.next[0] for snap in reversed(history) if snap.next and snap.next[0] != "__start__"]


def start(ctx: RegistryContext, out: ClassMappingOutput, source: object) -> tuple[Graph, str, list[str], RegistryContext]:
    """문서 하나를 등록해 실행기(동기 모드)로 시작한다. 검토 대기 알림(subscribe_review, 자동 제안의 진입점)을 모은다."""
    run_ctx = dataclasses.replace(ctx, llm=FakeLLM({ClassMappingOutput: [out]}))
    assert run_ctx.ops is not None
    graph = build_graph().compile(checkpointer=InMemorySaver())
    runner = Runner(run_ctx, lambda: nullcontext(graph), max_queue=5, sync=True, proposals=proposal_deps(run_ctx.ops))
    notified: list[str] = []
    runner.subscribe_review(notified.append)
    review_id, _ = service.register_document(run_ctx, source, status="uploaded")  # type: ignore[arg-type]
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    assert runner.run_pending() == 1
    runner.close()
    return graph, review_id, notified, run_ctx


def test_non_spec_document_fails_and_never_reaches_review_or_proposal(ctx: RegistryContext) -> None:
    graph, review_id, notified, run_ctx = start(
        ctx, mapping(states=False, reason="납기 일정과 견적 요청을 알리는 안내문이며 부품 사양이 없다."), SPEC_07)
    ops = require(run_ctx.ops, "ops")
    task = ops.get_review_task(review_id)
    assert task is not None
    assert task["status"] == "failed"  # ①
    assert task["failed_reason"] == f"MappingFailed: {NOT_A_SPEC}. LLM 판단: 납기 일정과 견적 요청을 알리는 안내문이며 부품 사양이 없다."
    assert task["current_stage"] == "map_class"
    assert node_path(graph, review_id) == ["parse", "map_class"]  # ② stage_review·review에 닿지 않는다
    assert ops.current_payload(review_id) is None
    assert notified == []  # ③ 검토 대기 알림이 없으므로 자동 제안이 요청되지 않는다(runner.REVIEW_OUTCOMES)
    assert require(run_ctx.ops, "ops").get_review_task(review_id)["status"] != "in_review"  # type: ignore[index]


def test_failed_item_keeps_its_source_and_reason_for_later_analysis(ctx: RegistryContext) -> None:
    _, review_id, _, run_ctx = start(ctx, mapping(states=False, reason="안내문이다."), SPEC_07)
    ops = require(run_ctx.ops, "ops")
    task = ops.get_review_task(review_id)
    assert task is not None
    doc = ops.get_source_doc(task["doc_id"])
    assert doc is not None and doc["filename"] == SPEC_07.name  # 원본 기록이 남아 오판 여부를 다시 볼 수 있다


def test_spec_with_values_but_no_class_still_goes_to_review(ctx: RegistryContext) -> None:
    """spec_11(스프링핀): 값이 있고 후보 클래스가 없다. 실패가 아니라 클래스 없음 검토 대기이며 제안 알림이 나간다."""
    out = mapping(states=True, value=[("b6", "SUS420J2")], reason="스프링핀 사양이며 후보 클래스에 없다.")
    graph, review_id, notified, run_ctx = start(ctx, out, SPEC_11)
    task = require(run_ctx.ops, "ops").get_review_task(review_id)
    assert task is not None and task["status"] == "in_review" and task["failed_reason"] is None
    assert node_path(graph, review_id) == ["parse", "map_class", "stage_review", "review"]
    assert notified == [review_id]


@pytest.mark.parametrize("path", [SPEC_07], ids=lambda p: p.name)
def test_switch_off_restores_the_old_flow(ctx: RegistryContext, path: object) -> None:
    settings = require(ctx.settings, "settings")
    off = settings.model_copy(update={"mapping": settings.mapping.model_copy(update={"fail_non_spec": False})})
    graph, review_id, notified, run_ctx = start(dataclasses.replace(ctx, settings=off),
                                                mapping(states=False, reason="안내문이다."), path)
    task = require(run_ctx.ops, "ops").get_review_task(review_id)
    assert task is not None and task["status"] == "in_review"
    assert node_path(graph, review_id) == ["parse", "map_class", "stage_review", "review"]
    assert notified == [review_id]
