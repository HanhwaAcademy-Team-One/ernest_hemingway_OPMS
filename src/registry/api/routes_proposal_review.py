"""A-33~A-35 온톨로지 제안 목록·관계 그래프·웹 등록 판단(CR-010). 규칙은 requests.py·views.py·proposals/judgement.py·
proposals/digest.py와 그래프 빌더(ProposalGraphService)에 있고, 여기는 쿼리 형식 검사와 응답 형식만 맞춘다.

체크포인터·실행기를 쓰지 않는다. A-35의 쓰기는 제안 상태와 판단 기록뿐이다(apply·sync를 부르지 않는다).
예외 → 응답은 api/ontology_errors.py 한 곳이다(requests가 부른다).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from registry.api import auth_guard, requests
from registry.api.auth_guard import AdminUser
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.contracts import (
    PAGE_MAX, OntologyProposalPage, ProposalDecisionIn, ProposalDecisionResult, ProposalGraphView, ProposalStatus,
)

router = APIRouter(tags=["ontology-proposals"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.get("/ontology-proposals", response_model=OntologyProposalPage, summary="A-33 온톨로지 제안 목록")
def list_proposals(
    svc: Services,
    status: Annotated[list[ProposalStatus] | None, Query(
        description="이 상태만(반복 가능). 생략하면 draft·invalid·accepted·declined")] = None,
    page: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 1,
    size: Annotated[int | None, Query(ge=1, description="생략하면 settings.proposal_review.default_page_size")] = None,
) -> OntologyProposalPage:
    """422 INVALID_REQUEST: 모르는 상태, page가 1~PAGE_MAX 밖, size가 1~proposal_review.max_page_size 밖."""
    return requests.proposal_page(svc, status or [], page, size)


@router.get("/ontology-proposals/{proposal_id}/graph", response_model=ProposalGraphView,
            summary="A-34 온톨로지 제안 관계 그래프")
def get_proposal_graph(svc: Services, proposal_id: str) -> ProposalGraphView:
    """404 PROPOSAL_NOT_FOUND, 409 PROPOSAL_NOT_READY·SNAPSHOT_UNREADABLE·ONTOLOGY_NOT_SYNCED, 503 ONTOLOGY_BUSY(Retry-After)."""
    return requests.proposal_graph(svc, proposal_id)


@router.post("/ontology-proposals/{proposal_id}/decision", response_model=ProposalDecisionResult,
             summary="A-35 온톨로지 제안 웹 등록 판단")
def decide_proposal(svc: Services, user: AdminUser, proposal_id: str, body: ProposalDecisionIn) -> ProposalDecisionResult:
    """200 새 판단 또는 같은 판단 반복(replayed). 403 WEB_DECISION_DISABLED·FORBIDDEN_ROLE(관리자 아님, KAN-124),
    404 PROPOSAL_NOT_FOUND, 409 PROPOSAL_STATE_CHANGED·DECISION_NOT_ALLOWED, 422 INVALID_REQUEST. accept만 A-34와 같은 409·503."""
    return requests.decide_proposal(svc, proposal_id, auth_guard.bind_reviewer(body, user))  # KAN-124. 판단자는 로그인 사용자
