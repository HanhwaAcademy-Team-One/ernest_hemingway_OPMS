"""제안 관계 그래프 서비스(CR-010 G14). ProposalGraphBuilder(graph_types.py)의 구현이다.

순서(G14): 본문 확인(ProposalNotReady) → 기준 읽기(현재 버전 → 카탈로그 메타 → 스냅샷. 스냅샷 적재 대기는 카탈로그의
snapshot_wait_seconds) → 캐시 확인 → 코드 이력(codes_ever, Neo4j. 슬롯 밖, B3-FIX-A S5) → 계산 슬롯 획득(graph_wait_seconds,
넘으면 GraphBusy) → 캐시 다시 확인(db R4 a) → 계산(build_graph. 변경 목록은 compare.compare 순수 호출이고 VersionComparer
세마포어를 거치지 않는다, G9) → 캐시 저장 → 슬롯 해제. 슬롯 안은 순수 계산뿐이고 다른 세마포어·Neo4j를 부르지 않는다.
카탈로그·Neo4j 예외는 그대로 올린다(X3이 응답으로 바꾼다). 다만 현재 버전의 카탈로그 메타·스냅샷이 없으면(VersionNotFound)
요청한 버전이 없다는 404가 아니라 sync가 끝나지 않은 상태라 OntologyVersionNotFound(409 ONTOLOGY_NOT_SYNCED)로 바꾼다
(B3-FIX-A S4. A-34·A-35는 버전을 받지 않는다).

- 캐시 키: (content_digest, 제안의 base_version, 기준 버전, 기준 해시). LRU(graph_cache_size)
- codes_ever(): 기준 해시 키로 하나만 캐시한다(새 버전이 나오면 현재 해시도 바뀐다)
- last_basis_version(): 마지막으로 계산하거나 캐시에서 돌려준 그래프의 기준 버전(메모리 값, Neo4j 호출 없음)
잠금 순서: 맵 잠금(캐시·이력·마지막 기준) 하나와 슬롯 세마포어. 맵 잠금은 짧게 잡고, 잡은 채 슬롯을 기다리거나 계산하지 않는다.
neo4j·sqlalchemy·ontology.loader를 import하지 않는다(G15).
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Protocol

from registry.config import Settings
from registry.ontology.catalog import OntologyCatalog, VersionNotFound
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory
from registry.ontology.source import OntologyVersionNotFound
from registry.proposals.digest import content_digest
from registry.proposals.graph import build_graph
from registry.proposals.graph_types import BuiltGraph, GraphBusy, ProposalNotReady
from registry.proposals.records import OntologyHistory, ProposalRecord

CacheKey = tuple[str, str, str, str]  # (content_digest, base_version, basis_version, basis_hash)


class CurrentVersion(Protocol):
    """현재 온톨로지 버전 읽기. OntologySource(Neo4j·파일)가 만족한다."""

    def current_version(self) -> str: ...


class GraphBuildFn(Protocol):
    def __call__(self, record: ProposalRecord, basis: CompiledOntology, *, settings: Settings,
                 history: CodeHistory) -> BuiltGraph: ...


class ProposalGraphService:
    """ProposalGraphBuilder 구현. 조립(context.py)은 C10-2가 한다: 운영은 Neo4jOntologySource·Neo4j 카탈로그·
    Neo4jOntologyHistory, 데모는 FileOntologySource·MemoryOntologyCatalog·FileOntologyHistory."""

    def __init__(self, *, source: CurrentVersion, catalog: OntologyCatalog, history: OntologyHistory,
                 settings: Settings, build: GraphBuildFn = build_graph) -> None:
        cfg = settings.proposal_review
        self._source, self._catalog, self._history = source, catalog, history
        self._settings, self._build = settings, build
        self._size, self._wait = cfg.graph_cache_size, cfg.graph_wait_seconds
        self._slots = threading.BoundedSemaphore(cfg.max_concurrent_graphs)
        self._lock = threading.Lock()
        self._cache: OrderedDict[CacheKey, BuiltGraph] = OrderedDict()
        self._codes: tuple[str, CodeHistory] | None = None
        self._last_basis: str | None = None

    def build(self, record: ProposalRecord) -> BuiltGraph:
        if not (record.edited or record.draft):
            raise ProposalNotReady(record.proposal_id, record.status)
        basis = self._basis()
        key = (content_digest(record), record.base_version, basis.version, basis.hash)
        if (hit := self._cached(key)) is None:
            hit = self._compute(key, record, basis)
        with self._lock:
            self._last_basis = basis.version
        return hit

    def last_basis_version(self) -> str | None:
        with self._lock:
            return self._last_basis

    # ------------------------------------------------------------ 내부

    def _basis(self) -> CompiledOntology:
        version = self._source.current_version()
        try:
            meta = self._catalog.get(version)
            if meta is None:
                raise VersionNotFound(version)
            return self._catalog.snapshot(meta)  # 메타를 읽은 뒤 사라져도 VersionNotFound다
        except VersionNotFound as exc:
            raise OntologyVersionNotFound(
                f"현재 온톨로지 버전 {version}의 카탈로그 메타·스냅샷이 없다. registry ontology sync를 다시 실행한다") from exc

    def _compute(self, key: CacheKey, record: ProposalRecord, basis: CompiledOntology) -> BuiltGraph:
        history = self._codes_ever(basis.hash)  # Neo4j 읽기는 슬롯 밖에서(슬롯을 쥔 채 기다리지 않는다, B3-FIX-A S5)
        if not self._slots.acquire(timeout=self._wait):
            raise GraphBusy(self._wait)
        try:
            if (hit := self._cached(key)) is not None:
                return hit
            built = self._build(record, basis, settings=self._settings, history=history)
            self._store(key, built)  # 슬롯을 놓기 전에 넣어, 슬롯을 기다리던 같은 키 요청이 다시 확인할 때 보게 한다
            return built
        finally:
            self._slots.release()

    def _codes_ever(self, basis_hash: str) -> CodeHistory:
        with self._lock:
            if self._codes is not None and self._codes[0] == basis_hash:
                return self._codes[1]
        codes = self._history.codes_ever()
        with self._lock:
            self._codes = (basis_hash, codes)
        return codes

    def _cached(self, key: CacheKey) -> BuiltGraph | None:
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
            return hit

    def _store(self, key: CacheKey, built: BuiltGraph) -> None:
        with self._lock:
            self._cache[key] = built
            self._cache.move_to_end(key)
            while len(self._cache) > self._size:
                self._cache.popitem(last=False)
