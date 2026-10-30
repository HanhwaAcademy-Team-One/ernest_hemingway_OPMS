"""A-08~A-10 부품, A-14 협력사, A-15 클래스 트리."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from registry.api.errors import ERROR_RESPONSES, not_implemented
from registry.contracts import ClassNode, PartExport, PartPage, PartView, SupplierView

router = APIRouter(tags=["parts"], responses=ERROR_RESPONSES)


@router.get("/parts", response_model=PartPage, summary="A-08 부품 목록")
async def list_parts(
    q: str | None = None,
    class_code: Annotated[str | None, Query(alias="class", description="리프 또는 상위 클래스(하위 전부 포함)")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=500)] = 20,
) -> PartPage:
    raise not_implemented("A-08")


@router.get("/parts/{part_no}", response_model=PartView, summary="A-09 부품 상세")
async def get_part(part_no: str) -> PartView:
    raise not_implemented("A-09")


@router.get("/parts/{part_no}/export", response_model=PartExport, summary="A-10 표준 JSON")
async def export_part(part_no: str) -> PartExport:
    raise not_implemented("A-10")


@router.get("/suppliers", response_model=list[SupplierView], summary="A-14 협력사 목록")
async def list_suppliers() -> list[SupplierView]:
    raise not_implemented("A-14")


@router.get("/classes", response_model=list[ClassNode], summary="A-15 클래스 트리와 부품 수")
async def list_classes() -> list[ClassNode]:
    raise not_implemented("A-15")
