"""챗봇 답(PRD-chatbot 6절 4단계).

- found일 때만 LLM이 문장을 쓴다. 입력은 facts·tables를 JSON 배열로(질문도 데이터). 출력은 ChatAnswerDraft{answer}.
- 값 대조(verify.py): 문장의 숫자·품번이 facts·tables의 값과 라벨, 질문에 없으면 LLM 문장을 버리고 코드 문장으로 대신한다.
  길이(answer_max_chars)가 넘거나 비었거나 LLM 호출이 실패해도 마찬가지다(조회는 성공했으니 오류가 아니다).
- 인사·잡담(chitchat)과 범위 밖(unsupported)은 LLM이 자연스러운 문장을 쓴다(chat_talk). 사실을 조회하지 않으므로 값 대조의 허용 문자열은
  질문과 안내 줄뿐이라 숫자·품번이 들어가면 버린다. 길이를 넘거나 비었거나 호출이 실패해도 코드 문장으로 대신한다.
- empty·ambiguous·error와 시간 초과는 LLM 없이 코드 문장이다(순수 함수). 0건 문장은 조건을 그대로 보여 주고 바꿔 볼 방법을
  안내하며, error는 "없음"이 아니라 "조회하지 못했어요"를 쓴다. 코드 문장에는 system_policy 출처를 붙여 answer_source_ids에 넣는다.
- found 코드 문장의 첫 줄은 스킬이 서버 값으로 만든 해요체 한 줄(SkillResult.headline)이다(없으면 일반 문구). headline은 LLM 프롬프트에도 실려
  첫 줄 결론으로 쓰게 하고, 값 대조의 허용 집합에도 들어간다. 인사·자기소개의 이름은 chat_settings.yaml의 agent_name이다.
- 승인 가능 여부·추천은 문장에 쓰지 않는다. 스킬이 투영한 facts에 있는 말만 전한다.
- 답 문장은 그 자체로 읽히는 친절한 해요체 대화체다(11/10 사용자 요구). 웹은 표와 사실 목록을 그리지 않으므로 표를 가리키는 문구("아래 표")를
  쓰지 않는다. 형식은 한눈에 보이게: 첫 줄 한 문장 결론 → 빈 줄 → 핵심 값을 한 줄씩 `• ` 글머리(settings.call.answer_preview_facts개까지)
  → 표가 있으면 `• 이름: 첫 열 값들 외 N건`(answer_preview_rows개까지) → 빈 줄 → 이동 버튼 안내 한 줄(links가 있을 때만).
  허용 서식은 줄바꿈과 `• `뿐이고, LLM 문장은 tidy_answer가 마크다운을 걷어 낸 뒤 값 대조·길이 검사를 한다.
- 상세 양식(KAN-130 S9): 결과에 detail(코드가 만든 섹션 블록)이 있으면 LLM 없이 `headline + 빈 줄 + 블록들(call.answer_detail_max_chars까지,
  넘으면 뒤쪽 블록을 통째로 빼고 안내 한 줄) + (링크가 있으면) 버튼 안내 한 줄`을 코드가 조립한다(form_answer). 문법은 form.py,
  여러 스킬을 합칠 때의 규칙은 service.merge_results다. 허용 서식은 줄바꿈·`• `·`■ `(섹션 제목)다.
- "외 N건"의 N처럼 코드가 계산한 파생 값(행 수·남은 수)은 값 대조의 허용 집합에 명시적으로 더한다(derived_values).
  LLM 문장 속 임의 숫자를 허용하지 않는다.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.callbacks import BaseCallbackHandler
from pydantic import BaseModel, ConfigDict

from registry.chat.form import compose_form, fit_blocks
from registry.chat.korean import with_copula, with_topic
from registry.chat.llm import call_config, json_array
from registry.chat.settings import ChatCallSettings, ChatSettings
from registry.chat.skills.base import make_source
from registry.chat.tidy import BULLET, tidy_answer
from registry.chat.verify import verify_answer
from registry.contracts import ChatEnvironment, ChatFact, ChatLink, ChatScalar, ChatSource, ChatTable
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
REF_FORM = "answer_form"  # 코드가 조립한 상세 양식 답(머리말·섹션 사이 빈 줄·안내 줄이 코드 문장이다)

PARAGRAPH_BREAK = "\n\n"  # 문단 사이의 빈 줄 하나
SUGGESTION_HEAD = "이렇게 물어보세요: "  # 예시 질문 한 줄의 머리말
SUGGESTION_BREAK = "\n"  #본문과 예시 줄 사이의 줄바꿈
SUGGESTION_SEPARATOR = " · "
SUGGESTION_QUOTES = ("‘", "’")

UNSUPPORTED_HEADLINE = "그건 도와드리기 어려워요."
READ_ONLY_NOTE = "{agent} 조회와 안내만 할 수 있어요. 등록·승인 같은 작업은 화면에서 직접 해 주세요."  # {agent}에 이름+은/는이 들어간다
PARTIAL_NOTE = "일부 조회는 실패했어요. 잠시 후 다시 시도해 주세요."
TIMEOUT_SENTENCE = "응답이 늦어지고 있어요.\n잠시 후 다시 시도해 주세요."
PLAN_FAILED_SENTENCE = "질문을 처리하지 못했어요.\n질문을 조금 바꿔서 다시 물어봐 주세요."
LINK_SENTENCE = "자세한 내용은 아래 버튼으로 볼 수 있어요."  # links가 있을 때만 쓴다(웹은 표를 그리지 않는다)
FOUND_HEADLINE = "조회 결과를 알려 드려요."  # LLM 없이 만드는 found 문장의 첫 줄(결론)
FOUND_EMPTY_HEADLINE = "조회 결과가 있어요."
EMPTY_HEADLINE = "조건에 맞는 결과가 없어요."
EMPTY_CLOSING = "조건을 바꿔서 다시 물어봐 주세요."
AMBIGUOUS_HEADLINE = "질문에 맞는 대상이 여럿이에요."
AMBIGUOUS_CLOSING = "어느 것인지 알려 주세요."
NAVIGATION_AMBIGUOUS_HEADLINE = "이동할 수 있는 화면이 여럿이에요."
NAVIGATION_AMBIGUOUS_CLOSING = "어느 화면으로 갈지 알려 주세요."
ERROR_HEADLINE = "조회하지 못했어요."
ERROR_CLOSING = "잠시 후 다시 시도해 주세요."
EMPTY_TABLE_NOTE = "해당 항목이 없어요"
BUTTON_POINTER = re.compile(r"아래\s*(?:버튼|링크)")
# LLM 문장이 웹에 없는 표·목록을 가리키는 문구(걸리면 문장을 버리고 코드 문장으로 대신한다)
TABLE_POINTER = re.compile(r"아래\s*(?:표|목록|후보)|표\s*[\'\"‘“(]|표(?:를|에서|에는|에)\s|\d+\s*행(?:이|을|입)")


TalkKind = Literal["chitchat", "unsupported"]
GREETING_INTRO = "안녕하세요! {agent}"  # 인사 첫 줄(이름 뒤에 조사를 붙인 말이 들어간다)
GREETING_ROLE = "부품 등록 시스템의 조회와 안내를 도와드려요."
CLARIFY_SENTENCE = "무엇을 알고 싶은지 정하기 어려워요.\n대상(품번·검토 건·문서·클래스)을 넣어 다시 물어봐 주세요."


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


def allowed_values(question: str, facts: Sequence[ChatFact], tables: Sequence[ChatTable], headline: str | None = None) -> list[str]:
    """값 대조가 허용하는 문자열: facts·tables의 값과 라벨, 질문, 스킬이 서버 값으로 만든 헤드라인."""
    allowed = [question]
    if headline:
        allowed.append(headline)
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


def extra_count(total: int, shown: int) -> int:
    """미리 보여 주는 개수를 넘는 나머지 수('외 N건'의 N)."""
    return max(total - shown, 0)


def derived_values(call: ChatCallSettings, facts: Sequence[ChatFact], tables: Sequence[ChatTable]) -> list[str]:
    """코드가 계산한 파생 값(표 행 수, 미리 보기 밖 행·사실 수). 값 대조가 '외 N건'의 N을 허용하도록 명시적으로 더한다."""
    values = [str(extra_count(len(facts), call.answer_preview_facts))]
    for table in tables:
        values.append(str(len(table.rows)))
        values.append(str(extra_count(len(table.rows), call.answer_preview_rows)))
    return values


def fact_items(facts: Sequence[ChatFact]) -> list[dict[str, Any]]:
    return [{"label": f.label, "value": f.value.value} for f in facts]


def table_items(tables: Sequence[ChatTable], preview_rows: int | None = None) -> list[dict[str, Any]]:
    """프롬프트용 표. preview_rows를 주면 행 수(row_count)와 미리 보기 밖 행 수(extra_rows)를 코드가 계산해 붙인다."""
    items = []
    for t in tables:
        item: dict[str, Any] = {"title": t.title, "columns": t.columns, "truncated": t.truncated,
                                "rows": [{col: cell.value for col, cell in row.items()} for row in t.rows]}
        if preview_rows is not None:
            item["row_count"] = len(t.rows)
            item["extra_rows"] = extra_count(len(t.rows), preview_rows)
        items.append(item)
    return items


def preview_items(call: ChatCallSettings, facts: Sequence[ChatFact]) -> list[dict[str, int]]:
    """프롬프트용 미리 보기 한도: 말할 사실 수, 사실 중 한도 밖 개수, 표에서 보여 줄 행 수(모두 코드가 정한 값)."""
    return [{"max_facts": call.answer_preview_facts, "extra_facts": extra_count(len(facts), call.answer_preview_facts),
             "max_rows": call.answer_preview_rows}]


def link_items(links: Sequence[ChatLink]) -> list[dict[str, str]]:
    return [{"label": link.label} for link in links]


# ---------------------------------------------------------------------------- found: LLM 문장 + 대조

def headline_items(headline: str | None) -> list[dict[str, str]]:
    """프롬프트용 첫 줄 결론(스킬이 서버 값으로 만든 문장). 없으면 빈 목록."""
    return [] if not headline else [{"headline": headline}]


def draft_answer(llm: LLM, settings: ChatSettings, question: str, facts: Sequence[ChatFact],
                 tables: Sequence[ChatTable], links: Sequence[ChatLink] = (),
                 callbacks: Sequence[BaseCallbackHandler] = (), headline: str | None = None) -> str:
    """LLM에게 문장을 쓰게 한다. 입력은 JSON 배열이다. 문장은 tidy_answer로 정리해 돌려준다. 호출 실패는 그대로 올린다."""
    prompt = load_prompt(ANSWER_PROMPT)
    call = settings.call
    messages = prompt.chat().format_messages(
        agent_name=settings.agent_name,
        max_chars=call.answer_max_chars,
        question_json=json_array([{"question": question}]),
        headline_json=json_array(headline_items(headline)),
        facts_json=json_array(fact_items(facts)),
        tables_json=json_array(table_items(tables, call.answer_preview_rows)),
        preview_json=json_array(preview_items(call, facts)),
        links_json=json_array(link_items(links)))
    draft: ChatAnswerDraft = structured(llm, ChatAnswerDraft).invoke(messages, call_config("answer", prompt, callbacks))
    return tidy_answer(draft.answer)


def answer_found(llm: LLM, settings: ChatSettings, question: str, facts: Sequence[ChatFact],
                 tables: Sequence[ChatTable], links: Sequence[ChatLink] = (),
                 callbacks: Sequence[BaseCallbackHandler] = (), headline: str | None = None) -> Answer:
    """found 답. LLM 문장이 대조·길이 검사를 통과하면 그대로, 아니면 코드 문장이다. 버튼 안내는 links가 있을 때만 있다.

    headline은 스킬이 서버 값으로 만든 첫 줄이다(코드 문장의 첫 줄, LLM에게는 첫 줄 결론으로 주는 문장).
    """
    data_ids = data_source_ids(facts, tables)
    if facts or tables:
        text = checked_draft(llm, settings, question, facts, tables, links, callbacks, headline)
        if text is not None:
            return Answer(with_link_sentence(text, links), data_ids)
    code = found_answer(facts, tables, settings.call, links, headline)
    return Answer(code.text, [*data_ids, policy_id(code.reference)], code.reference)


def form_answer(call: ChatCallSettings, facts: Sequence[ChatFact], tables: Sequence[ChatTable], links: Sequence[ChatLink],
                headline: str | None, details: Sequence[str]) -> Answer:
    """상세 양식 답(LLM 없음). 값은 스킬이 만든 headline·블록뿐이고 코드는 줄을 잇고 상한을 지킬 뿐이다.

    첫 줄은 headline(없으면 일반 문구), 이어서 블록들(settings.call.answer_detail_max_chars까지), 링크가 있을 때만 버튼 안내 한 줄이다.
    출처는 데이터 출처의 합집합과 코드가 정한 문장의 system_policy 출처다.
    """
    blocks = fit_blocks(details, call.answer_detail_max_chars)
    text = compose_form(headline or FOUND_HEADLINE, blocks, [LINK_SENTENCE] if links else [])
    return Answer(text, [*data_source_ids(facts, tables), policy_id(REF_FORM)], REF_FORM)


def with_link_sentence(text: str, links: Sequence[ChatLink]) -> str:
    """링크가 있는데 LLM 문장에 버튼 안내가 없으면 빈 줄 뒤에 한 줄을 붙인다(코드 문장 상수. 길이 상한은 LLM 문장에만 건다)."""
    if links and not BUTTON_POINTER.search(text):
        return f"{text}{PARAGRAPH_BREAK}{LINK_SENTENCE}"
    return text


def points_to_missing_ui(text: str, links: Sequence[ChatLink]) -> bool:
    """웹에 없는 표를 가리키거나, 버튼이 없는데 버튼을 가리키는 문장인가."""
    return bool(TABLE_POINTER.search(text)) or (not links and bool(BUTTON_POINTER.search(text)))


def checked_draft(llm: LLM, settings: ChatSettings, question: str, facts: Sequence[ChatFact],
                  tables: Sequence[ChatTable], links: Sequence[ChatLink],
                  callbacks: Sequence[BaseCallbackHandler], headline: str | None = None) -> str | None:
    """대조와 길이를 통과한 LLM 문장. 통과하지 못하면(호출 실패 포함) None. 로그에는 이유만 남기고 문장은 남기지 않는다."""
    try:
        text = draft_answer(llm, settings, question, facts, tables, links, callbacks, headline)
    except Exception as exc:
        log.warning("챗봇 답 호출 실패, 코드 문장으로 대신한다: %s", type(exc).__name__)
        return None
    if not text or len(text) > settings.call.answer_max_chars:
        log.info("챗봇 답 문장이 비었거나 길이 상한을 넘어 코드 문장으로 대신한다")
        return None
    if points_to_missing_ui(text, links):
        log.info("챗봇 답 문장이 없는 표·버튼을 가리켜 코드 문장으로 대신한다")
        return None
    allowed = [*allowed_values(question, facts, tables, headline), *derived_values(settings.call, facts, tables)]
    violations = verify_answer(text, allowed)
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
        agent_name=settings.agent_name,
        max_chars=settings.call.answer_max_chars,
        kind_json=json_array([{"kind": kind}]),
        question_json=json_array([{"question": question}]),
        capabilities_json=json_array(lines))
    draft: ChatTalkDraft = structured(llm, ChatTalkDraft).invoke(messages, call_config("talk", prompt, callbacks))
    return tidy_answer(draft.answer)


def talk_answer(llm: LLM, settings: ChatSettings, kind: TalkKind, question: str, lines: Sequence[str],
                callbacks: Sequence[BaseCallbackHandler] = ()) -> Answer:
    """인사·잡담(chitchat)·범위 밖(unsupported) 답. LLM 문장이 길이·값 대조를 통과하면 그대로, 아니면 코드 문장이다.

    lines는 등록된 예시 질문 전체다(LLM이 고르게 보여 준다). 조회한 사실이 없으므로 허용하는 숫자·품번은 질문과 이 줄에 있는 것뿐이다
    (지어낸 값은 버린다). 코드 문장은 질문과 겹치지 않는 예시를 suggestion_count개 보여 준다.
    """
    reference = REF_CHITCHAT if kind == "chitchat" else REF_UNSUPPORTED
    text = checked_talk(llm, settings, kind, question, lines, callbacks)
    if text is not None:
        return Answer(text, [policy_id(reference)], reference)
    examples = pick_suggestions(lines, question, settings.call.suggestion_count)
    code = greeting_answer(examples, settings.agent_name) if kind == "chitchat" else unsupported_answer(examples, settings.agent_name)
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

def bullet(text: str) -> str:
    return f"{BULLET}{text}"


def compose(head: Sequence[str], bullets: Sequence[str] = (), closing: Sequence[str] = ()) -> str:
    """코드 문장의 뼈대. head(첫 줄 결론과 사유 줄) → bullets(`• ` 줄) → closing(맺는 줄)을 빈 줄 하나로 가른다.

    글머리가 없고 head가 결론 한 줄뿐이면 맺는 줄을 바로 아래 줄에 붙여 두 줄 문장으로 한다(빈 줄은 문단 구분에만 쓴다).
    연속 줄바꿈 3개 이상은 만들지 않는다.
    """
    if bullets:
        blocks = [list(head), [bullet(b) for b in bullets], list(closing)]
    elif len(head) == 1:
        blocks = [[*head, *closing]]
    else:
        blocks = [list(head), list(closing)]
    return PARAGRAPH_BREAK.join("\n".join(block) for block in blocks if block)


def first_column_preview(table: ChatTable, limit: int) -> str:
    """표의 첫 열 값을 limit개까지 쉼표로 이어 보이고, 나머지는 '외 N건'(조회가 잘렸으면 '외 N건 이상')으로 줄인다."""
    if not table.rows or not table.columns:
        return EMPTY_TABLE_NOTE
    first = table.columns[0]
    shown = ", ".join(display(row[first].value) for row in table.rows[:limit])
    extra = extra_count(len(table.rows), limit)
    if extra:
        return f"{shown} 외 {extra}건" + (" 이상" if table.truncated else "")
    return shown + (" 등" if table.truncated else "")


def table_bullet(table: ChatTable, limit: int) -> str:
    """`이름: 첫 열 값들 외 N건` (글머리 기호는 compose가 붙인다)."""
    return f"{table.title}: {first_column_preview(table, limit)}"


def found_answer(facts: Sequence[ChatFact], tables: Sequence[ChatTable], call: ChatCallSettings,
                 links: Sequence[ChatLink] = (), headline: str | None = None) -> CodeAnswer:
    """LLM 문장을 쓰지 못할 때의 found 문장: 첫 줄 결론, 사실 몇 개와 표의 첫 열 값 몇 개를 `• ` 줄로 말한다(표를 가리키지 않는다).
    첫 줄은 스킬의 headline이 있으면 그것이고, 없으면 일반 문구다. 링크가 있을 때만 마지막에 이동 버튼 안내 한 줄을 붙인다."""
    bullets = [f"{f.label}: {display(f.value.value)}" for f in facts[:call.answer_preview_facts]]
    extra = extra_count(len(facts), call.answer_preview_facts)
    if extra:
        bullets.append(f"외 {extra}개 항목")
    bullets.extend(table_bullet(table, call.answer_preview_rows) for table in tables)
    head = headline or (FOUND_HEADLINE if bullets else FOUND_EMPTY_HEADLINE)
    return CodeAnswer(compose([head], bullets, [LINK_SENTENCE] if links else []), REF_FALLBACK)


def unique_reasons(reasons: Iterable[str | None]) -> list[str]:
    return list(dict.fromkeys(r.strip() for r in reasons if r and r.strip()))


def empty_answer(reasons: Iterable[str | None], partial: bool = False) -> CodeAnswer:
    """0건: 첫 줄 결론, 조건(스킬이 만든 사유)을 그대로 보여 주고 바꿔 볼 방법을 안내한다. 조회가 일부 실패했으면 그 사실도 말한다."""
    closing = [EMPTY_CLOSING, *([PARTIAL_NOTE] if partial else [])]
    return CodeAnswer(compose([EMPTY_HEADLINE, *unique_reasons(reasons)], closing=closing), REF_EMPTY)


def ambiguous_answer(reasons: Iterable[str | None], partial: bool = False, tables: Sequence[ChatTable] = (),
                     preview_rows: int = 1) -> CodeAnswer:
    """후보가 여럿이다: 후보 표의 첫 열 값을 preview_rows개까지 `• ` 줄로 보여 주고 어느 것인지 되묻는다(웹은 표를 그리지 않는다)."""
    head = unique_reasons(reasons) or [AMBIGUOUS_HEADLINE]
    candidates = [table_bullet(t, preview_rows) for t in tables if t.rows]
    closing = [AMBIGUOUS_CLOSING, *([PARTIAL_NOTE] if partial else [])]
    return CodeAnswer(compose(head, candidates, closing), REF_AMBIGUOUS)


def navigation_ambiguous_answer(link_labels: Sequence[str], limit: int) -> CodeAnswer:
    """이동 요청인데 대상 화면이 여럿이다. 화면 이름은 limit개까지 `• ` 줄로, 나머지는 `• 외 N개`."""
    extra = extra_count(len(link_labels), limit)
    labels = [*link_labels[:limit], *([f"외 {extra}개"] if extra else [])]
    return CodeAnswer(compose([NAVIGATION_AMBIGUOUS_HEADLINE], labels, [NAVIGATION_AMBIGUOUS_CLOSING]), REF_NAVIGATION)


def error_answer(reasons: Iterable[str | None]) -> CodeAnswer:
    """저장소 장애 등: '없음'이 아니라 '조회하지 못했어요'. 사유(코드가 정한 문장)가 있으면 그 줄을 보인다."""
    return CodeAnswer(compose([ERROR_HEADLINE, *unique_reasons(reasons)], closing=[ERROR_CLOSING]), REF_ERROR)


def plan_failed_answer() -> CodeAnswer:
    return CodeAnswer(PLAN_FAILED_SENTENCE, REF_PLAN_FAILED)


def timeout_answer() -> CodeAnswer:
    return CodeAnswer(TIMEOUT_SENTENCE, REF_TIMEOUT)


def normalize_for_overlap(text: str) -> str:
    return "".join(text.split()).casefold()


def pick_suggestions(suggestions: Iterable[str], question: str, count: int) -> list[str]:
    """보여 줄 예시 질문. 등록 순서에서 앞쪽부터 count개이고, 질문과 겹치는 것(같거나 한쪽이 다른 쪽을 포함)·같은 문장은 건너뛴다.

    같은 입력이면 늘 같은 결과다(난수·시계 없음). 스킬마다 예시가 하나라 같은 스킬을 반복하지 않는다.
    """
    asked = normalize_for_overlap(question)
    picked: list[str] = []
    for suggestion in dict.fromkeys(suggestions):
        key = normalize_for_overlap(suggestion)
        if asked and (key in asked or asked in key):
            continue
        picked.append(suggestion)
        if len(picked) == count:
            break
    return picked


def suggestion_line(examples: Sequence[str]) -> str:
    """예시 질문 한 줄: `이렇게 물어보세요: ‘A’ · ‘B’ · ‘C’`. 예시가 없으면 빈 문자열."""
    if not examples:
        return ""
    left, right = SUGGESTION_QUOTES
    return SUGGESTION_BREAK + SUGGESTION_HEAD + SUGGESTION_SEPARATOR.join(f"{left}{example}{right}" for example in examples)


def greeting_sentence(agent_name: str) -> str:
    """인사·자기소개 두 줄: 이름(chat_settings.yaml의 agent_name)과 하는 일."""
    intro = GREETING_INTRO.format(agent=with_copula(agent_name)) + "."
    return f"{intro}\n{GREETING_ROLE}"


def greeting_answer(examples: Sequence[str], agent_name: str) -> CodeAnswer:
    """인사·잡담 답을 LLM이 쓰지 못할 때의 코드 문장: 이름을 밝히는 인사 + 예시 질문 한 줄."""
    return CodeAnswer(greeting_sentence(agent_name) + suggestion_line(examples), REF_CHITCHAT)


def unsupported_answer(examples: Sequence[str], agent_name: str) -> CodeAnswer:
    """범위 밖: 첫 줄 결론 + 조회·안내만 한다는 것 한 줄 + 예시 질문 한 줄."""
    note = READ_ONLY_NOTE.format(agent=with_topic(agent_name))
    return CodeAnswer(f"{UNSUPPORTED_HEADLINE}\n{note}" + suggestion_line(examples), REF_UNSUPPORTED)


def clarify_answer(examples: Sequence[str]) -> CodeAnswer:
    """질문이 모호해 스킬을 정할 수 없다: 대상을 넣어 다시 묻게 하고 예시 질문 한 줄을 보인다."""
    return CodeAnswer(CLARIFY_SENTENCE + suggestion_line(examples), REF_CLARIFY)
