"""A-20 결정 이력(CR-004 D16). 조립은 review_history.history_view가 하고 여기서는 없으면 404만 한다.

상태와 무관하게(등록·반려·실패 포함) 읽는다. 원천은 운영 DB(review_action·review_payload)뿐이고 체크포인터는 읽지 않는다.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from registry import review_history
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.context import require
from registry.contracts import ReviewHistoryView

router = APIRouter(tags=["reviews"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.get("/reviews/{review_id}/history", response_model=ReviewHistoryView, summary="A-20 결정 이력")
def get_review_history(svc: Services, review_id: str) -> ReviewHistoryView:
    view = review_history.history_view(require(svc.ctx.ops, "ops"), review_id)
    if view is None:
        raise ApiException(404, "DRAFT_NOT_FOUND", "검토 건을 찾을 수 없습니다")
    return view
