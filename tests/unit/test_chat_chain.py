"""챗봇 호출 잇기(앞 호출이 찾은 부품의 품번을 뒤 호출의 인자로 넘긴다): 계획 검증, 중복 제거 번호 보정, 서비스 실행.

"가장 긴 볼트와 같이 쓸 수 있는 부품"처럼 뒤 호출의 인자를 앞 결과에서 가져와야 하는 질문을 다룬다.
LLM은 연결(from_call·into_arg)만 말하고 품번은 코드가 앞 결과(서버 값)에서 채운다.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.chat.answering import ChatAnswerDraft
from registry.chat.planning import ChatPlan, SkillCall, plan_errors, plan_question, unique_calls
from registry.chat.service import CHAIN_NO_PARTS_REASON, ChatService
from registry.chat.settings import ChatSettings
from registry.contracts import ChatAskIn, ChatAskOut
from tests.chat_service_util import (
    NOW, StubSkill, chat_schemas, chat_settings, draft_of, found, outcome_result, plan_of, ref, registry_of,  # noqa: F401
)
from tests.fakes import FakeLLM

pytestmark = pytest.mark.usefixtures("chat_schemas")

PART_A, PART_B, PART_C, PART_D = (f"P-{n:011d}" for n in (1, 2, 3, 4))
QUESTION = "가장 긴 볼트와 같이 쓸 수 있는 부품 알려줘"
CHAIN = [("finder", '{"n": 1}'), ("mate", "{}", 0, "q")]  # finder가 부품을 찾고 mate가 그 품번(q)을 받는다


def skills(finder: Any = None, mate: Any = None) -> tuple[StubSkill, StubSkill, StubSkill]:
    finder_skill = StubSkill("finder", finder if finder is not None else found(references=[ref("part", PART_A)]), yields_parts=True)
    mate_skill = StubSkill("mate", mate if mate is not None else found(), chain_arg="q")
    return finder_skill, mate_skill, StubSkill("plain", found())


def errors_of(plan: ChatPlan) -> list[str]:
    return plan_errors(plan, registry_of(*skills()), 5)


def settings_chain(parts: int) -> ChatSettings:
    base = chat_settings()
    return base.model_copy(update={"call": base.call.model_copy(update={"max_chain_parts": parts})})


def service(finder: Any = None, mate: Any = None, *, parts: int | None = None) -> tuple[ChatService, StubSkill, StubSkill]:
    finder_skill, mate_skill, plain = skills(finder, mate)
    llm = FakeLLM({ChatPlan: [plan_of(calls=CHAIN)], ChatAnswerDraft: [draft_of("조회 결과입니다.")]})
    svc = ChatService(registry_of(finder_skill, mate_skill, plain), settings_chain(parts) if parts else chat_settings(), llm,
                      object(), clock=lambda: NOW)  # type: ignore[arg-type]
    return svc, finder_skill, mate_skill


def ask(svc: ChatService) -> ChatAskOut:
    return svc.ask(ChatAskIn(question=QUESTION))


# ---------------------------------------------------------------------------- 계획 검증

def test_chain_of_a_finder_and_a_target_passes() -> None:
    assert errors_of(plan_of(calls=CHAIN)) == []


def test_chained_call_is_validated_without_the_value_and_not_grounded_on_the_question() -> None:
    """뒤 호출은 into_arg 칸을 LLM이 쓰지 않는다. 칸이 비어도 검증을 통과하고, 질문에 없는 값이라는 근거 검사에도 걸리지 않는다."""
    llm = FakeLLM({ChatPlan: [plan_of(calls=CHAIN)]})
    plan = plan_question(llm, registry_of(*skills()), chat_settings(), ChatAskIn(question=QUESTION))
    assert [(c.skill_id, c.from_call, c.into_arg) for c in plan.calls] == [("finder", None, None), ("mate", 0, "q")]
    assert llm.calls[ChatPlan] == 1


@pytest.mark.parametrize("calls, expected", [
    ([("finder", "{}"), ("mate", "{}", 0, None)], "함께 쓰거나"),  # 둘 중 하나만
    ([("finder", "{}"), ("mate", "{}", None, "q")], "함께 쓰거나"),
    ([("finder", "{}"), ("mate", "{}", 0, "n")], "chain_arg"),  # 받을 수 없는 칸
    ([("finder", "{}"), ("plain", "{}", 0, "q")], "chain_arg"),  # 잇는 칸이 없는 스킬
    ([("mate", "{}", 0, "q"), ("finder", "{}")], "앞선 호출"),  # 앞이 아니라 자기 자신·뒤를 가리킴
    ([("finder", "{}"), ("mate", "{}", 1, "q")], "앞선 호출"),
    ([("finder", "{}"), ("mate", "{}", 5, "q")], "앞선 호출"),
    ([("plain", "{}"), ("mate", "{}", 0, "q")], "yields_parts"),  # 부품을 찾는 스킬이 아닌 앞 호출
])
def test_invalid_chains_are_rejected_with_a_reason(calls: list[tuple[Any, ...]], expected: str) -> None:
    errors = errors_of(plan_of(calls=calls))
    assert errors and any(expected in e for e in errors), errors


def test_invalid_chain_is_retried_with_the_error_then_succeeds() -> None:
    bad = plan_of(calls=[("plain", "{}"), ("mate", "{}", 0, "q")])
    llm = FakeLLM({ChatPlan: [bad, plan_of(calls=CHAIN)]})
    plan = plan_question(llm, registry_of(*skills()), chat_settings(), ChatAskIn(question=QUESTION))
    assert plan.calls[1].from_call == 0 and llm.calls[ChatPlan] == 2


def test_duplicate_removal_rewrites_from_call_to_the_kept_index() -> None:
    plan = plan_of(calls=[("plain", "{}"), ("plain", "{}"), ("finder", "{}"), ("mate", "{}", 2, "q")])
    kept = unique_calls(plan, registry_of(*skills()))
    assert [(c.skill_id, c.from_call) for c in kept.calls] == [("plain", None), ("finder", None), ("mate", 1)]


def test_the_same_target_chained_to_different_sources_is_not_a_duplicate() -> None:
    plan = plan_of(calls=[("finder", '{"n": 1}'), ("finder", '{"n": 2}'), ("mate", "{}", 0, "q"), ("mate", "{}", 1, "q")])
    assert len(unique_calls(plan, registry_of(*skills())).calls) == 4


def test_every_call_has_both_chain_fields_in_the_strict_schema() -> None:
    """strict json_schema는 모든 필드가 required여야 한다: 기본값이 없어 LLM이 둘 다 적는다(null 포함)."""
    schema = SkillCall.model_json_schema()
    assert {"from_call", "into_arg"} <= set(schema["required"])


# ---------------------------------------------------------------------------- 서비스 실행

def test_chained_call_gets_the_part_no_from_the_previous_result() -> None:
    svc, finder, mate = service()
    out = ask(svc)
    assert out.outcome == "found" and out.skill_ids == ["finder", "mate"]
    assert [c.q for c in mate.calls] == [PART_A] and len(finder.calls) == 1


def test_all_found_parts_are_used_in_order_without_duplicates() -> None:
    finder = found(references=[ref("part", PART_A), ref("part", PART_B), ref("part", PART_A)])
    svc, _, mate = service(finder)
    ask(svc)
    assert [c.q for c in mate.calls] == [PART_A, PART_B]


def test_parts_beyond_the_cap_are_dropped_and_reported() -> None:
    finder = found(references=[ref("part", p) for p in (PART_A, PART_B, PART_C, PART_D)])
    svc, _, mate = service(finder, parts=2)
    out = ask(svc)
    assert [c.q for c in mate.calls] == [PART_A, PART_B]
    assert [w.code for w in out.warnings] == ["TRUNCATED_RESULT"] and "4개" in out.warnings[0].message and "2개" in out.warnings[0].message


def test_non_part_references_are_not_used() -> None:
    finder = found(references=[ref("review", "01HZX3Y4N5Q6R7S8T9V0W1X2Y3"), ref("part", PART_B)])
    svc, _, mate = service(finder)
    ask(svc)
    assert [c.q for c in mate.calls] == [PART_B]


def test_chained_call_is_skipped_when_the_finder_found_nothing() -> None:
    svc, _, mate = service(outcome_result("empty", "볼트를 찾지 못했어요."))
    out = ask(svc)
    assert mate.calls == [] and out.outcome == "empty"
    assert out.skill_ids == ["finder", "mate"]


def test_chained_call_is_skipped_when_the_finder_failed() -> None:
    svc, _, mate = service(RuntimeError("boom"))
    out = ask(svc)
    assert mate.calls == [] and out.outcome == "error"


def test_finder_found_without_part_references_skips_the_chained_call_and_keeps_the_finder_answer() -> None:
    svc, _, mate = service(found(references=[]))
    out = ask(svc)
    assert mate.calls == [] and out.outcome == "found"  # 앞 호출 결과가 있으므로 병합 결과는 found다


def test_chain_reason_is_the_code_sentence_when_nothing_else_was_found() -> None:
    svc, _, mate = service(outcome_result("empty", "볼트를 찾지 못했어요."))
    out = ask(svc)
    assert mate.calls == [] and out.outcome == "empty" and CHAIN_NO_PARTS_REASON in out.answer


def test_value_written_by_the_llm_into_the_chain_arg_is_overwritten_by_the_server_value() -> None:
    plan = plan_of(calls=[("finder", "{}"), ("mate", json.dumps({"q": "P-99999999999"}), 0, "q")])
    finder_skill, mate_skill, plain = skills()
    llm = FakeLLM({ChatPlan: [plan], ChatAnswerDraft: [draft_of("조회 결과입니다.")]})
    svc = ChatService(registry_of(finder_skill, mate_skill, plain), chat_settings(), llm, object(), clock=lambda: NOW)  # type: ignore[arg-type]
    ask(svc)
    assert [c.q for c in mate_skill.calls] == [PART_A]
