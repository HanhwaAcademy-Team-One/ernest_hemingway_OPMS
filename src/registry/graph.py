"""그래프 정의(PRD 4절). 노드 10개와 분기.

build_graph()는 빌더를 돌려주고 호출하는 쪽이 compile한다. langgraph.json에 등록하는 graph는 체크포인터 없이 compile한다.
node_overrides는 테스트가 노드를 시나리오 구현으로 바꿔 끼우는 유일한 통로다.
LLM 노드와 저장소를 쓰는 노드에는 일시 오류만 재시도하는 정책을 건다(retry.py, settings.retry).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from langgraph.graph import END, START, StateGraph

from registry import routing
from registry.config import get_settings
from registry.context import RegistryContext
from registry.nodes.dedupe import dedupe
from registry.nodes.extract import extract
from registry.nodes.map_class import map_class
from registry.nodes.normalize import normalize
from registry.nodes.parse import parse
from registry.nodes.register import register
from registry.nodes.reserve_part_no import reserve_part_no
from registry.nodes.review import review
from registry.nodes.stage_review import stage_review
from registry.nodes.validate import validate
from registry.retry import RETRY_NODES, node_retry_policy
from registry.state import PipelineState

NODES: dict[str, Callable[..., dict[str, Any]]] = {
    "parse": parse,
    "map_class": map_class,
    "extract": extract,
    "normalize": normalize,
    "validate": validate,
    "dedupe": dedupe,
    "stage_review": stage_review,
    "review": review,
    "reserve_part_no": reserve_part_no,
    "register": register,
}


def build_graph(node_overrides: Mapping[str, Callable[..., dict[str, Any]]] | None = None) -> StateGraph:
    overrides = dict(node_overrides or {})
    unknown = set(overrides) - set(NODES)
    if unknown:
        raise KeyError(f"없는 노드를 바꾸려 함: {sorted(unknown)}")
    nodes = {**NODES, **overrides}

    builder = StateGraph(PipelineState, context_schema=RegistryContext)
    policy = node_retry_policy(get_settings().retry)
    for name, fn in nodes.items():
        builder.add_node(name, fn, retry_policy=policy if name in RETRY_NODES else None)

    builder.add_edge(START, "parse")
    builder.add_edge("parse", "map_class")
    builder.add_conditional_edges("map_class", routing.route_after_mapping, ["extract", "stage_review"])
    builder.add_edge("extract", "normalize")
    builder.add_edge("normalize", "validate")
    builder.add_conditional_edges("validate", routing.route_after_validate, ["extract", "dedupe"])
    builder.add_edge("dedupe", "stage_review")
    builder.add_edge("stage_review", "review")
    builder.add_conditional_edges("review", routing.route_after_review,
                                  ["review", "extract", "normalize", "dedupe", "reserve_part_no", END])
    builder.add_conditional_edges("reserve_part_no", routing.route_after_reserve, ["review", "stage_review", "register"])
    builder.add_conditional_edges("register", routing.route_after_register, ["review", "stage_review", "dedupe", END])
    return builder


graph = build_graph().compile()
