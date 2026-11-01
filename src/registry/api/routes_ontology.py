"""A-29~A-32 온톨로지 버전 열람(CR-007). 읽기만 한다: 체크포인터·실행기를 쓰지 않고 쓰기가 없다(V19·V21).

라우트는 size 기본값·상한 검사(설정값) → ontology_views 호출 → 예외를 ApiException으로 바꾸는 일만 한다.
검사 순서(A-30~A-32): 경로 형식(422) → catalog.get(404, A-32는 base 다음 target) → 스냅샷(409·503, 그사이 사라지면 404)
→ (A-32) 결과 캐시 → 세마포어(503) → 계산.
Neo4j 일시 오류(연결 끊김·세션 만료·일시 오류)는 어느 단계든 503 ONTOLOGY_BUSY + Retry-After다(B2-FIX-B).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.api.ontology_views import diff_view, schema_view, version_page, version_view
from registry.context import require
from registry.contracts import PAGE_MAX, OntologyDiffView, OntologySchemaView, OntologyVersionPage, OntologyVersionView
from registry.ontology.catalog import (
    VERSION_PATH_PATTERN, SnapshotBusy, SnapshotUnreadable, VersionMeta, VersionNotFound,
)
from registry.ontology.compare import ComparisonBusy
from registry.ontology.compile import COMPILER_VERSION
from registry.stores.neo4j_client import UNAVAILABLE_ERRORS  # 라우트는 드라이버를 직접 import하지 않는다

log = logging.getLogger(__name__)

router = APIRouter(tags=["ontology"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]
# 부분마다 ASCII 숫자 1~9자리(앞자리 0 허용). 부분이 10자리 이상인 버전은 열 수 없다(422, catalog.VERSION_PATH_PATTERN)
VersionPath = Annotated[str, Path(pattern=VERSION_PATH_PATTERN, description="온톨로지 버전(예: 0.4.0)")]

NOT_FOUND = "ONTOLOGY_VERSION_NOT_FOUND"
UNREADABLE = "SNAPSHOT_UNREADABLE"
BUSY = "ONTOLOGY_BUSY"
BUSY_MESSAGE = "온톨로지 버전을 읽는 요청이 많습니다. 잠시 뒤 다시 시도하세요"
# 카탈로그(Neo4j)에 닿지 못한 일시 오류(B2-FIX-B, 25 S5, neo4j_client.UNAVAILABLE_ERRORS)는 500이 아니라 503 ONTOLOGY_BUSY +
# Retry-After로 알린다. 드라이버가 execute_read 안에서 이미 다시 시도한 뒤에 올라온 것이다


def _not_found(version: str) -> ApiException:
    return ApiException(404, NOT_FOUND, "온톨로지 버전을 찾을 수 없습니다", {"version": version})


def _busy(wait_seconds: float) -> ApiException:
    """503 + Retry-After(초 단위 정수로 올림). details는 대기 설정값 그대로다."""
    return ApiException(503, BUSY, BUSY_MESSAGE, {"retry_after_seconds": wait_seconds},
                        headers={"Retry-After": str(math.ceil(wait_seconds))})


def _unreadable(exc: SnapshotUnreadable) -> ApiException:
    """고정 문장과 메타데이터만 싣는다. 예외 원문(detail)은 로그에만 남긴다(V7)."""
    meta = exc.meta
    log.warning("온톨로지 버전 %s의 스냅샷을 읽을 수 없다(%s): %s", meta.version, exc.reason, exc.detail)
    return ApiException(
        409, UNREADABLE,
        f"온톨로지 버전 {meta.version}의 스냅샷을 이 서버가 읽을 수 없습니다. "
        f"관리자가 git 커밋 {meta.git_commit}의 원본으로 확인해야 합니다",
        {"version": meta.version, "reason": exc.reason, "compiler_version": meta.compiler_version,
         "current_compiler_version": COMPILER_VERSION, "git_commit": meta.git_commit})


@contextmanager
def _mapped(svc: ApiServices) -> Iterator[None]:
    """도메인 예외 → 오류 응답. 판단은 하지 않는다. Neo4j 일시 오류는 503(대기 값은 snapshot_wait_seconds, B2-FIX-B)."""
    try:
        yield
    except UNAVAILABLE_ERRORS as exc:
        log.warning("온톨로지 카탈로그(Neo4j)를 읽지 못해 503으로 알린다: %s: %s", type(exc).__name__, exc)
        raise _busy(svc.settings.ontology_versions.snapshot_wait_seconds) from exc
    except VersionNotFound as exc:
        raise _not_found(exc.version) from exc
    except SnapshotUnreadable as exc:
        raise _unreadable(exc) from exc
    except (SnapshotBusy, ComparisonBusy) as exc:
        raise _busy(exc.wait_seconds) from exc


def _meta(svc: ApiServices, version: str) -> VersionMeta:
    with _mapped(svc):  # 메타데이터 읽기의 Neo4j 장애도 503(B2-FIX-B)
        meta = svc.ontology_versions.catalog.get(version)
    if meta is None:
        raise _not_found(version)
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
    with _mapped(svc):
        return version_page(svc.ontology_versions, page, size or conf.default_page_size)


@router.get("/ontology/versions/{version}", response_model=OntologyVersionView, summary="A-30 온톨로지 버전 요약")
def get_version(svc: Services, version: VersionPath) -> OntologyVersionView:
    meta = _meta(svc, version)
    with _mapped(svc):
        return version_view(svc.ontology_versions, meta, svc.proposals.store.list({"applied"}),
                            require(svc.ctx.ops, "ops"))


@router.get("/ontology/versions/{version}/schema", response_model=OntologySchemaView, summary="A-31 스키마 전체")
def get_schema(svc: Services, version: VersionPath) -> OntologySchemaView:
    meta = _meta(svc, version)
    with _mapped(svc):
        return schema_view(svc.ontology_versions.catalog.snapshot(meta))


@router.get("/ontology/versions/{base}/diff/{target}", response_model=OntologyDiffView, summary="A-32 두 버전 비교")
def diff_versions(svc: Services, base: VersionPath, target: VersionPath) -> OntologyDiffView:
    base_meta = _meta(svc, base)
    target_meta = _meta(svc, target)
    with _mapped(svc):
        return diff_view(svc.ontology_versions, base_meta, target_meta,
                         svc.proposals.store.list({"applied"}),
                         require(svc.ctx.ops, "ops"))
