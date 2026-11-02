"""A-26·A-27·A-28 묶음 업로드(CR-006). 규칙은 api/batches.py와 uploads/에 있고, 라우트는 부르고 응답만 한다."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from registry.api import batches
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES
from registry.contracts import UploadBatchView


class BatchFormRoute(APIRoute):
    """폼 본문이 있는 라우트(A-26)는 FastAPI가 기본 한도(1000)로 폼을 읽기 전에 batches.read_form이 상한으로 먼저 읽는다."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()
        if self.body_field is None:
            return handler

        async def limited(request: Request) -> Response:
            await batches.read_form(request, services(request).settings.upload)
            return await handler(request)

        return limited


router = APIRouter(prefix="/upload-batches", tags=["upload-batches"], responses=ERROR_RESPONSES,
                   route_class=BatchFormRoute)
Services = Annotated[ApiServices, Depends(services)]
BINARY = {200: {"content": {"application/octet-stream": {}}, "description": "압축 원본(application/zip)"}}


@router.post("", status_code=201, response_model=UploadBatchView, summary="A-26 묶음 업로드(zip 하나 또는 폴더)")
def upload_batch(
    svc: Services,
    archive: Annotated[UploadFile | None, File(description="zip 하나. files와 함께 보내지 않는다")] = None,
    files: Annotated[list[UploadFile] | None, File(description="폴더의 파일들. paths와 같은 순서")] = None,
    paths: Annotated[list[str] | None, Form(description="files[i]의 상대 경로(webkitRelativePath)")] = None,
    supplier: Annotated[str | None, Form(description="GET /suppliers의 코드. 묶음 전체에 하나")] = None,
) -> UploadBatchView:
    return batches.upload(
        svc, archive=(archive.filename, archive.file) if archive is not None else None,
        files=[(f.filename, f.file) for f in files] if files else None, paths=paths, supplier=supplier,
    )


@router.get("/{batch_id}", response_model=UploadBatchView, summary="A-27 묶음 하나(문서·건너뜀)")
def get_batch(svc: Services, batch_id: str) -> UploadBatchView:
    return batches.batch(svc, batch_id)


@router.get("/{batch_id}/source", response_class=StreamingResponse, responses=BINARY, summary="A-28 압축 원본 내려받기")
def download_batch_source(svc: Services, batch_id: str) -> StreamingResponse:
    return batches.archive_source(svc, batch_id)
