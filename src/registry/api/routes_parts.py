"""A-08~A-10 부품, A-14 협력사, A-15 클래스 트리. 제목·분류 경로·표시값은 현재 스냅샷으로 만든다."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.api.views import ProvenanceMissing, class_tree, part_export, part_summary, part_view
from registry.context import require
from registry.contracts import ClassNode, PartExport, PartPage, PartView, SupplierView
from registry.ontology.compiled import CompiledOntology

router = APIRouter(tags=["parts"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]
MIGRATE_PARTS = "registry migrate parts --apply"  # 이전 전 품목을 푸는 운영 명령(CR-002 D11)


def _snapshot(svc: ApiServices) -> CompiledOntology:
    ontology = require(svc.ctx.ontology, "ontology")
    return ontology.load(ontology.current_version())


def _detail(svc: ApiServices, part_no: str) -> dict[str, Any]:
    detail = require(svc.ctx.products, "products").get_part_detail(part_no)
    if detail is None:
        raise ApiException(404, "PART_NOT_FOUND", "부품을 찾을 수 없습니다", {"part_no": part_no})
    return detail


@router.get("/parts", response_model=PartPage, summary="A-08 부품 목록")
def list_parts(
    svc: Services,
    q: str | None = None,
    class_code: Annotated[str | None, Query(alias="class", description="리프 또는 상위 클래스(하위 전부 포함)")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=500)] = 20,
) -> PartPage:
    snapshot = _snapshot(svc)
    codes = snapshot.descendants(class_code) if class_code else None
    rows, total = require(svc.ctx.products, "products").list_parts(codes, q or None, page, size)
    return PartPage(items=[part_summary(snapshot, r) for r in rows], total=total, page=page, size=size)


@router.get("/parts/{part_no}", response_model=PartView, summary="A-09 부품 상세")
def get_part(svc: Services, part_no: str) -> PartView:
    """출처 기록이 없는 품목(이전 전)은 409 PROVENANCE_MISSING으로 바꾸기만 한다(CR-002 D10). 판단은 views가 한다."""
    try:
        return part_view(svc.ctx, _snapshot(svc), _detail(svc, part_no))
    except ProvenanceMissing as exc:
        raise ApiException(409, "PROVENANCE_MISSING",
                           f"부품 출처 기록이 없습니다. 관리자가 `{MIGRATE_PARTS}`를 실행해야 합니다",
                           {"part_no": exc.part_no, "command": MIGRATE_PARTS}) from exc


@router.get("/parts/{part_no}/export", response_model=PartExport, summary="A-10 표준 JSON")
def export_part(svc: Services, part_no: str) -> PartExport:
    return part_export(_detail(svc, part_no))


@router.get("/suppliers", response_model=list[SupplierView], summary="A-14 협력사 목록")
def list_suppliers(svc: Services) -> list[SupplierView]:
    return [SupplierView(**s) for s in require(svc.ctx.products, "products").list_suppliers()]


@router.get("/classes", response_model=list[ClassNode], summary="A-15 클래스 트리와 부품 수")
def list_classes(svc: Services) -> list[ClassNode]:
    return class_tree(_snapshot(svc), require(svc.ctx.products, "products").count_by_class())
