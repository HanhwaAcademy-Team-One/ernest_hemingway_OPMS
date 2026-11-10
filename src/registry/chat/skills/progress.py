"""진행 현황 스킬 4개(PRD-chatbot 5절): review_queue, review_detail, documents, document_status.

승인 가능 여부·허용 조치·차단 사유는 서버가 준 값(DraftView.allowed_actions·approve_blockers·review_reasons)을 그대로 옮긴다.
챗봇이 다시 판단하지 않는다. 검토 건·문서는 표시 번호(rv-0003·doc-0005)로도 물을 수 있지만 읽기 통로(resolve_*)로 ULID로 바꿔서만 쓰고,
참조값·링크에는 ULID만 싣는다(표시 번호는 표의 값으로만 나간다). 문서 원문, 분할안의 블록 본문, 협력사 품번은 결과에 넣지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, page_size, pick_class
from registry.chat.skills.labels import (
    ACTION_LABELS, AGENT_VERDICT_LABELS, DOC_STATUS_LABELS, DUPLICATE_VERDICT_LABELS, ISSUE_STAGE_LABELS, LEVEL_LABELS, PLAN_STATE_LABELS,
    QUEUE_GROUP_LABELS, SPLIT_ALLOWED_LABELS, SPLIT_DECISION_LABELS, SPLIT_RECOMMENDED_LABELS, SPLIT_USE_LABELS, STAGE_LABELS,
    STAGE_STATE_LABELS, label_of, yes_no,
)
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, ChatScalar, DocStatus, DocumentView, DraftView, QueueGroup, ReviewQueueCounts, ReviewQueueQuery, SplitOptionView,
    SplitProposalView,
)

AMBIGUOUS_DISPLAY_NO = "AMBIGUOUS_DISPLAY_NO"  # 읽기 통로가 표시 번호 충돌에 쓰는 오류 코드(api/chat_source.py)
PlanState = Literal["proposed", "confirmed"]  # A-11 plan_state 쿼리 값


def _cond(*pairs: tuple[str, str | None]) -> str:
    shown = [f"{name} '{value}'" for name, value in pairs if value]
    return ", ".join(shown) if shown else "조건 없음"


def _more(page_no: int, size: int, shown: int, total: int) -> bool:
    """이 쪽 뒤에 더 있는 행이 있는가."""
    return total > (page_no - 1) * size + shown


def _resolve(draft: Draft, resolver: Callable[[str], str | None], ref: str, what: str, hint: str) -> str | SkillResult:
    """표시 번호·ULID를 ULID로 바꾼다. 없으면 empty, 번호가 여러 건에 겹치면 ambiguous 결과를 돌려준다."""
    try:
        found = resolver(ref)
    except ChatSourceError as exc:
        if exc.code == AMBIGUOUS_DISPLAY_NO:
            return draft.finish("ambiguous", f"{what} '{ref}': {exc.message}")
        raise
    if found is None:
        return draft.finish("empty", f"{what} '{ref}'을(를) 찾지 못했습니다. {hint}")
    return found


# ---------------------------------------------------------------- review_queue


class ReviewQueueArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group: QueueGroup | None = Field(
        default=None,
        description="검토 대기 묶음. class_pending=클래스 지정 필요, blocked=오류 해결 필요, pending_edits=저장분 반영 필요, "
                    "agent_approved=에이전트 승인, link_required=기존 품번 연결 필요, approvable=승인 가능. 생략하면 전체.")
    class_code: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="이 클래스(상위 클래스면 하위 전부)만. 클래스 코드나 이름.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")


class ReviewQueueSkill(ReadSkill[ReviewQueueArgs]):
    what = "검토 대기 목록"
    spec = SkillSpec(
        skill_id="review_queue",
        description="검토 대기(담당자 판단을 기다리는) 건의 수와 목록을 묶음별로 정리한다. 승인 가능 건수, 조치가 필요한 건, "
                    "클래스 지정이 필요한 건, 기존 품번 연결이 필요한 건 등을 묻는 질문에 쓴다. 건 하나의 자세한 상태는 review_detail을 쓴다.",
        input_schema=ReviewQueueArgs, data_kinds=("registry_state",))

    def read(self, args: ReviewQueueArgs, ctx: SkillContext) -> SkillResult:
        code: str | None = None
        if args.class_code is not None:
            picked = pick_class(ctx, args.class_code)
            if isinstance(picked, SkillResult):
                return picked
            code = picked
        query = _queue_query(args, code, page_size(ctx))
        page = ctx.source.review_queue(query)
        draft = Draft(ctx, "registry_state", "review_queue", "검토 대기")
        cond = _cond(("묶음", None if args.group is None else label_of(QUEUE_GROUP_LABELS, args.group)), ("클래스", args.class_code))
        if page.total == 0:
            return draft.finish("empty", f"{cond}에 맞는 검토 대기 건이 없습니다(검토 대기 전체 {page.counts.total}건).")
        if not page.items:
            return draft.finish("empty", f"{page.page}쪽에는 검토 건이 없습니다(조건에 맞는 {page.total}건, 쪽당 {page.size}건). 앞쪽 번호로 다시 물어보세요.")
        _queue_facts(draft, page.counts, page.total, page.page)
        draft.table("검토 대기 목록", ["검토 번호", "파일명", "묶음", "승인 가능", "차단 오류 수", "저장분 수", "사유", "중복 후보", "업로드 시각"],
                    [_queue_row(d) for d in page.items], more=_more(page.page, page.size, len(page.items), page.total))
        for doc in page.items:
            draft.ref("review", doc.review_id)
        if len(page.items) == 1:
            draft.link("review", f"{page.items[0].review_no} 검토 화면 열기", page.items[0].review_id)
        else:
            draft.link("review_queue", "검토 대기 화면 열기")
        return draft.finish()


def _queue_query(args: ReviewQueueArgs, class_code: str | None, size: int) -> ReviewQueueQuery:
    """A-21 쿼리. 값이 없는 조건은 넘기지 않는다(계약 모델의 선택 칸에 None을 명시하지 않는다)."""
    fields: dict[str, Any] = {"page": args.page, "size": size}
    if args.group is not None:
        fields["group"] = args.group
    if class_code is not None:
        fields["class_code"] = class_code
    return ReviewQueueQuery(**fields)


def _queue_facts(draft: Draft, c: ReviewQueueCounts, total: int, page_no: int) -> None:
    draft.fact("검토 대기 전체 건수", c.total)
    draft.fact("승인 가능 탭 건수", c.approvable_total)
    draft.fact("조치 필요 탭 건수", c.needs_action_total)
    counts = c.model_dump()
    for group, label in QUEUE_GROUP_LABELS.items():  # 묶음 이름이 곧 ReviewQueueCounts의 필드 이름이다
        draft.fact(f"{label} 건수", counts[group])
    draft.fact("재확인 필요 건수", c.recheck)
    if c.unsummarized:
        draft.fact("묶음 집계 전 건수", c.unsummarized)
    draft.fact("조건에 맞는 검토 건 수", total)
    draft.fact("현재 쪽", page_no)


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
        input_schema=ReviewDetailArgs, data_kinds=("registry_state",))

    def read(self, args: ReviewDetailArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "review_detail", "검토 건 상세")
        hint = "'검토 대기 알려줘'로 검토 대기 목록을 확인할 수 있습니다."
        review_id = _resolve(draft, ctx.source.resolve_review, args.review_ref, "검토 건", hint)
        if isinstance(review_id, SkillResult):
            return review_id
        view = ctx.source.review_detail(review_id)
        if view is None:
            return draft.finish("empty", f"검토 건 '{args.review_ref}'을(를) 찾지 못했습니다. {hint}")
        _review_facts(draft, view)
        _blocker_table(draft, view)
        _issue_table(draft, view)
        _duplicate_table(draft, view)
        draft.ref("review", review_id)
        draft.ref("document", view.doc_id)
        draft.link("review", f"{view.review_no} 검토 화면 열기", review_id)
        return draft.finish()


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
        input_schema=DocumentsArgs, data_kinds=("registry_state",))

    def read(self, args: DocumentsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "documents", "문서 목록")
        page = ctx.source.documents(status=args.status, plan_state=args.plan_state, page=args.page, size=page_size(ctx))
        cond = _cond(("상태", None if args.status is None else label_of(DOC_STATUS_LABELS, args.status)),
                     ("분할 계획", None if args.plan_state is None else label_of(PLAN_STATE_LABELS, args.plan_state)))
        if page.total == 0:
            return draft.finish("empty", f"{cond}에 맞는 문서가 없습니다. 조건을 바꿔 다시 물어보세요.")
        if not page.items:
            return draft.finish("empty", f"{page.page}쪽에는 문서가 없습니다(전체 {page.total}건, 쪽당 {page.size}건). 앞쪽 번호로 다시 물어보세요.")
        draft.fact("조건에 맞는 문서 수", page.total)
        draft.fact("현재 쪽", page.page)
        draft.table("문서 목록", ["문서 번호", "파일명", "상태", "현재 단계", "검토 번호", "품번", "실패 사유", "분할 계획", "업로드 시각"],
                    [_document_row(d) for d in page.items], more=_more(page.page, page.size, len(page.items), page.total))
        for doc in page.items:
            draft.ref("document", doc.doc_id)
        draft.link("documents", "처리 현황 화면 열기")
        return draft.finish()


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
        input_schema=DocumentStatusArgs, data_kinds=("registry_state",))

    def read(self, args: DocumentStatusArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "document_status", "문서 처리 상태")
        hint = "'문서 목록 알려줘'로 문서 목록을 확인할 수 있습니다."
        doc_id = _resolve(draft, ctx.source.resolve_document, args.doc_ref, "문서", hint)
        if isinstance(doc_id, SkillResult):
            return doc_id
        doc = ctx.source.document(doc_id)
        if doc is None:
            return draft.finish("empty", f"문서 '{args.doc_ref}'을(를) 찾지 못했습니다. {hint}")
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
        return draft.finish()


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
