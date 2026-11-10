"""A-39 대시보드 상태 비율(KAN-128). 셈은 api/dashboard.py와 저장소가 하고, 여기서는 응답 형식만 맞춘다."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from registry.api import dashboard
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.contracts import StatusCountsView

router = APIRouter(tags=["dashboard"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.get("/stats/status-counts", response_model=StatusCountsView, summary="A-39 대시보드 상태별 건수")
def get_status_counts(svc: Services) -> StatusCountsView:
    return dashboard.status_counts(svc)
