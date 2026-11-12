"""챗봇 서비스(PRD-chatbot 6절): 계획 → 실행 → 병합 → 답 → 이동 → 응답 조립. 순수 오케스트레이션이다.

- 의존성은 생성자로 받는다: SkillRegistry, ChatSettings, LLM, ChatReadSource, 시계, 추적기. 저장소·웹 층을 모른다.
- LLM은 계획(planning.py), found 답과 인사·잡담·범위 밖 답(answering.py)에서만 부른다. 스킬 선택은 계획 검증을 통과한 것만 실행하고,
  outcome·이동·경고는 코드가 정한다. 승인 가능 여부·허용 조치는 스킬이 투영한 서버 값(facts)이며 여기서 판단하지 않는다.
- 스킬 예외·시간 초과는 그 스킬의 error 결과로 바꾼다(전체를 중단하지 않는다). 계획이 끝내 실패하거나 모델 호출이 실패하면
  outcome="error" 코드 문장이다. 응답은 ChatAskOut 검증을 통과해야 하고, 못 하면 안전한 error 응답으로 바꾼다.
- 로그에는 스킬 id·예외 종류만 남긴다. 질문·결과 본문은 남기지 않는다(KAN-110 9절).
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
from collections.abc import Callable, Hashable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Literal, TypeVar

from pydantic import BaseModel, ValidationError

from registry.chat.answering import (
    Answer, CodeAnswer, ambiguous_answer, answer_found, clarify_answer, empty_answer, error_answer, form_answer,
    navigation_ambiguous_answer, pick_suggestions, plan_failed_answer, policy_id, policy_source, talk_answer,
    timeout_answer,
)
from registry.chat.context import ResolvedContext, resolve_context
from registry.chat.errors import ChatDisabled, ChatSourceError, SkillArgsInvalid
from registry.chat.planning import PlanFailed, SkillCall, plan_question
from registry.chat.settings import ChatSettings
from registry.chat.skills.base import SkillContext, SkillResult
from registry.chat.skills.navigate import SKILL_ID as OPEN_SCREEN_SKILL_ID
from registry.chat.skills.registry import SkillRegistry
from registry.chat.source import ChatReadSource
from registry.chat.tracing import ChatTracer, NullTracer
from registry.contracts import (
    CHAT_REFERENCES_MAX, ChatAskIn, ChatAskOut, ChatFact, ChatLink, ChatLinkTarget, ChatOutcome,
    ChatReference, ChatSource, ChatTable, ChatWarning,
)
from registry.llm.client import LLM

log = logging.getLogger(__name__)

PARTIAL_FAILURE_MESSAGE = "일부 조회가 실패해 결과가 불완전할 수 있어요."
SKILL_TIMEOUT_REASON = "조회가 제한 시간을 넘었어요."
SKILL_FAILED_REASON = "조회 중 오류가 났어요."
CHAIN_NO_PARTS_REASON = "앞 조회에서 기준이 될 부품을 찾지 못했어요."
CHAIN_TRUNCATED_MESSAGE = "기준 부품이 {total}개라 앞쪽 {cap}개만 이어서 조회했어요."
SAFE_FAILURE_REASON = "조회 결과를 만들지 못했어요."
NAVIGATE_SUFFIX = "\n\n해당 화면으로 이동할게요."  # 바로 이동할 때 답 끝에 붙인다(빈 줄 뒤 한 줄)
SKILL_THREAD_PREFIX = "registry-chat-skill"
NAVIGABLE_OUTCOMES: tuple[ChatOutcome, ...] = ("found", "empty")  # 이동 버튼·바로 이동을 낼 수 있는 결과

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)


class SkillTimedOut(Exception):
    """스킬이 제한 시간 안에 끝나지 않았다."""


def run_with_timeout(fn: Callable[[], T], timeout_seconds: float) -> T:
    """fn을 별도 스레드에서 돌려 제한 시간을 넘으면 SkillTimedOut. 넘친 스레드는 기다리지 않고 버린다(읽기 전용 조회라 부작용이 없다)."""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=SKILL_THREAD_PREFIX)
    future = pool.submit(contextvars.copy_context().run, fn)
    try:
        return future.result(timeout=timeout_seconds)
    except TimeoutError as exc:
        if future.done():  # 스킬이 스스로 던진 TimeoutError는 그대로 올린다
            raise
        future.cancel()
        raise SkillTimedOut from exc
    finally:
        pool.shutdown(wait=False)


# ---------------------------------------------------------------------------- 병합(순수 함수)

def dedupe(items: Iterable[M]) -> list[M]:
    """같은 내용(JSON 직렬화가 같은 것)은 처음 것만 남긴다."""
    seen: dict[Hashable, M] = {}
    for item in items:
        seen.setdefault(item.model_dump_json(), item)
    return list(seen.values())


@dataclass(frozen=True)
class Merged:
    """스킬 결과를 합친 것. outcome은 우선순위 규칙의 결과이고 reasons는 outcome별 코드 사유다."""

    outcome: Literal["found", "empty", "ambiguous", "error"]
    facts: list[ChatFact]
    tables: list[ChatTable]
    references: list[ChatReference]
    links: list[ChatLink]
    sources: list[ChatSource]
    warnings: list[ChatWarning]
    partial: bool  # 일부 스킬만 error였다
    empty_reasons: list[str | None] = field(default_factory=list)
    ambiguous_reasons: list[str | None] = field(default_factory=list)
    error_reasons: list[str | None] = field(default_factory=list)
    headline: str | None = None  # found 결과 중 처음으로 헤드라인이 있는 스킬의 것(코드 문장의 첫 줄). 양식 있는 결과가 있으면 그중에서만 고른다
    details: list[str] = field(default_factory=list)  # 양식이 있는 found 결과의 상세 블록(스킬 순서대로 이어 붙인 것, 같은 블록은 한 번)


def merge_outcome(outcomes: Sequence[str]) -> Literal["found", "empty", "ambiguous", "error"]:
    """모두 error면 error, 하나라도 found면 found, found 없이 ambiguous가 있으면 ambiguous, 아니면 empty."""
    if outcomes and all(o == "error" for o in outcomes):
        return "error"
    if "found" in outcomes:
        return "found"
    return "ambiguous" if "ambiguous" in outcomes else "empty"


def pick_headline(results: Sequence[SkillResult]) -> tuple[str | None, list[str]]:
    """(첫 줄 결론, 상세 블록들). 양식이 있는(detail이 있는) found 결과가 하나라도 있으면 양식 쪽만 쓴다:
    블록은 그 결과들의 것을 스킬 순서대로 이어 붙이고(같은 블록은 한 번), 헤드라인은 그중 처음으로 있는 것이다.
    양식 없는 결과의 헤드라인은 쓰지 않는다(섞여도 답의 머리말이 양식 쪽 내용과 어긋나지 않게). 양식이 하나도 없으면 기존대로
    found 결과 중 처음으로 헤드라인이 있는 것이다."""
    found = [r for r in results if r.outcome == "found"]
    formed = [r for r in found if r.detail]
    if formed:
        return next((r.headline for r in formed if r.headline), None), list(dict.fromkeys(b for r in formed for b in r.detail))
    return next((r.headline for r in found if r.headline), None), []


def merge_results(results: Sequence[SkillResult]) -> Merged:
    """facts·tables·references·links·sources·warnings를 합치고(중복 제거) outcome을 정한다.

    일부만 error이고 결과가 있으면(found 외에 empty·ambiguous 포함) PARTIAL_FAILURE 경고를 붙인다.
    출처는 source_id가 같으면 처음 것을 쓴다. 상세 양식 블록과 헤드라인은 pick_headline의 규칙이다.
    """
    outcome = merge_outcome([r.outcome for r in results])
    partial = outcome != "error" and any(r.outcome == "error" for r in results)
    sources = list({s.source_id: s for r in results for s in r.sources}.values())
    warnings = dedupe(w for r in results for w in r.warnings)
    if partial:
        warnings.append(ChatWarning(code="PARTIAL_FAILURE", message=PARTIAL_FAILURE_MESSAGE))
    headline, details = pick_headline(results)
    return Merged(
        outcome=outcome, facts=dedupe(f for r in results for f in r.facts), tables=dedupe(t for r in results for t in r.tables),
        references=dedupe(x for r in results for x in r.references)[:CHAT_REFERENCES_MAX],
        links=dedupe(link for r in results for link in r.links), sources=sources, warnings=warnings, partial=partial,
        empty_reasons=[r.reason for r in results if r.outcome == "empty"],
        ambiguous_reasons=[r.reason for r in results if r.outcome == "ambiguous"],
        error_reasons=[r.reason for r in results if r.outcome == "error"],
        headline=headline, details=details)


# ---------------------------------------------------------------------------- 이동(순수 함수)

# '알려줘=조회, 보여줘=이동'(KAN-130). 계획(LLM)이 wants_navigation을 정하되 코드가 다시 검증한다: 이동을 뜻하는 말이 질문에 없으면 끄고,
# 이동하지 말라는 말(부정)이 있으면 끈다. 켜는 쪽(질문에 말이 없는데 이동)으로는 절대 바꾸지 않는다.
MOVE_WORDS = re.compile(r"열어|열기|열고|이동|넘어가|(?<![가-힣])가\s*줘|(?<![가-힣])가자|띄워|보여|보기|보이게")
NO_MOVE_WORDS = re.compile(r"이동\S{0,3}\s*(?:하지|안|말|없이|않)|(?:열|띄우|보여주|가)지\s*(?:말|마)|조회만|답만|말로만|(?:화면|페이지|탭)\S{0,3}\s*(?:열지|없이|말고)")


def confirm_navigation(question: str, wants_navigation: bool) -> bool:
    """계획이 낸 이동 의도를 코드가 확인한다. 이동을 뜻하는 말(보여줘·열어줘·띄워줘·이동해줘 …)이 질문에 있고 이동을 막는 말
    ("이동하지 말고", "조회만")이 없을 때만 참이다. '알려줘'만 있는 질문은 조회라 계획이 참이라 해도 거짓이다."""
    if not wants_navigation:
        return False
    return MOVE_WORDS.search(question) is not None and NO_MOVE_WORDS.search(question) is None


def unique_targets(links: Iterable[ChatLink]) -> list[ChatLinkTarget]:
    return dedupe(link.target for link in links)


def navigation_links(calls: Sequence[SkillCall], results: Sequence[SkillResult], links: Sequence[ChatLink],
                     wants_navigation: bool) -> list[ChatLink]:
    """바로 이동을 정할 때 보는 링크. 이동 요청이 있고 open_screen을 불렀으면 open_screen이 만든 링크만이다
    (같은 질문의 다른 스킬 링크가 함께 있어도 open_screen 쪽이 우선). 그 외 이동 요청은 스킬 결과가 알리는 값으로 정한다(KAN-130 S11):
    링크가 물은 내역을 화면이 정확히 보이는가(SkillResult.exact_link)다. 링크를 낸 결과 중 하나라도 정확하지 않으면(속성별 분포·두 부품 비교처럼
    화면이 표현하지 못하는 조건이 걸렸다) 이동하지 않고 빈 목록이라 답과 버튼만 둔다. 모두 정확하면 그 링크들이고, 대상이 둘 이상이면
    서비스가 되묻는다. 이동 요청이 없으면 병합한 링크 전체다."""
    if not wants_navigation:
        return list(links)
    pairs = list(zip(calls, results, strict=True))
    if any(call.skill_id == OPEN_SCREEN_SKILL_ID for call, _ in pairs):
        return dedupe(link for call, result in pairs if call.skill_id == OPEN_SCREEN_SKILL_ID for link in result.links)
    contributing = [result for _, result in pairs if result.links]
    if not all(result.exact_link for result in contributing):
        return []
    return dedupe(link for result in contributing for link in result.links)


def decide_navigation(outcome: ChatOutcome, wants_navigation: bool,
                      links: Sequence[ChatLink]) -> tuple[ChatLinkTarget | None, bool]:
    """(navigate, 되물어야 하는가). 바로 이동은 세 조건이 모두 맞을 때만이다:
    이동을 명시적으로 요청했고(wants_navigation) · 결과가 found·empty이고 · 링크 target이 중복 제거 후 정확히 하나다.
    대상이 여럿인데 이동 요청이 있으면 되묻는다(ambiguous). 대상이 없으면 이동하지 않고 그대로 답한다.
    links는 navigation_links가 고른 링크다(open_screen을 불렀으면 그 링크만).
    """
    if not wants_navigation or outcome not in NAVIGABLE_OUTCOMES:
        return None, False
    targets = unique_targets(links)
    if len(targets) == 1:
        return targets[0], False
    return None, len(targets) > 1


# ---------------------------------------------------------------------------- 서비스

class ChatService:
    """ask(ChatAskIn) → ChatAskOut. enabled=false면 ChatDisabled."""

    def __init__(self, registry: SkillRegistry, settings: ChatSettings, llm: LLM, source: ChatReadSource, *,
                 clock: Callable[[], datetime] | None = None, tracer: ChatTracer | None = None) -> None:
        self.registry = registry
        self.settings = settings
        self.llm = llm
        self.source = source
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.tracer: ChatTracer = tracer or NullTracer()

    # ---- 공개 API

    def ask(self, body: ChatAskIn) -> ChatAskOut:
        if not self.settings.enabled:
            raise ChatDisabled("챗봇이 꺼져 있습니다")
        with self.tracer.scope():
            return self._ask(body)

    def timeout_out(self, body: ChatAskIn) -> ChatAskOut:
        """질문당 제한 시간 초과 응답(실행기가 쓴다): outcome="error"와 '응답이 늦어지고 있어요' 코드 문장."""
        return self._respond("error", self._code(timeout_answer()), [])

    # ---- 흐름

    def _resolve_context(self, body: ChatAskIn) -> ResolvedContext | None:
        """웹이 보낸 화면 컨텍스트의 id를 읽기 통로로 확인한다. 못 찾거나 읽기에 실패하면 None(컨텍스트 없이 묻는 것과 같다).
        컨텍스트는 사용자 입력과 같은 신뢰 수준이라 확인 전에는 계획에 싣지 않는다."""
        if body.context is None:
            return None
        skills = self.settings.skills
        try:
            return run_with_timeout(lambda: resolve_context(self.source, body.context, scan_rows=skills.filter_scan_rows),
                                    skills.default_timeout_seconds)
        except SkillTimedOut:
            log.warning("화면 컨텍스트 확인이 제한 시간(%.1f초)을 넘었다", skills.default_timeout_seconds)
        except Exception as exc:  # 저장소 장애는 resolve_context가 처리하고, 여기는 예상 밖 예외의 마지막 방어선이다
            log.warning("화면 컨텍스트 확인 중 예외: %s", type(exc).__name__)
        return None

    def _ask(self, body: ChatAskIn) -> ChatAskOut:
        context = self._resolve_context(body)
        try:
            plan = plan_question(self.llm, self.registry, self.settings, body, callbacks=self.tracer.callbacks(), now=self.clock(),
                                 context=context)
        except PlanFailed:
            return self._respond("error", self._code(plan_failed_answer()), [])
        except Exception as exc:  # 모델 호출 실패(타임아웃·연결·거부). 종류만 남긴다
            log.warning("챗봇 계획 호출 실패: %s", type(exc).__name__)
            return self._respond("error", self._code(plan_failed_answer()), [])
        if plan.intent in ("chitchat", "unsupported"):
            return self._talk(plan.intent, body)
        if plan.intent == "clarify":
            examples = pick_suggestions(self.registry.suggestions(), body.question, self.settings.call.suggestion_count)
            return self._respond("ambiguous", self._code(clarify_answer(examples)), [])
        skill_ids = list(dict.fromkeys(c.skill_id for c in plan.calls))
        ran, results = self._run_calls(plan.calls)
        merged = merge_results(results)
        wants_navigation = confirm_navigation(body.question, plan.wants_navigation)
        choices = navigation_links(ran, results, merged.links, wants_navigation)
        navigate, ask_again = decide_navigation(merged.outcome, wants_navigation, choices)
        outcome: ChatOutcome = "ambiguous" if ask_again else merged.outcome
        answer = self._answer(body, merged, choices if ask_again else [], navigate is not None)
        return self._respond(outcome, answer, skill_ids, merged, navigate)

    def _talk(self, kind: Literal["chitchat", "unsupported"], body: ChatAskIn) -> ChatAskOut:
        """인사·잡담은 found(조회는 없지만 정상 답), 범위 밖은 unsupported. 문장은 LLM이 쓰고 코드가 대조한다."""
        answer = talk_answer(self.llm, self.settings, kind, body.question, self.registry.suggestions(), self.tracer.callbacks())
        return self._respond("found" if kind == "chitchat" else "unsupported", answer, [])

    def _answer(self, body: ChatAskIn, merged: Merged, choices: Sequence[ChatLink], navigating: bool) -> Answer:
        """choices는 이동 대상이 여럿이라 되물을 때의 링크(아니면 빈 목록). 바로 이동하면 "아래 버튼" 안내는 쓰지 않는다."""
        if choices:
            return self._code(navigation_ambiguous_answer([link.label for link in choices],
                                                          self.settings.call.answer_preview_facts))
        if merged.outcome == "found" and merged.details and not navigating:
            # 양식이 있는 결과: LLM 없이 코드가 headline + 상세 블록으로 조립한다. 바로 이동하는 답은 화면이 상세를 보이므로 한두 줄 요약(아래 경로)
            return form_answer(self.settings.call, merged.facts, merged.tables, merged.links, merged.headline, merged.details)
        if merged.outcome == "found":
            return answer_found(self.llm, self._answer_settings(navigating), body.question, merged.facts, merged.tables,
                                [] if navigating else merged.links, self.tracer.callbacks(), merged.headline)
        if merged.outcome == "error":
            return self._code(error_answer(merged.error_reasons))
        if merged.outcome == "ambiguous":
            return self._code(ambiguous_answer(merged.ambiguous_reasons, merged.partial, merged.tables,
                                               self.settings.call.answer_preview_rows))
        return self._code(empty_answer(merged.empty_reasons, merged.partial))

    def _answer_settings(self, navigating: bool) -> ChatSettings:
        """바로 이동하는 답은 한두 줄 요약이다(KAN-130): 이동한 화면이 상세를 보이므로 미리 보기 한도를 settings.call.navigate_*로 줄인다."""
        if not navigating:
            return self.settings
        call = self.settings.call
        shorter = call.model_copy(update={"answer_preview_facts": min(call.answer_preview_facts, call.navigate_preview_facts),
                                          "answer_preview_rows": min(call.answer_preview_rows, call.navigate_preview_rows)})
        return self.settings.model_copy(update={"call": shorter})

    # ---- 스킬 실행

    def _run_calls(self, calls: Sequence[SkillCall]) -> tuple[list[SkillCall], list[SkillResult]]:
        """계획의 호출을 순서대로 실행한다. 돌려주는 두 목록은 실제로 실행한 호출과 그 결과로 길이가 같다(잇는 호출은 품번마다 하나씩 늘 수 있다)."""
        ran: list[SkillCall] = []
        results: list[SkillResult] = []
        per_call: list[list[SkillResult]] = []  # 계획의 호출 번호별 결과(잇는 호출이 앞 결과를 찾는다)
        for call in calls:
            if call.from_call is None:
                pairs = [(call, self._run_skill(call))]
            else:
                pairs = self._run_chained(call, per_call[call.from_call])
            ran.extend(c for c, _ in pairs)
            results.extend(r for _, r in pairs)
            per_call.append([r for _, r in pairs])
        return ran, results

    def _run_chained(self, call: SkillCall, sources: Sequence[SkillResult]) -> list[tuple[SkillCall, SkillResult]]:
        """앞 호출이 찾은 부품의 품번(서버 값)을 into_arg 칸에 넣어 부른다. LLM은 품번을 쓰지 않는다.
        품번은 결과의 part 참조에서 순서대로 중복 없이 가져오고, settings.call.max_chain_parts개까지만 쓴다(넘으면 알린다).
        기준 부품이 하나도 없으면 호출하지 않고 앞 결과가 error면 error, 아니면 empty다."""
        part_nos = list(dict.fromkeys(ref.value for result in sources for ref in result.references if ref.kind == "part"))
        if not part_nos:
            if sources and all(result.outcome == "error" for result in sources):
                return [(call, self._error_result(SKILL_FAILED_REASON))]
            carried = [source for result in sources for source in result.sources]
            return [(call, SkillResult(outcome="empty", sources=carried, reason=CHAIN_NO_PARTS_REASON))]
        cap = self.settings.call.max_chain_parts
        pairs: list[tuple[SkillCall, SkillResult]] = []
        for part_no in part_nos[:cap]:
            args = {**json.loads(call.args_json), call.into_arg: part_no}
            single = call.model_copy(update={"args_json": json.dumps(args, ensure_ascii=False), "from_call": None, "into_arg": None})
            pairs.append((single, self._run_skill(single)))
        if len(part_nos) > cap:
            first_call, first = pairs[0]
            warning = ChatWarning(code="TRUNCATED_RESULT", message=CHAIN_TRUNCATED_MESSAGE.format(cap=cap, total=len(part_nos)))
            pairs[0] = (first_call, replace(first, warnings=[*first.warnings, warning]))
        return pairs

    def _run_skill(self, call: SkillCall) -> SkillResult:
        spec = self.registry.get(call.skill_id).spec
        timeout = spec.timeout_seconds or self.settings.skills.default_timeout_seconds
        ctx = SkillContext(source=self.source, environment=self.settings.environment,
                           max_rows=self.settings.skills.default_max_rows, now=self.clock,
                           filter_scan_rows=self.settings.skills.filter_scan_rows, timezone=self.settings.zone,
                           preview_rows=self.settings.call.answer_preview_rows, preview_facts=self.settings.call.answer_preview_facts,
                           history_scan_reviews=self.settings.skills.history_scan_reviews,
                           relation_max_depth=self.settings.skills.relation_max_depth,
                           relation_max_nodes=self.settings.skills.relation_max_nodes,
                           compare_max_parts=self.settings.skills.compare_max_parts,
                           batch_max_parts=self.settings.skills.batch_max_parts,
                           extreme_max_limit=self.settings.skills.extreme_max_limit,
                           mates_scan_parts=self.settings.skills.mates_scan_parts,
                           mates_max_shown=self.settings.skills.mates_max_shown,
                           mates_overview_specs=self.settings.skills.mates_overview_specs,
                           mates_overview_items=self.settings.skills.mates_overview_items,
                           supplier_names=self.settings.skills.supplier_names,
                           quote_max_chars=self.settings.skills.quote_max_chars)
        try:
            return run_with_timeout(lambda: self.registry.run(call.skill_id, call.args_json, ctx), timeout)
        except SkillTimedOut:
            log.warning("스킬 %s가 제한 시간(%.1f초)을 넘었다", call.skill_id, timeout)
            return self._error_result(SKILL_TIMEOUT_REASON)
        except ChatSourceError as exc:
            log.warning("스킬 %s의 저장소 장애: %s", call.skill_id, exc.code)
            return self._error_result(exc.message)
        except SkillArgsInvalid:
            log.warning("스킬 %s의 인자가 실행 때 거절됐다", call.skill_id)
            return self._error_result(SKILL_FAILED_REASON)
        except Exception as exc:
            log.warning("스킬 %s가 예외로 끝났다: %s", call.skill_id, type(exc).__name__)
            return self._error_result(SKILL_FAILED_REASON)

    def _error_result(self, reason: str) -> SkillResult:
        return SkillResult(outcome="error", sources=[policy_source("source_error", self.settings.environment)], reason=reason)

    # ---- 코드 문장과 응답 조립

    @staticmethod
    def _code(code: CodeAnswer) -> Answer:
        return Answer(code.text, [policy_id(code.reference)], code.reference)

    def _respond(self, outcome: ChatOutcome, answer: Answer, skill_ids: list[str], merged: Merged | None = None,
                 navigate: ChatLinkTarget | None = None) -> ChatAskOut:
        try:
            return self._assemble(outcome, answer, skill_ids, merged, navigate)
        except ValidationError:
            # 스킬이 출처를 빠뜨리는 등 계약을 못 지킨 결과. 본문은 남기지 않고 안전한 오류 응답으로 바꾼다
            log.error("챗봇 응답이 ChatAskOut 계약을 통과하지 못해 오류 응답으로 바꾼다(skill_ids=%s)", skill_ids)
            code = error_answer([SAFE_FAILURE_REASON])
            return self._assemble("error", self._code(code), skill_ids, None, None)

    def _assemble(self, outcome: ChatOutcome, answer: Answer, skill_ids: list[str], merged: Merged | None,
                  navigate: ChatLinkTarget | None) -> ChatAskOut:
        env = self.settings.environment
        sources = list(merged.sources) if merged else []
        if answer.policy_reference is not None and all(s.source_id != policy_id(answer.policy_reference) for s in sources):
            sources.append(policy_source(answer.policy_reference, env))
        text = answer.text + (NAVIGATE_SUFFIX if navigate is not None else "")
        return ChatAskOut(
            answer=text, answer_source_ids=answer.source_ids, outcome=outcome, skill_ids=skill_ids,
            facts=merged.facts if merged else [], tables=merged.tables if merged else [],
            references=merged.references if merged else [], links=merged.links if merged else [], navigate=navigate,
            sources=sources, warnings=list(merged.warnings) if merged else [], environment=env)


__all__ = ["ChatService", "Merged", "confirm_navigation", "decide_navigation", "merge_outcome", "merge_results", "navigation_links", "run_with_timeout"]
