"""A-01·A-02·A-03·A-11 문서."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile

from registry.api import requests
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.api.views import document_view
from registry.context import require
from registry.contracts import DocStatus, DocumentPage, DocumentView

router = APIRouter(prefix="/documents", tags=["documents"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.post("", status_code=201, response_model=DocumentView, summary="A-01 문서 업로드")
def upload_document(
    svc: Services,
    file: Annotated[UploadFile, File(description="md·txt·xlsx")],
    supplier: Annotated[str | None, Form(description="GET /suppliers의 코드. 없으면 사내 문서")] = None,
    supplier_part_no: Annotated[str | None, Form()] = None,
) -> DocumentView:
    return requests.upload(svc, file.filename, file.file, supplier, supplier_part_no)


@router.post("/{doc_id}/process", status_code=202, response_model=DocumentView, summary="A-02 처리 시작·다시 처리")
def process_document(svc: Services, doc_id: str) -> DocumentView:
    return requests.process(svc, doc_id)


@router.get("/{doc_id}/status", response_model=DocumentView, summary="A-03 문서 상태와 단계")
def document_status(svc: Services, doc_id: str) -> DocumentView:
    return document_view(svc.ctx, requests.task_of_doc(svc, doc_id))


@router.get("", response_model=DocumentPage, summary="A-11 문서 목록")
def list_documents(
    svc: Services,
    status: DocStatus | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DocumentPage:
    rows, total = require(svc.ctx.ops, "ops").list_documents(status=status, page=page, size=size)
    return DocumentPage(items=[document_view(svc.ctx, t) for t in rows], total=total, page=page, size=size)
