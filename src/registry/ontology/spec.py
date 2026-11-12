"""온톨로지 원본 파일(YAML·CSV)의 Pydantic 모델과 읽기(PRD 10.1절). 원본을 읽는 곳은 이 모듈뿐이다.

원본을 읽는 쪽은 compile·sync·검사 스크립트와 테스트 픽스처다. 노드는 원본을 읽지 않는다(CLAUDE.md 원칙 2).
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

Level = Literal["error", "warning"]
Datatype = Literal["string", "decimal", "concept"]
SEMVER = r"^\d+\.\d+\.\d+$"


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Label(_Spec):
    ko: str
    en: str | None = None


class OntologyMeta(_Spec):
    version: str = Field(pattern=SEMVER)
    severity_defaults: dict[str, Level]


class KeyPropertySpec(_Spec):
    prop: str
    blocking: bool = False
    weight: float = Field(default=1.0, gt=0)
    tolerance: float | None = Field(default=None, ge=0)
    tolerance_type: Literal["absolute", "relative"] | None = None


class ClassSpec(_Spec):
    parent: str | None = None
    label: Label
    definition: str = ""
    key_properties: list[KeyPropertySpec] | None = None
    distinguishing_properties: list[str] = []


class ValuePattern(_Spec):
    match: str
    to: str
    inferred: bool = False


class LookupSpec(_Spec):
    """다른 속성(key) 값에 딸린 값 표(KAN-104). 예: 나사 규격별 피치(보통·가는 나사).

    table은 {key 값: {열 개념 코드: [값, …]}}다. 열은 scheme 체계의 개념이고, 원문이 '세목'처럼 열 이름만 주면
    그 열의 값으로 고른다. 원문에 값이 없으면 default 열의 값을 관례로 채운다(그 열에 값이 하나일 때만).
    """

    key: str
    scheme: str
    default: str | None = None
    table: dict[str, dict[str, list[float]]]


class PropertySpec(_Spec):
    label: Label
    datatype: Datatype
    canonical_unit: str | None = None
    assume_unit: bool = False
    scheme: str | None = None
    pattern: str | None = None
    value_patterns: list[ValuePattern] = []
    lookup: LookupSpec | None = None
    # 원문에 값이 없을 때 관례로 채우는 개념 코드(KAN-126, 예: 나사 방향 생략 = 오른나사). concept 속성만 쓴다
    omitted_default: str | None = None
    # 속성이 무엇을 뜻하는지 한 문장(0.21.0). 비어 있어도 된다
    definition: str = ""


class ConstraintSpec(_Spec):
    """적은 필드만 상위 제약을 덮어쓴다(None = 상속)."""

    required: bool | None = None
    min: float | None = None
    max: float | None = None
    severity: dict[str, Level] | None = None
    # CR-NEXT H1. 이 클래스(와 하위 클래스)가 그 속성을 고정하는 개념 코드. concept 속성만 쓰고, 값은 그 체계의 선택 가능한 개념이다
    fixed: str | None = None


class ConceptRow(_Spec):
    scheme: str
    code: str
    pref_label: str
    broader: str | None = None
    selectable: bool
    is_none: bool

    @field_validator("broader", mode="before")
    @classmethod
    def _empty_is_none(cls, value: Any) -> Any:
        return value or None


class TermRow(_Spec):
    target_type: Literal["class", "concept", "property"]
    target_code: str
    text: str = Field(min_length=1)
    lang: str


class UnitRow(_Spec):
    dimension: str
    unit: str
    canonical_unit: str
    factor: float = Field(gt=0)


class RuleBase(BaseModel):
    """rules.yaml 한 항목의 공통 필드. 유형별 필드는 rules/<type>.py의 Spec이 더한다."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    id: str
    type: str
    applies_to: str
    severity: Level
    message: str


class RelationPairSpec(_Spec):
    """관계 한 쌍(KAN-126). from 클래스와 to 클래스(하위 클래스가 물려받는다)의 부품이 match 속성 값이 모두 같으면 관계가 성립한다.
    prefer는 성립 여부에 쓰지 않는 권장 조건이다."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    from_class: str = Field(alias="from")
    to_class: str = Field(alias="to")
    match: list[str] = Field(min_length=1)
    prefer: list[str] = []


class RelationSpec(_Spec):
    """relations.yaml 한 항목(KAN-126). 계산형이라 부품 사이에 저장하지 않고, 조회할 때 이 규칙으로 판정한다."""

    label: Label
    definition: str = ""
    symmetric: bool = False  # 참이면 from→to로 적어도 to→from으로도 쓴다
    terms: list[str] = []
    pairs: list[RelationPairSpec] = Field(min_length=1)


class SourceFiles(_Spec):
    """원본 전체. rules는 유형 플러그인이 검증하기 전의 dict다."""

    meta: OntologyMeta
    classes: dict[str, ClassSpec]
    properties: dict[str, PropertySpec]
    constraints: dict[str, dict[str, ConstraintSpec]]
    rules: list[dict[str, Any]]
    concepts: list[ConceptRow]
    terms: list[TermRow]
    units: list[UnitRow]
    relations: dict[str, RelationSpec] = {}  # KAN-126. relations.yaml이 없으면 비어 있다


class SourceError(ValueError):
    """원본 파일을 읽을 수 없거나 형식이 맞지 않는다."""


def _yaml(path: Path, key: str | None) -> Any:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SourceError(f"{path.name}: {exc}") from exc
    if key is None:
        return data or {}
    if not isinstance(data, dict) or key not in data:
        raise SourceError(f"{path.name}: 최상위 키 '{key}'가 없다")
    return data[key] or ({} if key != "rules" else [])


def _csv(path: Path) -> list[dict[str, str]]:
    """#으로 시작하는 줄은 주석. 셀 앞뒤 공백은 지운다."""
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]
    except OSError as exc:
        raise SourceError(f"{path.name}: {exc}") from exc
    return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(io.StringIO("\n".join(lines)))]


def _bool(value: str) -> bool:
    if value.lower() not in ("true", "false"):
        raise SourceError(f"true/false가 아니다: {value!r}")
    return value.lower() == "true"


def read_source(src_dir: Path) -> SourceFiles:
    """ontology/ 디렉터리를 읽어 형식을 검증한다. 참조·의미 검사는 compile.py가 한다."""
    try:
        concepts = [{**row, "selectable": _bool(row["selectable"]), "is_none": _bool(row["is_none"])}
                    for row in _csv(src_dir / "vocab" / "concepts.csv")]
        return SourceFiles(
            meta=_yaml(src_dir / "ontology.yaml", None),
            classes=_yaml(src_dir / "classes.yaml", "classes"),
            properties=_yaml(src_dir / "properties.yaml", "properties"),
            constraints=_yaml(src_dir / "constraints.yaml", "constraints"),
            rules=_yaml(src_dir / "rules.yaml", "rules"),
            concepts=concepts,
            terms=_csv(src_dir / "vocab" / "terms.csv"),
            units=_csv(src_dir / "units.csv"),
            relations=_yaml(src_dir / "relations.yaml", "relations") if (src_dir / "relations.yaml").exists() else {},
        )
    except ValidationError as exc:
        raise SourceError(f"원본 형식 오류:\n{exc}") from exc
    except KeyError as exc:
        raise SourceError(f"CSV 열이 없다: {exc}") from exc
