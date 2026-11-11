"""챗봇 코드 문장의 첫 줄(headline)과 해요체 통일(11/10 사용자 요구).

- SkillResult.headline: 주요 스킬이 서버 값으로 만든 해요체 한 줄. 판단은 서버 값을 옮길 때만 쓴다.
- answering: 코드 문장은 headline이 있으면 그것을 첫 줄로, 없으면 일반 문구를 쓴다. LLM 문장 경로에서는 프롬프트에 headline이 실리고
  값 대조의 허용 집합에도 들어간다.
- 스킬이 만드는 사용자 노출 문장(reason·경고)은 합니다체가 아니라 해요체다.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from registry.chat.answering import (
    FOUND_EMPTY_HEADLINE, FOUND_HEADLINE, LINK_SENTENCE, ChatAnswerDraft, allowed_values, answer_found, found_answer, headline_items,
)
from registry.chat.demo_llm import DemoChatLLM, draft_for
from registry.chat.errors import ChatSourceError
from registry.chat.llm import json_array
from registry.chat.planning import ChatPlan
from registry.chat.service import ChatService, merge_results
from registry.chat.skills import build_default_registry
from registry.chat.skills.base import SkillResult
from registry.chat.skills.registry import TRUNCATED_MESSAGE
from registry.chat.verify import verify_answer
from registry.contracts import ChatAskIn, DraftView
from tests.chat_fakes import NOW, check_result, demo_source, example, run_skill, skill_ctx
from tests.chat_service_util import (
    SRC, StubSkill, chat_schemas, chat_settings, draft_of, fact, found, link, plan_of, registry_of, table,  # noqa: F401
)
from tests.fakes import FakeLLM
from tests.unit.test_chat_skills_common import FOUND_ARGS, source_for

pytestmark = pytest.mark.usefixtures("chat_schemas")

registry = build_default_registry()
SETTINGS = chat_settings()
CALL = SETTINGS.call


def run(skill_id: str, args: dict[str, Any], source: Any = None) -> SkillResult:
    result = run_skill(registry, skill_id, args, skill_ctx(source or demo_source()))
    check_result(result)
    return result


def facts(result: SkillResult) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


# ---------------------------------------------------------------------------- 스킬별 헤드라인(서버 값)

@pytest.mark.parametrize(("skill_id", "args", "expected"), [
    ("review_queue", {}, "검토 대기는 2건이에요."),
    ("review_queue", {"groups": ["class_pending"]}, "조건(클래스 지정 필요)에 맞는 검토 대기는 2건이에요."),
    ("review_queue", {"proposal_exclude": ["ready"]}, "조건(제안 판단 대기 제외)에 맞는 검토 대기는 2건이에요."),
    ("review_detail", {"review_ref": "rv-0003"}, "rv-0003 검토 건은 승인을 막는 사유가 2건 있어요."),
    ("documents", {}, "업로드한 문서는 2건이에요."),
    ("documents", {"status": "in_review"}, "상태 '검토 대기'에 맞는 문서는 2건이에요."),
    # 후보 2건으로 나뉜 문서는 후보 1의 상태(검토 대기)가 아니라 후보 상태별 건수로 말한다(KAN-135)
    ("document_status", {"doc_ref": "doc-0010"}, "doc-0010 문서는 후보 2건으로 나뉘었고, 업로드됨 1건 · 검토 대기 1건이에요."),
    ("parts_list", {}, "등록 부품은 2건이에요."),
    ("parts_list", {"q": "M8"}, "검색어 'M8'에 맞는 등록 부품은 2건이에요."),
    ("part_detail", {"part_no": "P-00000000001"}, "P-00000000001 부품은 육각볼트 (HexBolt) 클래스예요."),
    ("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "SUS304"}]}, "조건에 맞는 부품은 2건이에요."),
    ("class_tree", {}, "클래스는 5개이고 등록 부품은 3개예요."),
    ("ontology_schema", {}, "온톨로지 0.3.0 버전에는 클래스 3개, 속성 2개가 있어요."),
    ("ontology_schema", {"class_code": "HexBolt"}, "육각볼트 (HexBolt) 클래스는 속성 2개를 가져요."),
    ("ontology_versions", {}, "기록된 온톨로지 버전은 2개이고, 현재는 0.4.0 버전이에요."),
    ("ontology_versions", {"version": "0.4.0"}, "온톨로지 버전 0.4.0에는 클래스 7개, 속성 9개가 있어요."),
    ("ontology_proposals", {}, "판단할 것(기본) 제안은 2건이에요."),
    ("open_screen", {"screen": "review_queue"}, "검토 대기 화면을 열 수 있어요."),
    ("open_screen", {"screen": "upload"}, "메인 화면을 열 수 있어요."),
    ("open_screen", {"screen": "review", "ref": "rv-0003"}, "rv-0003 검토 화면을 열 수 있어요."),
    ("open_screen", {"screen": "part", "ref": "P-00000000001"}, "P-00000000001 부품 상세를 열 수 있어요."),
    ("open_screen", {"screen": "ontology_version", "ref": "0.4.0"}, "스키마 0.4.0 화면을 열 수 있어요."),
])
def test_main_skills_give_a_server_value_headline_in_haeyo_style(skill_id: str, args: dict[str, Any], expected: str) -> None:
    result = run(skill_id, args)
    assert result.outcome == "found" and result.headline == expected
    assert result.headline.endswith("요.")  # 해요체 한 줄
    assert "\n" not in result.headline and not re.search(r"습니다|입니다|합니다", result.headline)


def test_part_search_headline_follows_the_servers_search_mode() -> None:
    similar = example("PartSearchPage.similar")
    result = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "SUS304"}], "mode": "similar"},
                 demo_source(search_page=similar))
    assert similar.mode == "similar" and result.headline == f"비슷한 부품은 {similar.total}건이에요."


def test_headline_numbers_are_the_servers_numbers() -> None:
    """헤드라인의 숫자는 같은 결과의 facts에 있는 서버 값이다(새로 세지 않는다)."""
    queue = run("review_queue", {})
    assert str(facts(queue)["조건에 맞는 검토 건 수"]) in queue.headline
    docs = run("documents", {})
    assert str(facts(docs)["조건에 맞는 문서 수"]) in docs.headline
    tree = run("class_tree", {})
    assert str(facts(tree)["클래스 수"]) in tree.headline and str(facts(tree)["등록 부품 수"]) in tree.headline
    parts = run("parts_list", {})
    assert str(facts(parts)["조건에 맞는 등록 부품 수"]) in parts.headline
    versions = run("ontology_versions", {})
    assert str(facts(versions)["기록된 버전 수"]) in versions.headline and facts(versions)["현재 버전"] in versions.headline
    found_search = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "SUS304"}]})
    assert str(facts(found_search)["일치한 부품 수"]) in found_search.headline


def test_headline_is_only_for_found() -> None:
    # KAN-130 S14: 안내도 상세 양식을 만들어 첫 줄 결론이 있다(항목 하나면 그 제목, 여럿이면 일반 문장). 본문은 사람이 검토한 문장 그대로다
    assert run("site_guide", {"item_ids": ["flow"]}).headline == "부품 등록 전체 순서 안내예요."
    assert run("part_detail", {"part_no": "P-99999999999"}).headline is None  # empty
    assert run("review_detail", {"review_ref": "rv-0999"}).headline is None
    failed = run("class_tree", {}, demo_source(fail_with=ChatSourceError("DB_DOWN", "x")))
    assert failed.outcome == "error" and failed.headline is None


def test_every_found_skill_has_a_headline() -> None:
    for skill_id, args in FOUND_ARGS:
        result = run(skill_id, args, source_for(skill_id))  # part_compare는 서로 다른 두 부품이, part_mates는 짝 규칙과 너트·와셔가 있어야 found다
        assert result.headline, skill_id  # S14: site_guide도 양식을 만들면서 첫 줄이 생겼다


def test_review_detail_headline_copies_the_servers_approvable_flag() -> None:
    """승인 가능 여부는 review_reasons.approvable을 그대로 옮긴다(차단 사유가 남아 있어 보여도 새로 판단하지 않는다)."""
    draft: DraftView = example("DraftView.spec03_pending")
    reasons = example("ReviewQueuePage.example").items[1].review_reasons
    assert reasons is not None and reasons.approvable
    for flag, tail in ((True, "승인할 수 있어요."), (False, "승인할 수 없어요.")):
        patched = draft.model_copy(update={"document": draft.document.model_copy(update={
            "review_reasons": reasons.model_copy(update={"approvable": flag})})})
        result = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={patched.review_id: patched}))
        assert result.headline == f"rv-0003 검토 건은 {tail}"
        assert facts(result)["승인 가능 여부"] == ("예" if flag else "아니오")


def test_review_detail_headline_does_not_claim_approvability_without_server_reasons() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    clean = draft.model_copy(update={"approve_blockers": []})
    assert clean.document.review_reasons is None
    result = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={clean.review_id: clean}))
    assert result.headline == "rv-0003 검토 건의 상태를 알려 드려요."


# ---------------------------------------------------------------------------- 코드 문장·병합·답

FACTS = [fact("검토 대기 건수", 2), fact("승인 가능 건수", 1)]
TABLES = [table("검토 대기 목록", ["검토 번호"], [["rv-0003"], ["rv-0009"]])]
LINKS = [link("검토 대기 열기", "review_queue")]


def test_found_code_sentence_uses_the_headline_as_its_first_line_else_the_generic_one() -> None:
    with_head = found_answer(FACTS, TABLES, CALL, LINKS, "검토 대기는 2건이에요.")
    assert with_head.text == ("검토 대기는 2건이에요.\n\n• 검토 대기 건수: 2\n• 승인 가능 건수: 1\n• 검토 대기 목록: rv-0003, rv-0009\n\n" + LINK_SENTENCE)
    assert found_answer(FACTS, TABLES, CALL).text.startswith(FOUND_HEADLINE)
    assert found_answer([], [], CALL).text == FOUND_EMPTY_HEADLINE
    assert found_answer([], [], CALL, headline="한 줄만 있어요.").text == "한 줄만 있어요."
    assert found_answer(FACTS, [], CALL, headline="").text.startswith(FOUND_HEADLINE)  # 빈 문자열은 없는 것과 같다


def test_allowed_values_include_the_headline() -> None:
    assert "검토 대기는 7건이에요." in allowed_values("q", FACTS, TABLES, "검토 대기는 7건이에요.")
    assert "검토 대기는 7건이에요." not in allowed_values("q", FACTS, TABLES)
    assert verify_answer("검토 대기는 7건이에요.", allowed_values("q", FACTS, TABLES, "검토 대기는 7건이에요.")) == []
    assert verify_answer("검토 대기는 7건이에요.", allowed_values("q", FACTS, TABLES)) == ["7"]


def test_headline_items_are_a_json_array_block() -> None:
    assert headline_items(None) == [] and headline_items("") == []
    assert headline_items("검토 대기는 2건이에요.") == [{"headline": "검토 대기는 2건이에요."}]


class SeenPrompts:
    """LLM이 받은 프롬프트를 모아 두는 가짜(고정 문장을 돌려준다)."""

    def __init__(self, text: str) -> None:
        self.text, self.seen = text, []

    def with_structured_output(self, schema: Any, **_: Any) -> Any:
        from langchain_core.runnables import RunnableLambda

        def call(messages: Any, config: Any = None) -> ChatAnswerDraft:
            self.seen.append(messages)
            return draft_of(self.text)
        return RunnableLambda(call)


def test_llm_prompt_carries_the_headline_and_the_headline_numbers_pass_the_value_check() -> None:
    llm = SeenPrompts("검토 대기는 7건이에요.\n\n• 검토 대기 건수: 2")
    answer = answer_found(llm, SETTINGS, "검토 대기 알려줘", FACTS, TABLES, LINKS, headline="검토 대기는 7건이에요.")  # type: ignore[arg-type]
    assert answer.policy_reference is None  # 헤드라인 속 7이 허용 집합에 있어 LLM 문장이 그대로 쓰인다
    text = str(llm.seen[0][-1].content)
    assert json_array([{"headline": "검토 대기는 7건이에요."}]) in text
    # 헤드라인이 없으면 같은 문장은 근거 없는 숫자라 코드 문장으로 바뀐다
    assert answer_found(SeenPrompts("검토 대기는 7건이에요."), SETTINGS, "검토 대기 알려줘", FACTS, TABLES, LINKS  # type: ignore[arg-type]
                        ).policy_reference == "answer_fallback"


def test_llm_fallback_code_sentence_starts_with_the_headline() -> None:
    llm = SeenPrompts("")  # 빈 문장 -> 코드 문장
    answer = answer_found(llm, SETTINGS, "검토 대기 알려줘", FACTS, TABLES, LINKS, headline="검토 대기는 2건이에요.")  # type: ignore[arg-type]
    assert answer.policy_reference == "answer_fallback" and answer.text.startswith("검토 대기는 2건이에요.\n\n•")


def test_merge_takes_the_first_found_headline_only() -> None:
    a = SkillResult(outcome="found", headline="첫째 줄이에요.")
    b = SkillResult(outcome="found", headline="둘째 줄이에요.")
    empty = SkillResult(outcome="empty", headline="비었어요.")  # found가 아니면 헤드라인을 쓰지 않는다
    plain = SkillResult(outcome="found")
    assert merge_results([a, b]).headline == "첫째 줄이에요."
    assert merge_results([plain, b]).headline == "둘째 줄이에요."
    assert merge_results([empty, plain]).headline is None
    assert merge_results([]).headline is None


def test_service_answer_for_a_headline_skill_starts_with_it() -> None:
    skill = StubSkill("demo", SkillResult(outcome="found", facts=[fact("검토 대기 건수", 2)], sources=found().sources,
                                          headline="검토 대기는 2건이에요."))
    llm = FakeLLM({ChatPlan: [plan_of(calls=[("demo", "{}")])], ChatAnswerDraft: [draft_of("")]})  # 빈 LLM 문장 -> 코드 문장
    svc = ChatService(registry_of(skill), SETTINGS, llm, object(), clock=lambda: NOW)  # type: ignore[arg-type]
    out = svc.ask(ChatAskIn(question="검토 대기 몇 건?"))
    assert out.outcome == "found" and out.answer == "검토 대기는 2건이에요.\n\n• 검토 대기 건수: 2"


# ---------------------------------------------------------------------------- 데모 LLM

DEMO_PROMPT = ('<headline>[{"headline": "검토 대기는 9건이에요."}]</headline>'
               '<facts>[{"label": "검토 대기 건수", "value": 9}]</facts><tables>[]</tables>'
               '<preview>[{"max_facts": 4, "extra_facts": 0, "max_rows": 5}]</preview><links>[]</links>')


def test_demo_draft_uses_the_prompt_headline_as_the_first_line() -> None:
    assert draft_for(DEMO_PROMPT).answer == "검토 대기는 9건이에요.\n\n• 검토 대기 건수: 9"
    assert draft_for(DEMO_PROMPT.replace('[{"headline": "검토 대기는 9건이에요."}]', "[]")).answer == f"{FOUND_HEADLINE}\n\n• 검토 대기 건수: 9"


def test_demo_llm_answers_review_queue_with_the_headline_end_to_end() -> None:
    svc = ChatService(build_default_registry(), SETTINGS, DemoChatLLM(), demo_source(), clock=lambda: NOW)  # type: ignore[arg-type]
    out = svc.ask(ChatAskIn(question="검토 대기 알려줘"))
    # review_queue는 상세 양식이 있어(KAN-130 S13) 코드가 헤드라인 + 양식으로 답을 조립한다(LLM 문장 없음, 출처에 양식 정책이 붙는다)
    assert out.outcome == "found" and out.answer.startswith("검토 대기는 2건이에요.\n\n■ 검토 대기 (2건)\nrv-0003\nspec_03_bom_sts.txt")
    assert out.answer.endswith(LINK_SENTENCE) and out.answer_source_ids == ["registry_state:review_queue", "system_policy:answer_form"]
    nav = svc.ask(ChatAskIn(question="검토 대기 화면 열어줘"))
    assert nav.answer.startswith("검토 대기 화면을 열 수 있어요.") and nav.navigate is not None


# ---------------------------------------------------------------------------- 말투: 합니다체가 남지 않는다

FORMAL = re.compile(r"(습니다|입니다|합니다|됩니다|십시오)")


def test_fixed_skill_messages_are_haeyo_style() -> None:
    from registry.chat.service import PARTIAL_FAILURE_MESSAGE
    from registry.chat.skills.progress import PARTIAL_SCAN_MESSAGE

    for message in (TRUNCATED_MESSAGE, PARTIAL_FAILURE_MESSAGE, PARTIAL_SCAN_MESSAGE):
        assert message.endswith("요.") and not FORMAL.search(message), message
    assert TRUNCATED_MESSAGE == "결과가 많아 앞쪽 일부만 보여 드려요."
    assert PARTIAL_FAILURE_MESSAGE == "일부 조회가 실패해 결과가 불완전할 수 있어요."


@pytest.mark.parametrize(("skill_id", "args"), [
    ("review_queue", {"class_code": "NoSuchClass"}),
    ("review_queue", {"proposal_include": ["ready"], "proposal_exclude": ["ready"]}),
    ("review_queue", {"page": 99}),
    ("review_detail", {"review_ref": "rv-0999"}),
    ("documents", {"status": "failed"}),
    ("documents", {"page": 99}),
    ("document_status", {"doc_ref": "doc-0999"}),
    ("parts_list", {"q": "없는품번"}),
    ("parts_list", {"page": 99}),
    ("part_detail", {"part_no": "P-99999999999"}),
    ("part_search", {"class_code": "NoSuchClass", "criteria": [{"property": "material", "value": "x"}]}),
    ("part_search", {"class_code": "HexBolt", "criteria": [{"property": "nothing", "value": "x"}]}),
    ("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "min": "1"}]}),
    ("class_tree", {"class_code": "NoSuchClass"}),
    ("ontology_schema", {"class_code": "NoSuchClass"}),
    ("ontology_schema", {"version": "9.9.9"}),
    ("ontology_versions", {"version": "9.9.9"}),
    ("ontology_versions", {"page": 99}),
    ("ontology_proposals", {"page": 99}),
    ("open_screen", {"screen": "review", "ref": "rv-0999"}),
    ("open_screen", {"screen": "part", "ref": "P-99999999999"}),
    ("open_screen", {"screen": "review"}),
    ("open_screen", {"screen": "document_split", "ref": "doc-0999"}),
    ("open_screen", {"screen": "ontology_version", "ref": "9.9.9"}),
    ("open_screen", {"screen": "ontology_proposal", "ref": "01JZZZZZZZZZZZZZZZZZZZZZZZ"}),
])
def test_skill_reasons_for_empty_and_ambiguous_results_are_haeyo_style(skill_id: str, args: dict[str, Any]) -> None:
    result = run(skill_id, args)
    assert result.outcome in {"empty", "ambiguous", "found"}
    if result.outcome != "found":
        assert result.reason and not FORMAL.search(result.reason), result.reason
    assert all(not FORMAL.search(w.message) for w in result.warnings)


def test_error_reason_leads_with_a_haeyo_sentence() -> None:
    result = run("class_tree", {}, demo_source(fail_with=ChatSourceError("DB_DOWN", "저장소를 읽지 못했어요")))
    assert result.reason == "클래스 계층을(를) 조회하지 못했어요. 저장소를 읽지 못했어요 (오류 코드 DB_DOWN)"
