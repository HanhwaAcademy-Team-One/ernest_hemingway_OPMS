"""A-04~A-07·A-12·A-13 검토 초안과 A-16 재개 작업."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from registry.api import requests
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.api.runner import JobKind
from registry.api.views import draft_view
from registry.contracts import ActionView, ApplyIn, ApproveIn, ContractModel, DraftEditsIn, DraftView, RejectIn, SetClassIn

router = APIRouter(tags=["drafts"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.get("/drafts/{review_id}", response_model=DraftView, summary="A-04 검토 초안")
def get_draft(svc: Services, review_id: str) -> DraftView:
    return draft_view(svc.ctx, *requests.review_of(svc, review_id))


@router.patch("/drafts/{review_id}", response_model=DraftView, summary="A-05 수정 저장(재개하지 않음)")
def save_draft_edits(svc: Services, review_id: str, body: DraftEditsIn) -> DraftView:
    requests.save_edits(svc, review_id, body.edits, body.reviewer, body.review_round)
    return draft_view(svc.ctx, *requests.review_of(svc, review_id))


def _resume(svc: ApiServices, review_id: str, kind: JobKind, body: ContractModel, response: Response) -> ActionView:
    view, status = requests.resume(svc, review_id, kind, body.model_dump(mode="json"))
    response.status_code = status
    return view


@router.post("/drafts/{review_id}/apply", status_code=202, response_model=ActionView, summary="A-12 서버에 반영(edit)")
def apply_draft(svc: Services, review_id: str, body: ApplyIn, response: Response) -> ActionView:
    return _resume(svc, review_id, "apply", body, response)


@router.post("/drafts/{review_id}/approve", status_code=202, response_model=ActionView, summary="A-06 승인")
def approve_draft(svc: Services, review_id: str, body: ApproveIn, response: Response) -> ActionView:
    return _resume(svc, review_id, "approve", body, response)


@router.post("/drafts/{review_id}/reject", status_code=202, response_model=ActionView, summary="A-07 반려")
def reject_draft(svc: Services, review_id: str, body: RejectIn, response: Response) -> ActionView:
    return _resume(svc, review_id, "reject", body, response)


@router.post("/drafts/{review_id}/class", status_code=202, response_model=ActionView, summary="A-13 클래스 지정")
def set_draft_class(svc: Services, review_id: str, body: SetClassIn, response: Response) -> ActionView:
    return _resume(svc, review_id, "class", body, response)


@router.get("/actions/{action_id}", response_model=ActionView, summary="A-16 재개 작업 결과")
def get_action(svc: Services, action_id: str) -> ActionView:
    return requests.action_of(svc, action_id)
