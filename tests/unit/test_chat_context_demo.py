"""데모 계획(DemoChatLLM, data/chat/demo_plan.yaml)의 화면 컨텍스트 질문(KAN-130): LLM·Neo4j 없이 시연이 되게 한다.

규칙의 context는 인자 이름 → 화면 종류다. 질문에 번호가 적혀 있으면 그것이, 없으면 서버가 확인한 컨텍스트가, 그다음 최근 대화가 쓰인다.
컨텍스트도 최근 대화도 없는 지시어는 되묻는다(실제 모델의 지시어 규칙과 같다).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.chat.demo_llm import DemoChatLLM, load_demo_plan, plan_for
from registry.chat.planning import ChatPlan
from registry.chat.service import ChatService
from registry.chat.skills import build_default_registry
from registry.contracts import ChatAskIn, ChatContextIn
from tests.chat_fakes import demo_source
from tests.chat_service_util import NOW, chat_schemas, chat_settings  # noqa: F401

pytestmark = pytest.mark.usefixtures("chat_schemas")

RV3 = "01JBX3K7Q2M4V8N6R1T5Y9W0ZC"
OTHER = "01JBX3K7Q2M4V8N6R1T5Y9W0ZD"
REGISTRY = build_default_registry()
DEMO = load_demo_plan()
DEMO_IDS = set(REGISTRY.ids())


def demo_plan(question: str, *context: tuple[str, str], history: list[dict[str, Any]] | None = None) -> ChatPlan:
    return plan_for(question, history or [], DEMO_IDS, DEMO, [{"screen": s, "id": i} for s, i in context])


def only_call(result: ChatPlan) -> tuple[str, dict[str, Any]]:
    assert result.intent == "skills" and len(result.calls) == 1
    return result.calls[0].skill_id, json.loads(result.calls[0].args_json)


@pytest.mark.parametrize("question", ["지금 보는 건이 왜 반려야?", "반려 사유 정리해줘", "이 건 왜 반려됐어?"])
def test_deictic_rejection_questions_are_resolved_from_the_context(question: str) -> None:
    assert only_call(demo_plan(question, ("review", RV3))) == ("review_outcome", {"focus": "rejection", "review_ref": RV3})


def test_outcome_question_without_the_word_rejection_uses_the_default_focus() -> None:
    assert only_call(demo_plan("이 건 결과 알려줘", ("review", RV3))) == ("review_outcome", {"review_ref": RV3})


def test_deictic_question_without_a_context_asks_back() -> None:
    assert demo_plan("이 건 왜 반려야?").intent == "clarify"


def test_a_number_in_the_question_wins_then_the_context_then_the_history() -> None:
    assert only_call(demo_plan("rv-0005 왜 반려야?", ("review", RV3)))[1]["review_ref"] == "rv-0005"
    history = [{"question": "q", "skill_ids": [], "references": [{"kind": "review", "value": OTHER}]}]
    assert only_call(demo_plan("이 건 왜 반려야?", ("review", RV3), history=history))[1]["review_ref"] == RV3
    assert only_call(demo_plan("이 건 왜 반려야?", history=history))[1]["review_ref"] == OTHER


def test_the_context_is_used_only_for_the_screen_kind_the_rule_names() -> None:
    assert demo_plan("이 건 왜 반려야?", ("part", "P-00000000001")).intent == "clarify"  # 부품 화면의 id는 검토 건이 아니다
    assert only_call(demo_plan("이 건 승인할 수 있어?", ("review", RV3))) == ("review_detail", {"review_ref": RV3})
    assert only_call(demo_plan("이 문서는 어떤 상태야?", ("document_split", "DOC1")))[0] == "document_status"
    assert only_call(demo_plan("이 부품은 어떻게 등록됐어?", ("part", "P-00000000001"))) == ("part_origin", {"part_no": "P-00000000001"})
    assert only_call(demo_plan("이 부품 속성 알려줘", ("part", "P-00000000001"))) == ("part_detail", {"part_no": "P-00000000001"})


def test_the_version_is_filled_only_for_a_deictic_question() -> None:
    assert only_call(demo_plan("이 스키마 속성 개요 알려줘", ("ontology_version", "0.4.0"))) == ("ontology_schema", {"version": "0.4.0"})
    assert only_call(demo_plan("이 버전 알려줘", ("ontology_version", "0.4.0"))) == ("ontology_versions", {"version": "0.4.0"})
    assert only_call(demo_plan("HexBolt 속성 알려줘", ("ontology_version", "0.4.0")))[1].get("version") is None  # 지시어가 없다


def test_unrelated_questions_ignore_the_context() -> None:
    assert only_call(demo_plan("클래스 계층 알려줘", ("review", RV3)))[0] == "class_tree"
    assert only_call(demo_plan("검토 대기 알려줘", ("part", "P-00000000001")))[0] == "review_queue"


def test_every_context_rule_names_a_known_screen_and_a_real_argument() -> None:
    from registry.contracts import ChatContextScreen
    from typing import get_args

    screens = set(get_args(ChatContextScreen))
    for rule in DEMO.rules:
        for name, wanted in rule.context.items():
            assert name in REGISTRY.get(rule.skill_id).spec.input_schema.model_fields, (rule.skill_id, name)
            assert set([wanted] if isinstance(wanted, str) else wanted) <= screens, (rule.skill_id, wanted)


def test_demo_llm_with_the_service_answers_the_context_question_end_to_end() -> None:
    """키 없이(데모 LLM) 컨텍스트 질문이 돈다: 서버가 확인한 id로 계획 → 스킬 → 코드 첫 줄."""
    svc = ChatService(REGISTRY, chat_settings(), DemoChatLLM(), demo_source(), clock=lambda: NOW)
    asked = ChatAskIn(question="지금 보는 건이 왜 반려야?", context=ChatContextIn(screen="review", id=RV3))
    out = svc.ask(asked)
    assert out.outcome == "found" and out.skill_ids == ["review_outcome"]
    assert out.answer.splitlines()[0].startswith("rv-0003 검토 건은 반려된 건이 아니에요(현재 상태: ")  # 예시 이력의 검토 건은 등록 완료다
    nothing = svc.ask(ChatAskIn(question="이 건 왜 반려야?"))
    assert nothing.outcome == "ambiguous" and nothing.skill_ids == []
