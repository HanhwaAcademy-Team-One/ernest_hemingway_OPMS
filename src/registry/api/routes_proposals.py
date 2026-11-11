"""A-17·A-18 온톨로지 제안(CR-003). 규칙은 requests.py·views.py·proposals/followup.py에 있고 여기는 응답 형식만 맞춘다.

화면은 A-17이 돌려준 proposal_id로 A-18을 폴링한다(A-16 /actions는 재개 결과 전용이라 쓰지 않는다).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from registry.api import auth_guard, requests
from registry.api.auth_guard import CurrentUser
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.api.routes_drafts import _outdated  # 409 PAYLOAD_OUTDATED(A-04·A-05와 같은 형식)
from registry.api.views import PayloadOutdated
from registry.contracts import OntologyProposalView, ProposalRequestIn

router = APIRouter(tags=["ontology-proposals"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.post("/drafts/{review_id}/ontology-proposals", status_code=202, response_model=OntologyProposalView,
             summary="A-17 온톨로지 제안 요청")
def request_proposal(svc: Services, user: CurrentUser, review_id: str, body: ProposalRequestIn,
                     response: Response) -> OntologyProposalView:
    """202 새 작업, 200 같은 키의 기존 행. 409 INVALID_STATE·STALE_ROUND·PAYLOAD_OUTDATED, 429 QUEUE_FULL."""
    body = auth_guard.bind_reviewer(body, user)  # KAN-124. 요청한 사람은 로그인 사용자
    try:
        view, status = requests.request_proposal(svc, review_id, body.reviewer, body.review_round)
    except PayloadOutdated as exc:
        raise _outdated(exc) from exc
    response.status_code = status
    return view


@router.get("/ontology-proposals/{proposal_id}", response_model=OntologyProposalView, summary="A-18 온톨로지 제안 조회")
def get_proposal(svc: Services, proposal_id: str) -> OntologyProposalView:
    return requests.proposal_of(svc, proposal_id)
