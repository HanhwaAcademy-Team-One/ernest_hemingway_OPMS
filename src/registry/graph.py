"""그래프 정의. Step 0은 hello 노드 하나로 Runtime context 주입과 LangSmith 추적을 확인한다.

build_graph()는 빌더를 돌려주고 호출하는 쪽이 compile한다. langgraph.json에 등록하는 graph는 체크포인터 없이 compile한다.
node_overrides는 테스트가 노드를 시나리오 구현으로 바꿔 끼우는 유일한 통로다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from registry.context import RegistryContext, resolve_context


class HelloState(TypedDict, total=False):
    message: str
    runtime: dict[str, str]


def hello(state: HelloState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    settings = ctx.settings
    assert settings is not None  # resolve_context가 보장한다
    return {
        "message": "hello",
        "runtime": {
            "app_env": settings.APP_ENV,
            "review_mode": ctx.review_mode,
            "register_mode": ctx.register_mode,
            "database_url": settings.DATABASE_URL,
            "neo4j_uri": settings.NEO4J_URI,
        },
    }


NODES: dict[str, Callable[..., dict[str, Any]]] = {"hello": hello}


def build_graph(node_overrides: Mapping[str, Callable[..., dict[str, Any]]] | None = None) -> StateGraph:
    overrides = dict(node_overrides or {})
    unknown = set(overrides) - set(NODES)
    if unknown:
        raise KeyError(f"없는 노드를 바꾸려 함: {sorted(unknown)}")
    nodes = {**NODES, **overrides}

    builder = StateGraph(HelloState, context_schema=RegistryContext)
    builder.add_node("hello", nodes["hello"])
    builder.add_edge(START, "hello")
    builder.add_edge("hello", END)
    return builder


graph = build_graph().compile()
