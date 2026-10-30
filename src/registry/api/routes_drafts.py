"""A-04~A-07·A-12·A-13 검토 초안과 A-16 재개 작업."""

from __future__ import annotations

from fastapi import APIRouter

from registry.api.errors import ERROR_RESPONSES, not_implemented
from registry.contracts import ActionView, ApplyIn, ApproveIn, DraftEditsIn, DraftView, RejectIn, SetClassIn

router = APIRouter(tags=["drafts"], responses=ERROR_RESPONSES)


@router.get("/drafts/{review_id}", response_model=DraftView, summary="A-04 검토 초안")
async def get_draft(review_id: str) -> DraftView:
    raise not_implemented("A-04")


@router.patch("/drafts/{review_id}", response_model=DraftView, summary="A-05 수정 저장(재개하지 않음)")
async def save_draft_edits(review_id: str, body: DraftEditsIn) -> DraftView:
    raise not_implemented("A-05")


@router.post("/drafts/{review_id}/apply", status_code=202, response_model=ActionView, summary="A-12 서버에 반영(edit)")
async def apply_draft(review_id: str, body: ApplyIn) -> ActionView:
    raise not_implemented("A-12")


@router.post("/drafts/{review_id}/approve", status_code=202, response_model=ActionView, summary="A-06 승인")
async def approve_draft(review_id: str, body: ApproveIn) -> ActionView:
    raise not_implemented("A-06")


@router.post("/drafts/{review_id}/reject", status_code=202, response_model=ActionView, summary="A-07 반려")
async def reject_draft(review_id: str, body: RejectIn) -> ActionView:
    raise not_implemented("A-07")


@router.post("/drafts/{review_id}/class", status_code=202, response_model=ActionView, summary="A-13 클래스 지정")
async def set_draft_class(review_id: str, body: SetClassIn) -> ActionView:
    raise not_implemented("A-13")


@router.get("/actions/{action_id}", response_model=ActionView, summary="A-16 재개 작업 결과")
async def get_action(action_id: str) -> ActionView:
    raise not_implemented("A-16")
