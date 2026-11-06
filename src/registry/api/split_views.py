"""CR-012 다중 후보 응답 조립: DocumentView의 후보 정보(candidate·candidates)와 분할안 뷰(A-36).

운영 DB의 문서·검토 건 행(source_doc 계획 열, review_task 후보 열)만 옮긴다. 체크포인터와 원본 파일은 읽지 않는다(API 요청
스레드 규칙). 후보 정보는 이미 읽은 행에서 만들므로 목록(A-11·A-21)이 행마다 읽는 문장을 늘리지 않는다(B2-FIX-B).
허용 동작(allowed)은 여기서 서버가 정한다. 분할 규칙·결정은 registry.split의 몫이고 여기서는 하지 않는다.
문서 텍스트(블록 text, 후보 표시 이름)는 그대로 데이터다. 화면이 텍스트로만 그린다.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from registry.api.errors import ApiException
from registry.contracts import (
    BlockView, CandidateInfo, CandidateSplitMethod, CandidateSummary, SplitAllowed, SplitCandidateView,
    SplitDecisionRecord, SplitOptionView, SplitProposalView, SplitReason as SplitReasonView,
)
from registry.split import REASON_MESSAGES, SplitOption, SplitProposal
from registry.stores.doc_plan import PLAN_CONFIRMED, PLAN_PROPOSED, PLAN_SECTIONS, PLAN_TABLE_ROWS, DocPlanRecord
from registry.stores.ops_repo import ReviewTaskRecord, SourceDocRecord

MIN_CANDIDATES = 2  # 후보가 이 수 이상인 문서만 candidate를 채운다(후보 1/1은 보이지 않는다, v1.3)
SPLIT_METHODS = (PLAN_TABLE_ROWS, PLAN_SECTIONS)  # 계약에는 single이 나오지 않는다


def candidate_info(task: ReviewTaskRecord, doc: SourceDocRecord) -> CandidateInfo | None:
    """DocumentView.candidate: 후보가 2개 이상으로 확정된 문서의 검토 건만. 계획 전·확인 대기·이전 문서·single은 None."""
    count = doc["candidate_count"]
    if (count is None or count < MIN_CANDIDATES or doc["plan_method"] not in SPLIT_METHODS
            or task["candidate_no"] is None):
        return None
    return CandidateInfo(candidate_no=task["candidate_no"], candidate_count=count, label=task["candidate_label"] or None,
                         split_method=cast(CandidateSplitMethod, doc["plan_method"]),
                         common_block_ids=list(task["common_block_ids"] or []),
                         supplier_part_no_withheld=doc["supplier_part_no_withheld"])


def candidate_summaries(tasks: Sequence[ReviewTaskRecord]) -> list[CandidateSummary]:
    """A-03의 candidates: 같은 문서의 검토 건을 후보 번호 순(tasks_of_doc 순서 그대로)으로 한 줄씩."""
    return [CandidateSummary(
        review_id=t["review_id"], review_no=t["review_no"], candidate_no=t["candidate_no"],
        label=t["candidate_label"] or None, status=t["status"],
        current_stage="upload" if t["status"] == "uploaded" else t["current_stage"],  # type: ignore[arg-type]  # DocumentView와 같다
        class_code=t["class_code"], part_no=t["part_no"] if t["status"] == "registered" else None)
        for t in tasks if t["candidate_no"] is not None]


# ---------------------------------------------------------------- A-36


def _option_view(option: SplitOption, block_ids: Sequence[str]) -> SplitOptionView:
    """안 하나. 공통 블록은 어느 후보도 갖지 않은 블록이다(split.decide와 같은 계산, 원문 순서)."""
    owned = {block_id for c in option.candidates for block_id in c.block_ids}
    return SplitOptionView(
        method=option.method,
        candidates=[SplitCandidateView(candidate_no=c.candidate_no, label=c.label or None, block_ids=list(c.block_ids))
                    for c in option.candidates],
        common_block_ids=[b for b in block_ids if b not in owned])


def _allowed(proposal: SplitProposal) -> list[SplitAllowed]:
    """확인 대기일 때 고를 수 있는 동작. 나누지 않기는 언제나, 나누기는 그 안이 있을 때만."""
    allowed: list[SplitAllowed] = []
    if proposal.split is not None:
        allowed.append("split_proposal")
    if proposal.alternative is not None:
        allowed.append("split_alternative")
    allowed.append("no_split")
    return allowed


def _decision_record(plan: DocPlanRecord, stored: dict[str, object] | None) -> SplitDecisionRecord | None:
    """확인된 문서의 결정 기록. 동작·안·뺀 후보는 plan_proposal.decision, 시각은 source_doc.plan_decided_at이다."""
    decided_at = plan.get("plan_decided_at")
    if not stored or decided_at is None:
        return None
    return SplitDecisionRecord.model_validate({
        "action": stored["action"], "use": stored["use"], "exclude": stored["exclude"],
        "reviewer": stored.get("reviewer") or plan.get("plan_decided_by") or "", "decided_at": decided_at})


def split_proposal_view(doc: SourceDocRecord, plan: DocPlanRecord | None) -> SplitProposalView:
    """A-36. doc는 표시 열(doc_id·doc_no·filename), plan은 ops.doc_plan(doc_id)(분할안을 읽는 유일한 경로).
    분할안이 없는 문서(확인 없이 진행했거나 계획 전)는 404 SPLIT_NOT_FOUND. 운영 DB 행만 읽는다."""
    stored = plan.get("plan_proposal") if plan else None
    if plan is None or not stored:
        raise ApiException(404, "SPLIT_NOT_FOUND", "이 문서에는 분할 확인 기록이 없습니다", {"doc_id": doc["doc_id"]})
    proposal = SplitProposal.from_dict(stored)
    block_ids = [b.block_id for b in proposal.blocks]
    pending = plan.get("plan_status") == PLAN_PROPOSED
    return SplitProposalView(
        doc_id=doc["doc_id"], doc_no=doc["doc_no"], filename=doc["filename"],
        plan_state=PLAN_PROPOSED if pending else PLAN_CONFIRMED, recommended=proposal.recommended,
        proposal=_option_view(proposal.split, block_ids) if proposal.split else None,
        alternative=_option_view(proposal.alternative, block_ids) if proposal.alternative else None,
        reasons=[SplitReasonView(code=code, message=REASON_MESSAGES[code]) for code in proposal.reasons],
        blocks=[BlockView(block_id=b.block_id, kind=b.kind, text=b.text, page=None, sheet=b.sheet, cell=b.cell)
                for b in proposal.blocks],
        allowed=_allowed(proposal) if pending else [],
        decision=None if pending else _decision_record(plan, stored.get("decision")))
