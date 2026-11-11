"""KAN-130 S11: 웹의 모든 화면(ChatScreen 11종)에 대해 "○○ 보여줘"가 그 화면으로 이동한다.

- 화면 × 질문 점검표: 데모 계획(가짜 LLM)과 실제 스킬·서비스로 질문마다 이동 화면을 확인한다
- 이동 결정은 스킬 결과의 exact_link가 한다(스킬 이름 목록이 아니다): 스킬마다 정확한 경우와 버튼만 두는 경우
- 이동할 수 없는 화면(실패·버전 비교)은 계약(ChatScreen)에 없다
"""

from __future__ import annotations

import json
from typing import Any, get_args

import pytest

from registry import contracts as c
from registry.chat.demo_llm import DemoChatLLM, load_demo_plan, plan_for
from registry.chat.service import ChatService
from registry.chat.skills import build_default_registry
from registry.config import PROJECT_ROOT
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, example, run_skill, skill_ctx
from tests.chat_service_util import NOW, chat_settings
from tests.unit.test_chat_skills_progress import _qdoc

registry = build_default_registry()
CURRENT = "0.4.0"
DOC10 = "01JC1A4K5N7Q9S1V3X5Z7B9D1F"  # doc-0010(분할안 있음)의 doc_id
SCREENS: tuple[str, ...] = get_args(c.ChatScreen)


def world(**overrides: Any) -> FakeChatReadSource:
    """대역의 현재 버전(0.4.0)과 스키마 버전을 맞춘 데모 상태."""
    schema = demo_source().ontology_schema(None)
    assert schema is not None
    return demo_source(schemas={CURRENT: schema.model_copy(update={"version": CURRENT})}, queue_items=[_qdoc(1), _qdoc(2)], **overrides)


def ask(question: str, source: FakeChatReadSource | None = None) -> c.ChatAskOut:
    service = ChatService(registry, chat_settings(), DemoChatLLM(), source or world(), clock=lambda: NOW)  # type: ignore[arg-type]
    return service.ask(c.ChatAskIn(question=question))


def proposal_id() -> str:
    return world().proposal_summaries[0].proposal_id


# 화면 -> (질문, 담당 스킬, 이동 화면 id). 화면마다 최소 한 질문이다
SCREEN_QUESTIONS: list[tuple[str, str, str, str | None]] = [
    ("upload", "메인 페이지 보여줘", "open_screen", None),
    ("documents", "처리 현황 보여줘", "documents", None),
    ("documents", "문서 목록 화면 열어줘", "open_screen", None),
    ("review_queue", "검토 대기 보여줘", "review_queue", None),
    ("review_queue", "검토 대기 화면 열어줘", "open_screen", None),
    ("review", "rv-0003 보여줘", "open_screen", "REVIEW"),
    ("document_split", "doc-0010 분할 확인 보여줘", "open_screen", DOC10),
    ("parts", "등록 부품 보여줘", "parts_list", None),
    ("parts", "부품 목록 화면 보여줘", "parts_list", None),
    ("parts", "부품 목록 화면 열어줘", "open_screen", None),
    ("parts", "클래스 계층 보여줘", "class_tree", None),
    ("part", "P-00000000001 보여줘", "part_detail", "P-00000000001"),
    ("ontology_versions", "스키마 버전 목록 보여줘", "ontology_versions", None),
    ("ontology_version", "스키마 구조 보여줘", "ontology_schema", CURRENT),
    ("ontology_version", "현재 스키마 보여줘", "ontology_schema", CURRENT),
    ("ontology_version", "온톨로지 스키마 화면 보여줘", "open_screen", CURRENT),
    ("ontology_version", "버전 상세 보여줘", "open_screen", CURRENT),
    ("ontology_proposals", "제안 목록 보여줘", "ontology_proposals", None),
    ("ontology_proposal", "제안 PROPOSAL 보여줘", "open_screen", "PROPOSAL"),
]


def _filled(question: str, source: FakeChatReadSource) -> str:
    return question.replace("PROPOSAL", source.proposal_summaries[0].proposal_id)


def test_every_chat_screen_has_a_show_question() -> None:
    assert {screen for screen, *_ in SCREEN_QUESTIONS} == set(SCREENS)


@pytest.mark.parametrize("screen, question, skill, ident", SCREEN_QUESTIONS, ids=[q for _, q, _, _ in SCREEN_QUESTIONS])
def test_show_question_picks_the_skill_and_navigates_to_the_screen(screen: str, question: str, skill: str, ident: str | None) -> None:
    source = world()
    if screen == "ontology_proposals":  # 제안이 한 건이면 그 상세로 가므로(클리핑) 목록 화면은 두 건 이상일 때를 본다
        first = source.proposal_summaries[0]
        source = world(proposals=[first, first.model_copy(update={"proposal_id": "01JBX3K7Q2M4V8N6R1T5Y9W0ZZ"})])
    text = _filled(question, source)
    plan = plan_for(text, [], set(registry.ids()), load_demo_plan())
    assert plan.wants_navigation is True and [call.skill_id for call in plan.calls] == [skill]
    out = ask(text, source)
    assert out.navigate is not None and out.navigate.screen == screen, (out.outcome, out.answer)
    if ident is not None:
        expected = {"REVIEW": next(iter(source.review_details)), "PROPOSAL": source.proposal_summaries[0].proposal_id}.get(ident, ident)
        assert out.navigate.id == expected
    assert out.answer.endswith("해당 화면으로 이동할게요.")
    c.ChatAskOut.model_validate(out.model_dump())


def test_lookup_wording_keeps_the_same_questions_as_buttons() -> None:
    """같은 질문도 "알려줘"면 이동하지 않고 버튼이다(알려줘 = 조회)."""
    out = ask("스키마 구조 알려줘")
    assert out.navigate is None and any(link.target.screen == "ontology_version" for link in out.links)


def test_chat_screen_list_is_the_eleven_known_screens() -> None:
    """실패 화면(/documents/:docId/failure)과 버전 비교 화면(/ontology/versions/:base/diff/:target)은 ChatScreen에 없다.
    넣으려면 계약(contracts.py) 변경 승인이 필요하다: 이 시험은 목록이 바뀌면 이 문서의 점검표를 다시 보게 한다."""
    assert set(SCREENS) == {"upload", "review_queue", "review", "documents", "document_split", "parts", "part",
                            "ontology_versions", "ontology_version", "ontology_proposals", "ontology_proposal"}


# ---------------------------------------------------------------- 스킬의 exact_link: 화면 전체를 묻는가, 화면이 못 보이는 조건이 걸렸는가


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None) -> Any:
    result = run_skill(registry, skill_id, args, skill_ctx(source or world()))
    check_result(result)
    return result


def targets(result: Any) -> list[tuple[str, str | None, dict[str, str] | None]]:
    return [(link.target.screen, link.target.id, link.target.query) for link in result.links]


def test_schema_overview_links_the_current_version_exactly_and_a_class_does_not() -> None:
    whole = run("ontology_schema", {})
    # KAN-130 S14: 스키마 구조를 물으면 버전 상세 화면의 스키마 탭이 바로 열리게 query tab=schema를 싣는다
    assert targets(whole) == [("ontology_version", CURRENT, {"tab": "schema"})] and whole.exact_link is True
    pinned = run("ontology_schema", {"version": CURRENT})
    assert pinned.exact_link is True and targets(pinned) == [("ontology_version", CURRENT, {"tab": "schema"})]
    one_class = run("ontology_schema", {"class_code": "HexBolt"})
    # 한 클래스의 속성은 스키마 탭이 그 클래스만 보이지 못한다: 버튼만이고 탭 조건도 없다
    assert one_class.outcome == "found" and targets(one_class) == [("ontology_version", CURRENT, None)] and one_class.exact_link is False
    detail = run("ontology_versions", {"version": CURRENT})
    assert targets(detail) == [("ontology_version", CURRENT, None)]  # 버전 상세를 물으면 요약 탭(쿼리 없음)
    missing = run("ontology_schema", {"class_code": "NoSuchClass"})
    assert missing.outcome == "empty" and missing.exact_link is False  # 못 찾은 질문으로는 이동하지 않는다


@pytest.mark.parametrize("skill_id, args", [
    ("ontology_rules", {"class_code": "HexBolt"}),
    ("ontology_search", {"term": "HexBolt"}),
    ("ontology_relations", {"start": "HexBolt"}),
])
def test_ontology_questions_about_one_thing_stay_buttons(skill_id: str, args: dict[str, Any]) -> None:
    result = run(skill_id, args)
    assert result.links and result.exact_link is False


def test_class_tree_filters_the_parts_screen_by_class() -> None:
    whole = run("class_tree", {})
    assert targets(whole) == [("parts", None, None)] and whole.exact_link is True
    one = run("class_tree", {"class_code": "HexBolt"})
    assert targets(one) == [("parts", None, {"class": "HexBolt"})] and one.exact_link is True


def test_part_stats_by_class_opens_parts_and_by_property_stays_a_button() -> None:
    by_class = run("part_stats", {})
    assert targets(by_class) == [("parts", None, None)] and by_class.exact_link is True
    scoped = run("part_stats", {"class_code": "HexBolt"})
    assert scoped.exact_link is True and targets(scoped)[0][0] == "parts"
    by_property = run("part_stats", {"class_code": "Bolt", "group_by": "material"})
    assert by_property.outcome == "found" and by_property.links and by_property.exact_link is False


def test_supplier_stats_and_work_summary_stay_buttons() -> None:
    suppliers = run("supplier_stats", {})
    assert suppliers.links and suppliers.exact_link is False
    summary = run("work_summary", {"term": "볼트"})
    assert summary.links and summary.exact_link is False


def test_versions_list_is_the_list_screen_and_one_version_is_the_detail() -> None:
    listed = run("ontology_versions", {})
    assert targets(listed) == [("ontology_versions", None, None)] and listed.exact_link is True
    paged = run("ontology_versions", {"page": 2})
    assert paged.exact_link is True and paged.links == []  # 빈 쪽은 링크가 없다
    one = run("ontology_versions", {"version": CURRENT}, world(version_views={CURRENT: example("OntologyVersionView.v0_4_0")}))
    assert targets(one) == [("ontology_version", CURRENT, None)] and one.exact_link is True


def test_empty_list_screens_still_open_for_show_questions() -> None:
    """비어 있어도 (필터된) 목록 화면이 질문의 내용이다: 제안 0건 · 부품 없음 · 문서 없음."""
    none = world(proposals=[])
    out = ask("제안 목록 보여줘", none)
    assert out.outcome == "empty" and out.navigate == c.ChatLinkTarget(screen="ontology_proposals", id=None, query=None)
    out = ask("판단 대기 제안 보여줘", none)
    assert out.outcome == "empty" and out.navigate == c.ChatLinkTarget(screen="ontology_proposals", id=None, query={"status": "draft"})
    assert ask("제안 목록 알려줘", none).navigate is None  # 알려줘는 조회


def test_empty_result_that_the_screen_cannot_express_does_not_navigate() -> None:
    result = run("parts_list", {"q": "한글검색"})  # 한글 검색어는 주소 조건 표에 없다: 비어 있어도 화면이 답과 같은 조건을 걸지 못한다
    assert result.outcome == "empty" and result.exact_link is False


def test_document_status_without_a_split_stays_a_button() -> None:
    source = world()
    doc = next(iter(source.document_views.values()))
    source.split_views = {}
    result = run("document_status", {"doc_ref": doc.doc_id}, source)
    assert targets(result)[0][0] == "documents" and result.exact_link is False


# ---------------------------------------------------------------- 점검표 검증(문서와 같은 값)


def test_demo_plan_routes_every_show_question_to_a_navigable_skill() -> None:
    for _, question, skill, _ in SCREEN_QUESTIONS:
        text = question.replace("PROPOSAL", "01JBX3K7Q2M4V8N6R1T5Y9W0ZZ")
        plan = plan_for(text, [], set(registry.ids()), load_demo_plan())
        assert plan.intent == "skills" and plan.calls[0].skill_id == skill, question
        json.loads(plan.calls[0].args_json)


def test_failure_and_diff_screens_have_no_chat_target() -> None:
    web = (PROJECT_ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "/documents/:docId/failure" in web and "/ontology/versions/:base/diff/:target" in web  # 웹에는 있다
    assert not {"failure", "document_failure", "ontology_diff", "ontology_version_diff"} & set(SCREENS)  # ChatScreen에는 없다
