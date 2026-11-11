"""검토 건 결과·사유 스킬 review_outcome(KAN-130): 지금 보는 검토 건이 어떻게 됐는지(반려·실패·등록·대기)와 그 사유를 서버가 기록한 값으로만 정리한다.

읽는 것(모두 기존 ChatReadSource 함수): review_history(상태·품번·결정 이력), review_detail(이슈·차단 사유·중복 후보·문서 정보),
document 목록(실패한 건의 실패 사유가 payload 없이 문서에만 있을 때만). 새 읽기 함수가 없다.

- 사유는 서버에 기록된 것만 낸다: 반려 사유 분류(reject_reason)·검토자·시각·메모, 실패 사유(failed_reason), 승인 차단 사유·이슈, 중복 판정,
  결정 결과(outcome). LLM이 사유를 지어내지 못하도록 이 스킬이 낸 facts 밖의 사유는 답에 쓸 수 없다(값 대조).
- 검토자가 적은 메모·이름과 문서에서 온 문자열(실패 사유·파일명)은 신뢰할 수 없는 데이터다. 메모는 한 줄로 정리하고(제어·숨김 문자·줄바꿈을
  공백으로) settings.skills.quote_max_chars로 자르며, 라벨에 '원문 인용'을 밝힌다. 이름·메모는 링크·참조에 쓰지 않는다.
- 승인 가능 여부·차단 사유는 서버 값(review_reasons.approvable·approve_blockers)을 그대로 옮기고 새로 판단하지 않는다.
  반려가 아닌 건에 반려를 물으면 '반려된 건이 아니에요(현재 상태: …)'를 헤드라인으로 낸다(코드 문장).
- 온톨로지 제안은 상태 이름만 싣는다(제안 문장은 싣지 않는다, 원칙 16).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from registry import text_safety
from registry.chat import form
from registry.chat.errors import ChatSourceError
from registry.chat.period import format_local
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, resolve_ref
from registry.chat.skills.labels import (
    DOC_STATUS_LABELS, DUPLICATE_VERDICT_LABELS, HISTORY_ACTION_LABELS, HISTORY_OUTCOME_LABELS, ISSUE_STAGE_LABELS, LEVEL_LABELS,
    QUEUE_GROUP_LABELS, STAGE_LABELS, label_of, yes_no,
)
from registry.chat.skills.progress import PROPOSAL_FILTER_LABELS, blocker_lines, issue_section, rest_fact, shown_limit
from registry.chat.skills.when import scan_documents
from registry.contracts import CHAT_ID_MAX, ChatScalar, ChatWarning, DocumentView, DraftView, ReviewHistoryEntry, ReviewHistoryView

SKILL_ID = "review_outcome"
Focus = Literal["outcome", "rejection"]
# 반려 사유 분류(RejectReason)의 화면 문구(web/src/pages/review/types.ts REJECT_REASONS). 키가 계약 Literal과 같음은 시험이 고정한다
REJECT_REASON_LABELS: Mapping[str, str] = {
    "KEY_PROPERTY_GAP": "핵심 속성은 같지만 다른 부품", "LOW_QUALITY": "문서 품질이 낮아 추출 불가", "NOT_PART": "부품 문서가 아님",
    "DUPLICATE_DOC": "같은 문서를 다시 올림", "OTHER": "기타",
}
NO_RECORD = "기록 없음"
NO_MEMO = "없음"
MEMO_LABEL = "반려 메모(검토자가 적은 글, 원문 인용)"
FAILURE_LABEL = "실패 사유(처리 중 서버가 남긴 문장, 원문 인용)"
ELLIPSIS = "…"
PARTIAL_MESSAGE = "일부 정보(이슈·중복 후보)를 읽지 못해 이 부분은 빠졌어요."


class ReviewOutcomeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_ref: str = Field(min_length=1, max_length=CHAT_ID_MAX, description="검토 건 번호(예 rv-0003) 또는 검토 건 식별자(review_id). 지금 보는 건이면 <context>의 id.")
    focus: Focus = Field(
        default="outcome",
        description="rejection=반려 여부와 반려 사유를 묻는 질문('왜 반려야?', '반려 사유 정리해줘'). outcome=반려에 한정하지 않는 결과 정리"
                    "('어떻게 됐어?', '결과 알려줘', '왜 실패했어?'). 생략하면 outcome.")


class ReviewOutcomeSkill(ReadSkill[ReviewOutcomeArgs]):
    what = "검토 건 결과"
    spec = SkillSpec(
        skill_id=SKILL_ID,
        description="검토 건 하나가 어떻게 됐는지와 그 사유를 서버 기록으로 정리한다: 반려 여부·반려 사유 분류·검토자·시각·메모, 실패 사유, 등록 품번, "
                    "결정 이력, 아직 대기 중이면 승인 차단 사유·이슈. '이 건 왜 반려야?', '반려 사유 정리해줘', '이 건 결과 알려줘'에 쓴다. "
                    "승인할 수 있는지·차단 사유는 review_detail이다. 반려가 아닌 건이면 그렇다고 알려 준다.",
        suggestion="rv-0003 왜 반려됐어?", input_schema=ReviewOutcomeArgs, data_kinds=("registry_state",))

    def read(self, args: ReviewOutcomeArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", SKILL_ID, "검토 건 결과")
        hint = "'검토 대기 알려줘'로 검토 대기 목록을 확인할 수 있어요."
        review_id = resolve_ref(draft, ctx.source.resolve_review, args.review_ref, "검토 건", hint)
        if isinstance(review_id, SkillResult):
            return review_id
        history = ctx.source.review_history(review_id)
        if history is None:
            return draft.finish("empty", f"검토 건 '{args.review_ref}'을(를) 찾지 못했어요. {hint}")
        view = _read_detail(draft, ctx, review_id)
        doc = view.document if view is not None else _failed_document(ctx, review_id, history)
        _facts(draft, ctx, history, view, doc)
        _tables(draft, ctx, history, view)
        draft.ref("review", review_id)
        if doc is not None:
            draft.ref("document", doc.doc_id)
        if history.status == "registered" and history.part_no:
            draft.ref("part", history.part_no)
        draft.link("review", f"{history.review_no} 검토 화면 열기", review_id)
        return draft.finish(headline=_headline(args.focus, history, view), detail=_form(draft, ctx, history, view, doc))


# ---------------------------------------------------------------- 읽기

def _read_detail(draft: Draft, ctx: SkillContext, review_id: str) -> DraftView | None:
    """이슈·차단 사유·중복 후보·문서 정보. 읽기에 실패하면 그 부분만 빼고(경고) 이력으로 계속한다. 아직 초안이 없으면 None."""
    try:
        return ctx.source.review_detail(review_id)
    except ChatSourceError:
        draft.warnings.append(ChatWarning(code="PARTIAL_FAILURE", message=PARTIAL_MESSAGE))
        return None


def _failed_document(ctx: SkillContext, review_id: str, history: ReviewHistoryView) -> DocumentView | None:
    """초안 없이 실패한 건(분류 단계 실패 등)의 문서. 실패 문서만 훑어(상한 filter_scan_rows) 검토 건 id로 찾는다. 다른 상태는 읽지 않는다."""
    if history.status != "failed":
        return None
    scan = scan_documents(ctx, status="failed", plan_state=None)
    return next((d for d in scan.rows if d.review_id == review_id), None)


def quote(text: str, limit: int | None) -> str:
    """사람이 적었거나 문서에서 온 글을 사실에 싣는 모양: 제어·숨김 문자는 공백으로, 연속 공백은 한 칸으로, limit자로 자른다."""
    one_line = " ".join("".join(" " if text_safety.is_unsafe(ch) else ch for ch in text).split())
    if limit is not None and len(one_line) > limit:
        return one_line[:limit].rstrip() + ELLIPSIS
    return one_line


def _last(entries: Sequence[ReviewHistoryEntry], action: str, *, applied_first: bool = True) -> ReviewHistoryEntry | None:
    """action이 같은 이력 중 마지막 것(반영된 것이 있으면 그중 마지막). 이력은 라운드순이다."""
    same = [e for e in entries if e.action == action]
    if not same:
        return None
    applied = [e for e in same if e.outcome == "applied"]
    return (applied or same)[-1] if applied_first else same[-1]


# ---------------------------------------------------------------- 사실

def _facts(draft: Draft, ctx: SkillContext, history: ReviewHistoryView, view: DraftView | None, doc: DocumentView | None) -> None:
    """사실의 순서가 곧 답 문장이 앞에서부터 말하는 순서다(미리 보기 수 안에 사유가 들도록 사유를 앞에 둔다).
    반려된 건은 사유(분류·메모·검토자·시각)가 맨 앞이고, 나머지는 상태와 반려 여부가 먼저다(반려를 물었을 때 아니라는 사실이 앞에 온다)."""
    status = history.status
    if status == "rejected":
        _rejected_facts(draft, ctx, history)
    draft.fact("현재 상태", label_of(DOC_STATUS_LABELS, status))
    draft.fact("반려 여부", yes_no(status == "rejected"))
    if status == "failed":
        _failed_facts(draft, ctx, doc)
    elif status == "registered":
        _registered_facts(draft, ctx, history)
    elif status != "rejected":
        _pending_facts(draft, history, view, doc)
    draft.fact("검토 번호", history.review_no)
    if doc is not None:
        draft.fact("파일명", quote(doc.filename, ctx.quote_max_chars))
    _requested_rejects(draft, history)
    _context_facts(draft, history, view, doc)


def _rejected_facts(draft: Draft, ctx: SkillContext, history: ReviewHistoryView) -> None:
    entry = _last(history.entries, "reject")
    if entry is None:  # 상태는 반려인데 이력에 반려 기록이 없다(기록을 계약에 맞지 않아 뺐을 수 있다). 추측하지 않는다
        draft.fact("반려 기록", "결정 이력에 반려 기록이 없어요")
        return
    draft.fact("반려 사유 분류", label_of(REJECT_REASON_LABELS, entry.reject_reason) if entry.reject_reason else NO_RECORD)
    draft.fact("반려한 사람", entry.reviewer)
    draft.fact("반려 시각", format_local(entry.decided_at, ctx.now(), ctx.timezone))
    memo = quote(entry.comment, ctx.quote_max_chars)
    draft.fact(MEMO_LABEL, memo if memo else NO_MEMO)
    if entry.comment_truncated:
        draft.fact("반려 메모가 서버에서 잘렸는지", yes_no(True))


def _failed_facts(draft: Draft, ctx: SkillContext, doc: DocumentView | None) -> None:
    reason = quote(doc.failed_reason, ctx.quote_max_chars) if doc is not None and doc.failed_reason else ""
    draft.fact(FAILURE_LABEL, reason if reason else NO_RECORD)
    if doc is not None and doc.current_stage:
        draft.fact("실패한 단계", label_of(STAGE_LABELS, doc.current_stage))


def _registered_facts(draft: Draft, ctx: SkillContext, history: ReviewHistoryView) -> None:
    draft.fact("등록 품번", history.part_no if history.part_no else NO_RECORD)
    entry = _last(history.entries, "approve")
    if entry is None:
        return
    draft.fact("승인한 사람", entry.reviewer)
    draft.fact("승인 시각", format_local(entry.decided_at, ctx.now(), ctx.timezone))
    if entry.link_to:
        draft.fact("연결한 기존 품번", entry.link_to)


def _pending_facts(draft: Draft, history: ReviewHistoryView, view: DraftView | None, doc: DocumentView | None) -> None:
    """아직 끝나지 않은 건: 단계와 서버가 계산한 승인 가능 여부·차단 사유 수(새로 판단하지 않는다)."""
    if doc is not None and doc.current_stage:
        draft.fact("현재 단계", label_of(STAGE_LABELS, doc.current_stage))
    if view is None:
        return
    reasons = view.document.review_reasons
    if reasons is not None:
        draft.fact("승인 가능 여부", yes_no(reasons.approvable))
        draft.fact("검토 대기 묶음", label_of(QUEUE_GROUP_LABELS, reasons.group))
    if history.status == "in_review":
        draft.fact("승인 차단 사유 수", len(view.approve_blockers))
        draft.fact("반영 전 저장분 수", len(view.pending_edits))


def _requested_rejects(draft: Draft, history: ReviewHistoryView) -> None:
    """반려가 아닌 건인데 반려를 요청한 기록이 있으면(반영 안 됨·되돌아옴 …) 그 사실과 마지막 결과."""
    if history.status == "rejected":
        return
    rejects = [e for e in history.entries if e.action == "reject"]
    if rejects:
        draft.fact("반려를 요청한 기록 수", len(rejects))
        draft.fact("마지막 반려 요청의 결과", label_of(HISTORY_OUTCOME_LABELS, rejects[-1].outcome))


def _context_facts(draft: Draft, history: ReviewHistoryView, view: DraftView | None, doc: DocumentView | None) -> None:
    """상태와 함께 보면 사유를 이해하는 값: 이슈·중복 수, 제안 상태, 같은 파일 중복, 마지막 결정, 결정 이력 수."""
    draft.fact("결정 이력 건수", len(history.entries))
    if history.entries and history.status != "rejected":
        last = history.entries[-1]
        draft.fact("마지막 결정", f"{label_of(HISTORY_ACTION_LABELS, last.action)}({label_of(HISTORY_OUTCOME_LABELS, last.outcome)})")
    if view is not None and history.status != "registered":
        errors = sum(1 for i in view.issues if i.level == "error")
        draft.fact("오류 이슈 수", errors)
        draft.fact("경고 이슈 수", len(view.issues) - errors)
        draft.fact("중복 후보 수", len(view.duplicates))
    if doc is not None:
        if doc.proposal_state is not None:
            draft.fact("온톨로지 제안 상태", label_of(PROPOSAL_FILTER_LABELS, doc.proposal_state))
        if doc.duplicate_of is not None:
            draft.fact("먼저 올라온 같은 파일의 문서 번호", doc.duplicate_of.doc_no)


# ---------------------------------------------------------------- 표

def _tables(draft: Draft, ctx: SkillContext, history: ReviewHistoryView, view: DraftView | None) -> None:
    if view is not None and history.status == "in_review" and view.approve_blockers:
        messages = {(i.code, i.prop_key or "-"): i.message for i in view.issues if i.level == "error"}
        rows: list[list[ChatScalar]] = []
        for blocker in view.approve_blockers:
            code, _, prop = blocker.partition(":")
            rows.append([blocker, messages.get((code, prop or "-"), "-")])
        draft.table("승인 차단 사유", ["차단 사유", "메시지"], rows)  # 차단 사유는 서버 값 그대로(이슈코드:속성)
    if view is not None and history.status != "registered":
        if view.issues:
            draft.table("이슈", ["단계", "등급", "속성 코드", "이슈 코드", "메시지"],
                        [[label_of(ISSUE_STAGE_LABELS, i.stage), label_of(LEVEL_LABELS, i.level), i.prop_key or "-", i.code, i.message]
                         for i in view.issues])
        if view.duplicates:
            draft.table("중복 후보", ["품번", "이름", "판정", "점수"],
                        [[p.part_no, p.label, label_of(DUPLICATE_VERDICT_LABELS, p.verdict), p.score] for p in view.duplicates])
    _returned_table(draft, history)
    _history_table(draft, ctx, history)


def _returned_table(draft: Draft, history: ReviewHistoryView) -> None:
    """마지막 결정이 반영되지 않았거나 되돌아왔으면 서버가 남긴 되돌림 이슈(왜 반영되지 않았는지)."""
    if not history.entries:
        return
    last = history.entries[-1]
    if last.outcome in ("returned", "not_applied", "failed") and last.returned_issues:
        draft.table("되돌아온 이슈", ["이슈 코드", "등급", "메시지"],
                    [[i.code, label_of(LEVEL_LABELS, i.level), i.message] for i in last.returned_issues])


def _history_table(draft: Draft, ctx: SkillContext, history: ReviewHistoryView) -> None:
    """결정 이력(최근 것이 앞). 메모·수정 값은 싣지 않는다(반려 메모는 위 사실에만, 길이를 자른 한 줄로)."""
    if not history.entries:
        return
    draft.table("결정 이력", ["시각", "행동", "결과", "검토자"],
                [[format_local(e.decided_at, ctx.now(), ctx.timezone), label_of(HISTORY_ACTION_LABELS, e.action),
                  label_of(HISTORY_OUTCOME_LABELS, e.outcome), e.reviewer] for e in reversed(history.entries)])


# ---------------------------------------------------------------- 상세 양식(KAN-130 S13)
# 값은 위 사실·표와 같은 서버 기록을 코드가 줄로 놓은 것이다. 순서(중요도): 결과 -> 사유 -> 차단 사유 -> 이슈 -> 되돌아온 이슈 -> 결정 이력.

def _result_lines(ctx: SkillContext, history: ReviewHistoryView, view: DraftView | None, doc: DocumentView | None) -> list[str]:
    """`결과`: 검토 번호 줄 + 설명 줄(파일명·상태) + 상태에 맞는 서버 기록(반려 사유 분류·검토자·시각, 등록 품번, 승인 가능 여부 …)."""
    status = history.status
    head = form.item(history.review_no, [form.one_line(doc.filename, ctx.quote_max_chars) if doc is not None else "", label_of(DOC_STATUS_LABELS, status)])
    lines = [f"반려 여부: {yes_no(status == 'rejected')}"]
    if status == "rejected":
        lines += _rejected_lines(ctx, history)
    elif status == "failed":
        lines += [f"실패한 단계: {label_of(STAGE_LABELS, doc.current_stage)}"] if doc is not None and doc.current_stage else []
    elif status == "registered":
        lines += _registered_lines(ctx, history)
    else:
        lines += _pending_lines(history, view, doc)
    rejects = [e for e in history.entries if e.action == "reject"]
    if status != "rejected" and rejects:
        lines.append(f"반려를 요청한 기록 {len(rejects)}건 (마지막 결과: {label_of(HISTORY_OUTCOME_LABELS, rejects[-1].outcome)})")
    if doc is not None and doc.proposal_state is not None:
        lines.append(f"온톨로지 제안 상태: {label_of(PROPOSAL_FILTER_LABELS, doc.proposal_state)}")
    return [head, *form.bullets(lines)]


def _rejected_lines(ctx: SkillContext, history: ReviewHistoryView) -> list[str]:
    entry = _last(history.entries, "reject")
    if entry is None:
        return ["반려 기록: 결정 이력에 반려 기록이 없어요"]
    when = format_local(entry.decided_at, ctx.now(), ctx.timezone)
    reason = label_of(REJECT_REASON_LABELS, entry.reject_reason) if entry.reject_reason else NO_RECORD
    return [f"반려 사유 분류: {reason}", f"반려한 사람: {form.one_line(entry.reviewer)} ({when})"]


def _registered_lines(ctx: SkillContext, history: ReviewHistoryView) -> list[str]:
    lines = [f"등록 품번: {history.part_no if history.part_no else NO_RECORD}"]
    entry = _last(history.entries, "approve")
    if entry is not None:
        lines.append(f"승인한 사람: {form.one_line(entry.reviewer)} ({format_local(entry.decided_at, ctx.now(), ctx.timezone)})")
        lines += [f"연결한 기존 품번: {entry.link_to}"] if entry.link_to else []
    return lines


def _pending_lines(history: ReviewHistoryView, view: DraftView | None, doc: DocumentView | None) -> list[str]:
    """아직 끝나지 않은 건: 단계와 서버가 계산한 승인 가능 여부·묶음·차단 사유 수(새로 판단하지 않는다)."""
    lines = [f"현재 단계: {label_of(STAGE_LABELS, doc.current_stage)}"] if doc is not None and doc.current_stage else []
    reasons = view.document.review_reasons if view is not None else None
    if reasons is not None:
        lines += [f"승인 가능 여부: {yes_no(reasons.approvable)}", f"검토 대기 묶음: {label_of(QUEUE_GROUP_LABELS, reasons.group)}"]
    if view is not None and history.status == "in_review":
        lines += [f"승인 차단 사유 {len(view.approve_blockers)}건", f"반영 전 저장분 {len(view.pending_edits)}건"]
    return lines


def _reason_lines(ctx: SkillContext, history: ReviewHistoryView, doc: DocumentView | None) -> list[str]:
    """`사유`: 검토자가 적은 메모·문서에서 온 실패 사유는 한 줄로 정리해 원문 인용임을 밝힌다(길이는 quote_max_chars)."""
    chars = ctx.quote_max_chars
    if history.status == "rejected":
        entry = _last(history.entries, "reject")
        if entry is None:
            return []
        lines = [f"검토자 메모(원문 인용): {form.one_line(entry.comment, chars) or NO_MEMO}"]
        return form.bullets([*lines, *(["메모가 서버에서 잘렸어요"] if entry.comment_truncated else [])])
    if history.status == "failed":
        reason = form.one_line(doc.failed_reason, chars) if doc is not None and doc.failed_reason else ""
        return form.bullets([f"실패 사유(원문 인용): {reason or NO_RECORD}"])
    return []


def _returned_lines(draft: Draft, history: ReviewHistoryView, limit: int, chars: int | None) -> list[str]:
    """마지막 결정이 반영되지 않았거나 되돌아왔을 때 서버가 남긴 이슈(왜 반영되지 않았는지)."""
    last = history.entries[-1] if history.entries else None
    if last is None or last.outcome not in ("returned", "not_applied", "failed"):
        return []
    lines = [form.describe([label_of(LEVEL_LABELS, i.level), i.code, form.one_line(i.message, chars)]) for i in last.returned_issues]
    shown, rest = form.shown_and_rest(lines, limit)
    rest_fact(draft, "목록에서 줄인 되돌아온 이슈 수", rest)
    return [*form.bullets(shown), *([form.more(rest)] if rest else [])]


def _history_lines(draft: Draft, ctx: SkillContext, history: ReviewHistoryView) -> list[str]:
    """결정 이력 요약: 최근 것이 앞(시각 · 행동 · 결과 · 검토자). 메모·수정 값은 싣지 않는다."""
    lines = [form.describe([format_local(e.decided_at, ctx.now(), ctx.timezone), label_of(HISTORY_ACTION_LABELS, e.action),
                            label_of(HISTORY_OUTCOME_LABELS, e.outcome), e.reviewer]) for e in reversed(history.entries)]
    shown, rest = form.shown_and_rest(lines, shown_limit(ctx))
    rest_fact(draft, "목록에서 줄인 결정 이력 수", rest)
    return [*form.bullets(shown), *([form.more(rest)] if rest else [])]


def _form(draft: Draft, ctx: SkillContext, history: ReviewHistoryView, view: DraftView | None, doc: DocumentView | None) -> list[str]:
    limit, chars = shown_limit(ctx), ctx.quote_max_chars
    blocked = view is not None and history.status == "in_review" and bool(view.approve_blockers)
    open_view = view is not None and history.status != "registered"
    blocks = [form.section("결과", _result_lines(ctx, history, view, doc)),
              form.section("사유", _reason_lines(ctx, history, doc)),
              form.section(form.count_title("차단 사유", len(view.approve_blockers)), blocker_lines(view, limit, chars, draft)) if blocked and view else "",
              issue_section(draft, view.issues, limit, chars) if open_view and view and view.issues else "",
              form.section("되돌아온 이슈", _returned_lines(draft, history, limit, chars)),
              form.section(form.count_title("결정 이력", len(history.entries)), _history_lines(draft, ctx, history))]
    return [b for b in blocks if b]


# ---------------------------------------------------------------- 헤드라인

def _headline(focus: Focus, history: ReviewHistoryView, view: DraftView | None) -> str:
    """found 첫 줄(서버 값으로 만든 해요체 한 줄). 반려를 물었는데 반려가 아니면 그렇다고 먼저 말한다."""
    no, status = history.review_no, history.status
    state = label_of(DOC_STATUS_LABELS, status)
    if status == "rejected":
        entry = _last(history.entries, "reject")
        reason = label_of(REJECT_REASON_LABELS, entry.reject_reason) if entry is not None and entry.reject_reason else None
        return f"{no} 검토 건은 반려됐어요." + (f" 사유 분류는 '{reason}'이에요." if reason else "")
    if focus == "rejection":
        return f"{no} 검토 건은 반려된 건이 아니에요(현재 상태: {state})."
    if status == "registered":
        return f"{no} 검토 건은 승인되어 등록됐어요(품번 {history.part_no})." if history.part_no else f"{no} 검토 건은 등록 완료 상태예요."
    if status == "failed":
        return f"{no} 검토 건은 처리에 실패했어요."
    reasons = view.document.review_reasons if view is not None else None
    if status == "in_review" and reasons is not None:
        return f"{no} 검토 건은 검토 대기 중이고 승인할 수 {'있어요' if reasons.approvable else '없어요'}."
    return f"{no} 검토 건은 {state} 상태예요."


__all__ = ["REJECT_REASON_LABELS", "ReviewOutcomeArgs", "ReviewOutcomeSkill", "quote"]
