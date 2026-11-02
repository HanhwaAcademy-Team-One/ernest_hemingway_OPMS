"""A-29~A-32 온톨로지 버전 열람(CR-007). 읽기만 한다: 체크포인터·실행기를 쓰지 않고 쓰기가 없다(V19·V21).

라우트는 size 기본값·상한 검사(설정값) → ontology_views 호출 → 예외를 ApiException으로 바꾸는 일만 한다.
검사 순서(A-30~A-32): 경로 형식(422) → catalog.get(404, A-32는 base 다음 target) → 스냅샷(409·503, 그사이 사라지면 404)
→ (A-32) 결과 캐시 → 세마포어(503) → 계산.
Neo4j 일시 오류(연결 끊김·세션 만료·일시 오류)는 어느 단계든 503 ONTOLOGY_BUSY + Retry-After다(B2-FIX-B).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.api.ontology_errors import not_found, ontology_errors  # 예외 → 응답 매핑(CR-010 X3, 이 라우트와 A-34·A-35 공통)
from registry.api.ontology_views import diff_view, schema_view, version_page, version_view
from registry.context import require
from registry.contracts import PAGE_MAX, OntologyDiffView, OntologySchemaView, OntologyVersionPage, OntologyVersionView
from registry.ontology.catalog import VERSION_PATH_PATTERN, VersionMeta

router = APIRouter(tags=["ontology"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]
# 부분마다 ASCII 숫자 1~9자리(앞자리 0 허용). 부분이 10자리 이상인 버전은 열 수 없다(422, catalog.VERSION_PATH_PATTERN)
VersionPath = Annotated[str, Path(pattern=VERSION_PATH_PATTERN, description="온톨로지 버전(예: 0.4.0)")]


def _meta(svc: ApiServices, version: str) -> VersionMeta:
    with ontology_errors(svc):  # 메타데이터 읽기의 Neo4j 장애도 503(B2-FIX-B)
        meta = svc.ontology_versions.catalog.get(version)
    if meta is None:
        raise not_found(version)
    return meta


@router.get("/ontology/versions", response_model=OntologyVersionPage, summary="A-29 온톨로지 버전 목록")
def list_versions(
    svc: Services,
    page: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 1,  # B2-FIX-B. 넘으면 422(V17의 '상한 없음'을 바꿈)
    size: Annotated[int | None, Query(ge=1, description="생략하면 settings.ontology_versions.default_page_size")] = None,
) -> OntologyVersionPage:
    conf = svc.settings.ontology_versions
    if size is not None and size > conf.max_page_size:
        raise ApiException(422, "INVALID_REQUEST", "요청 형식이 계약과 맞지 않습니다",
                           {"errors": [{"loc": ["query", "size"], "msg": f"size는 {conf.max_page_size} 이하여야 합니다"}]})
    with ontology_errors(svc):
        return version_page(svc.ontology_versions, page, size or conf.default_page_size)


@router.get("/ontology/versions/{version}", response_model=OntologyVersionView, summary="A-30 온톨로지 버전 요약")
def get_version(svc: Services, version: VersionPath) -> OntologyVersionView:
    meta = _meta(svc, version)
    with ontology_errors(svc):
        return version_view(svc.ontology_versions, meta, svc.proposals.store.list({"applied"}),
                            require(svc.ctx.ops, "ops"))


@router.get("/ontology/versions/{version}/schema", response_model=OntologySchemaView, summary="A-31 스키마 전체")
def get_schema(svc: Services, version: VersionPath) -> OntologySchemaView:
    meta = _meta(svc, version)
    with ontology_errors(svc):
        return schema_view(svc.ontology_versions.catalog.snapshot(meta))


@router.get("/ontology/versions/{base}/diff/{target}", response_model=OntologyDiffView, summary="A-32 두 버전 비교")
def diff_versions(svc: Services, base: VersionPath, target: VersionPath) -> OntologyDiffView:
    base_meta = _meta(svc, base)
    target_meta = _meta(svc, target)
    with ontology_errors(svc):
        return diff_view(svc.ontology_versions, base_meta, target_meta,
                         svc.proposals.store.list({"applied"}),
                         require(svc.ctx.ops, "ops"))
