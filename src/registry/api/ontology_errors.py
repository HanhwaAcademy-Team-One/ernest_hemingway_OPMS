"""온톨로지 읽기 예외 → 오류 응답(CR-010 X3, db D2). CR-007 라우트(A-29~A-32)와 제안 그래프·판단(A-34·A-35)이 함께 쓴다.

매핑은 이 파일 한 곳이다. 판단은 하지 않는다.
- Neo4j 일시 오류(neo4j_client.UNAVAILABLE_ERRORS: 연결 끊김·세션 만료·일시 오류) → 503 ONTOLOGY_BUSY + Retry-After
  (대기 값은 snapshot_wait_seconds, B2-FIX-B). 드라이버가 execute_read 안에서 이미 다시 시도한 뒤에 올라온 것이다
- SnapshotBusy·ComparisonBusy·GraphBusy → 503 ONTOLOGY_BUSY + Retry-After(그 예외의 대기 값, db R4 c)
- SnapshotUnreadable → 409 SNAPSHOT_UNREADABLE(고정 문장과 메타데이터, 원문은 로그에만, V7)
- VersionNotFound → 404 ONTOLOGY_VERSION_NOT_FOUND
- OntologyVersionNotFound(현재 버전 없음: sync 전) → 409 ONTOLOGY_NOT_SYNCED
- ProposalNotReady(본문 없는 제안: queued·running·failed) → 409 PROPOSAL_NOT_READY
- ProposalBodyInvalid(그래프 빌더가 저장된 본문을 정규형 ProposalDraft로 읽지 못함. 요청이 아니라 저장된 데이터의
  문제다) → 409 PROPOSAL_BODY_INVALID(원문은 로그에만). pydantic ValidationError 자체는 매핑하지 않는다: 응답 모델·계약 모델을
  만들다 난 것은 코드·계약 결함이라 500으로 드러나야 한다(B3-FIX-A R1)
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager

from registry.api.deps import ApiServices
from registry.api.errors import ApiException
from registry.ontology.catalog import SnapshotBusy, SnapshotUnreadable, VersionNotFound
from registry.ontology.compare import ComparisonBusy
from registry.ontology.compile import COMPILER_VERSION
from registry.ontology.source import OntologyVersionNotFound
from registry.proposals.graph_types import GraphBusy, ProposalBodyInvalid, ProposalNotReady
from registry.stores.neo4j_client import UNAVAILABLE_ERRORS  # 라우트는 드라이버를 직접 import하지 않는다

log = logging.getLogger(__name__)

NOT_FOUND = "ONTOLOGY_VERSION_NOT_FOUND"
UNREADABLE = "SNAPSHOT_UNREADABLE"
BUSY = "ONTOLOGY_BUSY"
NOT_SYNCED = "ONTOLOGY_NOT_SYNCED"
NOT_READY = "PROPOSAL_NOT_READY"
BODY_INVALID = "PROPOSAL_BODY_INVALID"
BUSY_MESSAGE = "온톨로지 버전을 읽는 요청이 많습니다. 잠시 뒤 다시 시도하세요"


def not_found(version: str) -> ApiException:
    return ApiException(404, NOT_FOUND, "온톨로지 버전을 찾을 수 없습니다", {"version": version})


def busy(wait_seconds: float) -> ApiException:
    """503 + Retry-After(초 단위 정수로 올림). details는 대기 설정값 그대로다."""
    return ApiException(503, BUSY, BUSY_MESSAGE, {"retry_after_seconds": wait_seconds},
                        headers={"Retry-After": str(math.ceil(wait_seconds))})


def unreadable(exc: SnapshotUnreadable) -> ApiException:
    """고정 문장과 메타데이터만 싣는다. 예외 원문(detail)은 로그에만 남긴다(V7)."""
    meta = exc.meta
    log.warning("온톨로지 버전 %s의 스냅샷을 읽을 수 없다(%s): %s", meta.version, exc.reason, exc.detail)
    return ApiException(
        409, UNREADABLE,
        f"온톨로지 버전 {meta.version}의 스냅샷을 이 서버가 읽을 수 없습니다. "
        f"관리자가 git 커밋 {meta.git_commit}의 원본으로 확인해야 합니다",
        {"version": meta.version, "reason": exc.reason, "compiler_version": meta.compiler_version,
         "current_compiler_version": COMPILER_VERSION, "git_commit": meta.git_commit})


def not_synced() -> ApiException:
    return ApiException(409, NOT_SYNCED, "현재 온톨로지 버전이 없습니다. 관리자가 registry ontology sync를 먼저 해야 합니다")


def not_ready(exc: ProposalNotReady) -> ApiException:
    return ApiException(409, NOT_READY, "아직 내용이 없는 제안입니다(생성 중이거나 실패). 그래프를 그릴 수 없습니다",
                        {"proposal_id": exc.proposal_id, "status": exc.status})


@contextmanager
def ontology_errors(svc: ApiServices) -> Iterator[None]:
    """도메인 예외 → 오류 응답(위 표). 판단은 하지 않는다."""
    try:
        yield
    except UNAVAILABLE_ERRORS as exc:
        log.warning("온톨로지(Neo4j)를 읽지 못해 503으로 알린다: %s: %s", type(exc).__name__, exc)
        raise busy(svc.settings.ontology_versions.snapshot_wait_seconds) from exc
    except VersionNotFound as exc:
        raise not_found(exc.version) from exc
    except OntologyVersionNotFound as exc:
        raise not_synced() from exc
    except SnapshotUnreadable as exc:
        raise unreadable(exc) from exc
    except (SnapshotBusy, ComparisonBusy, GraphBusy) as exc:
        raise busy(exc.wait_seconds) from exc
    except ProposalNotReady as exc:
        raise not_ready(exc) from exc
    except ProposalBodyInvalid as exc:
        log.warning("저장된 제안 본문을 정규형으로 읽지 못했다: %s: %s", exc, exc.__cause__)
        raise ApiException(409, BODY_INVALID, "저장된 제안 내용이 정규형이 아니라 그래프를 그릴 수 없습니다. 관리자가 확인합니다",
                           {"errors": exc.errors}) from exc
