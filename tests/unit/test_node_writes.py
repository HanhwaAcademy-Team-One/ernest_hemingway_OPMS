"""각 노드(스텁 포함)의 반환 키가 NODE_WRITES 안에 있고, 이슈는 자기 단계에만 쓴다(PRD 5절, CLAUDE.md 원칙 6·10)."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from registry.context import RegistryContext
from registry.graph import NODES, build_graph
from registry.nodes import NODE_STAGES, NODE_WRITES
from tests.conftest import SAMPLE_SPEC


@pytest.fixture
def ctx(clean_ctx: RegistryContext) -> RegistryContext:
    """이 모듈의 경로는 승인·등록까지 간다. 추출값이 normalize·validate를 오류 없이 지나야 한다."""
    return clean_ctx


def _updates(ctx: RegistryContext, *resumes: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    config: Any = {"configurable": {"thread_id": "t"}}
    inputs: list[Any] = [{"review_id": "t", "doc_id": "d", "source_path": str(SAMPLE_SPEC)}]
    inputs += [Command(resume={"reviewer": "kim", **r}) for r in resumes]
    out = []
    for graph_input in inputs:
        for chunk in graph.stream(graph_input, {**config, "run_id": uuid.uuid4()}, context=ctx, stream_mode="updates"):
            out += [(name, update or {}) for name, update in chunk.items() if name != "__interrupt__"]
    return out


def test_node_writes_covers_every_node() -> None:
    assert set(NODE_WRITES) == set(NODES)
    assert set(NODE_STAGES) <= set(NODES)


def test_stub_and_review_outputs_stay_within_node_writes(ctx: RegistryContext) -> None:
    updates = _updates(ctx, {"action": "edit", "edits": {"length": "30"}},
                       {"action": "set_class", "class_code": "HexFlangeBolt"},
                       {"action": "approve", "review_round": 99}, {"action": "approve"})
    updates += _updates(dataclasses.replace(ctx, review_mode="auto", register_mode="dry_run"))
    updates += _updates(ctx, {"action": "reject", "reject_reason": "OTHER"})
    assert {name for name, _ in updates} == set(NODES)
    for name, update in updates:
        assert set(update) <= NODE_WRITES[name], (name, sorted(set(update) - NODE_WRITES[name]))
        stages = set(update.get("issues_by_stage", {}))
        assert stages <= NODE_STAGES.get(name, frozenset()), (name, stages)
