"""규칙 스냅샷을 주는 쪽(OntologySource)과 노드·decision.py가 보는 스냅샷 읽기 API의 Protocol, 그리고 구현(PRD 10.5절).

- Neo4jOntologySource: 운영. OntologyVersion.snapshot을 읽어 역직렬화하고 버전 키로 프로세스 안에서 캐시한다
- FileOntologySource: 테스트·검사 스크립트. 원본을 compile_ontology로 컴파일한다(노드는 원본을 직접 읽지 않는다)
노드는 load(state["ontology_version"])만 부른다.

반영된 적 있는 코드의 이력(OntologyHistory, CR-003 E19)도 여기서 구현한다. 노드가 보는 OntologySource는 넓히지 않고,
제안 서비스·CLI만 Backend.proposals.history로 받는다.
- Neo4jOntologyHistory: 모든 :OntologyVersion 스냅샷의 코드 합집합(diff.history_of). 쿼리 결과의 순서에 기대지 않는다
- FileOntologyHistory: 원본 디렉터리 하나 = 버전 하나라 그 버전의 코드가 곧 이력이다(데모 백엔드·테스트)
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology
    from registry.ontology.diff import CodeHistory
    from registry.stores.neo4j_client import Neo4jClient


class OntologySnapshot(Protocol):
    """노드·decision.py가 쓰는 스냅샷 읽기 API의 부분. CompiledOntology가 만족한다."""

    version: str

    def leaf_classes(self) -> list[dict[str, Any]]:
        """[{class_code, label, terms, path, definition, distinguishing}]"""
        ...

    def class_info(self, code: str) -> dict[str, Any] | None:
        """{class_code, label, path(루트부터 자신까지의 코드), …}. 없는 클래스면 None"""
        ...

    def is_leaf(self, code: str) -> bool: ...

    def property_specs(self, class_code: str) -> list[dict[str, Any]]:
        """[{prop_key, label, required, datatype, canonical_unit, assume_unit, scheme, allowed, terms, pattern, min, max}]"""
        ...

    def key_properties(self, class_code: str) -> list[dict[str, Any]]:
        """[{prop_key, blocking, weight, tolerance, tolerance_type}]"""
        ...

    def part_label(self, class_code: str, values: dict[str, Any]) -> str: ...


class OntologySource(Protocol):
    def current_version(self) -> str: ...

    def load(self, version: str) -> OntologySnapshot:
        """버전 키로 프로세스 안에서 캐시한다."""
        ...


class OntologyVersionNotFound(LookupError):
    pass


class FileOntologySource:
    """원본 디렉터리 하나 = 버전 하나."""

    def __init__(self, src_dir: str | Path) -> None:
        self.src_dir = Path(src_dir)

    @cached_property
    def compiled(self) -> CompiledOntology:
        from registry.ontology.compile import compile_ontology

        return compile_ontology(self.src_dir)

    def current_version(self) -> str:
        return self.compiled.version

    def load(self, version: str) -> CompiledOntology:
        if version != self.compiled.version:
            raise OntologyVersionNotFound(f"{self.src_dir}의 버전은 {self.compiled.version}이다(요청 {version})")
        return self.compiled


class Neo4jOntologySource:
    """current_version()은 매번 조회한다(검토 중 sync를 알아채야 한다). 스냅샷은 버전이 불변이므로 캐시한다."""

    def __init__(self, client: Neo4jClient) -> None:
        self.client = client
        self._cache: dict[str, CompiledOntology] = {}

    def current_version(self) -> str:
        from registry.ontology import queries

        record = self.client.read(lambda tx: tx.run(queries.CURRENT_VERSION_ONLY).single())
        if record is None:
            raise OntologyVersionNotFound("Neo4j에 현재 온톨로지 버전이 없다. registry ontology sync를 먼저 실행한다")
        return record["version"]

    def load(self, version: str) -> CompiledOntology:
        if version not in self._cache:
            from registry.ontology import queries
            from registry.ontology.compiled import CompiledOntology

            record = self.client.read(lambda tx: tx.run(queries.VERSION_SNAPSHOT, version=version).single())
            if record is None:
                raise OntologyVersionNotFound(f"Neo4j에 온톨로지 버전 {version}이 없다")
            self._cache[version] = CompiledOntology.from_json(record["snapshot"])
        return self._cache[version]


class FileOntologyHistory:
    """FileOntologySource의 버전 하나가 이력 전부다(지운 코드가 생길 수 없다)."""

    def __init__(self, source: FileOntologySource) -> None:
        self.source = source

    def codes_ever(self) -> CodeHistory:
        from registry.ontology.diff import history_of

        return history_of([self.source.compiled])


class Neo4jOntologyHistory:
    """매번 모든 :OntologyVersion을 읽는다(sync로 버전이 늘어난다). 스냅샷은 버전이 불변이므로 역직렬화 결과를 캐시한다.
    합집합(diff.history_of)만 쓰므로 ALL_VERSION_SNAPSHOTS의 순서(버전 문자열 순)에 기대지 않는다."""

    def __init__(self, client: Neo4jClient) -> None:
        self.client = client
        self._cache: dict[str, CompiledOntology] = {}

    def codes_ever(self) -> CodeHistory:
        from registry.ontology import queries
        from registry.ontology.compiled import CompiledOntology
        from registry.ontology.diff import history_of

        records = self.client.read(lambda tx: [r.data() for r in tx.run(queries.ALL_VERSION_SNAPSHOTS)])
        for record in records:
            if record["version"] not in self._cache:
                self._cache[record["version"]] = CompiledOntology.from_json(record["snapshot"])
        return history_of(self._cache[r["version"]] for r in records)
