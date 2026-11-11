"""작업 내역 스킬 review_activity(PRD-chatbot 5절): 검토 건의 결정 이력(승인·반려·수정 …)을 날짜·검토자·행동으로 찾는다.

- 읽기 통로의 review_actions가 운영 DB의 결정(review_action) 전체를 기간·검토자·행동으로 한 번에 거른다(KAN-130 S2). 문서 목록을 훑거나
  검토 건마다 이력을 읽지 않으므로 오래전에 업로드한 문서의 최근 결정도 빠지지 않는다. 결과(outcome)는 유도값이라 SQL로 못 거르므로 outcome 조건이
  있을 때만 최신 결정부터 settings.skills.history_scan_reviews건까지 따져 보고, 넘으면 그 사실을 경고와 사유로 정직하게 알린다.
- 검토자 이름 해석: 읽기 통로의 검토자 이름 목록(review_action_reviewers)에서 정확히 같은 이름(대소문자 무시)이 있으면 그것만, 없으면 일부가 맞는 이름이다.
  맞는 이름이 없으면 결정 조회를 하지 않고 일치하는 이름이 없다고 답한다.
- 검토자 이름과 메모는 사람이 입력한 신뢰할 수 없는 문자열이다. comment·edits·discarded_edits 값은 결과에 넣지 않는다.
  검토자 이름은 facts·표 셀의 텍스트로만 나가고 링크·참조에는 쓰지 않는다(링크는 review_id ULID뿐).
- 승인 가능 여부 같은 판단은 새로 하지 않는다. 서버가 기록한 행동·결과(outcome)를 그대로 옮긴다.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import Field, field_validator

from registry.chat import form
from registry.chat.activity_types import ReviewActionItem, ReviewActionPage
from registry.chat.period import DateRange, format_local
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, page_size
from registry.chat.skills.labels import HISTORY_ACTION_LABELS, HISTORY_ACTION_NOUNS, HISTORY_OUTCOME_LABELS, label_of
from registry.chat.skills.progress import rest_fact, shown_limit
from registry.chat.skills.when import PeriodArgs, range_of
from registry.contracts import CHAT_ID_MAX, PAGE_MAX, ChatWarning, HistoryAction, HistoryOutcome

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
        cond = _describe(args, when)
        names = _reviewer_names(ctx, args.reviewer)
        if args.reviewer and not names:
            return draft.finish("empty", f"{cond}에 맞는 작업 내역이 없어요. 검토자 '{args.reviewer.strip()}'와(과) 일치하는 이름이 작업 내역에 없어요.")
        size = page_size(ctx)
        found = ctx.source.review_actions(
            since=when.start_utc if when else None, until=when.end_utc_exclusive if when else None,
            reviewers=names or None, action=args.action, outcome=args.outcome, page=args.page, size=size,
            scan_limit=_scan_limit(ctx))
        if found.total == 0:
            return draft.finish("empty", _empty_reason(draft, found, cond))
        if not found.items:
            return draft.finish("empty", f"{args.page}쪽에는 작업 내역이 없어요(조건에 맞는 {_count_text(found)}, 쪽당 {size}건). 앞쪽 번호로 다시 물어보세요.")
        _facts(draft, ctx, found, when)
        _partial_warning(draft, found)
        start = (args.page - 1) * size
        draft.table("작업 내역", ["시각", "검토 번호", "검토자", "행동", "결과"],  # 첫 열이 답 문장의 미리 보기에 쓰이므로 행마다 다른 시각이 첫 열이다
                    [_row(i, ctx) for i in found.items], more=start + len(found.items) < found.total or not found.complete)
        reviews = list(dict.fromkeys((i.review_id, i.review_no) for i in found.items))
        for review_id, _ in reviews[:ctx.max_rows]:
            draft.ref("review", review_id)
        if found.reviews == 1 and len(reviews) == 1:
            draft.link("review", f"{reviews[0][1]} 검토 화면 열기", reviews[0][0])
        else:
            draft.link("documents", "처리 현황 화면 열기")
        # 검토자·기간·행동의 결정 이력은 화면이 보이지 못한다(KAN-130 S11)
        return draft.finish(headline=_headline(args, when, found, names), exact_link=False, detail=_form(draft, ctx, found, cond, start))


# ---------------------------------------------------------------- 찾기

def _scan_limit(ctx: SkillContext) -> int:
    """결과(outcome) 조건을 가리려고 최신 결정부터 따져 보는 건수 상한. 설정이 없으면 문서 목록을 훑는 상한, 그것도 없으면 표 행 상한이다."""
    return ctx.history_scan_reviews or ctx.filter_scan_rows or ctx.max_rows


def _reviewer_names(ctx: SkillContext, wanted: str | None) -> list[str]:
    """검토자 조건에 맞는 이름(조건이 없으면 빈 목록). 이름 목록은 읽기 통로에서 읽는다."""
    if wanted is None:
        return []
    known = ctx.source.review_action_reviewers(limit=ctx.filter_scan_rows or ctx.max_rows)
    return sorted(_matching_names(wanted, known))


def _matching_names(wanted: str | None, names: Sequence[str]) -> set[str]:
    """검토자 조건에 맞는 이름. 대소문자를 무시해 정확히 같은 이름이 있으면 그것만, 없으면 이름의 일부가 맞는 것이다."""
    if wanted is None:
        return set()
    key = wanted.strip().casefold()
    exact = {n for n in names if n.strip().casefold() == key}
    return exact or {n for n in names if key in n.casefold()}


# ---------------------------------------------------------------- 문장·사실

def _count_text(found: ReviewActionPage) -> str:
    """'N건'. 결과 조건을 가리려고 최신 결정 일부만 따졌으면 'N건 이상'(전체 개수처럼 말하지 않는다)."""
    return f"{found.total}건" if found.complete else f"{found.total}건 이상"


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


def _scope_message(found: ReviewActionPage) -> str:
    return (f"결과 조건을 가리려고 최신 결정 {found.scanned}건까지만 따져 봤어요. "
            "그보다 오래된 결정은 빠졌을 수 있어요.")


def _partial_warning(draft: Draft, found: ReviewActionPage) -> None:
    """최신 결정 일부만 따졌다는 경고(TRUNCATED_RESULT). 같은 코드는 한 번만."""
    if not found.complete and all(w.code != "TRUNCATED_RESULT" for w in draft.warnings):
        draft.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=_scope_message(found)))


def _empty_reason(draft: Draft, found: ReviewActionPage, cond: str) -> str:
    """0건 사유: 조건을 그대로 보여 준다. 일부만 따졌으면 '없다'고 단정하지 않고 범위를 알린다."""
    if found.complete:
        return f"{cond}에 맞는 작업 내역이 없어요."
    _partial_warning(draft, found)
    return f"{cond}에 맞는 작업 내역을 찾지 못했어요. 일부만 조회했어요. {_scope_message(found)} 기간이나 조건을 더 좁혀 다시 물어보세요."


def _headline(args: ReviewActivityArgs, when: DateRange | None, found: ReviewActionPage, names: Sequence[str]) -> str:
    """found 첫 줄: 조건에 맞는 작업 건수(일부만 따졌으면 'N건 이상'). 값은 facts의 '작업 건수'와 같다."""
    prefix = f"{when.phrase} " if when is not None else ""
    if args.reviewer:
        prefix += f"검토자 {names[0] if len(names) == 1 else args.reviewer.strip()}의 "
    noun = label_of(HISTORY_ACTION_NOUNS, args.action) if args.action else DEFAULT_WORK
    outcome = f"({label_of(HISTORY_OUTCOME_LABELS, args.outcome)})" if args.outcome else ""
    return f"{prefix}{noun}{outcome}은 {_count_text(found)}이에요."


def _facts(draft: Draft, ctx: SkillContext, found: ReviewActionPage, when: DateRange | None) -> None:
    draft.fact("조회 기간", when.label_text if when is not None else ALL_PERIOD)
    draft.fact("작업 건수", found.total if found.complete else _count_text(found))
    draft.fact("해당 검토 건", _review_preview(found, ctx.preview_rows or ctx.max_rows))
    draft.fact("검토자별 건수", _reviewer_counts(found.by_reviewer, ctx.preview_facts or ctx.max_rows))
    draft.fact("행동별 건수", _action_counts(found.by_action))
    if not found.complete:
        draft.fact("조회 범위", f"최신 결정 {found.scanned}건만 따져 봄(일부)")


def _form(draft: Draft, ctx: SkillContext, found: ReviewActionPage, cond: str, start: int) -> list[str]:
    """상세 양식(KAN-130 S13): 작업 내역 -> 조건 -> 행동별 건수 -> 검토자별 건수 -> 조회 범위. 값은 위 사실·표와 같다.
    행동·검토자가 하나뿐이면 건수 섹션은 제목의 건수와 같은 말이라 싣지 않는다."""
    shown, rest = form.shown_and_rest(found.items, shown_limit(ctx), found.total - start)
    rest_fact(draft, "목록에서 줄인 작업 건수", rest)
    items = [form.item(i.review_no, [format_local(i.entry.decided_at, ctx.now(), ctx.timezone), label_of(HISTORY_ACTION_LABELS, i.entry.action),
                                     label_of(HISTORY_OUTCOME_LABELS, i.entry.outcome), i.entry.reviewer]) for i in shown]
    if rest:
        items.append(form.more(rest) if found.complete else form.more_at_least(rest))
    actions = [f"{label_of(HISTORY_ACTION_LABELS, a)} {found.by_action[a]}건" for a in HISTORY_ACTION_LABELS if found.by_action.get(a)]
    blocks = [form.section(f"작업 내역 ({_count_text(found)})", items),
              form.section("조건", form.bullets([cond]) if cond != NO_CONDITION else []),
              form.section("행동별 건수", form.bullets(actions) if len(found.by_action) > 1 else []),
              form.section("검토자별 건수", _reviewer_lines(found.by_reviewer, ctx)),
              form.section("조회 범위", form.bullets([_scope_message(found)]) if not found.complete else [])]
    return [b for b in blocks if b]


def _reviewer_lines(counts: dict[str, int], ctx: SkillContext) -> list[str]:
    """검토자별 건수(검토자가 둘 이상일 때): 사실과 같은 상한·순서(많은 순, 같으면 이름 순), 나머지는 `외 N명`. 이름은 텍스트로만 쓴다."""
    if len(counts) < 2:
        return []
    limit = ctx.preview_facts or ctx.max_rows
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    lines = form.bullets(f"{name} {count}건" for name, count in ranked[:limit])
    return [*lines, *([f"외 {len(ranked) - limit}명"] if len(ranked) > limit else [])]


def _action_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{label_of(HISTORY_ACTION_LABELS, a)} {counts[a]}건" for a in HISTORY_ACTION_LABELS if counts.get(a))


def _reviewer_counts(counts: dict[str, int], limit: int) -> str:
    """검토자별 건수: 많은 순(같으면 이름 순) 상위 limit명, 나머지는 '외 N명'. 이름은 텍스트로만 쓴다."""
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    text = ", ".join(f"{name} {count}건" for name, count in ranked[:limit])
    return text + (f" 외 {len(ranked) - limit}명" if len(ranked) > limit else "")


def _review_preview(found: ReviewActionPage, limit: int) -> str:
    """해당 검토 건: 이 쪽에 나온 검토 번호를 limit개까지, 나머지는 '외 N건'(전체 검토 건 수 기준). 번호는 표시용이다(키가 아니다)."""
    numbers = list(dict.fromkeys(i.review_no for i in found.items))
    text = ", ".join(numbers[:limit])
    rest = found.reviews - len(numbers[:limit])
    if rest > 0:
        text += f" 외 {rest}건" + ("" if found.complete else " 이상")
    return text


def _row(item: ReviewActionItem, ctx: SkillContext) -> list[str]:
    """표 한 줄. comment·edits는 싣지 않는다."""
    entry = item.entry
    return [format_local(entry.decided_at, ctx.now(), ctx.timezone), item.review_no, entry.reviewer,
            label_of(HISTORY_ACTION_LABELS, entry.action), label_of(HISTORY_OUTCOME_LABELS, entry.outcome)]


__all__ = ["ReviewActivityArgs", "ReviewActivitySkill"]
