"""A-21 검토 대기 목록(CR-004 D13). 조립은 requests.review_queue가 하고 여기서는 쿼리 모델로 받아 응답만 한다.

쿼리는 계약 모델 ReviewQueueQuery(FastAPI 쿼리 매개변수 모델)다. 모르는 매개변수·tab 밖의 group·범위 밖 size는 422다.
A-11(문서 목록)은 처리 현황이 그대로 쓰고, 검토 대기 화면은 이 경로를 쓴다.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from registry.api import requests
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.contracts import ReviewQueuePage, ReviewQueueQuery

router = APIRouter(tags=["reviews"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.get("/review-queue", response_model=ReviewQueuePage, summary="A-21 검토 대기 목록")
def list_review_queue(svc: Services, query: Annotated[ReviewQueueQuery, Query()]) -> ReviewQueuePage:
    return requests.review_queue(svc, query)
