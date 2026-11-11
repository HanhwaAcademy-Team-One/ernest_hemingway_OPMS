"""A-01·A-02·A-03·A-11 문서, A-24 원본 내려받기·A-25 텍스트 원문(CR-006, 규칙은 api/sources.py),
A-36·A-37 분할 확인(CR-012 v1.4, 규칙은 api/requests.py·split_views.py)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse

from registry.api import auth_guard, requests, sources
from registry.api.auth_guard import CurrentUser
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.context import require
from registry.contracts import (
    PAGE_MAX, DocStatus, DocumentPage, DocumentView, SourceTextView, SplitDecisionIn, SplitProposalView,
)

router = APIRouter(prefix="/documents", tags=["documents"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.post("", status_code=201, response_model=DocumentView, summary="A-01 문서 업로드")
def upload_document(
    svc: Services,
    file: Annotated[UploadFile, File(description="md·txt·xlsx·csv·pdf")],
    supplier: Annotated[str | None, Form(description="GET /suppliers의 코드. 없으면 사내 문서")] = None,
    supplier_part_no: Annotated[str | None, Form()] = None,
) -> DocumentView:
    return requests.upload(svc, file.filename, file.file, supplier, supplier_part_no)


@router.post("/{doc_id}/process", status_code=202, response_model=DocumentView, summary="A-02 처리 시작·다시 처리")
def process_document(svc: Services, doc_id: str) -> DocumentView:
    """문서 단위: 처리 가능한 검토 건(후보)을 후보 번호 순으로 자리가 있는 만큼 넣는다. 409 SPLIT_CONFIRM_REQUIRED
    (details.doc_id): 분할 확인 대기 문서. 409 INVALID_STATE·429 QUEUE_FULL: 하나도 넣지 못했다."""
    return requests.process(svc, doc_id)


@router.get("/{doc_id}/status", response_model=DocumentView, summary="A-03 문서 상태와 단계")
def document_status(svc: Services, doc_id: str) -> DocumentView:
    return requests.document_detail(svc, doc_id)


@router.get("/{doc_id}/split", response_model=SplitProposalView, summary="A-36 분할안 조회")
def get_split(svc: Services, doc_id: str) -> SplitProposalView:
    """404 DOCUMENT_NOT_FOUND, 404 SPLIT_NOT_FOUND(분할안이 없는 문서: 확인 없이 진행했거나 계획 전)."""
    return requests.split_proposal(svc, doc_id)


@router.post("/{doc_id}/split", response_model=DocumentView, summary="A-37 분할 확인")
def confirm_split(svc: Services, user: CurrentUser, doc_id: str, body: SplitDecisionIn) -> DocumentView:
    """200 후보 1의 문서 뷰. 404 DOCUMENT_NOT_FOUND, 409 SPLIT_NOT_PENDING(확인 대기가 아니거나 후보 1이 처리 중),
    422 SPLIT_TOO_FEW(남은 후보 2개 미만)·INVALID_REQUEST(없는 후보 번호·고를 수 없는 안)."""
    return requests.confirm_split(svc, doc_id, auth_guard.bind_reviewer(body, user))  # KAN-124. 확인한 사람은 로그인 사용자


# A-24의 200은 바이트다. 실제 Content-Type은 보관 키의 확장자로 허용 목록에서 고른다(sources.media.MEDIA)
SOURCE_DOWNLOAD_RESPONSES: dict[int | str, dict[str, Any]] = {200: {"content": {"application/octet-stream": {}},
                                                                    "description": "원본 바이트(항상 attachment)"}}


@router.get("/{doc_id}/source", response_class=StreamingResponse, responses=SOURCE_DOWNLOAD_RESPONSES,
            summary="A-24 원본 내려받기")
def download_source(svc: Services, doc_id: str) -> StreamingResponse:
    return sources.download(svc, doc_id)


@router.get("/{doc_id}/source/text", response_model=SourceTextView, summary="A-25 텍스트 원문과 블록 줄 범위")
def source_text(svc: Services, doc_id: str) -> SourceTextView:
    return sources.source_text(svc, doc_id)


@router.get("", response_model=DocumentPage, summary="A-11 문서 목록")
def list_documents(
    svc: Services,
    status: DocStatus | None = None,
    plan_state: Annotated[Literal["proposed", "confirmed"] | None, Query(
        description="문서의 분할 계획 상태로 거른다. proposed는 분할 확인 대기 문서의 검토 건만(CR-012 v1.4)")] = None,
    page: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 1,  # B2-FIX-B. 넘으면 422
    size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DocumentPage:
    rows, total = require(svc.ctx.ops, "ops").list_documents(status=status, plan_state=plan_state, page=page, size=size)
    return DocumentPage(items=requests.documents(svc, rows), total=total, page=page, size=size)
