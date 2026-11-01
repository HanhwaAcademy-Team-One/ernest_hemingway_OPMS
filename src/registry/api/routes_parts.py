"""A-08~A-10 부품, A-14 협력사, A-15 클래스 트리, A-22·A-23 부품 속성 검색(CR-005). 제목·분류 경로·표시값은 현재 스냅샷으로 만든다."""

from __future__ import annotations

import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from registry import part_search  # CR-005
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.api.gates import GateBusy  # B2-FIX-B
from registry.api.views import ProvenanceMissing, class_tree, part_export, part_summary, part_view
from registry.api.views import part_search_page, search_property_views  # CR-005
from registry.context import require
from registry.contracts import PAGE_MAX, ClassNode, PartExport, PartPage, PartView, SupplierView
from registry.contracts import PartSearchIn, PartSearchPage, SearchPropertyView  # CR-005
from registry.ontology.compiled import CompiledOntology
from registry.ops_commands import MIGRATE_PARTS  # 이전 전 품목을 푸는 운영 명령(CR-002 D11)

router = APIRouter(tags=["parts"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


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
    page: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 1,  # B2-FIX-B. 넘으면 422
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


# ---------------------------------------------------------------- 부품 속성 검색(CR-005 PS1·PS2·PS14·PS16, A-22·A-23)
# 판단은 part_search, 표시는 views. 라우트는 둘을 부르고 예외를 오류 본문으로 바꾸기만 한다(읽기 전용, 운영 DB·체크포인터 없음)


SearchError = (part_search.ClassNotFound | part_search.PageTooLarge | part_search.CriteriaInvalid
               | part_search.SearchTooBroad | part_search.SearchTimedOut)


def _search_error(exc: SearchError) -> ApiException:
    """part_search의 예외 → 404 CLASS_NOT_FOUND / 422 INVALID_REQUEST·INVALID_CRITERIA·SEARCH_TOO_BROAD / 503 SEARCH_TIMEOUT."""
    if isinstance(exc, part_search.ClassNotFound):  # 분류 정의가 없으면 요청을 해석할 수 없다(PS2)
        return ApiException(404, "CLASS_NOT_FOUND", "분류를 찾을 수 없습니다", {"class_code": exc.class_code})
    if isinstance(exc, part_search.PageTooLarge):
        return ApiException(422, "INVALID_REQUEST", f"쪽 크기는 {exc.max_page_size}까지입니다",
                            {"size": exc.size, "max_page_size": exc.max_page_size})
    if isinstance(exc, part_search.CriteriaInvalid):
        return ApiException(422, "INVALID_CRITERIA", "검색 조건을 해석할 수 없습니다", {"errors": exc.errors})
    if isinstance(exc, part_search.SearchTimedOut):  # B2-FIX-B. 읽기 전용이라 되돌릴 것이 없다
        return ApiException(503, "SEARCH_TIMEOUT",
                            "검색이 시간 안에 끝나지 않았습니다. 조건을 더 넣어 좁히거나 잠시 뒤 다시 시도하세요",
                            {"timeout_seconds": exc.timeout_seconds})
    labels = "·".join(n["label"] for n in exc.narrow_by)
    hint = f"{labels} 값을 넣어 좁히거나 하위 분류를 고르세요" if labels else "하위 분류를 고르세요"
    return ApiException(422, "SEARCH_TOO_BROAD", f"후보가 {exc.limit}개를 넘습니다. {hint}",
                        {"class_code": exc.class_code, "limit": exc.limit, "narrow_by": exc.narrow_by})


SEARCH_ERRORS = (part_search.ClassNotFound, part_search.PageTooLarge, part_search.CriteriaInvalid,
                 part_search.SearchTooBroad, part_search.SearchTimedOut)  # SearchError와 같은 다섯


def _search_busy(exc: GateBusy, timeout_seconds: float) -> ApiException:
    """동시 검색 상한(B2-FIX-B) → 429 SEARCH_BUSY + Retry-After. 자리는 늦어도 후보 읽기 시한 안에 비므로 그 값(초, 올림)을 준다."""
    wait = math.ceil(timeout_seconds)
    return ApiException(429, "SEARCH_BUSY", "검색 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요",
                        {"max_concurrent": exc.max_concurrent, "retry_after_seconds": wait},
                        headers={"Retry-After": str(wait)})


@router.post("/parts/search", response_model=PartSearchPage, summary="A-22 부품 속성 검색")
def search_parts(svc: Services, body: PartSearchIn) -> PartSearchPage:
    """현재 스냅샷 하나로 조건을 해석하고 후보를 읽어 일치·점수·정렬·쪽 넘김한다(PS13·4.2절). 쓰기 없음.
    동시 검색은 search_gate 자리 안에서만 한다(B2-FIX-B, 자리가 없으면 기다리지 않고 429)."""
    try:
        release = svc.search_gate.try_enter()
    except GateBusy as exc:
        raise _search_busy(exc, svc.settings.part_search.query_timeout_seconds) from exc
    try:
        snapshot = _snapshot(svc)
        try:
            result = part_search.search(snapshot, require(svc.ctx.products, "products"), body, svc.settings)
        except SEARCH_ERRORS as exc:
            raise _search_error(exc) from exc
        return part_search_page(snapshot, result)
    finally:
        release()


@router.get("/classes/{class_code}/search-properties", response_model=list[SearchPropertyView],
            summary="A-23 검색 칸 정의")
def get_search_properties(svc: Services, class_code: str) -> list[SearchPropertyView]:
    """그 분류 범위의 검색 칸(PS3·PS18). 화면은 이 값으로만 칸을 그린다."""
    try:
        rows = part_search.search_properties(_snapshot(svc), class_code)
    except part_search.ClassNotFound as exc:
        raise _search_error(exc) from exc
    return search_property_views(rows)
