"""chat_graph의 분기 함수와 그래프 모양 테스트. 분기마다 하나씩 본다."""

from __future__ import annotations

from typing import get_args

import pytest
from langgraph.graph import END

import chat_graph
import graph_chat_server as srv
from test_chat_flow import make_plan


@pytest.mark.parametrize(("route", "expected"), [("none", "refuse"), ("find_mates", "execute"), ("site", "execute")])
def test_after_plan(route: str, expected: str) -> None:
    assert chat_graph.after_plan({"plan": make_plan(route)}) == expected


def test_after_execute_ends_when_out_is_ready() -> None:
    out = srv.AskOut.model_construct(answer="끝")
    assert chat_graph.after_execute({"out": out, "result": None, "attempt": 1, "plan": make_plan()}) == END


def test_after_execute_retries_while_attempts_remain() -> None:
    state = {"out": None, "result": None, "attempt": srv.MAX_CYPHER_ATTEMPTS - 1, "plan": make_plan("cypher")}
    assert chat_graph.after_execute(state) == "plan"


def test_after_execute_gives_up_at_max_attempts() -> None:
    state = {"out": None, "result": None, "attempt": srv.MAX_CYPHER_ATTEMPTS, "plan": make_plan("cypher")}
    assert chat_graph.after_execute(state) == "give_up"


@pytest.mark.parametrize(("route", "expected"), [
    ("site_guide", "guide_reply"), ("site_action", "card_reply"),
    ("storage_weather", "code_answer"), ("price_history", "code_answer"), ("purchase_compare", "code_answer"),
    ("find_mates", "llm_answer"), ("site", "llm_answer"), ("cypher", "llm_answer"),
])
def test_after_execute_by_route(route: str, expected: str) -> None:
    state = {"out": None, "result": {"rows": []}, "attempt": 1, "plan": make_plan(route)}
    assert chat_graph.after_execute(state) == expected


def test_every_executable_route_has_a_next_node() -> None:
    """Plan에 route가 늘면 실행 뒤 갈 곳도 정해야 한다. none은 실행하지 않는다."""
    nodes = set(chat_graph.build_graph().get_graph().nodes)
    for route in get_args(srv.Plan.model_fields["route"].annotation):
        if route != "none":
            state = {"out": None, "result": {"rows": []}, "attempt": 1, "plan": make_plan(route)}
            assert chat_graph.after_execute(state) in nodes


def test_graph_shape() -> None:
    graph = chat_graph.build_graph().get_graph()
    assert set(graph.nodes) == {"__start__", "__end__", "plan", "refuse", "execute", "give_up", "guide_reply",
                                "card_reply", "code_answer", "llm_answer", "finish"}
    edges = {(e.source, e.target) for e in graph.edges}
    assert {("__start__", "plan"), ("execute", "plan"), ("code_answer", "finish"), ("llm_answer", "finish"),
            ("finish", "__end__"), ("execute", "__end__")} <= edges
