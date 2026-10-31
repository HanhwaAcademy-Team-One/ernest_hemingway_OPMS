"""식별자 발급과 시작 가드(PRD 10.7절)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.stores.ops_repo import SqlOpsRepo


@pytest.fixture
def ctx(clean_ctx: RegistryContext) -> RegistryContext:
    """이 모듈의 경로는 승인·등록까지 간다. 추출값이 normalize·validate를 오류 없이 지나야 한다."""
    return clean_ctx


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    path = tmp_path / "spec.md"
    path.write_text("BOLT, HEX M8-30 SUS304", encoding="utf-8")
    return path


def _ctx(ctx: RegistryContext, db: Path) -> RegistryContext:
    return dataclasses.replace(ctx, ops=SqlOpsRepo(f"sqlite:///{db.as_posix()}"))


def test_new_ops_db_restarts_display_no_but_not_review_id(ctx: RegistryContext, spec: Path, tmp_path: Path) -> None:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    first = service.start_run(graph, _ctx(ctx, tmp_path / "a.sqlite"), spec)
    second = service.start_run(graph, _ctx(ctx, tmp_path / "b.sqlite"), spec)
    assert first.review_no == second.review_no == "rv-0001"
    assert first.review_id != second.review_id
    assert len(first.review_id) == 26


def test_display_numbers_increase_within_one_db(ctx: RegistryContext, spec: Path) -> None:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    numbers = [service.start_run(graph, ctx, spec).review_no for _ in range(2)]
    assert numbers == ["rv-0001", "rv-0002"]


def test_start_guard_rejects_existing_thread(ctx: RegistryContext, spec: Path) -> None:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    first = service.start_run(graph, ctx, spec)
    with pytest.raises(service.RunAlreadyStarted):
        service.start_run(graph, ctx, spec, review_id=first.review_id)
    assert ctx.ops is not None
    assert ctx.ops.next_display_no("rv") == "rv-0002"  # 가드는 아무것도 기록하기 전에 실패한다


def test_start_records_task_and_payload(ctx: RegistryContext, spec: Path) -> None:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    result = service.start_run(graph, ctx, spec, supplier="ACME")
    assert ctx.ops is not None
    task = ctx.ops.get_review_task(result.review_id)
    assert task is not None and task["status"] == "in_review" and task["doc_no"] == "doc-0001"
    payload = ctx.ops.current_payload(result.review_id)
    assert payload is not None and payload["review_no"] == "rv-0001" and payload["doc_no"] == "doc-0001"
    assert ctx.ops.resolve_review_id("rv-0001") == result.review_id

    done = service.resume_run(graph, ctx, "rv-0001", {"action": "approve", "reviewer": "kim"})
    assert done.status == "registered"
    task = ctx.ops.get_review_task(result.review_id)
    assert task is not None and task["status"] == "registered" and task["part_no"] == "P-00000000004"
    assert task["review_round"] == 1


def test_failure_marks_task_failed_and_retry_continues(ctx: RegistryContext, spec: Path) -> None:
    calls = {"n": 0}

    def flaky_dedupe(state: dict) -> dict:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("Neo4j 끊김")
        return {"duplicates": [], "issues_by_stage": {"dedupe": []}}

    graph = build_graph({"dedupe": flaky_dedupe}).compile(checkpointer=InMemorySaver())
    with pytest.raises(ConnectionError):
        service.start_run(graph, ctx, spec)
    assert ctx.ops is not None
    review_id = ctx.ops.resolve_review_id("rv-0001")
    assert review_id is not None
    task = ctx.ops.get_review_task(review_id)
    assert task is not None and task["status"] == "failed" and "Neo4j 끊김" in (task["failed_reason"] or "")

    result = service.retry_run(graph, ctx, "rv-0001")
    assert result.payload is not None and result.status == "in_review"
    task = ctx.ops.get_review_task(review_id)
    assert task is not None and task["failed_reason"] is None
