"""진행 현황 스킬 4개(PRD-chatbot 5절): review_queue, review_detail, documents, document_status.

승인 가능 여부·허용 조치·차단 사유는 서버가 준 값(DraftView.allowed_actions·approve_blockers·review_reasons)을 그대로 옮긴다.
챗봇이 다시 판단하지 않는다. 검토 건·문서는 표시 번호(rv-0003·doc-0005)로도 물을 수 있지만 읽기 통로(resolve_*)로 ULID로 바꿔서만 쓰고,
참조값·링크에는 ULID만 싣는다(표시 번호는 표의 값으로만 나간다). 문서 원문, 분할안의 블록 본문, 협력사 품번은 결과에 넣지 않는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from registry.agent_review import AGENT_REASONS
from registry.chat import form
from registry.chat.period import DateRange, format_local, parse_utc
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import SOURCE_PAGE_SIZE_MAX, Draft, ReadSkill, match_property, page_size, pick_class, resolve_ref
from registry.chat.skills.labels import (
    ACTION_LABELS, AGENT_VERDICT_LABELS, DOC_FILTER_LABELS, DOC_STATUS_LABELS, DUPLICATE_VERDICT_LABELS, ISSUE_STAGE_LABELS, LEVEL_LABELS,
    PLAN_STATE_LABELS, QUEUE_GROUP_LABELS, QUEUE_TAB_LABELS, SPLIT_ALLOWED_LABELS, SPLIT_DECISION_LABELS, SPLIT_RECOMMENDED_LABELS,
    SPLIT_USE_LABELS, STAGE_LABELS, STAGE_STATE_LABELS, label_of, yes_no,
)
from registry.chat.skills.links import add_filtered_link, build_query
from registry.chat.skills.when import DocumentScan, PeriodArgs, failed_document, range_of, scan_documents
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, QUEUE_TAB_GROUPS, AgentVerdict, ChatScalar, ChatWarning, DocStatus, DocumentView, DraftView, IssueView, QueueGroup, QueueOrder, QueueTab,
    DuplicatePreview, ReviewQueueCounts, ReviewQueueQuery, ReviewReasons, SplitOptionView, SplitProposalView,
)

APPROVABLE_WORD = "승인 가능"  # 묶음 이름이 이미 승인 가능이면 같은 말을 다시 붙이지 않는다(QUEUE_GROUP_LABELS의 approvable)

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
    agent: AgentVerdict | None = Field(default=None, description="에이전트 판정 필터(agent_approved=승인, needs_human=사람 검토 필요).")
    agent_reason: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="에이전트가 넘긴 사유 코드. 확정 중복 없이 의심 중복만=suspected_only.")
    has_duplicate_candidates: bool | None = Field(
        default=None, description="true=중복 후보(기존 품번과 겹침)가 있는 건만, false=중복 후보가 없는 건만. 생략하면 무시.")
    has_blocking_errors: bool | None = Field(
        default=None, description="true=승인을 막는 오류(차단 오류)가 있는 건만, false=없는 건만. 생략하면 무시.")
    has_pending_edits: bool | None = Field(
        default=None, description="true=저장했지만 아직 반영하지 않은 수정(저장분)이 있는 건만, false=없는 건만. 생략하면 무시.")
    filename_contains: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX, description="파일명에 이 글자가 들어 있는 건만(대소문자 무시). 생략하면 무시.")
    order: QueueOrder | None = Field(
        default=None, description="정렬. oldest=오래된 순(서버 기본), newest=최근 순(최근에 올린 것부터). 생략하면 오래된 순.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")

    @field_validator("groups", "proposal_include", "proposal_exclude")
    @classmethod
    def _dedupe(cls, values: list[Any]) -> list[Any]:
        return _unique(values)

    @field_validator("filename_contains", "agent_reason")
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
        agent_codes = _agent_reason_codes(args.agent_reason)
        if args.agent_reason and not agent_codes:
            return draft.finish("empty", f"에이전트 사유 '{args.agent_reason.strip()}'을(를) 찾지 못했어요. 알려진 사유: {_known_agent_reasons()}")
        cond = _describe(args, agent_codes)
        if _proposal_conflict(args):
            return draft.finish("empty", f"{cond}: 제안 상태의 포함 조건이 제외 조건과 모두 겹쳐 맞는 검토 건이 없어요. 조건을 바꿔 다시 물어보세요.")
        plan = _plan(args, code, agent_codes)
        size = page_size(ctx)
        read = _read_filtered(ctx, plan, args.page, size) if plan.rows.active else _read_plain(ctx, plan, args.page, size)
        if read.matched == 0:
            exact = _queue_link(draft, plan, read)  # 비어 있어도 (필터된) 검토 대기 화면이 그 내용이다(KAN-130 S11)
            return draft.finish("empty", _empty_reason(draft, cond, read), exact_link=exact)
        if not read.items:
            return draft.finish("empty", f"{read.page}쪽에는 검토 건이 없어요(조건에 맞는 {_matched_text(read)}, 쪽당 {read.size}건). 앞쪽 번호로 다시 물어보세요.")
        _queue_facts(draft, read, None if cond == NO_CONDITION else cond)
        draft.table("검토 대기 목록", ["검토 번호", "파일명", "묶음", "승인 가능", "차단 오류 수", "저장분 수", "사유", "중복 후보", "업로드 시각", "업로드 시각(현지)",
                                   "에이전트 판정", "에이전트 사유", "닮은 품번 점수", "에이전트 근거"],
                    [_queue_row(d, ctx) for d in read.items], more=read.more)
        for doc in read.items:
            draft.ref("review", doc.review_id)
        exact = _queue_link(draft, plan, read)
        return draft.finish(headline=_queue_headline(cond, read), exact_link=exact, detail=_queue_form(draft, ctx, read, cond))


QUEUE_LINK_LABEL = "검토 대기 화면 열기"
QUEUE_FILTER_SUFFIX = " 건 보기"
ALL_TAB = "all"  # 탭 기본값(주소에 싣지 않는다)
QUEUE_ORDER_LABELS: Mapping[str, str] = {"oldest": "오래된 순", "newest": "최근 순"}  # 검토 대기 화면의 정렬 이름(web/src/pages/queue/query.ts ORDER_LABELS)


def _queue_query(plan: _QueuePlan) -> dict[str, str] | None:
    """화면이 표현할 수 있는 조건(탭·묶음·클래스)의 주소 매개변수. 코드가 행마다 거른 조건이 하나라도 있거나 걸 조건이 없으면 None."""
    if plan.rows.active:
        return None
    return build_query("review_queue", {"tab": None if plan.tab == ALL_TAB else plan.tab, "group": plan.group, "class": plan.class_code,
                                        "order": plan.order})


def _queue_link(draft: Draft, plan: _QueuePlan, read: _QueueRead) -> bool:
    """이동 링크 정책. 화면이 표현할 수 있는 조건이 있으면 **건수와 상관없이** 그 조건이 걸린 목록 링크를 낸다(맞는 건이 한 건이어도 그 건의 상세가
    아니라 조건이 걸린 목록으로 보낸다: 사용자가 '조건 검색'을 기대하기 때문이다). 조건이 없거나 화면이 표현하지 못하는 조건
    (제안 상태·중복 후보·파일명·묶음 여럿)이면 기존 규칙이다: 한 건이면 그 검토 화면, 여럿이면 query 없는 목록.

    돌려주는 값은 링크가 맞는 건을 정확히 담는지(바로 이동해도 되는지)다(KAN-130): 조건이 화면 필터로 다 표현됐거나 한 건의 상세면 True,
    코드가 따로 거른 조건이 있어 query 없는 목록으로만 보내면 False(이동한 화면이 답보다 넓은 결과를 보인다). 쪽 번호(2쪽 이상)는 주소에 싣지 못해 False다."""
    query = _queue_query(plan)
    first_page = read.page == 1
    if query is not None:
        _filtered_queue_link(draft, plan, query)
        return first_page
    if read.matched == 1 and read.complete:
        draft.link("review", f"{read.items[0].review_no} 검토 화면 열기", read.items[0].review_id)
        return True
    draft.link("review_queue", QUEUE_LINK_LABEL)
    no_screen_condition = plan.group is None and plan.class_code is None and plan.tab == ALL_TAB and plan.order is None
    return first_page and not plan.rows.active and no_screen_condition


def _filtered_queue_link(draft: Draft, plan: _QueuePlan, query: dict[str, str]) -> None:
    """조건이 걸린 검토 대기 링크. 라벨에 조건을 쓴다."""
    parts = [*([label_of(QUEUE_TAB_LABELS, plan.tab)] if plan.tab != ALL_TAB else []),
             *([label_of(QUEUE_GROUP_LABELS, plan.group)] if plan.group else []),
             *([f"클래스 '{plan.class_code}'"] if plan.class_code else []),
             *([QUEUE_ORDER_LABELS[plan.order]] if plan.order else [])]
    add_filtered_link(draft, "review_queue", " · ".join(parts) + QUEUE_FILTER_SUFFIX, query)


def _agent_reason_codes(text: str | None) -> frozenset[str]:
    """에이전트 사유 인자를 사유 코드표(AGENT_REASONS)의 코드로 푼다. 코드나 문구(공백 무시, 일부 포함)가 맞는 코드 전부. 없으면 빈 집합."""
    if text is None:
        return frozenset()
    return frozenset(code for code, _ in match_property(list(AGENT_REASONS.items()), text, lambda i: i[0], lambda i: i[1]))


def _known_agent_reasons() -> str:
    return ", ".join(f"{code}({label})" for code, label in AGENT_REASONS.items())


def _describe(args: ReviewQueueArgs, agent_codes: frozenset[str] = frozenset()) -> str:
    """적용한 조건을 사람이 읽는 한 줄로(예: '클래스 지정 필요 · 제안 판단 대기 제외')."""
    parts: list[str] = []
    groups = _unique([*([args.group] if args.group else []), *args.groups])
    if groups:
        parts.append(" 또는 ".join(label_of(QUEUE_GROUP_LABELS, g) for g in groups))
    if args.class_code:
        parts.append(f"클래스 '{args.class_code}'")
    if args.agent:
        parts.append(f"에이전트 판정 {label_of(AGENT_VERDICT_LABELS, args.agent)}")
    if agent_codes:
        parts.append("에이전트 사유 " + " 또는 ".join(AGENT_REASONS[c] for c in AGENT_REASONS if c in agent_codes))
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
    agent: str | None = None  # 에이전트 판정(verdict)
    agent_reasons: frozenset[str] = frozenset()  # 에이전트 사유 코드(하나라도 있으면 맞다)

    @property
    def active(self) -> bool:
        return bool(self.groups or self.proposal_include or self.proposal_exclude or self.name or self.agent or self.agent_reasons) or any(
            flag is not None for flag in (self.duplicates, self.blocking, self.pending))

    @property
    def needs_reasons(self) -> bool:
        """묶음·중복·차단·저장분·에이전트 판정은 서버가 계산한 review_reasons로만 알 수 있다."""
        return bool(self.groups or self.agent or self.agent_reasons) or any(flag is not None for flag in (self.duplicates, self.blocking, self.pending))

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
        if self.agent or self.agent_reasons:
            verdict = r.agent_assessment
            if verdict is None:  # 서버가 에이전트 판정을 싣지 않은 건은 맞는지 알 수 없다(맞는다고 추측하지 않는다)
                return None
            if self.agent and verdict.verdict != self.agent:
                return False
            if self.agent_reasons and not self.agent_reasons & {reason.code for reason in verdict.reasons}:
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
    order: QueueOrder | None = None  # 정렬(None이면 서버 기본인 오래된 순)


def _plan(args: ReviewQueueArgs, class_code: str | None, agent_codes: frozenset[str] = frozenset()) -> _QueuePlan:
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
        name=args.filename_contains.strip().casefold() if args.filename_contains else None, agent=args.agent, agent_reasons=agent_codes)
    return _QueuePlan(tab=tab, group=group, class_code=class_code, rows=rows, order=args.order)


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
    if plan.order is not None:
        fields["order"] = plan.order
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


def _queue_row(doc: DocumentView, ctx: SkillContext) -> list[ChatScalar]:
    r = doc.review_reasons
    top = r.top_duplicate if r else None
    a = r.agent_assessment if r else None
    return [doc.review_no, doc.filename, label_of(QUEUE_GROUP_LABELS, r.group) if r else "-", yes_no(r.approvable) if r else "-",
            r.blocker_count if r else "-", r.pending_edit_count if r else "-",
            (", ".join(item.label for item in r.reasons) if r and r.reasons else "-"),
            f"{top.part_no} {label_of(DUPLICATE_VERDICT_LABELS, top.verdict)}" if top else "-", doc.uploaded_at,
            format_local(doc.uploaded_at, ctx.now(), ctx.timezone),
            label_of(AGENT_VERDICT_LABELS, a.verdict) if a else "-", ", ".join(x.label for x in a.reasons) if a and a.reasons else "-",
            f"{top.score:.2f}" if top else "-", " / ".join(a.basis) if a and a.basis else "-"]


# ---- 상세 양식(KAN-130 S13): 값은 위 facts·표에서 코드가 옮긴 것뿐이다. 중요한 것부터: 목록 -> 조건 -> 묶음별 건수 -> 조회 범위


def shown_limit(ctx: SkillContext) -> int:
    """양식이 한 목록에서 보이는 항목 수 상한: 답 문장이 표에서 미리 보여 주는 행 수(settings.call.answer_preview_rows). 없으면 표 행 상한."""
    return ctx.preview_rows or ctx.max_rows


def rest_fact(draft: Draft, label: str, rest: int) -> None:
    """`외 N건`의 N을 근거로 남긴다(보이지 못한 수는 코드가 센 값이다)."""
    if rest > 0:
        draft.fact(label, rest)


def count_lines(counts: ReviewQueueCounts) -> list[str]:
    """검토 대기 집계(서버가 센 값)의 줄: 전체와 탭 건수, 0이 아닌 묶음별 건수(화면의 묶음 순서), 재확인·집계 전 건수."""
    dumped = counts.model_dump()
    lines = [f"전체 {counts.total}건 (승인 가능 탭 {counts.approvable_total}건 · 조치 필요 탭 {counts.needs_action_total}건)"]
    lines += [f"{label} {dumped[group]}건" for group, label in QUEUE_GROUP_LABELS.items() if dumped[group]]
    if counts.recheck:
        lines.append(f"재확인 필요 {counts.recheck}건")
    if counts.unsummarized:
        lines.append(f"묶음 집계 전 {counts.unsummarized}건")
    return lines


def reason_labels(r: ReviewReasons) -> list[str]:
    """검토 사유의 서버 값: 에이전트가 사람 검토로 넘긴 사유 라벨(에이전트 사유) + 대표 이슈 라벨(등급). 그대로 옮긴다."""
    agent = [x.label for x in r.agent_assessment.reasons if x.kind == "agent"] if r.agent_assessment is not None else []
    return [*agent, *(f"{i.label}({label_of(LEVEL_LABELS, i.level)})" for i in r.reasons)]


def similar_text(top: DuplicatePreview) -> str:
    """가장 닮은 기존 품번: `P-00000000001 (점수 1.00 · 중복 의심)`. 점수는 소수 둘째 자리(표의 `닮은 품번 점수`와 같다)."""
    return f"{top.part_no} (점수 {top.score:.2f} · {label_of(DUPLICATE_VERDICT_LABELS, top.verdict)})"


def _queue_item(doc: DocumentView, ctx: SkillContext) -> str:
    """검토 번호 줄 + 설명 줄 둘: ① 파일명·묶음·승인 가능·차단 오류·저장분·업로드 시각 ② 검토 사유·닮은 품번·에이전트 근거. 서버의 review_reasons를 그대로 옮긴다."""
    r, chars = doc.review_reasons, ctx.quote_max_chars
    first = [form.one_line(doc.filename, chars)]
    second: list[str] = []
    if r is not None:
        group = label_of(QUEUE_GROUP_LABELS, r.group)
        first += [group, APPROVABLE_WORD if r.approvable and group != APPROVABLE_WORD else ""]
        first += [f"차단 오류 {r.blocker_count}건" if r.blocker_count else "", f"저장분 {r.pending_edit_count}건" if r.pending_edit_count else ""]
        why = form.one_line(", ".join(reason_labels(r)), chars)
        second = [f"검토 사유 {why}" if why else "", f"닮은 품번 {similar_text(r.top_duplicate)}" if r.top_duplicate is not None else ""]
        if r.agent_assessment is not None and r.agent_assessment.basis:
            second.append(f"근거 {form.one_line(' / '.join(r.agent_assessment.basis), chars)}")
    first.append(f"업로드 {format_local(doc.uploaded_at, ctx.now(), ctx.timezone)}")
    lines = [form.describe(first), form.describe(second)]
    return "\n".join([form.one_line(doc.review_no), *(line for line in lines if line)])


def _agent_block(draft: Draft, ctx: SkillContext, items: Sequence[DocumentView], complete_page: bool) -> str:
    """`에이전트 판정`: 보인 건의 판정별 건수와 사유 라벨별 건수(서버 값을 센 것). 판정이 실린 건이 없으면 섹션이 없다.
    쪽이 조건에 맞는 건 전부가 아니면 제목에 이 쪽 기준임을 밝힌다."""
    assessed = [d.review_reasons.agent_assessment for d in items if d.review_reasons is not None and d.review_reasons.agent_assessment is not None]
    if not assessed:
        return ""
    verdicts = Counter(a.verdict for a in assessed)
    reasons = Counter(x.label for a in assessed for x in a.reasons)
    verdict_text = " · ".join(f"{label} {verdicts[v]}건" for v, label in AGENT_VERDICT_LABELS.items() if verdicts[v])
    ranked = sorted(reasons.items(), key=lambda item: -item[1])  # 안정 정렬: 같은 건수는 처음 나온 순서
    shown, rest = form.shown_and_rest([f"{label} {count}건" for label, count in ranked], shown_limit(ctx))
    rest_fact(draft, "목록에서 줄인 에이전트 사유 수", rest)
    draft.fact("에이전트 판정별 건수", verdict_text)
    if reasons:
        draft.fact("에이전트 사유별 건수", " · ".join(f"{label} {count}건" for label, count in ranked))
    lines = [*form.bullets([verdict_text, *shown]), *([form.more(rest)] if rest else [])]
    return form.section("에이전트 판정" if complete_page else f"에이전트 판정 (이 쪽 {len(assessed)}건 기준)", lines)


def _queue_form(draft: Draft, ctx: SkillContext, read: _QueueRead, cond: str) -> list[str]:
    shown, rest = form.shown_and_rest(read.items, shown_limit(ctx), read.matched - (read.page - 1) * read.size)
    rest_fact(draft, "목록에서 줄인 검토 건 수", rest)
    title = f"검토 대기 ({_matched_text(read)})"
    items = [_queue_item(d, ctx) for d in shown]
    if rest and read.complete:
        items.append(form.more(rest))
    elif rest:
        items.append(form.more_at_least(rest))
    blocks = [form.section(title, items), _agent_block(draft, ctx, read.items, read.complete and len(read.items) == read.matched)]
    if cond != NO_CONDITION:
        blocks.append(form.section("조건", form.bullets([cond])))
    blocks.append(form.section("묶음별 건수", form.bullets(count_lines(read.counts))))
    if not read.complete:
        blocks.append(form.section("조회 범위", form.bullets([PARTIAL_SCAN_MESSAGE])))
    return [b for b in blocks if b]


# ---------------------------------------------------------------- review_detail

NO_RECORD = "기록 없음"
FAILURE_LABEL = "실패 사유(처리 중 서버가 남긴 문장, 원문 인용)"
NO_DRAFT = "아직 없음"
NO_DRAFT_NOTE = "승인 가능 여부·차단 사유·허용 조치는 담당자 검토 단계에서 검토 초안이 만들어진 뒤에 볼 수 있어요."
# 실패한 건은 기다려도 초안이 생기지 않아 '아직'·'만들어진 뒤에'라고 하지 않는다
NO_DRAFT_FAILED = "없음"
NO_DRAFT_FAILED_NOTE = "검토 초안이 없어 승인 가능 여부·차단 사유·허용 조치는 볼 수 없어요."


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
            return _without_draft(draft, ctx, args.review_ref, review_id, hint)
        _review_facts(draft, view)
        _blocker_table(draft, view)
        _issue_table(draft, view)
        _duplicate_table(draft, view)
        draft.ref("review", review_id)
        draft.ref("document", view.doc_id)
        draft.link("review", f"{view.review_no} 검토 화면 열기", review_id)
        return draft.finish(headline=_review_headline(view), detail=_review_form(draft, ctx, view))


def _without_draft(draft: Draft, ctx: SkillContext, ref: str, review_id: str, hint: str) -> SkillResult:
    """번호는 풀렸지만 검토 초안(payload)이 아직 없는 건(시작 대기·처리 중·검토 전에 실패, KAN-135).
    초안이 없다는 404를 읽기 통로가 None으로 돌려주므로, 결정 이력으로 건이 있는지 다시 본다. 이력도 없으면 정말 없는 건이다.
    승인 가능 여부·차단 사유·허용 조치는 초안에서만 오는 서버 값이라 말하지 않는다(새로 판단하지 않는다).
    실패한 건이면 실패 사유(문서에서 온 문장)를 review_outcome과 같은 방법으로 찾아 원문 인용으로 싣는다.
    실패한 건은 기다려도 초안이 생기지 않으므로 '아직 없다'가 아니라 '없다'고 말한다."""
    history = ctx.source.review_history(review_id)
    if history is None:
        return draft.finish("empty", f"검토 건 '{ref}'을(를) 찾지 못했어요. {hint}")
    status = label_of(DOC_STATUS_LABELS, history.status)
    failed = history.status == "failed"
    doc = failed_document(ctx, review_id) if failed else None
    reason = form.one_line(doc.failed_reason, ctx.quote_max_chars) if doc is not None and doc.failed_reason else ""
    draft.fact("검토 번호", history.review_no)
    draft.fact("현재 상태", status)
    draft.fact("검토 초안", NO_DRAFT_FAILED if failed else NO_DRAFT)
    if failed:
        draft.fact(FAILURE_LABEL, reason or NO_RECORD)
        if doc is not None and doc.current_stage:
            draft.fact("실패한 단계", label_of(STAGE_LABELS, doc.current_stage))
    draft.ref("review", review_id)
    if doc is not None:
        draft.ref("document", doc.doc_id)
    draft.link("documents", "처리 현황 화면 열기")
    lines = [f"현재 상태 {status}", *([f"실패 사유(원문 인용): {reason or NO_RECORD}"] if failed else []),
             NO_DRAFT_FAILED_NOTE if failed else NO_DRAFT_NOTE, f"결과와 이력은 '{history.review_no} 결과 알려줘'로 물어볼 수 있어요."]
    yet = "" if failed else "아직 "
    return draft.finish(headline=f"{history.review_no} 검토 건은 {yet}검토 초안이 없어요(현재 상태: {status}).",
                        detail=[form.section(history.review_no, form.bullets(lines))])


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
        if assessment.basis:
            draft.fact("에이전트 판정 근거", " / ".join(assessment.basis))
        if assessment.link_to:
            draft.fact("에이전트가 연결하려는 기존 품번", assessment.link_to)
    if reasons is not None and reasons.reasons:
        draft.fact("검토 사유(대표 이슈)", ", ".join(f"{i.label}({label_of(LEVEL_LABELS, i.level)}) {i.count}건" for i in reasons.reasons))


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


def blocker_lines(d: DraftView, limit: int, max_chars: int | None, draft: Draft) -> list[str]:
    """승인을 막는 사유(서버의 approve_blockers 그대로) 줄: `이슈코드:속성: 메시지`. 메시지는 이슈의 문장이다."""
    messages = {(i.code, i.prop_key or "-"): i.message for i in d.issues if i.level == "error"}
    lines: list[str] = []
    for blocker in d.approve_blockers:
        code, _, prop = blocker.partition(":")
        message = form.one_line(messages.get((code, prop or "-"), ""), max_chars)
        lines.append(f"{blocker}: {message}" if message else blocker)
    shown, rest = form.shown_and_rest(lines, limit)
    rest_fact(draft, "목록에서 줄인 승인 차단 사유 수", rest)
    return [*form.bullets(shown), *([form.more(rest)] if rest else [])]


def issue_section(draft: Draft, issues: Sequence[IssueView], limit: int, max_chars: int | None) -> str:
    """`■ 이슈 (오류 N건 · 경고 N건)`: 오류가 먼저, 한 줄에 등급·단계·이슈 코드(:속성)·메시지. 값은 이슈 표와 같다."""
    ranked = sorted(issues, key=lambda i: i.level != "error")  # 안정 정렬: 오류를 앞에 둬 상한에 가려지지 않게 한다
    lines = [form.describe([label_of(LEVEL_LABELS, i.level), label_of(ISSUE_STAGE_LABELS, i.stage), f"{i.code}:{i.prop_key}" if i.prop_key else i.code,
                            form.one_line(i.message, max_chars)]) for i in ranked]
    shown, rest = form.shown_and_rest(lines, limit)
    rest_fact(draft, "목록에서 줄인 이슈 수", rest)
    errors = sum(1 for i in issues if i.level == "error")
    return form.section(f"이슈 (오류 {errors}건 · 경고 {len(issues) - errors}건)", [*form.bullets(shown), *([form.more(rest)] if rest else [])])


def _approval_lines(d: DraftView, limit: int, max_chars: int | None, draft: Draft) -> list[str]:
    """`승인할 수 있나요`: 서버 값(승인 가능 여부·허용 조치·차단 사유·저장분·에이전트 판정)을 그대로 줄로 놓는다. 새로 판단하지 않는다."""
    reasons = d.document.review_reasons
    lines: list[str] = []
    if reasons is not None:
        lines += [f"승인 가능 여부: {yes_no(reasons.approvable)}", f"검토 대기 묶음: {label_of(QUEUE_GROUP_LABELS, reasons.group)}"]
    lines.append("허용 조치: " + (", ".join(label_of(ACTION_LABELS, a) for a in d.allowed_actions) or "없음"))
    if "recheck" in d.resume_actions:
        lines.append("중복 다시 확인: 가능")
    if d.pending_edits:
        lines.append(f"반영 전 저장분 {len(d.pending_edits)}건" + ("(오래돼 다시 확인이 필요해요)" if d.pending_edits_stale else ""))
    lines.append(f"승인 차단 사유 {len(d.approve_blockers)}건" if d.approve_blockers else "승인 차단 사유 없음")
    return [*form.bullets(lines), *blocker_lines(d, limit, max_chars, draft)]


def _agent_lines(d: DraftView, max_chars: int | None) -> list[str]:
    """`에이전트 판정`: 서버가 결정적 규칙으로 낸 판정·사유·근거 문장(그대로 인용, 한 줄로 정리)과 연결하려는 기존 품번."""
    a = d.agent_assessment
    if a is None:
        return []
    lines = [f"판정: {label_of(AGENT_VERDICT_LABELS, a.verdict)}", *(f"사유: {x.label}" for x in a.reasons),
             *(f"근거: {form.one_line(b, max_chars)}" for b in a.basis)]
    return form.bullets([*lines, *([f"연결할 기존 품번: {a.link_to}"] if a.link_to else [])])


def _reason_lines(d: DraftView) -> list[str]:
    """`검토 사유`: 서버가 센 대표 이슈(등록부의 짧은 이름 · 등급 · 속성 수). 이슈 하나하나는 `이슈` 섹션이다."""
    r = d.document.review_reasons
    if r is None:
        return []
    return form.bullets(form.describe([i.label, label_of(LEVEL_LABELS, i.level), f"{i.count}건"]) for i in r.reasons)


def _duplicate_items(d: DraftView, limit: int, max_chars: int | None, draft: Draft) -> list[str]:
    shown, rest = form.shown_and_rest(d.duplicates, limit)
    rest_fact(draft, "목록에서 줄인 중복 후보 수", rest)
    items = [form.item(p.part_no, [form.one_line(p.label, max_chars), label_of(DUPLICATE_VERDICT_LABELS, p.verdict), f"점수 {p.score}",
                                   "협력사 품번으로 찾음" if p.via == "supplier_part_no" else "핵심 속성으로 찾음"]) for p in shown]
    return [*items, *([form.more(rest)] if rest else [])]


def _review_form(draft: Draft, ctx: SkillContext, d: DraftView) -> list[str]:
    """검토 건 하나의 양식: 건 -> 승인할 수 있나요 -> 이슈 -> 중복 후보. 모두 서버가 준 값이다."""
    doc, info, limit, chars = d.document, d.class_info, shown_limit(ctx), ctx.quote_max_chars
    identity = [form.describe([f"문서 {d.doc_no}", f"상태 {label_of(DOC_STATUS_LABELS, doc.status)}", f"현재 단계 {label_of(STAGE_LABELS, doc.current_stage)}"
                               if doc.current_stage else ""]),
                form.describe([f"분류 {info.label} ({info.code})" if info.code else "분류 없음", f"검토 라운드 {d.review_round}", f"온톨로지 버전 {d.ontology_version}",
                               f"후보 {doc.candidate.candidate_no}/{doc.candidate.candidate_count}" if doc.candidate is not None else ""])]
    blocks = [form.section(f"{d.review_no} · {form.one_line(doc.filename, chars)}", identity),
              form.section("승인할 수 있나요", _approval_lines(d, limit, chars, draft)),
              form.section("에이전트 판정", _agent_lines(d, chars)),
              form.section("검토 사유", _reason_lines(d)),
              issue_section(draft, d.issues, limit, chars) if d.issues else "",
              form.section(form.count_title("중복 후보", len(d.duplicates)), _duplicate_items(d, limit, chars, draft))]
    return [b for b in blocks if b]


# ---------------------------------------------------------------- documents


class DocumentsArgs(PeriodArgs):
    """문서 목록의 조건. 모두 선택이고 생략하면 무시하며, 여러 조건은 AND로 묶는다. 기간(period·date_from·date_to)은 업로드한 시각 기준이다."""

    status: DocStatus | None = Field(
        default=None,
        description="문서 상태. uploaded=시작 대기, processing=처리 중, in_review=검토 대기, needs_review=보류, "
                    "registered=등록 완료, rejected=반려, failed=실패. 생략하면 전체.")
    plan_state: PlanState | None = Field(default=None,
                                         description="분할 계획 상태. proposed=분할 확인 대기, confirmed=확인 완료. 생략하면 전체.")
    filename_contains: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX, description="파일명에 이 글자가 들어 있는 문서만(대소문자 무시). 생략하면 무시.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")

    @field_validator("filename_contains")
    @classmethod
    def _not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("공백만 있는 값은 쓸 수 없습니다")
        return value


class DocumentsSkill(ReadSkill[DocumentsArgs]):
    what = "문서 목록"
    spec = SkillSpec(
        skill_id="documents",
        description="업로드한 문서의 목록과 처리 상태(시작 대기·처리 중·검토 대기·등록 완료·반려·실패)를 알려 준다. 업로드한 날짜로 찾을 수 있다"
                    "('어제 업로드한 내용' = period yesterday, '11월 9일에 올린 문서' = date_from, 기간은 업로드한 시각 기준). "
                    "처리 중이거나 실패한 문서가 있는지, 분할 확인이 필요한 문서가 있는지 묻는 질문에 쓴다. 문서 한 건의 단계는 document_status를 쓴다.",
        suggestion="처리 중인 문서 알려줘", input_schema=DocumentsArgs, data_kinds=("registry_state",))

    def read(self, args: DocumentsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "documents", "문서 목록")
        when = range_of(args, ctx)
        name = args.filename_contains.strip().casefold() if args.filename_contains else None
        if when is None and name is None:
            return _read_page(args, ctx, draft)
        return _read_scoped(args, ctx, draft, when, name)


def _read_page(args: DocumentsArgs, ctx: SkillContext, draft: Draft) -> SkillResult:
    """날짜·파일명 조건이 없으면 서버의 쪽을 그대로 쓴다."""
    page = ctx.source.documents(status=args.status, plan_state=args.plan_state, page=args.page, size=page_size(ctx))
    cond = _cond(("상태", None if args.status is None else label_of(DOC_STATUS_LABELS, args.status)),
                 ("분할 계획", None if args.plan_state is None else label_of(PLAN_STATE_LABELS, args.plan_state)))
    if page.total == 0:
        exact = _documents_link(draft, args)  # 비어 있어도 (필터된) 처리 현황 화면이 그 내용이다(KAN-130 S11)
        return draft.finish("empty", f"{cond}에 맞는 문서가 없어요. 조건을 바꿔 다시 물어보세요.", exact_link=exact)
    if not page.items:
        return draft.finish("empty", f"{page.page}쪽에는 문서가 없어요(전체 {page.total}건, 쪽당 {page.size}건). 앞쪽 번호로 다시 물어보세요.")
    draft.fact("조건에 맞는 문서 수", page.total)
    draft.fact("현재 쪽", page.page)
    seen_all = page.page == 1 and page.total == len(page.items)  # 한 쪽에 전부 있어야 상태별 건수를 센 것이 전체 값이다
    docs = _distinct_documents(ctx, args, page.items, seen_all)
    _distinct_fact(draft, page.total, docs)
    counts = Counter(d.status for d in page.items) if args.status is None and seen_all else None
    if counts is not None:
        _status_count_facts(draft, counts)
    draft.table("문서 목록", ["문서 번호", "파일명", "상태", "현재 단계", "검토 번호", "품번", "실패 사유", "분할 계획", "업로드 시각", "업로드 시각(현지)"],
                [_document_row(d, ctx) for d in page.items], more=_more(page.page, page.size, len(page.items), page.total))
    for doc in page.items:
        draft.ref("document", doc.doc_id)
    exact = _documents_link(draft, args)
    start = (page.page - 1) * page.size
    form_blocks = _documents_form(draft, ctx, page.items, page.total - start, _form_count(page.total, docs), cond, counts, True, False,
                                  heading=_form_heading(page.total, docs))
    return draft.finish(headline=_documents_headline(cond, page.total, docs), exact_link=exact, detail=form_blocks)


def _distinct_documents(ctx: SkillContext, args: DocumentsArgs, items: Sequence[DocumentView], seen_all: bool) -> int | None:
    """조건에 맞는 문서의 고유 수(doc_id 기준). 문서 목록 API(A-11)는 검토 건마다 한 행이라, 여러 후보로 나뉜 문서는 후보 수만큼 행이 있다(KAN-135).
    한 쪽에 전부 있으면 그 행으로 세고, 아니면 같은 조건으로 훑는다(상한 filter_scan_rows). 끝까지 못 훑으면 None(세지 않는다)."""
    if seen_all:
        return len({d.doc_id for d in items})
    scan = scan_documents(ctx, status=args.status, plan_state=args.plan_state)
    return len({d.doc_id for d in scan.rows}) if scan.complete else None


def _distinct_fact(draft: Draft, rows: int, docs: int | None) -> None:
    """행 수와 고유 문서 수가 다를 때만(나뉜 문서가 있을 때만) 고유 문서 수를 사실로 낸다(첫 줄·양식의 숫자가 사실에 있어야 한다)."""
    if docs is not None and docs != rows:
        draft.fact("고유 문서 수(나뉜 문서는 한 번만)", docs)


def _count_phrase(rows: int, docs: int | None) -> str:
    """첫 줄의 수: 나뉜 문서가 없으면 'N건'(지금과 같다), 있으면 '29개(후보로 나뉜 것까지 46건)'."""
    if docs is None or docs == rows:
        return f"{rows}건"
    return f"{docs}개(후보로 나뉜 것까지 {rows}건)"


def _form_count(rows: int, docs: int | None) -> str:
    return f"{rows}건" if docs is None or docs == rows else f"{rows}건, 문서 {docs}개"


def _form_heading(rows: int, docs: int | None) -> str:
    """양식 목록 제목. 나뉜 문서가 있으면 목록의 줄은 검토 건(후보)이라 '처리 건'이라 부른다."""
    return "문서" if docs is None or docs == rows else "처리 건"


DOCUMENTS_LINK_LABEL = "처리 현황 화면 열기"


def _documents_link(draft: Draft, args: DocumentsArgs) -> bool:
    """상태만 건 문서 목록이면 처리 현황의 상태 필터(status)로 보낸다. 화면에 분할 계획 필터가 없어 plan_state가 있으면 query 없이 낸다.
    돌려주는 값은 링크가 적용한 조건을 전부 담았는지(바로 이동해도 되는지)다(KAN-130). 분할 계획 조건·2쪽 이상은 담지 못한다."""
    query = build_query("documents", {"status": args.status}) if args.plan_state is None else None
    if query is None or args.status is None:
        draft.link("documents", DOCUMENTS_LINK_LABEL)
        return args.plan_state is None and args.status is None and args.page == 1
    add_filtered_link(draft, "documents", f"{label_of(DOC_FILTER_LABELS, args.status)} 문서 보기", query)
    return args.page == 1


def _documents_headline(cond: str, total: int, docs: int | None = None) -> str:
    """found 첫 줄: 조건에 맞는 문서 수(서버의 total). 나뉜 문서가 있으면 고유 문서 수와 처리 건 수를 함께 말한다(KAN-135)."""
    count = _count_phrase(total, docs)
    if cond == NO_CONDITION:
        return f"업로드한 문서는 {count}이에요."
    return f"{cond}에 맞는 문서는 {count}이에요."


# ---- 업로드 날짜·파일명 조건: 최신 업로드순으로 훑어 코드가 거른다

SCOPED_TABLE_COLUMNS = ["문서 번호", "파일명", "상태", "업로드 시각", "검토 번호"]


def _scoped_stop(when: DateRange | None) -> Callable[[DocumentView], bool] | None:
    """목록이 최신 업로드순이라 범위 시작보다 오래된 행이 나오면 그 뒤는 모두 범위 밖이다(조기 종료)."""
    if when is None:
        return None

    def stop(doc: DocumentView) -> bool:
        moment = parse_utc(doc.uploaded_at)
        return moment is not None and moment < when.start_utc

    return stop


def _in_scope(doc: DocumentView, when: DateRange | None, name: str | None) -> bool:
    if when is not None and when.contains_iso(doc.uploaded_at) is not True:
        return False
    return name is None or name in doc.filename.casefold()


def _scoped_cond(args: DocumentsArgs, when: DateRange | None) -> tuple[str, str]:
    """(기간을 뺀 조건 문구, 기간을 포함한 전체 조건 문구)."""
    rest = _cond(("상태", None if args.status is None else label_of(DOC_STATUS_LABELS, args.status)),
                 ("분할 계획", None if args.plan_state is None else label_of(PLAN_STATE_LABELS, args.plan_state)),
                 ("파일명 포함", args.filename_contains.strip() if args.filename_contains else None))
    if when is None:
        return rest, rest
    return rest, f"기간 '{when.label_text}'" + ("" if rest == NO_CONDITION else f", {rest}")


def _scoped_headline(when: DateRange | None, rest: str, count: str) -> str:
    """found 첫 줄: 기간·조건에 맞는 문서 수(앞쪽 일부만 읽었으면 'N건 이상'). 값은 facts의 '조건에 맞는 문서 수'와 같다."""
    if when is None:
        return f"{rest}에 맞는 문서는 {count}이에요."
    if rest == NO_CONDITION:
        return f"{when.phrase} 업로드한 문서는 {count}이에요."
    return f"{when.phrase} 업로드한 문서 중 {rest}에 맞는 문서는 {count}이에요."


def _read_scoped(args: DocumentsArgs, ctx: SkillContext, draft: Draft, when: DateRange | None, name: str | None) -> SkillResult:
    scan = scan_documents(ctx, status=args.status, plan_state=args.plan_state, stop=_scoped_stop(when))
    matched = [d for d in scan.rows if _in_scope(d, when, name)]
    rest, cond = _scoped_cond(args, when)
    size = page_size(ctx)
    start = (args.page - 1) * size
    if not scan.complete:
        draft.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=PARTIAL_SCAN_MESSAGE))
    if not matched:
        if scan.complete:
            return draft.finish("empty", f"{cond}에 맞는 문서가 없어요.")
        return draft.finish("empty", f"{cond}에 맞는 문서를 앞쪽 {scan.scanned}건 안에서는 찾지 못했어요. 일부만 조회했어요"
                                     f"(전체 {scan.total}건). 기간이나 조건을 더 좁혀 다시 물어보세요.")
    count = _scoped_count(matched, scan.complete)
    shown = matched[start:start + size]
    if not shown:
        return draft.finish("empty", f"{args.page}쪽에는 문서가 없어요(조건에 맞는 {count}, 쪽당 {size}건). 앞쪽 번호로 다시 물어보세요.")
    _scoped_facts(draft, ctx, args, when, matched, scan, start, count)
    docs = len({d.doc_id for d in matched}) if scan.complete else None
    _distinct_fact(draft, len(matched), docs)
    draft.table("문서 목록", SCOPED_TABLE_COLUMNS, [_scoped_row(d, ctx) for d in shown],
                more=start + len(shown) < len(matched) or not scan.complete)
    for doc in shown:
        draft.ref("document", doc.doc_id)
    draft.link("documents", "처리 현황 화면 열기")
    counts = Counter(d.status for d in matched) if args.status is None else None
    form_count = count if docs is None else _form_count(len(matched), docs)
    form_blocks = _documents_form(draft, ctx, shown, len(matched) - start, form_count, cond, counts, False, not scan.complete,
                                  heading=_form_heading(len(matched), docs))
    # 날짜·파일명 조건은 화면이 못 걸어 이동하면 더 넓게 보인다
    headline_count = count if docs is None else _count_phrase(len(matched), docs)
    return draft.finish(headline=_scoped_headline(when, rest, headline_count), exact_link=False, detail=form_blocks)


def _scoped_count(matched: Sequence[DocumentView], complete: bool) -> str:
    """'N건'. 전부 훑지 못했으면 'N건 이상'(전체 개수처럼 말하지 않는다)."""
    return f"{len(matched)}건" if complete else f"{len(matched)}건 이상"


def _scoped_facts(draft: Draft, ctx: SkillContext, args: DocumentsArgs, when: DateRange | None, matched: Sequence[DocumentView],
                  scan: DocumentScan, start: int, count: str) -> None:
    """답 문장이 쓸 값. 채팅에는 표가 보이지 않아 문서 목록 미리보기도 사실로 낸다(미리 보기 수는 settings.call.answer_preview_rows)."""
    if when is not None:
        draft.fact("조회 기간", when.label_text)
    draft.fact("조건에 맞는 문서 수", len(matched) if scan.complete else count)
    draft.fact("업로드한 문서", _document_preview(matched, start, ctx.preview_rows or ctx.max_rows, scan.complete))
    if args.status is None:
        _status_count_facts(draft, Counter(d.status for d in matched))
    if not scan.complete:
        draft.fact("조회 범위", f"앞쪽 {scan.scanned}건만 조회(일부)")
    if args.page > 1:
        draft.fact("현재 쪽", args.page)


def _document_preview(matched: Sequence[DocumentView], start: int, limit: int, complete: bool) -> str:
    """'doc-0011(spec_11.md, 검토 대기), … 외 N건'. 미리 보기 수를 넘는 나머지는 코드가 센다."""
    items = matched[start:start + limit]
    text = ", ".join(f"{d.doc_no}({d.filename}, {label_of(DOC_STATUS_LABELS, d.status)})" for d in items)
    rest = len(matched) - start - len(items)
    return text + (f" 외 {rest}건" + ("" if complete else " 이상") if rest > 0 else "")


def _scoped_row(d: DocumentView, ctx: SkillContext) -> list[ChatScalar]:
    return [d.doc_no, d.filename, label_of(DOC_STATUS_LABELS, d.status), format_local(d.uploaded_at, ctx.now(), ctx.timezone), d.review_no]


def _document_row(d: DocumentView, ctx: SkillContext) -> list[ChatScalar]:
    return [d.doc_no, d.filename, label_of(DOC_STATUS_LABELS, d.status), label_of(STAGE_LABELS, d.current_stage), d.review_no,
            d.part_no or "-", d.failed_reason or "-", label_of(PLAN_STATE_LABELS, d.plan_state) if d.plan_state else "-", d.uploaded_at,
            format_local(d.uploaded_at, ctx.now(), ctx.timezone)]


def _status_count_facts(draft: Draft, counts: Counter[str]) -> None:
    """상태별 문서 수 사실(0건인 상태는 뺀다). 양식의 `상태별 건수`가 이 값을 옮긴다."""
    for status, label in DOC_STATUS_LABELS.items():
        if counts[status]:
            draft.fact(f"{label} 문서 수", counts[status])


def _document_item(d: DocumentView, ctx: SkillContext, detailed: bool) -> str:
    """문서 번호 줄 + 설명 줄. detailed(서버 쪽을 그대로 쓴 경로)면 표에 있는 품번·실패 사유·분할 계획도 싣는다."""
    chars = ctx.quote_max_chars
    parts = [form.one_line(d.filename, chars), label_of(DOC_STATUS_LABELS, d.status), f"검토 건 {d.review_no}" if d.review_no else ""]
    if detailed:
        parts += [f"품번 {d.part_no}" if d.part_no else "", f"실패: {form.one_line(d.failed_reason, chars)}" if d.failed_reason else "",
                  label_of(PLAN_STATE_LABELS, d.plan_state) if d.plan_state else ""]
    parts.append(f"업로드 {format_local(d.uploaded_at, ctx.now(), ctx.timezone)}")
    return form.item(d.doc_no, parts)


def _documents_form(draft: Draft, ctx: SkillContext, rows: Sequence[DocumentView], remaining: int, count: str, cond: str,
                    statuses: Counter[str] | None, detailed: bool, partial: bool, heading: str = "문서") -> list[str]:
    """문서 목록 양식: 문서 -> 조건 -> 상태별 건수. remaining은 이 쪽 앞부분을 뺀 뒤 남은 건 수, count는 제목에 쓰는 건 수 문구('3건'·'3건 이상')다.
    heading은 목록 제목(나뉜 문서가 있으면 줄이 검토 건이라 '처리 건')이다."""
    shown, rest = form.shown_and_rest(rows, shown_limit(ctx), remaining)
    rest_fact(draft, "목록에서 줄인 문서 수", rest)
    items = [_document_item(d, ctx, detailed) for d in shown]
    if rest:
        items.append(form.more_at_least(rest) if partial else form.more(rest))
    blocks = [form.section(f"{heading} ({count})", items)]
    if cond != NO_CONDITION:
        blocks.append(form.section("조건", form.bullets([cond])))
    if statuses is not None and len(statuses) > 1:
        suffix = " 이상" if partial else ""
        blocks.append(form.section("상태별 건수", form.bullets(f"{label} {statuses[status]}건{suffix}" for status, label in DOC_STATUS_LABELS.items() if statuses[status])))
    return [b for b in blocks if b]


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
        reasons = _candidate_failures(ctx, doc)
        _document_facts(draft, doc, ctx)
        _candidate_status_facts(draft, doc)
        draft.table("처리 단계", ["단계", "상태"], [[label_of(STAGE_LABELS, s.name), label_of(STAGE_STATE_LABELS, s.state)] for s in doc.stages])
        _candidate_table(draft, doc, ctx.max_rows, reasons)
        if split is not None:
            _split_view(draft, split)
        draft.ref("document", doc_id)
        draft.ref("review", doc.review_id)
        if split is not None:
            draft.link("document_split", f"{doc.doc_no} 분할 확인 화면 열기", doc_id)
        else:
            draft.link("documents", "처리 현황 화면 열기")
        # 분할안이 없으면 문서 한 건의 단계를 보이는 화면이 없어 목록 버튼만이다(KAN-130 S11)
        return draft.finish(headline=_document_headline(doc), exact_link=split is not None,
                            detail=_document_form(draft, ctx, doc, split, reasons))


def _split_candidates(d: DocumentView) -> bool:
    """여러 후보로 나뉜 문서인가(후보 줄은 후보가 2개 이상으로 확정된 문서에만 온다)."""
    return len(d.candidates) > 1


def _candidate_status_counts(d: DocumentView) -> str:
    """'등록 완료 1건 · 검토 대기 3건 · 실패 1건'(서버가 준 후보 상태를 센 것. 0건인 상태는 뺀다)."""
    counts = Counter(c.status for c in d.candidates)
    return " · ".join(f"{label} {counts[status]}건" for status, label in DOC_STATUS_LABELS.items() if counts[status])


def _document_headline(d: DocumentView) -> str:
    """found 첫 줄. 여러 후보로 나뉜 문서는 문서의 상태가 후보 1의 상태라(API A-03이 후보 1의 뷰를 준다) 후보 상태별 건수로 말한다(KAN-135)."""
    if _split_candidates(d):
        return f"{d.doc_no} 문서는 후보 {len(d.candidates)}건으로 나뉘었고, {_candidate_status_counts(d)}이에요."
    return f"{d.doc_no} 문서는 {label_of(DOC_STATUS_LABELS, d.status)} 상태예요."


def _candidate_status_facts(draft: Draft, d: DocumentView) -> None:
    """나뉜 문서면 후보 상태별 건수와, 사실의 '상태'·'현재 단계'가 어느 후보의 것인지 밝힌다."""
    if not _split_candidates(d):
        return
    draft.fact("후보 상태별 건수", _candidate_status_counts(d))
    if d.candidate is not None:
        draft.fact("상태·단계 기준 후보", f"후보 {d.candidate.candidate_no} ({d.review_no})")


def _candidate_failures(ctx: SkillContext, d: DocumentView) -> dict[str, str]:
    """실패한 후보의 실패 사유(review_id → 한 줄로 정리한 원문). 실패 후보가 있을 때만 실패 문서를 한 번 훑는다(상한 filter_scan_rows).
    후보 요약(CandidateSummary)에는 실패 사유가 없어 문서 목록의 그 검토 건 행에서 읽는다(KAN-135). 상한 안에서 못 찾은 후보는 빠진다."""
    failed = {c.review_id for c in d.candidates if c.status == "failed"}
    if not failed:
        return {}
    rows = scan_documents(ctx, status="failed", plan_state=None).rows
    return {r.review_id: form.one_line(r.failed_reason, ctx.quote_max_chars) for r in rows if r.review_id in failed and r.failed_reason}


def _document_facts(draft: Draft, d: DocumentView, ctx: SkillContext) -> None:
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
    draft.fact("업로드 시각(현지)", format_local(d.uploaded_at, ctx.now(), ctx.timezone))
    draft.fact("갱신 시각(현지)", format_local(d.updated_at, ctx.now(), ctx.timezone))


def _candidate_table(draft: Draft, d: DocumentView, limit: int, reasons: Mapping[str, str]) -> None:
    if not d.candidates:
        return
    columns = ["후보 번호", "표시 이름", "검토 번호", "상태", "현재 단계", "클래스 코드", "품번", *(["실패 사유(원문 인용)"] if reasons else [])]
    draft.table("같은 문서의 후보", columns,
                [[c.candidate_no, c.label or "-", c.review_no, label_of(DOC_STATUS_LABELS, c.status), label_of(STAGE_LABELS, c.current_stage),
                  c.class_code or "-", c.part_no or "-", *([reasons.get(c.review_id, "-")] if reasons else [])] for c in d.candidates])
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


def _candidate_items(draft: Draft, d: DocumentView, limit: int, chars: int | None, reasons: Mapping[str, str]) -> list[str]:
    """같은 문서의 후보: 검토 번호 줄 + 설명 줄(후보 번호·표시 이름·상태·단계·클래스 코드·품번, 실패했으면 실패 사유).
    표시 이름·실패 사유는 문서·서버가 남긴 글이라 한 줄로 만든다(실패 사유는 원문 인용임을 밝힌다)."""
    shown, rest = form.shown_and_rest(d.candidates, limit)
    rest_fact(draft, "목록에서 줄인 후보 수", rest)
    items = [form.item(c.review_no, [f"후보 {c.candidate_no}", form.one_line(c.label or "", chars), label_of(DOC_STATUS_LABELS, c.status),
                                     label_of(STAGE_LABELS, c.current_stage) if c.current_stage else "", c.class_code or "",
                                     f"품번 {c.part_no}" if c.part_no else "",
                                     f"실패 사유(원문 인용): {reasons[c.review_id]}" if c.review_id in reasons else ""]) for c in shown]
    return [*items, *([form.more(rest)] if rest else [])]


def _split_lines(draft: Draft, ctx: SkillContext, d: DocumentView, s: SplitProposalView) -> list[str]:
    """분할 확인: 서버가 정한 계획 상태·권고·허용 동작·확인 기록·이유를 줄로 옮긴다(블록 본문은 싣지 않는다)."""
    chars, lines = ctx.quote_max_chars, []
    if d.candidate is not None:
        lines.append(f"이 검토 건은 후보 {d.candidate.candidate_no}/{d.candidate.candidate_count}번째예요")
    lines += [f"분할 계획: {label_of(PLAN_STATE_LABELS, s.plan_state)}", f"규칙의 권고: {label_of(SPLIT_RECOMMENDED_LABELS, s.recommended)}",
              "분할 확인 허용 동작: " + (", ".join(label_of(SPLIT_ALLOWED_LABELS, a) for a in s.allowed) or "없음")]
    if s.decision is not None:
        dec = s.decision
        shown_at = format_local(dec.decided_at, ctx.now(), ctx.timezone)
        draft.fact("분할 확인 시각(현지)", shown_at)
        excluded = f"뺀 후보 {', '.join(str(n) for n in dec.exclude)}" if dec.exclude else ""
        lines.append(form.describe([f"확인 결과: {label_of(SPLIT_DECISION_LABELS, dec.action)} ({label_of(SPLIT_USE_LABELS, dec.use)})", excluded,
                                    f"확인한 사람 {dec.reviewer}", shown_at]))
    lines += [f"이유: {form.one_line(r.message, chars)}" for r in s.reasons]
    return form.bullets(lines)


def _document_form(draft: Draft, ctx: SkillContext, d: DocumentView, split: SplitProposalView | None,
                   reasons: Mapping[str, str]) -> list[str]:
    """문서 한 건의 양식: 문서 -> 실패 사유 -> 처리 단계 -> 후보 -> 분할 확인. 단계 상태는 서버의 stages 그대로다.
    나뉜 문서면 첫 줄의 상태·단계가 어느 후보의 것인지 앞에 밝힌다(KAN-135)."""
    chars = ctx.quote_max_chars
    basis = f"후보 {d.candidate.candidate_no} ({d.review_no}) 기준" if _split_candidates(d) and d.candidate is not None else ""
    identity = [form.describe([basis, f"상태 {label_of(DOC_STATUS_LABELS, d.status)}", f"현재 단계 {label_of(STAGE_LABELS, d.current_stage)}" if d.current_stage else "",
                               f"등록 품번 {d.part_no}" if d.part_no else ""]),
                form.describe([f"검토 건 {d.review_no}", f"라운드 {d.review_round}", f"업로드 {format_local(d.uploaded_at, ctx.now(), ctx.timezone)}",
                               f"갱신 {format_local(d.updated_at, ctx.now(), ctx.timezone)}"]),
                form.describe([f"먼저 올라온 같은 파일 {d.duplicate_of.doc_no}" if d.duplicate_of is not None else ""])]
    failed = [form.describe([f"{label_of(STAGE_LABELS, d.current_stage)} 단계에서 실패했어요" if d.current_stage else "", form.one_line(d.failed_reason, chars)])] if d.failed_reason else []
    steps = [f"{label_of(STAGE_LABELS, s.name)}: {label_of(STAGE_STATE_LABELS, s.state)}" for s in d.stages]
    blocks = [form.section(f"{d.doc_no} · {form.one_line(d.filename, chars)}", identity),
              form.section("실패 사유", form.bullets(failed)),
              form.section("처리 단계", form.bullets(steps)),
              form.section(form.count_title("같은 문서의 후보", len(d.candidates)), _candidate_items(draft, d, shown_limit(ctx), chars, reasons)),
              form.section("분할 확인", _split_lines(draft, ctx, d, split) if split is not None else [])]
    return [b for b in blocks if b]


def _option_table(draft: Draft, title: str, option: SplitOptionView | None) -> None:
    if option is not None:
        draft.table(title, ["후보 번호", "표시 이름", "블록 수"], [[c.candidate_no, c.label or "-", len(c.block_ids)] for c in option.candidates])


__all__ = ["DocumentStatusSkill", "DocumentsSkill", "ReviewDetailSkill", "ReviewQueueSkill"]
