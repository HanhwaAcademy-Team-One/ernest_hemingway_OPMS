"""규칙 스냅샷을 주는 쪽(OntologySource)과 노드·decision.py가 보는 스냅샷 읽기 API의 Protocol(PRD 10.5절).

OntologySnapshot은 CompiledOntology 읽기 API 중 지금까지 쓰는 것만 담는다. Step 2a·2b에서 CompiledOntology가
이 Protocol을 만족하도록 구현하고, 노드가 새 API를 쓰게 되면 여기에 더한다.
"""

from __future__ import annotations

from typing import Any, Protocol


class OntologySnapshot(Protocol):
    version: str

    def leaf_classes(self) -> list[dict[str, Any]]:
        """[{class_code, label, terms, path, definition, distinguishing}]"""
        ...

    def class_info(self, code: str) -> dict[str, Any] | None:
        """{class_code, label, path(루트부터 자신까지의 코드)}. 없는 클래스면 None"""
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
