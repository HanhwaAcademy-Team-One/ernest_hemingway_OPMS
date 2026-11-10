"""챗봇 답(PRD-chatbot 6절 4단계).

- found일 때만 LLM이 문장을 쓴다. 입력은 facts·tables를 JSON 배열로(질문도 데이터). 출력은 ChatAnswerDraft{answer}.
- 값 대조(verify.py): 문장의 숫자·품번이 facts·tables의 값과 라벨, 질문에 없으면 LLM 문장을 버리고 코드 문장으로 대신한다.
  길이(answer_max_chars)가 넘거나 비었거나 LLM 호출이 실패해도 마찬가지다(조회는 성공했으니 오류가 아니다).
- 인사·잡담(chitchat)과 범위 밖(unsupported)은 LLM이 자연스러운 문장을 쓴다(chat_talk). 사실을 조회하지 않으므로 값 대조의 허용 문자열은
  질문과 안내 줄뿐이라 숫자·품번이 들어가면 버린다. 길이를 넘거나 비었거나 호출이 실패해도 코드 문장으로 대신한다.
- empty·ambiguous·error와 시간 초과는 LLM 없이 코드 문장이다(순수 함수). 0건 문장은 조건을 그대로 보여 주고 바꿔 볼 방법을
  안내하며, error는 "없음"이 아니라 "조회하지 못했습니다"를 쓴다. 코드 문장에는 system_policy 출처를 붙여 answer_source_ids에 넣는다.
- 승인 가능 여부·추천은 문장에 쓰지 않는다. 스킬이 투영한 facts에 있는 말만 전한다.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.callbacks import BaseCallbackHandler
from pydantic import BaseModel, ConfigDict

from registry.chat.llm import call_config, json_array
from registry.chat.settings import ChatSettings
from registry.chat.skills.base import make_source
from registry.chat.verify import verify_answer
from registry.contracts import ChatEnvironment, ChatFact, ChatScalar, ChatSource, ChatTable
from registry.llm.client import LLM, load_prompt, structured

log = logging.getLogger(__name__)

ANSWER_PROMPT = "chat_answer"
TALK_PROMPT = "chat_talk"
POLICY_KIND = "system_policy"
POLICY_LABEL = "시스템 안내"
# system_policy 출처의 reference(코드 문장의 종류)
REF_EMPTY, REF_UNSUPPORTED, REF_CLARIFY = "empty_result", "unsupported", "clarify"
REF_AMBIGUOUS, REF_ERROR, REF_FALLBACK = "ambiguous", "source_error", "answer_fallback"
REF_PLAN_FAILED, REF_TIMEOUT, REF_NAVIGATION = "plan_failed", "timeout", "navigation_ambiguous"
REF_CHITCHAT = "chitchat"

FALLBACK_FACTS_MAX = 10  # 코드 문장이 나열하는 사실의 수
GUIDE_LINE_MAX_CHARS = 80  # '지금 물어볼 수 있는 것' 한 줄의 최대 길이(스킬 설명의 첫 문장)
SENTENCE_END = re.compile(r"(?<=[.!?。])\s")

READ_ONLY_NOTE = "이 챗봇은 조회와 안내만 합니다. 등록·승인·수정 같은 작업은 화면에서 직접 해 주세요."
PARTIAL_NOTE = "일부 조회는 실패했습니다. 잠시 뒤 다시 시도해 주세요."
TIMEOUT_SENTENCE = "응답이 지연되고 있습니다. 잠시 뒤 다시 시도해 주세요."
PLAN_FAILED_SENTENCE = "질문을 처리하지 못했습니다. 질문을 조금 바꿔서 다시 물어보세요."


TalkKind = Literal["chitchat", "unsupported"]
GREETING_SENTENCE = "안녕하세요. 부품 등록 시스템의 조회 도우미입니다. 궁금한 부품이나 검토 건이 있으면 편하게 물어보세요."


class ChatAnswerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str


class ChatTalkDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str


@dataclass(frozen=True)
class CodeAnswer:
    """코드가 만든 문장. reference는 붙일 system_policy 출처의 reference다."""

    text: str
    reference: str


@dataclass(frozen=True)
class Answer:
    """답 문장과 출처. policy_reference가 있으면 코드 문장이라 그 system_policy 출처를 sources에 넣어야 한다."""

    text: str
    source_ids: list[str]
    policy_reference: str | None = None


def policy_id(reference: str) -> str:
    return f"{POLICY_KIND}:{reference}"


def policy_source(reference: str, environment: ChatEnvironment) -> ChatSource:
    """코드가 정한 문장의 출처(조회 없이 만든 문장이라 observed_at이 없다)."""
    return make_source(POLICY_KIND, reference, POLICY_LABEL, environment, "server_authoritative")


# ---------------------------------------------------------------------------- 값 표시와 대조 입력

def display(value: ChatScalar) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "예" if value else "아니오"
    return str(value)


def allowed_values(question: str, facts: Sequence[ChatFact], tables: Sequence[ChatTable]) -> list[str]:
    """값 대조가 허용하는 문자열: facts·tables의 값과 라벨, 질문."""
    allowed = [question]
    for fact in facts:
        allowed.extend((fact.label, display(fact.value.value)))
    for table in tables:
        allowed.append(table.title)
        allowed.extend(table.columns)
        allowed.extend(display(cell.value) for row in table.rows for cell in row.values())
    return allowed


def data_source_ids(facts: Sequence[ChatFact], tables: Sequence[ChatTable]) -> list[str]:
    """facts·tables에 쓰인 출처 id(처음 나온 순서, 중복 없음). 답의 출처는 LLM이 아니라 이 합집합을 코드가 붙인다."""
    ids = [i for f in facts for i in f.value.source_ids]
    ids.extend(i for t in tables for row in t.rows for cell in row.values() for i in cell.source_ids)
    return list(dict.fromkeys(ids))


def fact_items(facts: Sequence[ChatFact]) -> list[dict[str, Any]]:
    return [{"label": f.label, "value": f.value.value} for f in facts]


def table_items(tables: Sequence[ChatTable]) -> list[dict[str, Any]]:
    return [{"title": t.title, "columns": t.columns, "truncated": t.truncated,
             "rows": [{col: cell.value for col, cell in row.items()} for row in t.rows]} for t in tables]


# ---------------------------------------------------------------------------- found: LLM 문장 + 대조

def draft_answer(llm: LLM, settings: ChatSettings, question: str, facts: Sequence[ChatFact],
                 tables: Sequence[ChatTable], callbacks: Sequence[BaseCallbackHandler] = ()) -> str:
    """LLM에게 문장을 쓰게 한다. 입력은 JSON 배열이다. 호출 실패는 그대로 올린다."""
    prompt = load_prompt(ANSWER_PROMPT)
    messages = prompt.chat().format_messages(
        max_chars=settings.call.answer_max_chars,
        question_json=json_array([{"question": question}]),
        facts_json=json_array(fact_items(facts)),
        tables_json=json_array(table_items(tables)))
    draft: ChatAnswerDraft = structured(llm, ChatAnswerDraft).invoke(messages, call_config("answer", prompt, callbacks))
    return draft.answer.strip()


def answer_found(llm: LLM, settings: ChatSettings, question: str, facts: Sequence[ChatFact],
                 tables: Sequence[ChatTable], callbacks: Sequence[BaseCallbackHandler] = ()) -> Answer:
    """found 답. LLM 문장이 대조·길이 검사를 통과하면 그대로, 아니면 코드 문장이다."""
    data_ids = data_source_ids(facts, tables)
    if facts or tables:
        text = checked_draft(llm, settings, question, facts, tables, callbacks)
        if text is not None:
            return Answer(text, data_ids)
    code = found_answer(facts, tables)
    return Answer(code.text, [*data_ids, policy_id(code.reference)], code.reference)


def checked_draft(llm: LLM, settings: ChatSettings, question: str, facts: Sequence[ChatFact],
                  tables: Sequence[ChatTable], callbacks: Sequence[BaseCallbackHandler]) -> str | None:
    """대조와 길이를 통과한 LLM 문장. 통과하지 못하면(호출 실패 포함) None. 로그에는 이유만 남기고 문장은 남기지 않는다."""
    try:
        text = draft_answer(llm, settings, question, facts, tables, callbacks)
    except Exception as exc:
        log.warning("챗봇 답 호출 실패, 코드 문장으로 대신한다: %s", type(exc).__name__)
        return None
    if not text or len(text) > settings.call.answer_max_chars:
        log.info("챗봇 답 문장이 비었거나 길이 상한을 넘어 코드 문장으로 대신한다")
        return None
    violations = verify_answer(text, allowed_values(question, facts, tables))
    if violations:
        log.info("챗봇 답 문장에 근거 없는 값 %d개가 있어 코드 문장으로 대신한다", len(violations))
        return None
    return text


# ---------------------------------------------------------------------------- 인사·잡담·범위 밖: LLM 문장 + 대조

def draft_talk(llm: LLM, settings: ChatSettings, kind: TalkKind, question: str, lines: Sequence[str],
               callbacks: Sequence[BaseCallbackHandler] = ()) -> str:
    """LLM에게 인사·잡담·범위 밖 답을 쓰게 한다. 입력은 JSON 배열이다. 호출 실패는 그대로 올린다."""
    prompt = load_prompt(TALK_PROMPT)
    messages = prompt.chat().format_messages(
        max_chars=settings.call.answer_max_chars,
        kind_json=json_array([{"kind": kind}]),
        question_json=json_array([{"question": question}]),
        capabilities_json=json_array(lines))
    draft: ChatTalkDraft = structured(llm, ChatTalkDraft).invoke(messages, call_config("talk", prompt, callbacks))
    return draft.answer.strip()


def talk_answer(llm: LLM, settings: ChatSettings, kind: TalkKind, question: str, lines: Sequence[str],
                callbacks: Sequence[BaseCallbackHandler] = ()) -> Answer:
    """인사·잡담(chitchat)·범위 밖(unsupported) 답. LLM 문장이 길이·값 대조를 통과하면 그대로, 아니면 코드 문장이다.

    조회한 사실이 없으므로 허용하는 숫자·품번은 질문과 안내 줄에 있는 것뿐이다(지어낸 값은 버린다).
    """
    reference = REF_CHITCHAT if kind == "chitchat" else REF_UNSUPPORTED
    text = checked_talk(llm, settings, kind, question, lines, callbacks)
    if text is not None:
        return Answer(text, [policy_id(reference)], reference)
    code = greeting_answer(lines) if kind == "chitchat" else unsupported_answer(lines)
    return Answer(code.text, [policy_id(code.reference)], code.reference)


def checked_talk(llm: LLM, settings: ChatSettings, kind: TalkKind, question: str, lines: Sequence[str],
                 callbacks: Sequence[BaseCallbackHandler]) -> str | None:
    """길이와 값 대조를 통과한 LLM 문장. 통과하지 못하면(호출 실패 포함) None. 로그에는 이유만 남기고 문장은 남기지 않는다."""
    try:
        text = draft_talk(llm, settings, kind, question, lines, callbacks)
    except Exception as exc:
        log.warning("챗봇 대화 답 호출 실패, 코드 문장으로 대신한다: %s", type(exc).__name__)
        return None
    if not text or len(text) > settings.call.answer_max_chars:
        log.info("챗봇 대화 답이 비었거나 길이 상한을 넘어 코드 문장으로 대신한다")
        return None
    if verify_answer(text, [question, *lines]):
        log.info("챗봇 대화 답에 근거 없는 값이 있어 코드 문장으로 대신한다")
        return None
    return text


# ---------------------------------------------------------------------------- 코드 문장(순수 함수)

def found_answer(facts: Sequence[ChatFact], tables: Sequence[ChatTable]) -> CodeAnswer:
    """LLM 문장을 쓰지 못할 때의 found 문장: 사실을 나열하고 표는 제목과 행 수만 말한다."""
    parts = [f"{f.label}: {display(f.value.value)}" for f in facts[:FALLBACK_FACTS_MAX]]
    sentence = "조회 결과입니다." + (f" {', '.join(parts)}." if parts else "")
    for table in tables:
        more = " 일부만 보여 줍니다." if table.truncated else ""
        sentence += f" 표 '{table.title}'에 {len(table.rows)}행이 있습니다.{more}"
    return CodeAnswer(sentence, REF_FALLBACK)


def unique_reasons(reasons: Iterable[str | None]) -> list[str]:
    return list(dict.fromkeys(r.strip() for r in reasons if r and r.strip()))


def empty_answer(reasons: Iterable[str | None], partial: bool = False) -> CodeAnswer:
    """0건: 조건을 그대로 보여 주고 바꿔 볼 방법을 안내한다. 조회가 일부 실패했으면 그 사실도 말한다."""
    echo = unique_reasons(reasons)
    sentence = "조건에 맞는 결과가 없습니다."
    if echo:
        sentence += f" {' '.join(echo)}"
    sentence += " 조건을 바꾸거나 검색어를 줄여 다시 물어보세요."
    return CodeAnswer(sentence + (f" {PARTIAL_NOTE}" if partial else ""), REF_EMPTY)


def ambiguous_answer(reasons: Iterable[str | None], partial: bool = False) -> CodeAnswer:
    """후보가 여럿이다: 아래 후보 중 어느 것인지 되묻는다."""
    echo = unique_reasons(reasons) or ["질문에 맞는 대상이 여럿입니다."]
    sentence = f"{' '.join(echo)} 아래 후보 중 어느 것인지 알려 주세요."
    return CodeAnswer(sentence + (f" {PARTIAL_NOTE}" if partial else ""), REF_AMBIGUOUS)


def navigation_ambiguous_answer(link_labels: Sequence[str]) -> CodeAnswer:
    """이동 요청인데 대상 화면이 여럿이다."""
    labels = ", ".join(link_labels[:FALLBACK_FACTS_MAX])
    return CodeAnswer(f"이동할 수 있는 화면이 여럿입니다({labels}). 어느 화면으로 갈지 알려 주세요.", REF_NAVIGATION)


def error_answer(reasons: Iterable[str | None]) -> CodeAnswer:
    """저장소 장애 등: '없음'이 아니라 '조회하지 못했습니다'."""
    why = unique_reasons(reasons)
    sentence = "조회하지 못했습니다." + (f" {' '.join(why)}" if why else "") + " 잠시 뒤 다시 시도해 주세요."
    return CodeAnswer(sentence, REF_ERROR)


def plan_failed_answer() -> CodeAnswer:
    return CodeAnswer(PLAN_FAILED_SENTENCE, REF_PLAN_FAILED)


def timeout_answer() -> CodeAnswer:
    return CodeAnswer(TIMEOUT_SENTENCE, REF_TIMEOUT)


def capability_lines(descriptions: Iterable[str]) -> list[str]:
    """등록된 스킬 설명의 첫 문장(길면 줄임). '지금 물어볼 수 있는 것' 안내 줄이다."""
    lines = []
    for description in descriptions:
        first = SENTENCE_END.split(description.strip(), maxsplit=1)[0]
        lines.append(first if len(first) <= GUIDE_LINE_MAX_CHARS else first[:GUIDE_LINE_MAX_CHARS - 1] + "…")
    return lines


def guide_block(lines: Sequence[str]) -> str:
    return "\n지금 물어볼 수 있는 것:\n" + "\n".join(f"- {line}" for line in lines) if lines else ""


def greeting_answer(lines: Sequence[str]) -> CodeAnswer:
    """인사·잡담 답을 LLM이 쓰지 못할 때의 코드 문장."""
    return CodeAnswer(GREETING_SENTENCE + guide_block(lines), REF_CHITCHAT)


def unsupported_answer(lines: Sequence[str]) -> CodeAnswer:
    """범위 밖: 조회·안내만 한다는 것과 등록된 스킬로 지금 물어볼 수 있는 것을 알린다."""
    return CodeAnswer(f"그 질문은 도와드릴 수 없습니다. {READ_ONLY_NOTE}{guide_block(lines)}", REF_UNSUPPORTED)


def clarify_answer(lines: Sequence[str]) -> CodeAnswer:
    """질문이 모호해 스킬을 정할 수 없다: 대상을 넣어 다시 묻게 한다."""
    return CodeAnswer("무엇을 알고 싶은지 정하기 어렵습니다. 대상(품번, 검토 건, 문서, 클래스 등)을 넣어 조금 더 구체적으로 물어봐 주세요."
                      + guide_block(lines), REF_CLARIFY)
