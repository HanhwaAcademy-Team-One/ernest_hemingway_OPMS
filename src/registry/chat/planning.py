"""챗봇 계획(PRD-chatbot 6절 1단계): 질문과 최근 대화를 보고 어떤 스킬을 어떤 인자로 부를지 LLM에 한 번 묻고, 코드가 검증한다.

- 출력은 ChatPlan 구조화 출력이다(method="json_schema", strict=True). 인자는 자유 dict를 받을 수 없어 JSON 문자열(args_json)로 받고,
  스킬의 input_schema로 코드가 검증한다. LLM이 낸 값은 확신도 같은 것을 담지 않는다. 분기는 검증 결과로만 한다.
- 알 수 없는 skill_id, 인자 검증 실패, 호출 수 초과, intent와 calls의 불일치는 오류 목록을 프롬프트에 붙여 plan_retries번 다시 묻는다.
  그래도 안 되면 PlanFailed다(서비스가 outcome="error" 코드 문장으로 바꾼다).
- 화면 컨텍스트(KAN-130): 서버가 존재를 확인한 컨텍스트가 있으면 <context> 블록으로 싣는다. 화면 대상을 받는 스킬 인자의 값이 질문·최근 대화·컨텍스트
  어디에도 없으면(지시어를 엉뚱한 id로 풀었거나 컨텍스트 없이 지어낸 id) 그 계획은 거절해 다시 묻는다. 끝내 그 이유로만 거절되면(대상이 없는 지시어)
  실패가 아니라 clarify 계획으로 바꿔 어느 건인지 되묻는다(코드 문장).
- 프롬프트의 변수 블록(질문·최근 대화·화면 컨텍스트·카탈로그·이전 오류)은 JSON 배열 문자열로만 넣는다(원칙 16).
  최근 대화는 질문·skill_ids·references만 쓴다(앞 답 문장은 받지도 않는다).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, ConfigDict, ValidationError

from registry.chat.context import ResolvedContext, context_items, ungrounded_args
from registry.chat.llm import call_config, json_array
from registry.chat.period import today_item
from registry.chat.settings import ChatSettings
from registry.chat.skills.registry import SkillRegistry
from registry.contracts import CHAT_ID_MAX, ChatAskIn
from registry.llm.client import LLM, Prompt, load_prompt, structured

log = logging.getLogger(__name__)

PLAN_PROMPT = "chat_plan"


CHAIN_PLACEHOLDER = "chained"  # 잇는 호출의 인자 검증에만 쓰는 자리 값(실행 때는 코드가 앞 결과의 품번으로 바꾼다)


class SkillCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: str
    args_json: str  # 스킬 input_schema로 코드가 검증한다. strict 스키마에 자유 dict가 없어서 JSON 문자열로 받는다
    # 호출 잇기: 앞 호출(calls의 번호, 0부터)이 찾은 부품의 품번을 이 호출의 into_arg 인자로 넘긴다. 둘 다 null이면 독립 호출이다.
    # LLM은 값을 쓰지 않고 연결만 말한다. 품번은 실행 때 코드가 앞 결과(서버 값)에서 가져온다
    from_call: int | None
    into_arg: str | None


class ChatPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal["skills", "chitchat", "unsupported", "clarify"]
    calls: list[SkillCall]  # intent == "skills"일 때만 비어 있지 않다
    wants_navigation: bool  # 사용자가 "열어줘·이동해줘"처럼 명시적으로 이동을 요청했는가


class PlanFailed(Exception):
    """계획 검증이 재시도 뒤에도 실패했다. errors는 마지막 시도의 오류 목록이다(입력 값 원문 없음)."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


# ---------------------------------------------------------------------------- 검증(코드)

def plan_errors(plan: ChatPlan, registry: SkillRegistry, max_calls: int) -> list[str]:
    """계획의 오류 목록. 비어 있으면 통과다. 값 원문은 싣지 않는다(위치와 사유만)."""
    errors: list[str] = []
    if plan.intent == "skills" and not plan.calls:
        errors.append("intent가 skills이면 calls가 하나 이상이어야 합니다")
    if plan.intent != "skills" and plan.calls:
        errors.append("intent가 skills가 아니면 calls는 비어 있어야 합니다")
    if len(plan.calls) > max_calls:
        errors.append(f"calls는 최대 {max_calls}개입니다(지금 {len(plan.calls)}개)")
    for index, call in enumerate(plan.calls):
        errors.extend(f"calls[{index}] {e}" for e in call_errors(call, index, plan.calls, registry))
    return errors


def call_errors(call: SkillCall, index: int, calls: Sequence[SkillCall], registry: SkillRegistry) -> list[str]:
    if call.skill_id not in registry.ids():
        return [f"알 수 없는 skill_id입니다: {call.skill_id[:CHAT_ID_MAX]!r}(카탈로그의 skill_id만 쓸 수 있습니다)"]
    spec = registry.get(call.skill_id).spec
    errors = chain_errors(call, index, calls, registry)
    try:
        spec.input_schema.model_validate_json(args_for_check(call, spec.chain_arg))
    except ValidationError as exc:
        errors.extend(f"{call.skill_id} 인자 오류 {'.'.join(str(p) for p in e['loc']) or '(본문)'}: {e['msg']}"
                      for e in exc.errors(include_input=False))
    return errors


def chain_errors(call: SkillCall, index: int, calls: Sequence[SkillCall], registry: SkillRegistry) -> list[str]:
    """호출 잇기(from_call·into_arg)의 오류. 앞 호출만 가리킬 수 있고, 앞 호출은 부품을 찾는 스킬(yields_parts)이어야 하며,
    이 호출은 앞 결과의 품번을 받는 인자(chain_arg)를 가진 스킬이어야 한다. 값 자체는 LLM이 쓰지 않으므로 값 검사는 없다."""
    if call.from_call is None and call.into_arg is None:
        return []
    if call.from_call is None or call.into_arg is None:
        return ["from_call과 into_arg는 함께 쓰거나 둘 다 null이어야 합니다"]
    errors: list[str] = []
    spec = registry.get(call.skill_id).spec
    if spec.chain_arg is None or call.into_arg != spec.chain_arg:
        errors.append(f"{call.skill_id}는 앞 호출의 결과를 into_arg={call.into_arg[:CHAT_ID_MAX]!r}로 받을 수 없습니다"
                      "(카탈로그의 chain_arg만 쓸 수 있습니다)")
    if not 0 <= call.from_call < index:
        errors.append("from_call은 이 호출보다 앞선 호출의 번호(0부터)여야 합니다")
        return errors
    source = calls[call.from_call].skill_id
    if source in registry.ids() and not registry.get(source).spec.yields_parts:
        errors.append(f"calls[{call.from_call}] {source}는 부품을 찾는 스킬(yields_parts)이 아니라 앞 결과로 쓸 수 없습니다")
    return errors


def args_for_check(call: SkillCall, chain_arg: str | None) -> str:
    """검증에 쓸 인자 JSON. 잇는 호출은 into_arg 칸을 자리 값으로 채운다(실행 때 코드가 앞 결과의 품번으로 채우므로 LLM이 쓰지 않는다)."""
    if call.from_call is None or chain_arg is None or call.into_arg != chain_arg:
        return call.args_json
    try:
        data = json.loads(call.args_json)
    except ValueError:
        return call.args_json
    return json.dumps({**data, chain_arg: CHAIN_PLACEHOLDER}) if isinstance(data, dict) else call.args_json


def parse_args(call: SkillCall, registry: SkillRegistry) -> BaseModel:
    """검증을 통과한 호출의 인자 모델. 잇는 호출의 into_arg 칸은 자리 값 대신 None으로 둔다(근거 검사·중복 판정이 자리 값을 보지 않게)."""
    spec = registry.get(call.skill_id).spec
    args = spec.input_schema.model_validate_json(args_for_check(call, spec.chain_arg))
    if call.from_call is not None and spec.chain_arg is not None:
        args = args.model_copy(update={spec.chain_arg: None})
    return args


def unique_calls(plan: ChatPlan, registry: SkillRegistry) -> ChatPlan:
    """같은 스킬을 같은 인자(같은 잇기)로 둘 이상 고른 것은 하나만 남긴다(검증을 통과한 계획에서만 부른다).
    호출이 빠지면 번호가 당겨지므로 from_call을 남은 호출의 새 번호로 다시 쓴다."""
    seen: dict[tuple[str, str, int | None, str | None], int] = {}
    new_index: list[int] = []
    kept: list[SkillCall] = []
    for call in plan.calls:
        source = None if call.from_call is None else new_index[call.from_call]
        key = (call.skill_id, parse_args(call, registry).model_dump_json(), source, call.into_arg)
        if key not in seen:
            seen[key] = len(kept)
            kept.append(call.model_copy(update={"from_call": source}))
        new_index.append(seen[key])
    return plan.model_copy(update={"calls": kept})


# ---------------------------------------------------------------------------- 프롬프트 입력

def history_items(body: ChatAskIn, history_turns: int) -> list[dict[str, object]]:
    """최근 대화 중 마지막 history_turns턴의 질문·skill_ids·references만(앞 답 문장은 없다)."""
    turns = body.history[-history_turns:] if history_turns > 0 else []
    return [{"question": t.question, "skill_ids": list(t.skill_ids),
             "references": [{"kind": r.kind, "value": r.value} for r in t.references]} for t in turns]


def today_items(settings: ChatSettings, now: datetime) -> list[dict[str, str]]:
    """<today> 블록의 원소: 오늘 날짜(현지)·요일·시간대. 연도 없는 날짜('11월 9일')를 date_from으로 바꿀 때만 쓰고, 날짜 계산은 코드(period.py)가 한다."""
    return [today_item(now, settings.zone, settings.timezone)]


def plan_messages(prompt: Prompt, body: ChatAskIn, registry: SkillRegistry, settings: ChatSettings,
                  errors: Sequence[str], now: datetime, context: ResolvedContext | None = None) -> list[BaseMessage]:
    return prompt.chat().format_messages(
        agent_name=settings.agent_name,
        max_skills=settings.call.max_skills_per_question,
        question_json=json_array([{"question": body.question}]),
        today_json=json_array(today_items(settings, now)),
        history_json=json_array(history_items(body, settings.input.history_turns)),
        context_json=json_array(context_items(context, registry.ids())),
        catalog_json=json_array(registry.catalog()),
        errors_json=json_array(errors))


# ---------------------------------------------------------------------------- 계획 호출

def grounding_errors(plan: ChatPlan, registry: SkillRegistry, body: ChatAskIn, context: ResolvedContext | None) -> list[str]:
    """구조 검증을 통과한 계획의 화면 대상 id가 근거(질문·최근 대화·컨텍스트)를 가지는지. 호출마다 인자를 스킬 스키마로 읽어 본다."""
    parsed = [(call.skill_id, parse_args(call, registry)) for call in plan.calls]
    return ungrounded_args(parsed, body, context)


def clarify_plan() -> ChatPlan:
    """대상을 정할 수 없을 때의 계획. 서비스가 되묻는 코드 문장으로 답한다."""
    return ChatPlan(intent="clarify", calls=[], wants_navigation=False)


def plan_question(llm: LLM, registry: SkillRegistry, settings: ChatSettings, body: ChatAskIn, *,
                  callbacks: Sequence[BaseCallbackHandler] = (), now: datetime | None = None,
                  context: ResolvedContext | None = None) -> ChatPlan:
    """계획을 묻고 검증한다. 검증 실패는 오류 목록을 붙여 plan_retries번 다시 묻고, 끝내 실패하면 PlanFailed.

    LLM 호출 자체의 실패(타임아웃·연결·거부)는 그대로 올린다(서비스가 error 응답으로 바꾼다).
    now는 <today> 블록의 기준 시각이다(서비스의 시계. 없으면 지금). context는 서버가 존재를 확인한 화면 컨텍스트다(없으면 None).
    마지막 시도가 '근거 없는 대상 id' 때문에만 거절됐으면 PlanFailed 대신 clarify 계획을 돌려준다(어느 건인지 되묻는다).
    """
    moment = now if now is not None else datetime.now(UTC)
    prompt = load_prompt(PLAN_PROMPT)
    config = call_config("plan", prompt, callbacks)
    errors: list[str] = []
    only_ungrounded = False
    for attempt in range(settings.call.plan_retries + 1):
        messages = plan_messages(prompt, body, registry, settings, errors, moment, context)
        only_ungrounded = False
        try:
            plan = structured(llm, ChatPlan).invoke(messages, config)
            errors = plan_errors(plan, registry, settings.call.max_skills_per_question)
            if not errors and plan.calls:
                errors = grounding_errors(plan, registry, body, context)
                only_ungrounded = bool(errors)
        except (ValidationError, OutputParserException):
            plan, errors = None, ["구조화 출력이 ChatPlan 스키마와 맞지 않습니다"]
        if plan is not None and not errors:
            return unique_calls(plan, registry) if plan.calls else plan
        log.info("챗봇 계획 검증 실패(시도 %d): 오류 %d개", attempt + 1, len(errors))
    if only_ungrounded:
        log.info("챗봇 계획이 근거 없는 대상 id로만 거절돼 되묻는다")
        return clarify_plan()
    raise PlanFailed(errors)
