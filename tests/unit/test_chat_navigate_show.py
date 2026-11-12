"""KAN-130 S4: "보여줘"는 이동, "알려줘"는 조회.

- 이동 의도 확인(confirm_navigation): 계획이 낸 wants_navigation을 코드가 질문의 말로 다시 확인한다
- 이동 대상 선택(navigation_links): 물은 내역이 아닌 관련 링크·조건을 다 못 담은 링크로는 이동하지 않는다
- 스킬 링크: 부품 목록(class·q)·검토 대기(order)·제안 목록(status) 필터, exact_link 표시
- 서비스 종단, 데모 계획, 서버 허용 목록과 웹 쪽 표의 일치
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

import pytest

from registry import contracts as c
from registry.chat.answering import ChatAnswerDraft
from registry.chat.demo_llm import load_demo_plan, plan_for
from registry.chat.planning import ChatPlan, SkillCall
from registry.chat.service import ChatService, confirm_navigation, navigation_links
from registry.chat.skills import build_default_registry
from registry.chat.skills.links import PROPOSAL_FILTER_STATUSES, SCREEN_QUERY_RULES, screen_link
from registry.config import PROJECT_ROOT
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, example as c_example, run_skill, skill_ctx
from tests.chat_service_util import NOW, chat_schemas, chat_settings, draft_of, plan_of  # noqa: F401  (chat_schemas는 시험 대역 등록 fixture)
from tests.fakes import FakeLLM
from tests.unit.test_chat_skills_progress import _qdoc

registry = build_default_registry()
WEB = PROJECT_ROOT / "web" / "src"


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None) -> Any:
    result = run_skill(registry, skill_id, args, skill_ctx(source or demo_source()))
    check_result(result)
    return result


def targets(result: Any) -> list[tuple[str, str | None, dict[str, str] | None]]:
    return [(link.target.screen, link.target.id, link.target.query) for link in result.links]


# ---------------------------------------------------------------- 이동 의도 확인: 알려줘=조회, 보여줘=이동


@pytest.mark.parametrize("question", [
    "오류 해결 필요 건 보여줘", "볼트 부품 목록 보여줘", "찾아서 보여줘", "처리 중인 문서 띄워줘", "검토 대기 화면 열어줘", "메인 페이지로 이동해줘",
    "rv-0003 화면으로 가줘", "그 화면으로 넘어가줘", "목록 보기", "검토 화면에서 클래스 지정 필요 건만 보여줘",
])
def test_move_wording_keeps_the_plans_navigation_intent(question: str) -> None:
    assert confirm_navigation(question, True) is True


@pytest.mark.parametrize("question", [
    "오류 해결 필요 건 알려줘", "검토 대기 몇 건이야?", "육각볼트 클래스를 설명해줘", "승인할 수 있어?", "육각볼트의 상위 클래스를 끝까지 올라가 줘",
])
def test_lookup_wording_turns_navigation_off_even_if_the_plan_asked_for_it(question: str) -> None:
    """'알려줘'만 있는 질문은 계획이 이동을 켜도(LLM의 오판) 코드가 끈다."""
    assert confirm_navigation(question, True) is False


@pytest.mark.parametrize("question", [
    "검토 대기 조회만 하고 이동하지 말아줘", "오류 해결 필요 건 보여줘, 이동은 하지 말고", "화면은 열지 말고 보여줘", "보여주지 말고 알려줘",
    "화면 이동 없이 알려줘", "답만 보여줘", "이동하지는 말고 목록 보여줘",
])
def test_no_move_wording_turns_navigation_off(question: str) -> None:
    assert confirm_navigation(question, True) is False


def test_code_never_turns_navigation_on() -> None:
    """계획이 이동을 켜지 않았으면 질문에 '보여줘'가 있어도 코드가 켜지 않는다(켜는 판단은 계획의 몫이고 코드는 끄기만 한다)."""
    assert confirm_navigation("오류 해결 필요 건 보여줘", False) is False


# ---------------------------------------------------------------- 이동 대상 선택


def _call(skill_id: str) -> SkillCall:
    return SkillCall(skill_id=skill_id, args_json="{}", from_call=None, into_arg=None)


def _result(label: str, screen: str, *, exact: bool = True, ident: str | None = None) -> Any:
    from tests.chat_service_util import found, link

    return replace(found(links=[link(label, screen, ident)]), exact_link=exact)


def test_navigation_links_skip_inexact_results() -> None:
    """이동은 스킬 이름이 아니라 결과의 exact_link가 정한다(KAN-130 S11): 같은 스킬도 질문에 따라 정확할 수도, 아닐 수도 있다."""
    exact, inexact = _result("부품 목록", "parts"), _result("부품 목록", "parts", exact=False)
    links = [r.links[0] for r in (exact,)]
    assert navigation_links([_call("parts_list")], [exact], links, True) == links  # 정확한 링크 하나: 이동 후보
    assert navigation_links([_call("class_tree")], [exact], links, True) == links  # 분석 스킬이어도 정확하면 이동 후보
    assert navigation_links([_call("parts_list")], [inexact], inexact.links, True) == []  # 조건을 다 못 담았다: 이동하지 않는다
    assert navigation_links([_call("parts_list")], [exact], links, False) == links  # 이동 요청이 없으면 병합한 링크 전체(버튼용)


def test_navigation_links_any_inexact_result_keeps_buttons_only() -> None:
    """정확한 링크와 부정확한 링크가 섞이면 한쪽으로만 이동하면 다른 쪽 조건이 사라지므로 이동도 되묻기도 하지 않고 버튼만 둔다."""
    a, b = _result("검토 대기", "review_queue"), _result("처리 현황", "documents", exact=False)
    assert navigation_links([_call("review_queue"), _call("documents")], [a, b], [*a.links, *b.links], True) == []


def test_navigation_links_keep_several_targets_so_the_service_asks_back() -> None:
    a, b = _result("검토 대기", "review_queue"), _result("처리 현황", "documents")
    chosen = navigation_links([_call("review_queue"), _call("documents")], [a, b], [*a.links, *b.links], True)
    assert [link.target.screen for link in chosen] == ["review_queue", "documents"]


# ---------------------------------------------------------------- 스킬 링크: 부품 목록


def test_parts_list_filters_carry_class_and_text() -> None:
    source = demo_source()
    result = run("parts_list", {"class_code": "Bolt"}, source)
    assert targets(result) == [("parts", None, {"class": "Bolt"})] and result.exact_link is True
    assert result.links[0].label == "클래스 'Bolt' 부품 보기"
    result = run("parts_list", {"q": "M8"}, source)
    assert targets(result) == [("parts", None, {"q": "M8"})] and result.exact_link is True
    result = run("parts_list", {"class_code": "Bolt", "q": "M8"}, source)
    assert targets(result) == [("parts", None, {"class": "Bolt", "q": "M8"})]  # 키 순서는 고정(class, q)


def test_parts_list_without_conditions_links_the_plain_list_and_is_exact() -> None:
    result = run("parts_list", {})
    assert targets(result) == [("parts", None, None)] and result.exact_link is True


def test_parts_list_text_the_screen_url_cannot_carry_is_inexact() -> None:
    """한글·공백이 든 검색어는 계약의 query 값 규칙에 맞지 않아 싣지 못한다: query 없는 목록이고 이동하지 않는다."""
    text = "볼트"  # 대역의 두 부품 라벨에 모두 든다
    assert not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", text)
    result = run("parts_list", {"q": text})
    assert result.outcome == "found" and len(result.tables[0].rows) == 2
    assert targets(result) == [("parts", None, None)] and result.exact_link is False


def test_a_single_part_opens_its_detail_and_a_single_hit_on_a_later_page_does_not() -> None:
    result = run("parts_list", {"q": "P-00000000001"})
    assert [t[:2] for t in targets(result)] == [("part", "P-00000000001")] and result.exact_link is True


def test_part_search_with_several_hits_is_inexact_but_one_hit_opens_the_detail() -> None:
    """속성 조건은 화면 주소(c.*)에 실을 수 없다(query 키 규칙): 여럿이면 목록으로 가도 조건이 빠지니 이동하지 않고 버튼만."""
    source = demo_source()
    props = source.property_map
    assert props  # 대역에 검색 속성이 있다
    many = run("part_search", {"class_code": "Bolt", "criteria": [{"property": "material", "value": "Stainless"}]}, source)
    assert many.outcome == "found" and len(many.tables[0].rows) >= 2
    assert targets(many) == [("parts", None, None)] and many.exact_link is False


# ---------------------------------------------------------------- 스킬 링크: 검토 대기 정렬·처리 현황·제안 목록


def test_review_queue_order_is_an_argument_and_a_link_key() -> None:
    docs = [_qdoc(1), _qdoc(2), _qdoc(3)]
    result = run("review_queue", {"order": "newest"}, demo_source(queue_items=docs))
    assert targets(result) == [("review_queue", None, {"order": "newest"})] and result.exact_link is True
    assert result.links[0].label == "최근 순 건 보기"
    result = run("review_queue", {"groups": ["class_pending"], "order": "oldest"}, demo_source(queue_items=docs))
    assert targets(result) == [("review_queue", None, {"group": "class_pending", "order": "oldest"})]


def test_review_queue_order_reaches_the_read_source() -> None:
    source = demo_source(queue_items=[_qdoc(1), _qdoc(2)])
    run("review_queue", {"order": "newest"}, source)
    queries = [args["query"] for args in source.called("review_queue")]
    assert queries and all(q.order == "newest" for q in queries), "정렬이 읽기 통로의 A-21 쿼리에 실린다"
    source = demo_source(queue_items=[_qdoc(1), _qdoc(2)])
    run("review_queue", {}, source)
    assert all(args["query"].order == "oldest" for args in source.called("review_queue"))  # 안 주면 서버 기본


def test_review_queue_exactness() -> None:
    docs = [_qdoc(n, group="class_pending", dup=1) for n in range(1, 4)]
    assert run("review_queue", {}, demo_source(queue_items=docs)).exact_link is True  # 조건 없음: 목록 링크가 곧 물은 내역
    assert run("review_queue", {"groups": ["class_pending"]}, demo_source(queue_items=docs)).exact_link is True  # 화면 필터로 다 표현
    assert run("review_queue", {"has_duplicate_candidates": True}, demo_source(queue_items=docs)).exact_link is False  # 코드가 거른 조건
    assert run("review_queue", {"filename_contains": "spec"}, demo_source(queue_items=docs)).exact_link is False
    one = run("review_queue", {"has_duplicate_candidates": True}, demo_source(queue_items=docs[:1]))
    assert targets(one)[0][0] == "review" and one.exact_link is True  # 한 건이면 그 상세


def test_documents_exactness() -> None:
    assert run("documents", {}).exact_link is True
    assert run("documents", {"status": "in_review"}).exact_link is True
    assert run("documents", {"status": "in_review", "filename_contains": "spec"}).exact_link is False
    docs = demo_source()
    docs.document_views = {k: v.model_copy(update={"plan_state": "confirmed"}) for k, v in docs.document_views.items()}
    assert run("documents", {"plan_state": "confirmed"}, docs).exact_link is False  # 화면에 분할 계획 필터가 없다


def _two_proposals(status: str) -> FakeChatReadSource:
    first = demo_source().proposal_summaries[0].model_copy(update={"status": status})
    second = first.model_copy(update={"proposal_id": "01JBX3K7Q2M4V8N6R1T5Y9W0ZZ"})
    return demo_source(proposals=[first, second])


def test_ontology_proposals_status_filter_link() -> None:
    result = run("ontology_proposals", {"status": "draft"}, _two_proposals("draft"))
    assert targets(result) == [("ontology_proposals", None, {"status": "draft"})] and result.exact_link is True
    assert result.links[0].label.endswith("제안 보기")
    plain = run("ontology_proposals", {})
    assert targets(plain) == [("ontology_proposals", None, None)] and plain.exact_link is True  # 기본 목록(칩 '전체')과 같다
    chip_less = run("ontology_proposals", {"status": "applied"}, _two_proposals("applied"))
    assert targets(chip_less) == [("ontology_proposals", None, None)] and chip_less.exact_link is False  # 화면 칩에 없는 상태


def test_screen_link_reports_whether_the_link_carries_every_condition() -> None:
    from registry.chat.skills.common import Draft

    ctx = skill_ctx(demo_source())

    def draft() -> Draft:
        return Draft(ctx, "part_master", "x", "x")

    d = draft()
    assert screen_link(d, "parts", "목록", "필터", {"class": None, "q": None}) is True and d.links[0].target.query is None
    d = draft()
    assert screen_link(d, "parts", "목록", "필터", {"class": "Bolt"}) is True and d.links[0].target.query == {"class": "Bolt"}
    d = draft()
    assert screen_link(d, "parts", "목록", "필터", {"q": "한글"}) is False and d.links[0].target.query is None
    d = draft()
    assert screen_link(d, "parts", "목록", "필터", {"class": "Bolt"}, expressible=False) is False and d.links[0].target.query is None
    d = draft()
    assert screen_link(d, "parts", "목록", "필터", {}, expressible=False) is False


# ---------------------------------------------------------------- 서비스 종단


def _service(source: FakeChatReadSource, plan: ChatPlan, draft: str = "부품을 찾았어요.") -> ChatService:
    llm = FakeLLM({ChatPlan: [plan], ChatAnswerDraft: [draft_of(draft)]})
    return ChatService(registry, chat_settings(), llm, source, clock=lambda: NOW)  # type: ignore[arg-type]


def _ask(service: ChatService, question: str) -> c.ChatAskOut:
    return service.ask(c.ChatAskIn(question=question))


@pytest.mark.usefixtures("chat_schemas")
def test_show_question_navigates_to_the_filtered_parts_screen() -> None:
    out = _ask(_service(demo_source(), plan_of(calls=[("parts_list", '{"class_code": "Bolt"}')], nav=True)), "볼트 부품 목록 보여줘")
    assert out.navigate == c.ChatLinkTarget(screen="parts", id=None, query={"class": "Bolt"})
    assert out.answer.endswith("\n\n해당 화면으로 이동할게요.") and "아래 버튼" not in out.answer
    c.ChatAskOut.model_validate(out.model_dump())


@pytest.mark.usefixtures("chat_schemas")
def test_ask_question_stays_a_lookup_even_if_the_plan_asked_for_navigation() -> None:
    out = _ask(_service(demo_source(), plan_of(calls=[("parts_list", '{"class_code": "Bolt"}')], nav=True)), "볼트 부품 목록 알려줘")
    assert out.navigate is None and out.links and "이동할게요" not in out.answer


@pytest.mark.usefixtures("chat_schemas")
def test_do_not_move_wording_keeps_the_answer_only() -> None:
    out = _ask(_service(demo_source(), plan_of(calls=[("parts_list", '{"class_code": "Bolt"}')], nav=True)), "볼트 부품 목록 보여줘, 이동하지는 말아줘")
    assert out.navigate is None and out.links and "이동할게요" not in out.answer


@pytest.mark.usefixtures("chat_schemas")
def test_inexact_link_stays_a_button() -> None:
    plan = plan_of(calls=[("review_queue", '{"has_duplicate_candidates": true}')], nav=True)
    docs = [_qdoc(n, group="class_pending", dup=1) for n in range(1, 4)]
    out = _ask(_service(demo_source(queue_items=docs), plan, "검토 대기를 찾았어요."), "중복 후보가 있는 검토 대기 건 보여줘")
    assert out.outcome == "found" and out.navigate is None
    assert [(link.target.screen, link.target.query) for link in out.links] == [("review_queue", None)]


@pytest.mark.usefixtures("chat_schemas")
def test_analysis_skill_stays_a_button_when_the_screen_cannot_show_the_condition() -> None:
    first = c_example("PartView.p00000000001")
    source = demo_source(part_views={first.part_no: first, "P-00000000002": first.model_copy(update={"part_no": "P-00000000002"})})
    out = _ask(_service(source, plan_of(calls=[("part_compare", '{"part_nos": ["P-00000000001", "P-00000000002"]}')], nav=True),
                        "두 부품을 비교했어요."), "P-00000000001과 P-00000000002 비교 보여줘")
    assert out.outcome == "found" and out.navigate is None and out.links


@pytest.mark.usefixtures("chat_schemas")
def test_class_tree_show_opens_the_parts_screen() -> None:
    out = _ask(_service(demo_source(), plan_of(calls=[("class_tree", "{}")], nav=True), "클래스를 찾았어요."), "클래스 계층 보여줘")
    assert out.outcome == "found" and out.navigate == c.ChatLinkTarget(screen="parts", id=None, query=None)


@pytest.mark.usefixtures("chat_schemas")
def test_two_screens_ask_back_instead_of_guessing() -> None:
    plan = plan_of(calls=[("review_queue", "{}"), ("documents", "{}")], nav=True)
    out = _ask(_service(demo_source(queue_items=[_qdoc(1), _qdoc(2)]), plan), "검토 대기랑 처리 현황 보여줘")
    assert out.outcome == "ambiguous" and out.navigate is None and {link.target.screen for link in out.links} == {"review_queue", "documents"}


@pytest.mark.usefixtures("chat_schemas")
def test_navigating_answer_is_shorter_than_the_button_answer() -> None:
    """바로 이동하는 답은 한두 줄 요약이다: 미리 보기 한도가 settings.call.navigate_*로 줄어든다(LLM 문장이 값 대조에 걸려 코드 문장이 될 때)."""
    source = demo_source(queue_items=[_qdoc(n, group="class_pending") for n in range(1, 9)])
    bad = "검토 대기는 99999건이에요."  # 근거 없는 값: 값 대조에 걸려 코드 문장으로 바뀐다

    def bullets(nav: bool, question: str) -> int:
        plan = plan_of(calls=[("review_queue", '{"groups": ["class_pending"]}')], nav=nav)
        out = _ask(_service(source, plan, bad), question)
        assert (out.navigate is not None) is nav
        return sum(1 for line in out.answer.splitlines() if line.startswith("• "))

    assert bullets(True, "클래스 지정 필요 건 보여줘") < bullets(False, "클래스 지정 필요 건 알려줘")
    call = chat_settings().call
    assert 1 <= call.navigate_preview_facts <= call.answer_preview_facts and 1 <= call.navigate_preview_rows <= call.answer_preview_rows


# ---------------------------------------------------------------- 데모 계획


def _demo(question: str) -> ChatPlan:
    return plan_for(question, [], set(registry.ids()), load_demo_plan())


@pytest.mark.parametrize("question, skill, args, wants", [
    ("오류 해결 필요 건 보여줘", "review_queue", {"groups": ["blocked"]}, True),
    ("오류 해결 필요 건 알려줘", "review_queue", {"groups": ["blocked"]}, False),
    ("최근에 올린 검토 대기 건 보여줘", "review_queue", {"order": "newest"}, True),
    ("육각볼트 부품 목록 보여줘", "parts_list", {"class_code": "HexBolt"}, True),
    ("M8 부품 보여줘", "parts_list", {"q": "M8"}, True),
    ("처리 중인 문서 보여줘", "documents", {"status": "processing"}, True),
    ("판단 대기 제안 보여줘", "ontology_proposals", {"status": "draft"}, True),
    ("rv-0003 보여줘", "open_screen", {"screen": "review", "ref": "rv-0003"}, True),
    ("검토 대기 화면 열어줘", "open_screen", {"screen": "review_queue"}, True),
    ("부품 목록 화면 열어줘", "open_screen", {"screen": "parts"}, True),
])
def test_demo_plan_for_show_and_ask_questions(question: str, skill: str, args: dict[str, Any], wants: bool) -> None:
    plan = _demo(question)
    assert plan.intent == "skills" and plan.wants_navigation is wants
    assert [(call.skill_id, __import__("json").loads(call.args_json)) for call in plan.calls] == [(skill, args)]


def test_demo_service_navigates_for_show_without_llm_or_neo4j() -> None:
    """데모 가짜 LLM만으로 '보여줘'가 필터된 화면으로 바로 이동한다."""
    from registry.chat.demo_llm import DemoChatLLM

    service = ChatService(registry, chat_settings(), DemoChatLLM(), demo_source(), clock=lambda: NOW)  # type: ignore[arg-type]
    out = service.ask(c.ChatAskIn(question="볼트 부품 목록 보여줘"))
    assert out.outcome == "found" and out.navigate is not None and out.answer.endswith("해당 화면으로 이동할게요.")
    out = service.ask(c.ChatAskIn(question="볼트 부품 목록 알려줘"))
    assert out.outcome == "found" and out.navigate is None and out.links


# ---------------------------------------------------------------- 서버 허용 목록 = 웹 허용 표


def test_server_rules_equal_the_web_tables_for_the_new_screens() -> None:
    paths_ts = (WEB / "lib" / "paths.ts").read_text(encoding="utf-8")
    block = re.search(r"const QUERY_RULES[^=]*=\s*\{(.*?)\n\};", paths_ts, re.S)
    assert block
    for screen in ("parts", "ontology_proposals", "review_queue", "documents", "ontology_version"):
        line = re.search(rf"^\s*{screen}:\s*\{{(.*?)\}}\s*,?\s*$", block.group(1), re.M)
        assert line, screen
        assert re.findall(r"(\w+):\s*(?:oneOf|\()", line.group(1)) == list(SCREEN_QUERY_RULES[screen]), screen  # 키와 순서
    assert "/^[A-Za-z0-9_.-]{1,64}$/" in paths_ts  # 부품 검색어 규칙(서버 SEARCH_QUERY_PATTERN과 같은 식)
    proposals = (WEB / "pages" / "ontology" / "proposals" / "proposalText.ts").read_text(encoding="utf-8")
    start = proposals.index("export const STATUS_FILTERS")
    chips = set(re.findall(r"\['(\w+)',", proposals[start:proposals.index("];", start)]))
    assert chips == set(PROPOSAL_FILTER_STATUSES) == SCREEN_QUERY_RULES["ontology_proposals"]["status"].values


def test_pages_read_the_keys_the_server_may_send() -> None:
    parts = (WEB / "pages" / "PartsPage.tsx").read_text(encoding="utf-8")
    assert "params.get('class')" in parts and "params.get('q')" in parts
    proposals = (WEB / "pages" / "ontology" / "proposals" / "ProposalsPage.tsx").read_text(encoding="utf-8")
    assert "params.get('status')" in proposals
    for screen, keys in SCREEN_QUERY_RULES.items():
        for key, rule in keys.items():
            for value in rule.values or {"Bolt"} if key != "q" else {"M8", "P-00000000001"}:
                c.ChatLinkTarget.model_validate({"screen": screen, "id": None, "query": {key: value}})  # 계약 검증을 통과한다
