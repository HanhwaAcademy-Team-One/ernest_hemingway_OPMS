"""A-39~A-41 대시보드 통계(KAN-128). 셈은 api/dashboard.py와 저장소가 하고, 여기서는 응답 형식만 맞춘다."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends

from registry.api import dashboard
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.contracts import AgentStatsView, RejectReasonStatsView, StatusCountsView

router = APIRouter(tags=["dashboard"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.get("/stats/status-counts", response_model=StatusCountsView, summary="A-39 대시보드 상태별 건수")
def get_status_counts(svc: Services) -> StatusCountsView:
    return dashboard.status_counts(svc)


@router.get("/stats/reject-reasons", response_model=RejectReasonStatsView, summary="A-40 대시보드 반려 사유별 건수")
def get_reject_reasons(svc: Services, period: Literal["all", "recent"] = "all") -> RejectReasonStatsView:
    return dashboard.reject_reasons(svc, period)


@router.get("/stats/agent", response_model=AgentStatsView, summary="A-41 대시보드 검토 에이전트 통계")
def get_agent_stats(svc: Services) -> AgentStatsView:
    return dashboard.agent_stats(svc)
