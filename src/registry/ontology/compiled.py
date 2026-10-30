"""컴파일된 온톨로지 스냅샷(PRD 10.2절). 불변이고 JSON으로 왕복한다. 읽기 API는 Step 2b에서 더한다.

해시는 파일 바이트가 아니라 내용(version·hash·warnings 제외)을 키 정렬한 정규 JSON의 SHA-256이다.
순서가 뜻이 없는 목록(표기, 규칙 id 등)은 컴파일러가 정렬해 두므로 CSV 행 순서나 주석은 해시에 영향이 없다.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

Level = Literal["error", "warning"]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EffectiveProperty(_Frozen):
    """조상 경로를 따라 필드 단위로 병합한 제약."""

    required: bool
    min: float | None
    max: float | None
    severity: dict[str, Level]


class KeyProperty(_Frozen):
    prop: str
    blocking: bool
    weight: float
    tolerance: float | None
    tolerance_type: Literal["absolute", "relative"] | None


class CompiledClass(_Frozen):
    label: dict[str, str | None]
    definition: str
    parent: str | None
    leaf: bool
    path: list[str]  # 루트부터 자신까지
    family_root: str | None  # key_properties를 정의한 가장 가까운 조상(자신 포함)
    properties: dict[str, EffectiveProperty]
    declared: dict[str, dict[str, Any]]  # 원본에 적힌 제약 그대로(Neo4j HAS_PROPERTY용)
    key_properties: list[KeyProperty]  # 상속된 핵심 속성(순서 = part_label 순서)
    distinguishing: list[str]  # 조상 경로의 구분 속성 합
    own_distinguishing: list[str]  # 이 클래스에 적힌 구분 속성(Neo4j DISTINGUISHED_BY용)
    sibling_markers: list[str]  # 형제 리프의 구분 속성 중 이 클래스에 없는 것
    rules: list[str]
    terms: list[str]  # normalize_term한 표기


class CompiledProperty(_Frozen):
    label: dict[str, str | None]
    datatype: Literal["string", "decimal", "concept"]
    canonical_unit: str | None
    assume_unit: bool
    scheme: str | None
    pattern: str | None
    value_patterns: list[dict[str, Any]]
    terms: list[str]


class CompiledConcept(_Frozen):
    scheme: str
    pref_label: str
    broader: str | None
    selectable: bool
    is_none: bool
    terms: list[str]


class CompiledUnit(_Frozen):
    unit: str  # 원래 표기
    dimension: str
    canonical_unit: str
    factor: float


class TermTarget(_Frozen):
    type: Literal["class", "concept", "property"]
    code: str


class TermEntry(_Frozen):
    text: str  # 대표 원문 표기(사람이 보는 값)
    targets: list[TermTarget]


class CompiledRule(_Frozen):
    type: str
    applies_to: str
    severity: Level
    message: str
    spec: dict[str, Any]  # 유형별 필드


class CompiledOntology(_Frozen):
    version: str
    hash: str
    severity_defaults: dict[str, Level]
    classes: dict[str, CompiledClass]
    properties: dict[str, CompiledProperty]
    concepts: dict[str, CompiledConcept]
    units: dict[str, CompiledUnit]  # 키는 normalize_term(unit)
    terms: dict[str, TermEntry]  # normalize_term(표기) -> 가리키는 대상
    rules: dict[str, CompiledRule]
    warnings: list[str] = []  # 컴파일 경고. 해시에 넣지 않는다

    def content(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"version", "hash", "warnings"})

    def to_json(self) -> str:
        return self.model_dump_json()

    @classmethod
    def from_json(cls, text: str) -> CompiledOntology:
        return cls.model_validate_json(text)


def content_hash(content: dict[str, Any]) -> str:
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
