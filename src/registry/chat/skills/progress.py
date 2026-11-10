"""진행 현황 스킬 4개(PRD-chatbot 5절): review_queue, review_detail, documents, document_status.

승인 가능 여부·허용 조치·차단 사유는 서버가 준 값(DraftView.allowed_actions·approve_blockers·review_reasons)을 그대로 옮긴다.
챗봇이 다시 판단하지 않는다. 검토 건·문서는 표시 번호(rv-0003·doc-0005)로도 물을 수 있지만 읽기 통로(resolve_*)로 ULID로 바꿔서만 쓰고,
참조값·링크에는 ULID만 싣는다(표시 번호는 표의 값으로만 나간다). 문서 원문, 분할안의 블록 본문, 협력사 품번은 결과에 넣지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import SOURCE_PAGE_SIZE_MAX, Draft, ReadSkill, page_size, pick_class, resolve_ref
from registry.chat.skills.labels import (
    ACTION_LABELS, AGENT_VERDICT_LABELS, DOC_STATUS_LABELS, DUPLICATE_VERDICT_LABELS, ISSUE_STAGE_LABELS, LEVEL_LABELS, PLAN_STATE_LABELS,
    QUEUE_GROUP_LABELS, SPLIT_ALLOWED_LABELS, SPLIT_DECISION_LABELS, SPLIT_RECOMMENDED_LABELS, SPLIT_USE_LABELS, STAGE_LABELS,
    STAGE_STATE_LABELS, label_of, yes_no,
)
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, QUEUE_TAB_GROUPS, ChatScalar, ChatWarning, DocStatus, DocumentView, DraftView, QueueGroup, QueueTab,
    ReviewQueueCounts, ReviewQueueQuery, SplitOptionView, SplitProposalView,
)

PlanState = Literal["proposed", "confirmed"]  # A-11 plan_state 쿼리 값


def _cond(*pairs: tuple[str, str | None]) -> str:
    shown = [f"{name} '{value}'" for name, value in pairs if value]
    return ", ".join(shown) if shown else NO_CONDITION


def _more(page_no: int, size: int, shown: int, total: int) -> bool:
    """이 쪽 뒤에 더 있는 행이 있는가."""
    return total > (page_no - 1) * size + shown


# ---------------------------------------------------------------- review_queue

ProposalFilter = Literal["none", "requested", "ready", "invalid", "failed", "accepted", "declined", "approved", "applied", "rejected"]
NO_PROPOSAL = "none"  # proposal_include·proposal_exclude에서 '제안이 없는 건'(DocumentView.proposal_state가 null)
NO_CONDITION = "조건 없음"
PARTIAL_SCAN_MESSAGE = "일부만 조회했어요. 조건에 맞는 건 수는 '이상'으로 읽어 주세요."
# 제안 요약 상태(ProposalState)와 제안 없음 -> 조건 문장에 쓰는 이름(제안 화면의 상태 문구에 맞췄다). 키가 ProposalFilter와 같음은 시험이 고정한다
PROPOSAL_FILTER_LABELS: Mapping[str, str] = {
    "none": "없음", "requested": "생성 중", "ready": "판단 대기", "invalid": "검사 실패", "failed": "생성 실패",
    "accepted": "등록 승인", "declined": "웹 반려", "approved": "원본 반영됨", "applied": "새 규칙에 반영됨", "rejected": "관리자 반려",
}


def _unique(values: list[Any]) -> list[Any]:
    return list(dict.fromkeys(values))


class ReviewQueueArgs(BaseModel):
    """검토 대기 목록의 조건. 모두 선택이고 생략하면 무시하며, 여러 조건은 AND로 묶는다(한 번의 호출로 조합한다)."""

    model_config = ConfigDict(extra="forbid")

    group: QueueGroup | None = Field(
        default=None,
        description="검토 대기 묶음 하나. class_pending=클래스 지정 필요(분류 불확실·클래스 미정), blocked=오류 해결 필요(오류로 막힘), "
                    "pending_edits=저장분 반영 필요, agent_approved=에이전트 승인, link_required=기존 품번 연결 필요, approvable=승인 가능. "
                    "여러 묶음이면 groups를 쓴다. 생략하면 전체.")
    groups: list[QueueGroup] = Field(
        default_factory=list, max_length=len(get_args(QueueGroup)),
        description="검토 대기 묶음 여러 개(OR). 값 뜻은 group과 같다. 예: '분류 불확실' = [class_pending]. 비우면 묶음 조건 없음.")
    class_code: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="이 클래스(상위 클래스면 하위 전부)만. 클래스 코드나 이름.")
    proposal_include: list[ProposalFilter] = Field(
        default_factory=list, max_length=len(get_args(ProposalFilter)),
        description="온톨로지 제안 상태가 이 중 하나인 건만(OR). ready=제안 검토 대기·판단 대기, requested=제안 생성 중, failed=생성 실패, "
                    "invalid=검사 실패, accepted=등록 승인(반영 대기), declined=웹 반려, approved=원본 반영됨, applied=새 규칙에 반영됨, "
                    "rejected=관리자 반려, none=제안이 없는 건(제안 없음·제안이 아직 없는). 비우면 조건 없음.")
    proposal_exclude: list[ProposalFilter] = Field(
        default_factory=list, max_length=len(get_args(ProposalFilter)),
        description="온톨로지 제안 상태가 이 중 하나인 건은 뺀다. 값 뜻은 proposal_include와 같다. '제안 검토 대기가 아닌·제안 판단 대기 제외' = [ready]. "
                    "같은 값이 proposal_include에도 있으면 제외가 이긴다. 비우면 조건 없음.")
    has_duplicate_candidates: bool | None = Field(
        default=None, description="true=중복 후보(기존 품번과 겹침)가 있는 건만, false=중복 후보가 없는 건만. 생략하면 무시.")
    has_blocking_errors: bool | None = Field(
        default=None, description="true=승인을 막는 오류(차단 오류)가 있는 건만, false=없는 건만. 생략하면 무시.")
    has_pending_edits: bool | None = Field(
        default=None, description="true=저장했지만 아직 반영하지 않은 수정(저장분)이 있는 건만, false=없는 건만. 생략하면 무시.")
    filename_contains: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX, description="파일명에 이 글자가 들어 있는 건만(대소문자 무시). 생략하면 무시.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")

    @field_validator("groups", "proposal_include", "proposal_exclude")
    @classmethod
    def _dedupe(cls, values: list[Any]) -> list[Any]:
        return _unique(values)

    @field_validator("filename_contains")
    @classmethod
    def _not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("공백만 있는 값은 쓸 수 없습니다")
        return value


class ReviewQueueSkill(ReadSkill[ReviewQueueArgs]):
    what = "검토 대기 목록"
    spec = SkillSpec(
        skill_id="review_queue",
        description="검토 대기(담당자 판단을 기다리는) 건의 수와 목록을 묶음별로 정리한다. 승인 가능 건수, 조치 필요·클래스 지정 필요·기존 품번 연결 "
                    "필요 건을 묻는 질문에 쓴다. 묶음·클래스·제안 상태·중복 후보·차단 오류·저장분·파일명 조건을 한 번에 조합해 걸러 볼 수 있다"
                    "(복합 조건도 이 스킬 한 번). 건 하나의 자세한 상태는 review_detail을 쓴다.",
        suggestion="검토 대기 알려줘", input_schema=ReviewQueueArgs, data_kinds=("registry_state",))

    def read(self, args: ReviewQueueArgs, ctx: SkillContext) -> SkillResult:
        code: str | None = None
        if args.class_code is not None:
            picked = pick_class(ctx, args.class_code)
            if isinstance(picked, SkillResult):
                return picked
            code = picked
        draft = Draft(ctx, "registry_state", "review_queue", "검토 대기")
        cond = _describe(args)
        if _proposal_conflict(args):
            return draft.finish("empty", f"{cond}: 제안 상태의 포함 조건이 제외 조건과 모두 겹쳐 맞는 검토 건이 없어요. 조건을 바꿔 다시 물어보세요.")
        plan = _plan(args, code)
        size = page_size(ctx)
        read = _read_filtered(ctx, plan, args.page, size) if plan.rows.active else _read_plain(ctx, plan, args.page, size)
        if read.matched == 0:
            return draft.finish("empty", _empty_reason(draft, cond, read))
        if not read.items:
            return draft.finish("empty", f"{read.page}쪽에는 검토 건이 없어요(조건에 맞는 {_matched_text(read)}, 쪽당 {read.size}건). 앞쪽 번호로 다시 물어보세요.")
        _queue_facts(draft, read, None if cond == NO_CONDITION else cond)
        draft.table("검토 대기 목록", ["검토 번호", "파일명", "묶음", "승인 가능", "차단 오류 수", "저장분 수", "사유", "중복 후보", "업로드 시각"],
                    [_queue_row(d) for d in read.items], more=read.more)
        for doc in read.items:
            draft.ref("review", doc.review_id)
        if read.matched == 1 and read.complete:
            draft.link("review", f"{read.items[0].review_no} 검토 화면 열기", read.items[0].review_id)
        else:
            draft.link("review_queue", "검토 대기 화면 열기")
        return draft.finish(headline=_queue_headline(cond, read))


def _describe(args: ReviewQueueArgs) -> str:
    """적용한 조건을 사람이 읽는 한 줄로(예: '클래스 지정 필요 · 제안 판단 대기 제외')."""
    parts: list[str] = []
    groups = _unique([*([args.group] if args.group else []), *args.groups])
    if groups:
        parts.append(" 또는 ".join(label_of(QUEUE_GROUP_LABELS, g) for g in groups))
    if args.class_code:
        parts.append(f"클래스 '{args.class_code}'")
    if args.proposal_include:
        parts.append("제안 " + " 또는 ".join(label_of(PROPOSAL_FILTER_LABELS, s) for s in args.proposal_include))
    if args.proposal_exclude:
        parts.append("제안 " + ", ".join(label_of(PROPOSAL_FILTER_LABELS, s) for s in args.proposal_exclude) + " 제외")
    for flag, name in ((args.has_duplicate_candidates, "중복 후보"), (args.has_blocking_errors, "차단 오류"), (args.has_pending_edits, "저장분")):
        if flag is not None:
            parts.append(f"{name} {'있음' if flag else '없음'}")
    if args.filename_contains:
        parts.append(f"파일명에 '{args.filename_contains}' 포함")
    return " · ".join(parts) if parts else NO_CONDITION


def _proposal_conflict(args: ReviewQueueArgs) -> bool:
    """제안 상태의 포함 목록이 있는데 제외 조건이 그 전부를 지운다(어떤 건도 맞을 수 없다)."""
    return bool(args.proposal_include) and not (set(args.proposal_include) - set(args.proposal_exclude))


@dataclass(frozen=True)
class _RowFilter:
    """서버 쿼리로 줄이지 못해 코드가 행마다 거르는 조건(AND)."""

    groups: frozenset[str] = frozenset()
    proposal_include: frozenset[str] = frozenset()
    proposal_exclude: frozenset[str] = frozenset()
    duplicates: bool | None = None
    blocking: bool | None = None
    pending: bool | None = None
    name: str | None = None  # casefold한 파일명 조각

    @property
    def active(self) -> bool:
        return bool(self.groups or self.proposal_include or self.proposal_exclude or self.name) or any(
            flag is not None for flag in (self.duplicates, self.blocking, self.pending))

    @property
    def needs_reasons(self) -> bool:
        """묶음·중복·차단·저장분은 서버가 계산한 review_reasons로만 알 수 있다."""
        return bool(self.groups) or any(flag is not None for flag in (self.duplicates, self.blocking, self.pending))

    def matches(self, doc: DocumentView) -> bool | None:
        """조건에 맞으면 True, 아니면 False. 판단에 필요한 서버 값(review_reasons)이 없으면 None(맞는다고 추측하지 않는다)."""
        proposal = doc.proposal_state or NO_PROPOSAL
        if self.proposal_include and proposal not in self.proposal_include:
            return False
        if proposal in self.proposal_exclude:
            return False
        if self.name is not None and self.name not in doc.filename.casefold():
            return False
        if not self.needs_reasons:
            return True
        r = doc.review_reasons
        if r is None:
            return None
        if self.groups and r.group not in self.groups:
            return False
        checks = ((self.duplicates, r.duplicate_count), (self.blocking, r.blocker_count), (self.pending, r.pending_edit_count))
        return all(flag is None or (count > 0) == flag for flag, count in checks)


@dataclass(frozen=True)
class _QueuePlan:
    """서버에 보내는 조건(탭·묶음·클래스)과 코드가 거르는 조건."""

    tab: QueueTab
    group: QueueGroup | None
    class_code: str | None
    rows: _RowFilter


def _plan(args: ReviewQueueArgs, class_code: str | None) -> _QueuePlan:
    """묶음이 하나(또는 한 탭의 묶음 전부)면 서버가 거르고, 나머지 조건은 행마다 코드가 거른다."""
    wanted = _unique([*([args.group] if args.group else []), *args.groups])
    tab: QueueTab = "all"
    group: QueueGroup | None = None
    in_code: frozenset[str] = frozenset(wanted)
    if len(wanted) == 1:
        group, in_code = wanted[0], frozenset()
    elif wanted:
        for name, members in QUEUE_TAB_GROUPS.items():
            if name != "all" and members == set(wanted):
                tab, in_code = cast(QueueTab, name), frozenset()
                break
    rows = _RowFilter(
        groups=in_code, proposal_include=frozenset(args.proposal_include) - frozenset(args.proposal_exclude),
        proposal_exclude=frozenset(args.proposal_exclude), duplicates=args.has_duplicate_candidates,
        blocking=args.has_blocking_errors, pending=args.has_pending_edits,
        name=args.filename_contains.strip().casefold() if args.filename_contains else None)
    return _QueuePlan(tab=tab, group=group, class_code=class_code, rows=rows)


@dataclass(frozen=True)
class _QueueRead:
    """읽은 결과. matched는 조건에 맞는 건 수이고, complete가 아니면 읽은 범위 안의 수다('N건 이상')."""

    counts: ReviewQueueCounts
    items: list[DocumentView]  # 이 쪽에 보일 행
    matched: int
    complete: bool  # 조건에 맞는 건을 빠짐없이 훑었다
    scanned: int  # 읽은 행 수
    unjudged: int  # 묶음 집계 전이라 조건을 판단하지 못한 건 수
    more: bool  # 이 쪽 뒤(또는 읽지 않은 범위)에 더 있다
    page: int
    size: int


def _query(plan: _QueuePlan, page_no: int, size: int) -> ReviewQueueQuery:
    """A-21 쿼리. 값이 없는 조건은 넘기지 않는다(계약 모델의 선택 칸에 None을 명시하지 않는다)."""
    fields: dict[str, Any] = {"page": page_no, "size": size, "tab": plan.tab}
    if plan.group is not None:
        fields["group"] = plan.group
    if plan.class_code is not None:
        fields["class_code"] = plan.class_code
    return ReviewQueueQuery(**fields)


def _read_plain(ctx: SkillContext, plan: _QueuePlan, page_no: int, size: int) -> _QueueRead:
    """서버가 모든 조건을 거른다: 서버의 쪽을 그대로 쓴다."""
    page = ctx.source.review_queue(_query(plan, page_no, size))
    return _QueueRead(counts=page.counts, items=page.items, matched=page.total, complete=True, scanned=len(page.items), unjudged=0,
                      more=_more(page.page, page.size, len(page.items), page.total), page=page.page, size=page.size)


def _read_filtered(ctx: SkillContext, plan: _QueuePlan, page_no: int, size: int) -> _QueueRead:
    """쪽을 넘기며 읽고 코드가 거른다. 읽는 행 수는 settings.skills.filter_scan_rows까지다(없으면 한 쪽)."""
    limit = ctx.filter_scan_rows if ctx.filter_scan_rows is not None else size
    read_size = min(limit, SOURCE_PAGE_SIZE_MAX)
    matched: list[DocumentView] = []
    scanned = unjudged = total = 0
    counts: ReviewQueueCounts | None = None
    for source_page in range(1, PAGE_MAX + 1):
        page = ctx.source.review_queue(_query(plan, source_page, read_size))
        counts, total = page.counts, page.total
        for doc in page.items:
            if scanned >= limit:
                break
            scanned += 1
            verdict = plan.rows.matches(doc)
            if verdict is None:
                unjudged += 1
            elif verdict:
                matched.append(doc)
        if not page.items or scanned >= limit or scanned >= total:
            break
    assert counts is not None  # 반복은 한 번 이상 돈다
    complete = scanned >= total
    start = (page_no - 1) * size
    shown = matched[start:start + size]
    return _QueueRead(counts=counts, items=shown, matched=len(matched), complete=complete, scanned=scanned, unjudged=unjudged,
                      more=len(matched) > start + len(shown) or not complete, page=page_no, size=size)


def _matched_text(read: _QueueRead) -> str:
    """'N건'. 전부 훑지 못했으면 'N건 이상'(전체 개수처럼 말하지 않는다)."""
    return f"{read.matched}건" if read.complete else f"{read.matched}건 이상"


def _partial_warning(draft: Draft, read: _QueueRead) -> None:
    """일부만 조회했다는 경고(TRUNCATED_RESULT). 같은 코드는 한 번만."""
    if not read.complete and all(w.code != "TRUNCATED_RESULT" for w in draft.warnings):
        draft.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=PARTIAL_SCAN_MESSAGE))


def _empty_reason(draft: Draft, cond: str, read: _QueueRead) -> str:
    if read.complete:
        return f"{cond}에 맞는 검토 대기 건이 없어요(검토 대기 전체 {read.counts.total}건)."
    _partial_warning(draft, read)
    return (f"{cond}에 맞는 건을 앞쪽 {read.scanned}건 안에서는 찾지 못했어요. 일부만 조회했어요"
            f"(검토 대기 전체 {read.counts.total}건). 조건을 더 좁혀 다시 물어보세요.")


def _queue_headline(cond: str, read: _QueueRead) -> str:
    """found 첫 줄: 조건에 맞는 검토 대기 건 수(전부 훑지 못했으면 'N건 이상'). 값은 facts의 '조건에 맞는 검토 건 수'와 같다."""
    if cond == NO_CONDITION:
        return f"검토 대기는 {_matched_text(read)}이에요."
    return f"조건({cond})에 맞는 검토 대기는 {_matched_text(read)}이에요."


def _queue_facts(draft: Draft, read: _QueueRead, cond: str | None) -> None:
    c = read.counts
    draft.fact("검토 대기 전체 건수", c.total)
    draft.fact("승인 가능 탭 건수", c.approvable_total)
    draft.fact("조치 필요 탭 건수", c.needs_action_total)
    counts = c.model_dump()
    for group, label in QUEUE_GROUP_LABELS.items():  # 묶음 이름이 곧 ReviewQueueCounts의 필드 이름이다
        draft.fact(f"{label} 건수", counts[group])
    draft.fact("재확인 필요 건수", c.recheck)
    if c.unsummarized:
        draft.fact("묶음 집계 전 건수", c.unsummarized)
    if cond is not None:
        draft.fact("적용한 조건", cond)
    draft.fact("조건에 맞는 검토 건 수", read.matched if read.complete else _matched_text(read))
    if not read.complete:
        draft.fact("조회 범위", f"앞쪽 {read.scanned}건만 조회(일부)")
        _partial_warning(draft, read)
    if read.unjudged:
        draft.fact("조건을 판단하지 못한 건 수(묶음 집계 전)", read.unjudged)
    draft.fact("현재 쪽", read.page)


def _queue_row(doc: DocumentView) -> list[ChatScalar]:
    r = doc.review_reasons
    top = r.top_duplicate if r else None
    return [doc.review_no, doc.filename, label_of(QUEUE_GROUP_LABELS, r.group) if r else "-", yes_no(r.approvable) if r else "-",
            r.blocker_count if r else "-", r.pending_edit_count if r else "-",
            (", ".join(item.label for item in r.reasons) if r and r.reasons else "-"),
            f"{top.part_no} {label_of(DUPLICATE_VERDICT_LABELS, top.verdict)}" if top else "-", doc.uploaded_at]


# ---------------------------------------------------------------- review_detail


class ReviewDetailArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_ref: str = Field(min_length=1, max_length=CHAT_ID_MAX, description="검토 건 번호(예 rv-0003) 또는 검토 건 식별자(review_id)")


class ReviewDetailSkill(ReadSkill[ReviewDetailArgs]):
    what = "검토 건 상세"
    spec = SkillSpec(
        skill_id="review_detail",
        description="검토 건 하나의 상태를 알려 준다: 문서·단계·클래스, 이슈, 승인 가능 여부와 승인 차단 사유, 허용 조치, 중복 후보. "
                    "특정 검토 건(예 rv-0003)이 왜 승인되지 않는지, 무엇을 해야 하는지 묻는 질문에 쓴다. 값은 서버가 계산한 그대로이며 새로 판단하지 않는다.",
        suggestion="rv-0003 승인할 수 있어?", input_schema=ReviewDetailArgs, data_kinds=("registry_state",))

    def read(self, args: ReviewDetailArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "review_detail", "검토 건 상세")
        hint = "'검토 대기 알려줘'로 검토 대기 목록을 확인할 수 있어요."
        review_id = resolve_ref(draft, ctx.source.resolve_review, args.review_ref, "검토 건", hint)
        if isinstance(review_id, SkillResult):
            return review_id
        view = ctx.source.review_detail(review_id)
        if view is None:
            return draft.finish("empty", f"검토 건 '{args.review_ref}'을(를) 찾지 못했어요. {hint}")
        _review_facts(draft, view)
        _blocker_table(draft, view)
        _issue_table(draft, view)
        _duplicate_table(draft, view)
        draft.ref("review", review_id)
        draft.ref("document", view.doc_id)
        draft.link("review", f"{view.review_no} 검토 화면 열기", review_id)
        return draft.finish(headline=_review_headline(view))


def _review_headline(d: DraftView) -> str:
    """found 첫 줄: 서버가 준 값을 그대로 옮긴다. 승인 가능 여부는 review_reasons.approvable이 있을 때만 말하고(새로 판단하지 않는다),
    없으면 서버의 승인 차단 사유 수(approve_blockers)를, 그것도 없으면 상태를 알려 드린다는 말만 한다."""
    reasons = d.document.review_reasons
    if reasons is not None:
        return f"{d.review_no} 검토 건은 승인할 수 {'있어요' if reasons.approvable else '없어요'}."
    if d.approve_blockers:
        return f"{d.review_no} 검토 건은 승인을 막는 사유가 {len(d.approve_blockers)}건 있어요."
    return f"{d.review_no} 검토 건의 상태를 알려 드려요."


def _review_facts(draft: Draft, d: DraftView) -> None:
    doc, info = d.document, d.class_info
    draft.fact("검토 번호", d.review_no)
    draft.fact("파일명", doc.filename)
    draft.fact("문서 번호", d.doc_no)
    draft.fact("문서 상태", label_of(DOC_STATUS_LABELS, doc.status))
    draft.fact("현재 단계", label_of(STAGE_LABELS, doc.current_stage))
    draft.fact("검토 라운드", d.review_round)
    draft.fact("온톨로지 버전", d.ontology_version)
    draft.fact("분류", f"{info.label} ({info.code})" if info.code else "분류 없음")
    if doc.candidate is not None:
        draft.fact("같은 문서의 후보 번호", f"{doc.candidate.candidate_no}/{doc.candidate.candidate_count}")
    _decision_facts(draft, d)
    errors = sum(1 for i in d.issues if i.level == "error")
    draft.fact("오류 이슈 수", errors)
    draft.fact("경고 이슈 수", len(d.issues) - errors)
    draft.fact("중복 후보 수", len(d.duplicates))


def _decision_facts(draft: Draft, d: DraftView) -> None:
    """승인 가능 여부·허용 조치·차단 사유: 서버 값을 그대로 옮긴다."""
    reasons = d.document.review_reasons
    if reasons is not None:
        draft.fact("승인 가능 여부", yes_no(reasons.approvable))
        draft.fact("검토 대기 묶음", label_of(QUEUE_GROUP_LABELS, reasons.group))
    draft.fact("허용 조치", ", ".join(f"{label_of(ACTION_LABELS, a)}({a})" for a in d.allowed_actions) or "없음")  # 서버 코드를 함께 보인다
    draft.fact("중복 다시 확인 가능", yes_no("recheck" in d.resume_actions))
    draft.fact("승인 차단 사유 수", len(d.approve_blockers))
    draft.fact("반영 전 저장분 수", len(d.pending_edits))
    if d.pending_edits_stale:
        draft.fact("저장분 상태", "오래됨(다시 확인 필요)")
    assessment = d.agent_assessment
    if assessment is not None:
        draft.fact("에이전트 판정", label_of(AGENT_VERDICT_LABELS, assessment.verdict))
        if assessment.reasons:
            draft.fact("사람 검토 사유", ", ".join(r.label for r in assessment.reasons))


def _blocker_table(draft: Draft, d: DraftView) -> None:
    if not d.approve_blockers:
        return
    messages = {(i.code, i.prop_key or "-"): i.message for i in d.issues if i.level == "error"}
    rows = []
    for blocker in d.approve_blockers:
        code, _, prop = blocker.partition(":")
        rows.append([blocker, code, prop or "-", messages.get((code, prop or "-"), "-")])
    draft.table("승인 차단 사유", ["차단 사유", "이슈 코드", "속성 코드", "메시지"], rows)  # 차단 사유는 서버 값 그대로(이슈코드:속성)


def _issue_table(draft: Draft, d: DraftView) -> None:
    if d.issues:
        draft.table("이슈", ["단계", "등급", "속성 코드", "이슈 코드", "메시지"],
                    [[label_of(ISSUE_STAGE_LABELS, i.stage), label_of(LEVEL_LABELS, i.level), i.prop_key or "-", i.code, i.message] for i in d.issues])


def _duplicate_table(draft: Draft, d: DraftView) -> None:
    if d.duplicates:
        draft.table("중복 후보", ["품번", "이름", "판정", "점수", "찾은 방식"],
                    [[p.part_no, p.label, label_of(DUPLICATE_VERDICT_LABELS, p.verdict), p.score,
                      "협력사 품번" if p.via == "supplier_part_no" else "핵심 속성"] for p in d.duplicates])


# ---------------------------------------------------------------- documents


class DocumentsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: DocStatus | None = Field(
        default=None,
        description="문서 상태. uploaded=시작 대기, processing=처리 중, in_review=검토 대기, needs_review=보류, "
                    "registered=등록 완료, rejected=반려, failed=실패. 생략하면 전체.")
    plan_state: PlanState | None = Field(default=None,
                                         description="분할 계획 상태. proposed=분할 확인 대기, confirmed=확인 완료. 생략하면 전체.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")


class DocumentsSkill(ReadSkill[DocumentsArgs]):
    what = "문서 목록"
    spec = SkillSpec(
        skill_id="documents",
        description="업로드한 문서의 목록과 처리 상태(시작 대기·처리 중·검토 대기·등록 완료·반려·실패)를 알려 준다. "
                    "처리 중이거나 실패한 문서가 있는지, 분할 확인이 필요한 문서가 있는지 묻는 질문에 쓴다. 문서 한 건의 단계는 document_status를 쓴다.",
        suggestion="처리 중인 문서 알려줘", input_schema=DocumentsArgs, data_kinds=("registry_state",))

    def read(self, args: DocumentsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "documents", "문서 목록")
        page = ctx.source.documents(status=args.status, plan_state=args.plan_state, page=args.page, size=page_size(ctx))
        cond = _cond(("상태", None if args.status is None else label_of(DOC_STATUS_LABELS, args.status)),
                     ("분할 계획", None if args.plan_state is None else label_of(PLAN_STATE_LABELS, args.plan_state)))
        if page.total == 0:
            return draft.finish("empty", f"{cond}에 맞는 문서가 없어요. 조건을 바꿔 다시 물어보세요.")
        if not page.items:
            return draft.finish("empty", f"{page.page}쪽에는 문서가 없어요(전체 {page.total}건, 쪽당 {page.size}건). 앞쪽 번호로 다시 물어보세요.")
        draft.fact("조건에 맞는 문서 수", page.total)
        draft.fact("현재 쪽", page.page)
        draft.table("문서 목록", ["문서 번호", "파일명", "상태", "현재 단계", "검토 번호", "품번", "실패 사유", "분할 계획", "업로드 시각"],
                    [_document_row(d) for d in page.items], more=_more(page.page, page.size, len(page.items), page.total))
        for doc in page.items:
            draft.ref("document", doc.doc_id)
        draft.link("documents", "처리 현황 화면 열기")
        return draft.finish(headline=_documents_headline(cond, page.total))


def _documents_headline(cond: str, total: int) -> str:
    """found 첫 줄: 조건에 맞는 문서 수(서버의 total)."""
    if cond == NO_CONDITION:
        return f"업로드한 문서는 {total}건이에요."
    return f"{cond}에 맞는 문서는 {total}건이에요."


def _document_row(d: DocumentView) -> list[ChatScalar]:
    return [d.doc_no, d.filename, label_of(DOC_STATUS_LABELS, d.status), label_of(STAGE_LABELS, d.current_stage), d.review_no,
            d.part_no or "-", d.failed_reason or "-", label_of(PLAN_STATE_LABELS, d.plan_state) if d.plan_state else "-", d.uploaded_at]


# ---------------------------------------------------------------- document_status


class DocumentStatusArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_ref: str = Field(min_length=1, max_length=CHAT_ID_MAX, description="문서 번호(예 doc-0005) 또는 문서 식별자(doc_id)")


class DocumentStatusSkill(ReadSkill[DocumentStatusArgs]):
    what = "문서 처리 상태"
    spec = SkillSpec(
        skill_id="document_status",
        description="문서 한 건의 처리 상태를 알려 준다: 8단계 진행, 실패 사유, 같은 문서에서 나온 후보, 분할안(분할 계획 상태·후보·권고·허용 조치). "
                    "특정 문서(예 doc-0005)가 어디까지 처리됐는지, 왜 실패했는지, 분할 확인이 필요한지 묻는 질문에 쓴다.",
        suggestion="doc-0003 상태 알려줘", input_schema=DocumentStatusArgs, data_kinds=("registry_state",))

    def read(self, args: DocumentStatusArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "document_status", "문서 처리 상태")
        hint = "'문서 목록 알려줘'로 문서 목록을 확인할 수 있어요."
        doc_id = resolve_ref(draft, ctx.source.resolve_document, args.doc_ref, "문서", hint)
        if isinstance(doc_id, SkillResult):
            return doc_id
        doc = ctx.source.document(doc_id)
        if doc is None:
            return draft.finish("empty", f"문서 '{args.doc_ref}'을(를) 찾지 못했어요. {hint}")
        split = ctx.source.split(doc_id)
        _document_facts(draft, doc)
        draft.table("처리 단계", ["단계", "상태"], [[label_of(STAGE_LABELS, s.name), label_of(STAGE_STATE_LABELS, s.state)] for s in doc.stages])
        _candidate_table(draft, doc, ctx.max_rows)
        if split is not None:
            _split_view(draft, split)
        draft.ref("document", doc_id)
        draft.ref("review", doc.review_id)
        if split is not None:
            draft.link("document_split", f"{doc.doc_no} 분할 확인 화면 열기", doc_id)
        else:
            draft.link("documents", "처리 현황 화면 열기")
        return draft.finish(headline=f"{doc.doc_no} 문서는 {label_of(DOC_STATUS_LABELS, doc.status)} 상태예요.")


def _document_facts(draft: Draft, d: DocumentView) -> None:
    draft.fact("문서 번호", d.doc_no)
    draft.fact("파일명", d.filename)
    draft.fact("상태", label_of(DOC_STATUS_LABELS, d.status))
    draft.fact("현재 단계", label_of(STAGE_LABELS, d.current_stage))
    draft.fact("검토 번호", d.review_no)
    draft.fact("검토 라운드", d.review_round)
    if d.part_no:
        draft.fact("등록 품번", d.part_no)
    if d.failed_reason:
        draft.fact("실패 사유", d.failed_reason)
    if d.duplicate_of is not None:
        draft.fact("먼저 올라온 같은 파일의 문서 번호", d.duplicate_of.doc_no)
    if d.plan_state is not None:
        draft.fact("분할 계획 상태", label_of(PLAN_STATE_LABELS, d.plan_state))
    if d.candidate is not None:
        draft.fact("같은 문서의 후보 번호", f"{d.candidate.candidate_no}/{d.candidate.candidate_count}")
    draft.fact("업로드 시각", d.uploaded_at)
    draft.fact("갱신 시각", d.updated_at)


def _candidate_table(draft: Draft, d: DocumentView, limit: int) -> None:
    if not d.candidates:
        return
    draft.table("같은 문서의 후보", ["후보 번호", "표시 이름", "검토 번호", "상태", "현재 단계", "클래스 코드", "품번"],
                [[c.candidate_no, c.label or "-", c.review_no, label_of(DOC_STATUS_LABELS, c.status), label_of(STAGE_LABELS, c.current_stage),
                  c.class_code or "-", c.part_no or "-"] for c in d.candidates])
    for candidate in d.candidates[:limit]:
        draft.ref("review", candidate.review_id)


def _split_view(draft: Draft, s: SplitProposalView) -> None:
    """분할안: 서버가 정한 계획 상태·권고·허용 조치를 옮긴다. 블록 본문(문서 원문)은 싣지 않는다."""
    draft.fact("분할안 상태", label_of(PLAN_STATE_LABELS, s.plan_state))
    draft.fact("규칙의 권고", label_of(SPLIT_RECOMMENDED_LABELS, s.recommended))
    draft.fact("분할 확인 허용 동작", ", ".join(label_of(SPLIT_ALLOWED_LABELS, a) for a in s.allowed) or "없음")
    if s.decision is not None:
        dec = s.decision
        excluded = f", 뺀 후보 {', '.join(str(n) for n in dec.exclude)}" if dec.exclude else ""
        draft.fact("분할 확인 결과", f"{label_of(SPLIT_DECISION_LABELS, dec.action)} ({label_of(SPLIT_USE_LABELS, dec.use)}){excluded}")
        draft.fact("분할 확인한 사람", dec.reviewer)
        draft.fact("분할 확인 시각", dec.decided_at)
    if s.reasons:
        draft.table("분할 확인이 필요한 이유", ["이유"], [[r.message] for r in s.reasons])
    _option_table(draft, "권장 분할 후보", s.proposal)
    _option_table(draft, "나눠 보기 후보", s.alternative)


def _option_table(draft: Draft, title: str, option: SplitOptionView | None) -> None:
    if option is not None:
        draft.table(title, ["후보 번호", "표시 이름", "블록 수"], [[c.candidate_no, c.label or "-", len(c.block_ids)] for c in option.candidates])


__all__ = ["DocumentStatusSkill", "DocumentsSkill", "ReviewDetailSkill", "ReviewQueueSkill"]
