"""시드 제품(data/seed/parts.yaml·suppliers.yaml) 읽기와 검사(PRD 10.1절, 10.4절 7번).

registry seed load(Neo4j)와 InMemoryProductRepo(테스트·gold·데모 백엔드)가 같은 검사를 거친 값을 쓴다.
시드 값은 정규형(개념은 코드, 숫자는 기준 단위)이고, 현재 스냅샷의 validate를 통과해야 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from registry.ontology.compiled import CompiledOntology
from registry.ontology.terms import normalize_part_no

SEED_SOURCE = "seed"  # 시드 협력사 품번 연결의 REFERS_TO.source(협력사 품번을 어디서 얻었나, CR-002 D8). 출처 상수가 아니다


class _Seed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SeedSupplierPart(_Seed):
    supplier: str
    supplier_part_no: str


class SeedPart(_Seed):
    part_no: str
    class_code: str = Field(alias="class")
    props: dict[str, Any]
    supplier_parts: list[SeedSupplierPart] = []


class SeedSupplier(_Seed):
    name: str


class SeedError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("시드 오류:\n- " + "\n- ".join(errors))


@dataclass(frozen=True)
class PartRow:
    """적재할 품목 하나(검사·투영을 마친 값)."""

    part_no: str
    class_code: str
    values: dict[str, Any]
    blocking_key: str | None
    concepts: list[dict[str, str]]  # [{prop, code}] HAS_VALUE용
    concept_props: list[str]  # 이 클래스의 개념형 속성 전부(재연결 전에 지울 HAS_VALUE)
    supplier_parts: list[dict[str, str]]  # [{supplier, supplier_part_no, key}]


@dataclass(frozen=True)
class SeedPlan:
    suppliers: dict[str, str]  # code -> name
    parts: list[PartRow]
    warnings: list[str]


def supplier_part_key(supplier: str, supplier_part_no: str) -> str | None:
    """:SupplierPart.key. 비교 키가 빈 협력사 품번('-'·'/')은 협력사 품번이 아니라 None이다(조회·저장하지 않는다)."""
    key = normalize_part_no(supplier_part_no)
    return f"{supplier}|{key}" if key else None


def read_seed(seed_dir: Path) -> tuple[dict[str, SeedSupplier], list[SeedPart]]:
    suppliers = yaml.safe_load((seed_dir / "suppliers.yaml").read_text(encoding="utf-8"))["suppliers"] or {}
    parts = yaml.safe_load((seed_dir / "parts.yaml").read_text(encoding="utf-8"))["parts"] or []
    return ({code: SeedSupplier.model_validate(v) for code, v in suppliers.items()},
            [SeedPart.model_validate(p) for p in parts])


def _canonical(snapshot: CompiledOntology, class_code: str, props: dict[str, Any]) -> dict[str, Any]:
    """YAML 정수(30)를 decimal 속성의 float(30.0)로 맞춘다."""
    out = dict(props)
    for key, value in props.items():
        spec = snapshot.properties.get(key)
        if spec is not None and spec.datatype == "decimal" and isinstance(value, int) and not isinstance(value, bool):
            out[key] = float(value)
    return out


def plan_seed(snapshot: CompiledOntology, seed_dir: Path) -> SeedPlan:
    """시드를 검사하고 적재할 행을 만든다. 오류가 하나라도 있으면 SeedError(아무것도 쓰지 않는다)."""
    suppliers, parts = read_seed(seed_dir)
    errors: list[str] = []
    warnings: list[str] = []
    rows: list[PartRow] = []
    seen_keys: dict[str, str] = {}
    for part in parts:
        where = f"parts.{part.part_no}"
        if not snapshot.is_leaf(part.class_code):
            errors.append(f"{where}: {part.class_code}은(는) 스냅샷 {snapshot.version}의 리프 클래스가 아니다")
            continue
        values = _canonical(snapshot, part.class_code, part.props)
        for issue in snapshot.validate(part.class_code, values):
            line = f"{where}.{issue['prop_key']}: {issue['code']} — {issue['message']}"
            (errors if issue["level"] == "error" else warnings).append(line)
        kept, _dropped = snapshot.project(part.class_code, values)
        supplier_parts = []
        for sp in part.supplier_parts:
            if sp.supplier not in suppliers:
                errors.append(f"{where}: 협력사 {sp.supplier}이(가) suppliers.yaml에 없다")
                continue
            key = supplier_part_key(sp.supplier, sp.supplier_part_no)
            if key is None:
                errors.append(f"{where}: 협력사 품번 {sp.supplier_part_no!r}의 비교 키가 비었다(구분 기호뿐)")
                continue
            if seen_keys.setdefault(key, part.part_no) != part.part_no:
                errors.append(f"{where}: 협력사 품번 {sp.supplier_part_no}이(가) {seen_keys[key]}에도 있다")
            supplier_parts.append({"supplier": sp.supplier, "supplier_part_no": sp.supplier_part_no, "key": key})
        concept_props = [k for k in snapshot.classes[part.class_code].properties
                         if snapshot.properties[k].datatype == "concept"]
        rows.append(PartRow(
            part_no=part.part_no, class_code=part.class_code, values=kept,
            blocking_key=snapshot.blocking_key(part.class_code, kept),
            concepts=[{"prop": k, "code": str(kept[k])} for k in concept_props if kept.get(k) is not None],
            concept_props=concept_props, supplier_parts=supplier_parts,
        ))
    if errors:
        raise SeedError(errors)
    return SeedPlan(suppliers={code: s.name for code, s in suppliers.items()}, parts=rows, warnings=warnings)
