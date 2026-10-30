"""A-01·A-02·A-03·A-11 문서."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile

from registry.api.errors import ERROR_RESPONSES, not_implemented
from registry.contracts import DocStatus, DocumentPage, DocumentView

router = APIRouter(prefix="/documents", tags=["documents"], responses=ERROR_RESPONSES)


@router.post("", status_code=201, response_model=DocumentView, summary="A-01 문서 업로드")
async def upload_document(
    file: Annotated[UploadFile, File(description="md·txt·xlsx")],
    supplier: Annotated[str | None, Form(description="GET /suppliers의 코드. 없으면 사내 문서")] = None,
    supplier_part_no: Annotated[str | None, Form()] = None,
) -> DocumentView:
    raise not_implemented("A-01")


@router.post("/{doc_id}/process", status_code=202, response_model=DocumentView, summary="A-02 처리 시작·다시 처리")
async def process_document(doc_id: str) -> DocumentView:
    raise not_implemented("A-02")


@router.get("/{doc_id}/status", response_model=DocumentView, summary="A-03 문서 상태와 단계")
async def document_status(doc_id: str) -> DocumentView:
    raise not_implemented("A-03")


@router.get("", response_model=DocumentPage, summary="A-11 문서 목록")
async def list_documents(
    status: DocStatus | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DocumentPage:
    raise not_implemented("A-11")
