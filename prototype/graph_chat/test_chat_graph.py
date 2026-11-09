"""chat_graph의 분기 함수와 그래프 모양 테스트. 분기마다 하나씩 본다."""

from __future__ import annotations

from collections.abc import Iterator
from typing import get_args

import pytest
from langgraph.graph import END

import chat_graph
import graph_chat_server as srv
from test_chat_flow import make_plan


@pytest.fixture
def prompt_vocabulary(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    fake = {"classes": [{"code": "HexBolt", "label": "육각볼트"}],
            "properties": [{"key": "threadSize", "label": "나사 규격"}],
            "concepts": [], "terms": [], "mates_with": [], "part_values": []}
    monkeypatch.setattr(srv, "vocabulary", lambda: fake)
    srv.plan_system_prompt.cache_clear()
    yield
    srv.plan_system_prompt.cache_clear()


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
    assert set(graph.nodes) == {"__start__", "__end__", "choose_area", "plan", "refuse", "execute", "give_up",
                                "guide_reply", "card_reply", "code_answer", "llm_answer", "finish"}
    edges = {(e.source, e.target) for e in graph.edges}
    assert {("__start__", "choose_area"), ("choose_area", "plan"), ("execute", "plan"),
            ("code_answer", "finish"), ("llm_answer", "finish"),
            ("finish", "__end__"), ("execute", "__end__")} <= edges


def test_area_prompt_does_not_contain_detailed_tools() -> None:
    assert "review_detail" not in srv.AREA_SYSTEM
    assert "find_mates" not in srv.AREA_SYSTEM
    assert "SUBCLASS_OF" not in srv.AREA_SYSTEM


def test_area_prompt_states_site_query_boundaries() -> None:
    assert "한 클래스의 속성 조건 검색" in srv.AREA_SYSTEM
    assert "비슷한 부품 검색" in srv.AREA_SYSTEM
    assert "클래스별 부품 수" in srv.AREA_SYSTEM
    assert "중복 다시 확인할 수 있어?" in srv.AREA_SYSTEM
    assert "'할 수 있어?·가능해?'는 실행 명령이 아니므로 site다" in srv.AREA_SYSTEM
    assert "챗봇 자체의 기능·범위를 묻는 질문도 site_guide다" in srv.AREA_SYSTEM


def test_site_prompt_distinguishes_search_from_search_field_description(prompt_vocabulary: None) -> None:
    prompt = srv.plan_system_prompt("site")
    assert "조건에 맞는 부품을 실제로 찾을 때는 쓰지 않는다" in prompt
    assert "class_code=HexBolt, threadSize=M8, length=25..40" in prompt
    assert '"key": "threadSize"' in prompt


@pytest.mark.parametrize(("area", "present", "absent"), [
    ("graph", "find_mates", ("사이트 안내 항목:", "사이트 도구:", "쓰기 도구:")),
    ("site_guide", "사이트 안내 항목:", ("find_mates", "사이트 도구:", "쓰기 도구:", "(:Part")),
    ("site", "사이트 도구:", ("find_mates", "사이트 안내 항목:", "쓰기 도구:", "(:Part")),
    ("site_action", "쓰기 도구:", ("find_mates", "사이트 안내 항목:", "사이트 도구:", "(:Part")),
])
def test_plan_prompt_only_contains_selected_area(area: str, present: str, absent: tuple[str, ...],
                                                 prompt_vocabulary: None) -> None:
    prompt = srv.plan_system_prompt(area)
    assert present in prompt
    assert all(text not in prompt for text in absent)


@pytest.mark.parametrize(("area", "routes"), [
    ("graph", {"find_mates", "storage_weather", "price_history", "purchase_compare", "cypher", "none"}),
    ("site_guide", {"site_guide", "none"}),
    ("site", {"site", "none"}),
    ("site_action", {"site_action", "none"}),
    ("none", {"none"}),
])
def test_plan_schema_is_limited_to_selected_area(area: str, routes: set[str]) -> None:
    assert set(get_args(srv.plan_model(area).model_fields["route"].annotation)) == routes


@pytest.mark.parametrize(("area", "fields"), [
    ("graph", {"route", "part_no", "part_nos", "source_class", "source_filters", "target_class",
               "preferred_only", "city_en", "price_preference", "cypher", "reason"}),
    ("site_guide", {"route", "guide_ids", "reason"}),
    ("site", {"route", "site_tool", "site_args", "reason"}),
    ("site_action", {"route", "site_tool", "site_args", "reason"}),
    ("none", {"route", "reason"}),
])
def test_plan_schema_only_contains_selected_area_fields(area: str, fields: set[str]) -> None:
    assert set(srv.plan_model(area).model_fields) == fields
