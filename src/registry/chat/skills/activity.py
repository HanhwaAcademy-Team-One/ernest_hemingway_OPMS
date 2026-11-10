"""작업 내역 스킬 review_activity(PRD-chatbot 5절): 검토 건의 결정 이력(승인·반려·수정 …)을 날짜·검토자·행동으로 찾는다.

- 전체 이력을 날짜·검토자로 조회하는 읽기 통로는 없다. 문서 목록을 최신 업로드순으로 훑어(상한 settings.skills.filter_scan_rows) 결정이 있으면 갱신되는
  검토 건(updated_at이 범위 시작 이후)만 추리고, 후보 수는 settings.skills.history_scan_reviews까지 두어 건별 이력(review_history)을 읽는다.
  상한에 닿았거나 오래전에 업로드된 문서의 이력은 놓칠 수 있어서, 그럴 때는 '앞쪽 N건 안에서만 찾았어요'를 경고와 사유로 정직하게 알린다.
- 검토자 이름과 메모는 사람이 입력한 신뢰할 수 없는 문자열이다. comment·edits·discarded_edits 값은 결과에 넣지 않는다.
  검토자 이름은 facts·표 셀의 텍스트로만 나가고 링크·참조에는 쓰지 않는다(링크는 review_id ULID뿐).
- 승인 가능 여부 같은 판단은 새로 하지 않는다. 서버가 기록한 행동·결과(outcome)를 그대로 옮긴다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import Field, field_validator

from registry.chat.period import DateRange, format_local, parse_utc
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, page_size
from registry.chat.skills.labels import HISTORY_ACTION_LABELS, HISTORY_ACTION_NOUNS, HISTORY_OUTCOME_LABELS, label_of
from registry.chat.skills.when import PeriodArgs, range_of, scan_documents
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, ChatWarning, DocumentView, HistoryAction, HistoryOutcome, ReviewHistoryEntry,
)

ALL_PERIOD = "전체 기간"
NO_CONDITION = "조건 없음"
DEFAULT_WORK = "작업"  # 행동 조건이 없을 때 헤드라인이 말하는 대상


class ReviewActivityArgs(PeriodArgs):
    """작업 내역의 조건. 모두 선택이고 생략하면 무시하며, 여러 조건은 AND로 묶는다. 기간은 결정한 시각 기준이다."""

    reviewer: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="검토자 이름(대소문자 무시, 정확히 같은 이름이 있으면 그 이름만, 없으면 이름의 일부가 맞는 이름). "
                    "'홍길동 검토자의 작업 내용'·'김철수가 한 일'이면 이름만 넣는다. 생략하면 모든 검토자.")
    action: HistoryAction | None = Field(
        default=None,
        description="행동. approve=승인(승인된 건·승인한 건), reject=반려, edit=수정(수정한 건), set_class=클래스 지정, "
                    "recheck=중복 다시 확인, auto_hold=자동 보류. 생략하면 모든 행동.")
    outcome: HistoryOutcome | None = Field(
        default=None,
        description="결과. applied=반영됨(정상 반영·등록된), returned=되돌아옴(예약·등록에서 되돌아옴), not_applied=반영 안 됨, "
                    "pending=처리 중, failed=실패. '승인된 건'은 action approve와 outcome applied를 함께 쓴다. 생략하면 모든 결과.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")

    @field_validator("reviewer")
    @classmethod
    def _not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("공백만 있는 값은 쓸 수 없습니다")
        return value


@dataclass(frozen=True)
class Work:
    """결정 이력 한 줄과 그 검토 건. entry는 신뢰할 수 없는 값(reviewer·comment …)을 담지만 comment·edits는 쓰지 않는다."""

    review_id: str
    review_no: str
    entry: ReviewHistoryEntry
    decided: datetime | None


@dataclass(frozen=True)
class Found:
    """찾은 작업과 훑은 범위. complete가 아니면 앞쪽 일부만 읽은 것이다('N건 이상')."""

    works: list[Work]
    complete: bool
    reviews_read: int  # 이력을 읽은 검토 건 수
    matched_names: list[str]  # 검토자 조건에 맞은 이름(조건이 없으면 빈 목록)


class ReviewActivitySkill(ReadSkill[ReviewActivityArgs]):
    what = "작업 내역"
    spec = SkillSpec(
        skill_id="review_activity",
        description="검토 건의 결정 이력(작업 내역)을 기간·검토자·행동·결과로 찾는다. '어제 승인된 건'(action approve + outcome applied + period yesterday), "
                    "'홍길동 검토자의 작업 내용'(reviewer 홍길동), '이번 주 반려한 건'(action reject), '누가 승인했어'에 쓴다. 기간은 결정한 시각 기준이다. "
                    "건수·행동별·검토자별 건수와 해당 검토 건을 알려 준다. 업로드한 문서를 찾는 질문은 documents를 쓴다.",
        suggestion="어제 승인된 건 알려줘", input_schema=ReviewActivityArgs, data_kinds=("registry_state",))

    def read(self, args: ReviewActivityArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "review_activity", "작업 내역(결정 이력)")
        when = range_of(args, ctx)
        found = _find(ctx, args, when)
        cond = _describe(args, when)
        if not found.works:
            return draft.finish("empty", _empty_reason(draft, args, found, cond))
        size = page_size(ctx)
        start = (args.page - 1) * size
        shown = found.works[start:start + size]
        if not shown:
            return draft.finish("empty", f"{args.page}쪽에는 작업 내역이 없어요(조건에 맞는 {_count_text(found)}, 쪽당 {size}건). 앞쪽 번호로 다시 물어보세요.")
        _facts(draft, ctx, found, when)
        _partial_warning(draft, found)
        draft.table("작업 내역", ["시각", "검토 번호", "검토자", "행동", "결과"],  # 첫 열이 답 문장의 미리 보기에 쓰이므로 행마다 다른 시각이 첫 열이다
                    [_row(w, ctx) for w in shown], more=start + len(shown) < len(found.works) or not found.complete)
        reviews = list(dict.fromkeys((w.review_id, w.review_no) for w in found.works))
        for review_id, _ in reviews[:ctx.max_rows]:
            draft.ref("review", review_id)
        if len(reviews) == 1:
            draft.link("review", f"{reviews[0][1]} 검토 화면 열기", reviews[0][0])
        else:
            draft.link("documents", "처리 현황 화면 열기")
        return draft.finish(headline=_headline(args, when, found))


# ---------------------------------------------------------------- 찾기

def _history_cap(ctx: SkillContext) -> int:
    """이력을 건별로 읽는 검토 건 수 상한. 설정이 없으면 문서 목록을 훑는 상한, 그것도 없으면 표 행 상한이다."""
    return ctx.history_scan_reviews or ctx.filter_scan_rows or ctx.max_rows


def _candidates(ctx: SkillContext, when: DateRange | None) -> tuple[list[DocumentView], bool]:
    """이력을 읽을 검토 건과 '빠짐없이 훑었는가'. 결정이 있으면 검토 건이 갱신되므로 updated_at이 범위 시작 이후인 건이 후보의 상위집합이다."""
    scan = scan_documents(ctx, status=None, plan_state=None)
    picked = [d for d in scan.rows if d.review_id and not _updated_before(d, when)]
    cap = _history_cap(ctx)
    return picked[:cap], scan.complete and len(picked) <= cap


def _updated_before(doc: DocumentView, when: DateRange | None) -> bool:
    if when is None:
        return False
    moment = parse_utc(doc.updated_at)
    return moment is not None and moment < when.start_utc  # 읽을 수 없으면 거르지 않는다(추측하지 않는다)


def _find(ctx: SkillContext, args: ReviewActivityArgs, when: DateRange | None) -> Found:
    reviews, complete = _candidates(ctx, when)
    works: list[Work] = []
    for doc in reviews:
        view = ctx.source.review_history(doc.review_id)
        if view is None:
            continue
        works.extend(Work(view.review_id, view.review_no, e, parse_utc(e.decided_at)) for e in view.entries)
    names = _matching_names(args.reviewer, [w.entry.reviewer for w in works])
    kept = [w for w in works if _keeps(w, args, when, names)]
    kept.sort(key=lambda w: w.decided or datetime.min.replace(tzinfo=UTC), reverse=True)
    return Found(works=kept, complete=complete, reviews_read=len(reviews), matched_names=sorted(names) if args.reviewer else [])


def _matching_names(wanted: str | None, names: Sequence[str]) -> set[str]:
    """검토자 조건에 맞는 이름. 대소문자를 무시해 정확히 같은 이름이 있으면 그것만, 없으면 이름의 일부가 맞는 것이다."""
    if wanted is None:
        return set()
    key = wanted.strip().casefold()
    exact = {n for n in names if n.strip().casefold() == key}
    return exact or {n for n in names if key in n.casefold()}


def _keeps(work: Work, args: ReviewActivityArgs, when: DateRange | None, names: set[str]) -> bool:
    entry = work.entry
    if args.action is not None and entry.action != args.action:
        return False
    if args.outcome is not None and entry.outcome != args.outcome:
        return False
    if args.reviewer is not None and entry.reviewer not in names:
        return False
    return when is None or (work.decided is not None and when.contains(work.decided))


# ---------------------------------------------------------------- 문장·사실

def _count_text(found: Found) -> str:
    """'N건'. 앞쪽 일부만 읽었으면 'N건 이상'(전체 개수처럼 말하지 않는다)."""
    return f"{len(found.works)}건" if found.complete else f"{len(found.works)}건 이상"


def _describe(args: ReviewActivityArgs, when: DateRange | None) -> str:
    """적용한 조건을 사람이 읽는 한 줄로(예: '기간 2026-11-09(어제) · 검토자 홍길동 · 행동 승인')."""
    parts: list[str] = []
    if when is not None:
        parts.append(f"기간 {when.label_text}")
    if args.reviewer:
        parts.append(f"검토자 '{args.reviewer.strip()}'")
    if args.action:
        parts.append(f"행동 {label_of(HISTORY_ACTION_LABELS, args.action)}")
    if args.outcome:
        parts.append(f"결과 {label_of(HISTORY_OUTCOME_LABELS, args.outcome)}")
    return " · ".join(parts) if parts else NO_CONDITION


def _scope_message(found: Found) -> str:
    return (f"최근 업로드한 검토 건 앞쪽 {found.reviews_read}건 안에서만 찾았어요. "
            "오래전에 업로드한 문서의 작업 내역은 빠졌을 수 있어요.")


def _partial_warning(draft: Draft, found: Found) -> None:
    """앞쪽 일부만 읽었다는 경고(TRUNCATED_RESULT). 같은 코드는 한 번만."""
    if not found.complete and all(w.code != "TRUNCATED_RESULT" for w in draft.warnings):
        draft.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=_scope_message(found)))


def _empty_reason(draft: Draft, args: ReviewActivityArgs, found: Found, cond: str) -> str:
    """0건 사유: 조건을 그대로 보여 준다. 앞쪽 일부만 읽었으면 '없다'고 단정하지 않고 범위를 알린다."""
    lines = [f"{cond}에 맞는 작업 내역이 없어요(이력을 읽은 검토 건 {found.reviews_read}건)."] if found.complete else [
        f"{cond}에 맞는 작업 내역을 찾지 못했어요. 일부만 조회했어요.", _scope_message(found)]
    if args.reviewer and not found.matched_names:
        lines.append(f"검토자 '{args.reviewer.strip()}'와(과) 일치하는 이름이 조회한 작업 내역에 없어요.")
    if not found.complete:
        _partial_warning(draft, found)
        lines.append("기간이나 조건을 더 좁혀 다시 물어보세요.")
    return " ".join(lines)


def _headline(args: ReviewActivityArgs, when: DateRange | None, found: Found) -> str:
    """found 첫 줄: 조건에 맞는 작업 건수(앞쪽 일부만 읽었으면 'N건 이상'). 값은 facts의 '작업 건수'와 같다."""
    prefix = f"{when.phrase} " if when is not None else ""
    if args.reviewer:
        names = found.matched_names
        prefix += f"검토자 {names[0] if len(names) == 1 else args.reviewer.strip()}의 "
    noun = label_of(HISTORY_ACTION_NOUNS, args.action) if args.action else DEFAULT_WORK
    outcome = f"({label_of(HISTORY_OUTCOME_LABELS, args.outcome)})" if args.outcome else ""
    return f"{prefix}{noun}{outcome}은 {_count_text(found)}이에요."


def _facts(draft: Draft, ctx: SkillContext, found: Found, when: DateRange | None) -> None:
    works = found.works
    draft.fact("조회 기간", when.label_text if when is not None else ALL_PERIOD)
    draft.fact("작업 건수", len(works) if found.complete else _count_text(found))
    draft.fact("해당 검토 건", _review_preview(works, ctx.preview_rows or ctx.max_rows, found.complete))
    draft.fact("검토자별 건수", _reviewer_counts(works, ctx.preview_facts or ctx.max_rows))
    draft.fact("행동별 건수", _action_counts(works))
    if not found.complete:
        draft.fact("조회 범위", f"최근 업로드한 검토 건 {found.reviews_read}건만 조회(일부)")


def _action_counts(works: Sequence[Work]) -> str:
    counts = Counter(w.entry.action for w in works)
    return ", ".join(f"{label_of(HISTORY_ACTION_LABELS, a)} {counts[a]}건" for a in HISTORY_ACTION_LABELS if counts[a])


def _reviewer_counts(works: Sequence[Work], limit: int) -> str:
    """검토자별 건수: 많은 순(같으면 이름 순) 상위 limit명, 나머지는 '외 N명'. 이름은 텍스트로만 쓴다."""
    ranked = sorted(Counter(w.entry.reviewer for w in works).items(), key=lambda item: (-item[1], item[0]))
    text = ", ".join(f"{name} {count}건" for name, count in ranked[:limit])
    return text + (f" 외 {len(ranked) - limit}명" if len(ranked) > limit else "")


def _review_preview(works: Sequence[Work], limit: int, complete: bool) -> str:
    """해당 검토 건: 검토 번호를 limit개까지, 나머지는 '외 N건'. 번호는 표시용이다(키가 아니다)."""
    numbers = list(dict.fromkeys(w.review_no for w in works))
    text = ", ".join(numbers[:limit])
    if len(numbers) > limit:
        text += f" 외 {len(numbers) - limit}건" + ("" if complete else " 이상")
    return text


def _row(work: Work, ctx: SkillContext) -> list[str]:
    """표 한 줄. comment·edits는 싣지 않는다."""
    entry = work.entry
    return [format_local(entry.decided_at, ctx.now(), ctx.timezone), work.review_no, entry.reviewer,
            label_of(HISTORY_ACTION_LABELS, entry.action), label_of(HISTORY_OUTCOME_LABELS, entry.outcome)]


__all__ = ["ReviewActivityArgs", "ReviewActivitySkill"]
