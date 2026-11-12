"""데모 백엔드(REGISTRY_BACKEND=gold)용 결정적 가짜 챗봇 LLM (PRD-chatbot 9절). 키·네트워크 없이 챗봇이 돈다.

- ChatPlan: 질문의 키워드 → 스킬 매핑. 매핑 표는 코드가 아니라 data/chat/demo_plan.yaml 한 파일이다(규칙은 데이터에서 읽는다).
  날짜 말(어제·지난주 …)은 choices 표로 period 값에 옮기고, 날짜 계산은 하지 않는다(스킬이 period.py로 한다).
  choices의 값은 문자열 또는 문자열 목록이다(검토 대기 묶음 groups 같은 목록 인자). 질문에서 같은 모양의 값을 여럿 뽑아 목록 인자로
  쓰려면 require_list를 쓴다(부품 비교의 품번들: 정규식으로 찾은 값이 min개 이상 max개 이하여야 규칙이 맞는다).
  화면 컨텍스트(KAN-130)는 프롬프트의 <context> 블록(서버가 확인한 대상)이다. 규칙의 context가 인자 이름 → 화면 종류를 정해 두면,
  질문에 번호가 직접 적히지 않았을 때(require가 못 잡았을 때) 그 화면의 id를 인자로 쓴다(최근 대화보다 먼저). <context>가 비어 있고
  번호도 없으면 규칙이 맞지 않아 되묻는다(실제 모델의 지시어 규칙과 같다).
- ChatTalkDraft: 인사·잡담이면 정해 둔 인사, 범위 밖이면 정해 둔 정중한 거절 문장(둘 다 data/chat/demo_plan.yaml).
  문장 속 에이전트 이름은 자리표시자 `{agent_name}`(이름)·`{agent_name_copula}`(이름+예요/이에요)·`{agent_name_topic}`(이름+은/는)으로 두고 설정의 agent_name으로 채운다.
- ChatAnswerDraft: 프롬프트의 facts를 `• 라벨: 값` 줄로 옮기고(preview의 max_facts개까지, 나머지는 `• 외 N개 항목`), 표는 첫 열 값을
  max_rows개까지 `• 이름: 값들 외 N건` 줄로 보여 준다. 첫 줄은 결론 한 문장, 글머리 앞뒤는 빈 줄 하나(코드 문장과 같은 뼈대 compose).
  표를 가리키지 않고, 이동 버튼(links)이 있을 때만 버튼을 안내한다. 첫 줄은 프롬프트의 headline(스킬이 서버 값으로 만든 문장)이 있으면 그것이다.
  값은 facts·tables에 있는 것과 코드가 계산해 프롬프트에 실어 준 파생 값(extra_*)뿐이라 값 대조(verify.py)를 통과한다.
- 같은 입력이면 같은 출력이다(시계·난수 없음). 실제 LLM의 판단이 아니라 화면·흐름 확인용이다.
- 프롬프트 변수 블록은 JSON 배열이라(llm.json_array) 구획 태그 사이를 JSON으로 읽는다. 카탈로그에 없는 스킬은 고르지 않는다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ConfigDict, Field

from registry.chat.answering import (
    EMPTY_TABLE_NOTE, FOUND_EMPTY_HEADLINE, FOUND_HEADLINE, LINK_SENTENCE, ChatAnswerDraft, ChatTalkDraft, compose, display,
)
from registry.chat.korean import with_copula, with_topic
from registry.chat.planning import ChatPlan, SkillCall
from registry.chat.settings import load_chat_settings
from registry.config import PROJECT_ROOT

DEMO_PLAN_PATH = PROJECT_ROOT / "data" / "chat" / "demo_plan.yaml"
TAG_BLOCK = r"<{tag}>\s*(.*?)\s*</{tag}>"
# demo_plan.yaml 답 문장의 이름 자리표시자(이름 / 이름+예요·이에요 / 이름+은·는)
AGENT_NAME_TOKEN, AGENT_NAME_COPULA_TOKEN, AGENT_NAME_TOPIC_TOKEN = "{agent_name}", "{agent_name_copula}", "{agent_name_topic}"


class DemoListSpec(BaseModel):
    """목록 인자 하나를 질문에서 뽑는 방법: pattern이 찾은 값(중복은 한 번)이 min개 이상(max가 있으면 max개 이하)이어야 규칙이 맞는다."""

    model_config = ConfigDict(extra="forbid")

    pattern: str
    min: int = Field(ge=1)
    max: int | None = Field(default=None, ge=1)


class DemoRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: str
    keywords: list[str] = Field(default_factory=list)
    args: dict[str, Any] = Field(default_factory=dict)
    require: dict[str, str] = Field(default_factory=dict)
    optional: dict[str, str] = Field(default_factory=dict)
    history: dict[str, str] = Field(default_factory=dict)  # 인자 이름 → 앞 대화 references의 kind
    context: dict[str, str | list[str]] = Field(default_factory=dict)  # 인자 이름 → 화면 종류(들). 질문에 값이 없으면 <context>의 그 화면 id를 쓴다(KAN-130)
    choices: dict[str, dict[str, str | list[str]]] = Field(default_factory=dict)  # 인자 이름 → {질문 속 말: 인자 값(문자열 또는 목록)}. 데이터 순서에서 처음 들어 있는 말의 값을 쓴다
    require_list: dict[str, DemoListSpec] = Field(default_factory=dict)  # 목록 인자 이름 → 질문에서 값을 여럿 뽑는 방법. 못 채우면 규칙이 맞지 않는다
    require_any: list[str] = Field(default_factory=list)  # 이 인자 중 하나는 값이 정해져야 규칙이 맞는다(날짜 말이 있는 질문에만 맞게 한다)
    navigation_only: bool = False  # true면 이동 요청(navigation_keywords)이 있는 질문에만 맞는다
    explicit_open: bool = False  # true면 화면을 열어 달라는 명시 표현(open_keywords: 열어줘·이동해줘)이 있는 질문에만 맞는다. "보여줘"는 조회 스킬로 간다(KAN-130)


class DemoPlanFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unsupported_keywords: list[str]
    identity_keywords: list[str] = Field(default_factory=list)  # 이름·정체를 묻는 말. 조회 규칙("뭐야" 등)보다 먼저 인사로 간다
    chitchat_keywords: list[str]
    chitchat_reply: str
    unsupported_reply: str
    navigation_keywords: list[str]  # 하나라도 있으면 wants_navigation=true("보여줘"·"열어줘"·"이동해줘" …)
    open_keywords: list[str] = Field(default_factory=list)  # 화면을 열어 달라는 명시 표현. 비면 navigation_keywords와 같다
    context_keywords: list[str] = Field(default_factory=list)  # 지시어("이 버전"·"지금 보는"). 선택 인자(require가 아닌 인자)는 이 말이 있을 때만 화면 컨텍스트로 채운다
    rules: list[DemoRule]


@cache
def load_demo_plan(path: Path = DEMO_PLAN_PATH) -> DemoPlanFile:
    return DemoPlanFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def block_items(text: str, tag: str) -> list[Any]:
    """프롬프트의 <tag>…</tag> 사이 JSON 배열. 없으면 빈 목록."""
    match = re.search(TAG_BLOCK.format(tag=tag), text, re.S)
    return json.loads(match.group(1)) if match else []


def user_text(messages: Any) -> str:
    """format_messages가 만든 메시지 목록에서 사용자 메시지 본문(없으면 전체 문자열)."""
    if isinstance(messages, Sequence) and not isinstance(messages, str):
        return str(messages[-1].content)
    return str(messages)


def captured(pattern: str, question: str) -> str | None:
    match = re.search(pattern, question)
    return None if match is None else match.group(match.lastindex or 0)


def captured_all(pattern: str, question: str) -> list[str]:
    """정규식이 질문에서 찾은 값 전부(나온 순서, 중복은 한 번). 그룹이 있으면 마지막 그룹, 없으면 전체가 값이다."""
    found = [m.group(m.lastindex or 0) for m in re.finditer(pattern, question)]
    return list(dict.fromkeys(found))


def history_reference(history: Sequence[dict[str, Any]], kind: str) -> str | None:
    """가장 최근 대화의 references 중 kind가 같은 마지막 값."""
    for turn in reversed(history):
        for ref in reversed(turn.get("references", [])):
            if ref.get("kind") == kind:
                return str(ref["value"])
    return None


def context_id(context: Sequence[dict[str, Any]], screens: str | list[str] | None) -> str | None:
    """<context> 블록(서버가 확인한 화면 대상)에서 screens에 드는 화면의 id. 없으면 None."""
    wanted = [screens] if isinstance(screens, str) else list(screens or [])
    return next((str(item["id"]) for item in context if item.get("screen") in wanted and item.get("id")), None)


def rule_args(rule: DemoRule, question: str, history: Sequence[dict[str, Any]],
              context: Sequence[dict[str, Any]] = (), deictic: bool = False) -> dict[str, Any] | None:
    """규칙이 맞으면 스킬 인자, 아니면 None. require 값은 질문 → 화면 컨텍스트 → 최근 대화 순으로 채운다.
    require가 아닌 인자(예: 버전)는 질문에 지시어가 있을 때(deictic)만 화면 컨텍스트로 채운다."""
    if rule.keywords and not any(k in question for k in rule.keywords):
        return None
    args = dict(rule.args)
    for name, pattern in rule.require.items():
        value = (captured(pattern, question) or context_id(context, rule.context.get(name))
                 or history_reference(history, rule.history.get(name, "")))
        if value is None:
            return None
        args[name] = value
    for name, spec in rule.require_list.items():
        values = captured_all(spec.pattern, question)
        if len(values) < spec.min or (spec.max is not None and len(values) > spec.max):
            return None
        args[name] = values
    for name, pattern in rule.optional.items():
        value = captured(pattern, question)
        if value is not None:
            args[name] = value
    for name, screens in rule.context.items():
        if deictic and name not in rule.require and name not in args and (value := context_id(context, screens)) is not None:
            args[name] = value
    for name, words in rule.choices.items():
        value = next((chosen for word, chosen in words.items() if word in question), None)
        if value is not None:
            args[name] = value
    if rule.require_any and not any(name in args for name in rule.require_any):
        return None
    return args


def plan_for(question: str, history: Sequence[dict[str, Any]], catalog_ids: set[str], plan: DemoPlanFile,
             context: Sequence[dict[str, Any]] = ()) -> ChatPlan:
    wants = any(k in question for k in plan.navigation_keywords)
    opens = any(k in question for k in (plan.open_keywords or plan.navigation_keywords))
    deictic = any(k in question for k in plan.context_keywords)
    if any(k in question for k in plan.unsupported_keywords):
        return ChatPlan(intent="unsupported", calls=[], wants_navigation=False)
    if any(k in question for k in plan.identity_keywords):
        return ChatPlan(intent="chitchat", calls=[], wants_navigation=False)
    for rule in plan.rules:
        applies = rule.skill_id in catalog_ids and (wants or not rule.navigation_only) and (opens or not rule.explicit_open)
        args = rule_args(rule, question, history, context, deictic) if applies else None
        if args is not None:
            call = SkillCall(skill_id=rule.skill_id, args_json=json.dumps(args, ensure_ascii=False), from_call=None, into_arg=None)
            return ChatPlan(intent="skills", calls=[call], wants_navigation=wants)
    if any(k in question for k in plan.chitchat_keywords):
        return ChatPlan(intent="chitchat", calls=[], wants_navigation=False)
    return ChatPlan(intent="clarify", calls=[], wants_navigation=False)


def table_bullet(table: dict[str, Any], max_rows: int) -> str:
    """`이름: 첫 열 값들 외 N건`. 나머지 수는 프롬프트가 싣고 온 extra_rows(코드가 계산한 값)다."""
    columns = table.get("columns") or []
    rows = table.get("rows") or []
    if not columns or not rows:
        return f"{table['title']}: {EMPTY_TABLE_NOTE}"
    shown = ", ".join(display(row[columns[0]]) for row in rows[:max_rows])
    extra = int(table.get("extra_rows", 0))
    return f"{table['title']}: {shown}" + (f" 외 {extra}건" if extra else "")


def fill_agent_name(reply: str, agent_name: str) -> str:
    """답 문장의 이름 자리표시자를 채운다(이름 뒤 조사는 받침에 맞춘다)."""
    filled = reply.replace(AGENT_NAME_COPULA_TOKEN, with_copula(agent_name)).replace(AGENT_NAME_TOPIC_TOKEN, with_topic(agent_name))
    return filled.replace(AGENT_NAME_TOKEN, agent_name)


def draft_for(text: str) -> ChatAnswerDraft:
    """facts를 `• 라벨: 값` 줄로, 표는 첫 열 값 미리 보기 줄로. 한도는 프롬프트의 preview 블록이 정한다(표를 가리키지 않는다).
    첫 줄은 프롬프트의 headline 블록(스킬이 서버 값으로 만든 문장)이 있으면 그것이다."""
    preview = (block_items(text, "preview") or [{"max_facts": 0, "extra_facts": 0, "max_rows": 0}])[0]
    facts = block_items(text, "facts")[:preview["max_facts"]]
    bullets = [f"{f['label']}: {display(f['value'])}" for f in facts]
    extra = int(preview["extra_facts"])
    if extra and bullets:
        bullets.append(f"외 {extra}개 항목")
    bullets.extend(table_bullet(table, preview["max_rows"]) for table in block_items(text, "tables"))
    headlines = block_items(text, "headline")
    head = str(headlines[0]["headline"]) if headlines else (FOUND_HEADLINE if bullets else FOUND_EMPTY_HEADLINE)
    closing = [LINK_SENTENCE] if block_items(text, "links") else []
    return ChatAnswerDraft(answer=compose([head], bullets, closing))


class DemoChatLLM:
    """LLM Protocol 구현(with_structured_output). ChatPlan·ChatAnswerDraft·ChatTalkDraft만 지원한다."""

    def __init__(self, plan: DemoPlanFile | None = None, agent_name: str | None = None) -> None:
        self.plan = plan or load_demo_plan()
        self.agent_name = agent_name if agent_name is not None else load_chat_settings(environ={}).agent_name  # 기본은 chat_settings.yaml의 이름

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        if schema is ChatPlan:
            return RunnableLambda(self._plan)
        if schema is ChatAnswerDraft:
            return RunnableLambda(self._answer)
        if schema is ChatTalkDraft:
            return RunnableLambda(self._talk)
        raise TypeError(f"DemoChatLLM은 {schema.__name__} 응답을 만들지 않는다")

    def _plan(self, messages: Any) -> ChatPlan:
        text = user_text(messages)
        questions = block_items(text, "question")
        catalog_ids = {item["skill_id"] for item in block_items(text, "catalog")}
        question = str(questions[0]["question"]) if questions else ""
        return plan_for(question, block_items(text, "history"), catalog_ids, self.plan, block_items(text, "context"))

    def _talk(self, messages: Any) -> ChatTalkDraft:
        kinds = block_items(user_text(messages), "kind")
        kind = kinds[0]["kind"] if kinds else "unsupported"
        reply = self.plan.chitchat_reply if kind == "chitchat" else self.plan.unsupported_reply
        return ChatTalkDraft(answer=fill_agent_name(reply, self.agent_name))

    def _answer(self, messages: Any) -> ChatAnswerDraft:
        return draft_for(user_text(messages))
