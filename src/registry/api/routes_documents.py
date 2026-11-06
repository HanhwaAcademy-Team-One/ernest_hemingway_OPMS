"""A-01·A-02·A-03·A-11 문서, A-24 원본 내려받기·A-25 텍스트 원문(CR-006, 규칙은 api/sources.py)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse

from registry.api import requests, sources
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.context import require
from registry.contracts import PAGE_MAX, DocStatus, DocumentPage, DocumentView, SourceTextView

router = APIRouter(prefix="/documents", tags=["documents"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.post("", status_code=201, response_model=DocumentView, summary="A-01 문서 업로드")
def upload_document(
    svc: Services,
    file: Annotated[UploadFile, File(description="md·txt·xlsx·csv")],
    supplier: Annotated[str | None, Form(description="GET /suppliers의 코드. 없으면 사내 문서")] = None,
    supplier_part_no: Annotated[str | None, Form()] = None,
) -> DocumentView:
    return requests.upload(svc, file.filename, file.file, supplier, supplier_part_no)


@router.post("/{doc_id}/process", status_code=202, response_model=DocumentView, summary="A-02 처리 시작·다시 처리")
def process_document(svc: Services, doc_id: str) -> DocumentView:
    return requests.process(svc, doc_id)


@router.get("/{doc_id}/status", response_model=DocumentView, summary="A-03 문서 상태와 단계")
def document_status(svc: Services, doc_id: str) -> DocumentView:
    return requests.document(svc, requests.task_of_doc(svc, doc_id))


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
    page: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 1,  # B2-FIX-B. 넘으면 422
    size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DocumentPage:
    rows, total = require(svc.ctx.ops, "ops").list_documents(status=status, page=page, size=size)
    return DocumentPage(items=requests.documents(svc, rows), total=total, page=page, size=size)
