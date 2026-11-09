"""질문 한 건의 흐름(계획 → 실행 → 답) 테스트. LLM·Neo4j·사이트 없이 가짜로 바꿔 확인한다.

LangGraph로 옮기기 전 ask()의 동작을 그대로 적었다. 옮긴 뒤에도 같은 테스트가 통과해야 한다.
"""

from __future__ import annotations

from typing import Any, Callable

import httpx
import pytest

import graph_chat_server as srv
import site_tools
from graph_chat_server import Plan


def make_plan(route: str = "find_mates", **kw: Any) -> Plan:
    base: dict[str, Any] = {"route": route, "guide_ids": [], "site_tool": None, "site_args": [], "part_no": None,
                            "part_nos": [], "source_class": None, "source_filters": [], "target_class": None,
                            "preferred_only": False, "city_en": None, "cypher": None, "reason": f"{route} 계획"}
    return Plan(**{**base, **kw})


def result(rows: list[dict[str, Any]] | None = None, **kw: Any) -> dict[str, Any]:
    return {"rows": rows or [], "truncated": False, "cypher": None, "params": None, "graph": None, **kw}


class Fakes:
    """계획·실행 결과를 차례로 내주고, 무엇이 불렸는지 적는다."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, plans: list[Plan], runs: list[Callable[[], dict[str, Any]]]) -> None:
        self.plans, self.runs = list(plans), list(runs)
        self.area = {"site_guide": "site_guide", "site": "site", "site_action": "site_action",
                     "none": "none"}.get(plans[0].route, "graph")
        self.area_calls = 0
        self.plan_calls: list[tuple[str, str | None, str | None]] = []
        self.answer_calls: list[dict[str, Any] | None] = []
        monkeypatch.setattr(srv, "choose_area", self.choose_area)
        monkeypatch.setattr(srv, "write_plan", self.write_plan)
        monkeypatch.setattr(srv, "execute", self.execute)
        monkeypatch.setattr(srv, "write_answer", self.write_answer)
        monkeypatch.setattr(srv, "get_driver", lambda: object())
        monkeypatch.setattr(srv, "virtual_terms", lambda driver, rows: [])
        monkeypatch.setattr(srv, "result_parts", lambda driver, route, rows: [r["part_no"] for r in rows if "part_no" in r])
        monkeypatch.setattr(srv, "review_ids", lambda refs: {})

    def choose_area(self, question: str, history: list[Any], model: str) -> srv.AreaChoice:
        self.area_calls += 1
        return srv.AreaChoice(area=self.area, reason="테스트 영역")

    def write_plan(self, area: str, question: str, history: list[Any], previous: str | None, error: str | None,
                   model: str) -> Plan:
        self.plan_calls.append((area, previous, error))
        return self.plans.pop(0)

    def execute(self, plan: Plan) -> dict[str, Any]:
        return self.runs.pop(0)()

    def write_answer(self, question: str, purpose: str, rows: list[dict[str, Any]], truncated: bool, model: str,
                     facts: dict[str, Any] | None = None) -> str:
        self.answer_calls.append(facts)
        return "LLM 답"


def raises(exc: Exception) -> Callable[[], dict[str, Any]]:
    def run() -> dict[str, Any]:
        raise exc
    return run


def test_none_route_answers_with_reason_without_running(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = Fakes(monkeypatch, [make_plan("none", reason="부품과 관계없는 질문입니다")], [])
    out = srv.ask("오늘 뭐 입지?")
    assert (out.answer, out.route, out.answerable, out.attempts) == ("부품과 관계없는 질문입니다", "none", False, 1)
    assert fakes.answer_calls == []


def test_rows_go_to_llm_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [{"part_no": "B-10234"}]
    fakes = Fakes(monkeypatch, [make_plan(part_nos=["B-1"])], [lambda: result(rows)])
    out = srv.ask("B-10234에 맞는 너트?")
    assert (out.answer, out.route, out.attempts, out.result_parts, out.followup_parts) == \
        ("LLM 답", "find_mates", 1, ["B-10234"], ["B-1"])
    assert out.links == srv.site_links.collect([srv.site_links.part_link("B-10234")])
    assert fakes.answer_calls == [None]


def test_zero_rows_does_not_call_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = Fakes(monkeypatch, [make_plan("cypher", cypher="MATCH (p:Part) RETURN p LIMIT 1")], [lambda: result()])
    out = srv.ask("없는 부품")
    assert out.answer == srv.EMPTY_RESULT_ANSWER and fakes.answer_calls == []


def test_rejected_plan_is_retried_with_error(monkeypatch: pytest.MonkeyPatch) -> None:
    first = make_plan("cypher", cypher="MATCH (n) DELETE n")
    fakes = Fakes(monkeypatch, [first, make_plan()],
                  [raises(srv.CypherRejected("쓰기 금지")), lambda: result([{"part_no": "N-1"}])])
    out = srv.ask("너트")
    assert (out.answer, out.attempts) == ("LLM 답", 2)
    assert fakes.area_calls == 1
    assert fakes.plan_calls == [("graph", None, None), ("graph", first.model_dump_json(), "쓰기 금지")]


def test_gives_up_after_max_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    plans = [make_plan("cypher", cypher="x") for _ in range(srv.MAX_CYPHER_ATTEMPTS)]
    runs = [raises(srv.ToolRejected(f"실패 {i}")) for i in range(srv.MAX_CYPHER_ATTEMPTS)]
    fakes = Fakes(monkeypatch, plans, runs)
    out = srv.ask("너트")
    assert (out.route, out.answerable, out.attempts) == ("failed", False, srv.MAX_CYPHER_ATTEMPTS)
    assert out.reason == f"실패 {srv.MAX_CYPHER_ATTEMPTS - 1}" and out.answer.startswith("조회 계획을 만들지 못해")
    assert len(fakes.plan_calls) == srv.MAX_CYPHER_ATTEMPTS and fakes.answer_calls == []


def test_ambiguous_site_target_asks_person(monkeypatch: pytest.MonkeyPatch) -> None:
    candidates = [{"doc_no": "doc-0001", "review_no": "rv-0001", "review_id": "01J", "filename": "a.md", "status": "검토 대기"},
                  {"doc_no": "doc-0002", "review_no": None, "filename": "b.md", "status": "처리 중"}]
    plan = make_plan("site", site_tool="review_detail", site_args=[{"key": "file", "value": "hexbolt"}])
    ambiguous = site_tools.SiteAmbiguous("hexbolt", candidates)
    fakes = Fakes(monkeypatch, [plan], [raises(ambiguous)])
    out = srv.ask("hexbolt 파일 보여 줘")
    assert out.answer == str(ambiguous) and out.result_refs == ["rv-0001", "doc-0002"]
    assert out.params == {"tool": "review_detail", "args": {"file": "hexbolt"}} and len(out.rows) == 2
    assert fakes.answer_calls == [] and len(out.links) == 1


def test_site_not_found_and_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = make_plan("site", site_tool="review_detail")
    Fakes(monkeypatch, [plan, plan], [raises(site_tools.SiteNotFound("rv-9999")), raises(site_tools.SiteConflict("이미 처리됨"))])
    assert srv.ask("rv-9999").answer == srv.SITE_NOT_FOUND_ANSWER.format(detail="rv-9999")
    assert srv.ask("rv-0001 승인").answer == "사이트가 지금 상태로는 할 수 없다고 했습니다: 이미 처리됨"


def test_outside_call_failure_does_not_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    Fakes(monkeypatch, [make_plan("site", site_tool="queue"), make_plan("storage_weather")],
          [raises(httpx.ConnectError("down")), raises(httpx.ConnectError("down"))])
    assert srv.ask("검토 대기").answer == srv.SITE_DOWN_ANSWER.format(url=site_tools.SITE_API_URL)
    assert srv.ask("창원 날씨에 보관 주의할 부품").answer.startswith("날씨 정보를 가져오지 못해")


def test_site_error_status_is_not_reported_as_connection_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("GET", "http://127.0.0.1:8002/api/v1/parts/P-1")
    error = httpx.HTTPStatusError("500", request=request, response=httpx.Response(500, request=request))
    Fakes(monkeypatch, [make_plan("site", site_tool="part_detail")], [raises(error)])
    assert srv.ask("P-1 상세").answer == srv.SITE_ERROR_ANSWER.format(status=500)


def test_site_answer_uses_facts_even_without_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    site = {"request": {"path": "/api/reviews"}, "facts": {"검토 대기": 3}, "raw": None}
    fakes = Fakes(monkeypatch, [make_plan("site", site_tool="queue"), make_plan("site", site_tool="queue")],
                  [lambda: result(site=site), lambda: result(site={**site, "facts": {}})])
    assert srv.ask("검토 대기 몇 건?").answer == "LLM 답" and fakes.answer_calls == [{"검토 대기": 3}]
    assert srv.ask("검토 대기 몇 건?").answer == "사이트 API가 빈 결과를 돌려줬습니다."


def test_code_written_answers_skip_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = Fakes(monkeypatch, [make_plan("storage_weather"), make_plan("storage_weather")],
                  [lambda: result(scope_parts=["B-1"], weather={}), lambda: result(scope_parts=[], weather={})])
    first, second = srv.ask("창원 보관"), srv.ask("창원 보관")
    assert first.answer == srv.NO_STORAGE_RULE_ANSWER and second.answer == srv.NO_SCOPE_PART_ANSWER
    assert "scope_parts" not in first.model_dump() and fakes.answer_calls == []


def test_price_answers_are_written_by_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(srv, "price_history_answer", lambda rows: "가격 이력 문장")
    monkeypatch.setattr(srv, "purchase_compare_answer", lambda rows, pref: f"비교 문장 {pref}")
    fakes = Fakes(monkeypatch, [make_plan("price_history"), make_plan("purchase_compare", price_preference="cheapest")],
                  [lambda: result([{"part_no": "B-1"}]), lambda: result([{"part_no": "B-1"}])])
    assert srv.ask("B-1 가격 추이").answer == "가격 이력 문장"
    assert srv.ask("B-1 제일 싼 곳").answer == "비교 문장 cheapest" and fakes.answer_calls == []


def test_guide_answer_and_links(monkeypatch: pytest.MonkeyPatch) -> None:
    guide = {"items": ["upload"], "pages": ["upload"]}
    fakes = Fakes(monkeypatch, [make_plan("site_guide", guide_ids=["upload"])],
                  [lambda: result(guide=guide, guide_answer="업로드는 이렇게 합니다")])
    out = srv.ask("업로드 어떻게 해?")
    assert out.answer == "업로드는 이렇게 합니다" and out.guide == guide
    assert out.links == srv.guide_web_links(["upload"]) and fakes.answer_calls == []


def test_action_card_answer_is_written_by_code(monkeypatch: pytest.MonkeyPatch) -> None:
    card = {"card_id": "c1", "review_no": "rv-0001", "file": "a.md", "label": "승인", "needs": [], "reasons": []}
    fakes = Fakes(monkeypatch, [make_plan("site_action", site_tool="approve")],
                  [lambda: result(action_card=card, params={"tool": "approve", "args": {}})])
    out = srv.ask("rv-0001 승인해 줘")
    assert out.answer == srv.action_card_answer(card) and out.action_card == card
    assert out.result_refs == ["rv-0001"] and fakes.answer_calls == []
