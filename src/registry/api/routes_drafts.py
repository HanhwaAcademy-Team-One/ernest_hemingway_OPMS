"""A-04~A-07·A-12·A-13·A-19 검토 초안과 A-16 재개 작업."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from registry.api import auth_guard, requests
from registry.api.auth_guard import CurrentUser
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.api.runner import JobKind
from registry.api.views import PayloadOutdated, check_payload_version
from registry.auth import AuthUser
from registry.contracts import (
    CONTRACT_VERSION, ActionView, ApplyIn, ApproveIn, ContractModel, DraftEditsIn, DraftView, RecheckIn, RejectIn,
    SetClassIn,
)
from registry.ops_commands import MIGRATE_REVIEW_PAYLOADS  # 옛 계약 버전 payload를 푸는 운영 명령

router = APIRouter(tags=["drafts"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


def _outdated(exc: PayloadOutdated) -> ApiException:
    """저장된 payload가 옛 계약 버전이면 409 PAYLOAD_OUTDATED. 판단은 views가 하고 여기서는 형식만 바꾼다.
    A-17(routes_proposals)도 이 함수를 쓴다(같은 형식)."""
    return ApiException(
        409, "PAYLOAD_OUTDATED",
        f"검토 초안이 옛 계약 버전({exc.stored_version})으로 저장돼 있습니다(현재 {CONTRACT_VERSION}). "
        f"관리자가 `{MIGRATE_REVIEW_PAYLOADS}`를 실행해야 합니다",
        {"review_id": exc.review_id, "stored_version": exc.stored_version, "current_version": CONTRACT_VERSION,
         "command": MIGRATE_REVIEW_PAYLOADS})


@router.get("/drafts/{review_id}", response_model=DraftView, summary="A-04 검토 초안")
def get_draft(svc: Services, review_id: str) -> DraftView:
    try:
        return requests.draft(svc, review_id)
    except PayloadOutdated as exc:
        raise _outdated(exc) from exc


@router.patch("/drafts/{review_id}", response_model=DraftView, summary="A-05 수정 저장(재개하지 않음)")
def save_draft_edits(svc: Services, user: CurrentUser, review_id: str, body: DraftEditsIn) -> DraftView:
    """옛 버전 payload면 저장하기 전에 409로 멈춘다(쓰고 나서 응답만 실패하지 않게)."""
    body = auth_guard.bind_reviewer(body, user)  # KAN-124. 검토자는 로그인 사용자
    try:
        check_payload_version(*requests.review_of(svc, review_id))
        requests.save_edits(svc, review_id, body.edits, body.reviewer, body.review_round)
        return requests.draft(svc, review_id)
    except PayloadOutdated as exc:
        raise _outdated(exc) from exc


def _resume(svc: ApiServices, user: AuthUser, review_id: str, kind: JobKind, body: ContractModel,
            response: Response) -> ActionView:
    body = auth_guard.bind_reviewer(body, user)  # KAN-124. 검토자는 로그인 사용자(A-06·A-07·A-12·A-13·A-19)
    view, status = requests.resume(svc, review_id, kind, body.model_dump(mode="json"))
    response.status_code = status
    return view


@router.post("/drafts/{review_id}/apply", status_code=202, response_model=ActionView, summary="A-12 서버에 반영(edit)")
def apply_draft(svc: Services, user: CurrentUser, review_id: str, body: ApplyIn, response: Response) -> ActionView:
    return _resume(svc, user, review_id, "apply", body, response)


@router.post("/drafts/{review_id}/approve", status_code=202, response_model=ActionView, summary="A-06 승인")
def approve_draft(svc: Services, user: CurrentUser, review_id: str, body: ApproveIn, response: Response) -> ActionView:
    return _resume(svc, user, review_id, "approve", body, response)


@router.post("/drafts/{review_id}/reject", status_code=202, response_model=ActionView, summary="A-07 반려")
def reject_draft(svc: Services, user: CurrentUser, review_id: str, body: RejectIn, response: Response) -> ActionView:
    return _resume(svc, user, review_id, "reject", body, response)


@router.post("/drafts/{review_id}/class", status_code=202, response_model=ActionView, summary="A-13 클래스 지정")
def set_draft_class(svc: Services, user: CurrentUser, review_id: str, body: SetClassIn, response: Response) -> ActionView:
    return _resume(svc, user, review_id, "class", body, response)


@router.post("/drafts/{review_id}/recheck", status_code=202, response_model=ActionView,
             summary="A-19 중복 다시 확인(recheck)")
def recheck_draft(svc: Services, user: CurrentUser, review_id: str, body: RecheckIn, response: Response) -> ActionView:
    """값은 그대로 두고 dedupe부터 다시 돌아 다음 라운드로 멈춘다. 저장분을 버리지 않는다(CR-004 D6·D8)."""
    return _resume(svc, user, review_id, "recheck", body, response)


@router.get("/actions/{action_id}", response_model=ActionView, summary="A-16 재개 작업 결과")
def get_action(svc: Services, action_id: str) -> ActionView:
    return requests.action_of(svc, action_id)
