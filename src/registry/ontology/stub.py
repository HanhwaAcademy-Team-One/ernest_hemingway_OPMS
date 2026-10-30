"""Step 1 자리표시 온톨로지. CompiledOntology(Step 2a)와 FileOntologySource·Neo4jOntologySource(Step 2b)가 나오면 지운다.

스텁 노드·Studio·CLI가 LLM·Neo4j 없이 끝까지 돌 수 있게 작은 볼트 계층과 속성 명세를 데이터로 준다.
테스트는 StubOntologySource.current를 바꿔 '검토 중 규칙 버전 변경'을, versions로 버전별 스냅샷을 준다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

STUB_VERSION = "0.0.0-stub"

# 코드 -> (라벨, 상위 코드)
STUB_CLASSES: dict[str, tuple[str, str | None]] = {
    "MechanicalPart": ("기계부품", None),
    "Fastener": ("체결부품", "MechanicalPart"),
    "Bolt": ("볼트", "Fastener"),
    "HexBolt": ("육각볼트", "Bolt"),
    "HexFlangeBolt": ("육각플랜지볼트", "Bolt"),
}

_MATERIALS = [{"code": "SUS304", "label": "SUS304"}, {"code": "SUS316", "label": "SUS316"},
              {"code": "SCM435", "label": "SCM435"}]


def _spec(prop_key: str, label: str, datatype: str, *, required: bool = True, canonical_unit: str | None = None,
          allowed: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {"prop_key": prop_key, "label": label, "required": required, "datatype": datatype,
            "canonical_unit": canonical_unit, "assume_unit": False, "scheme": None, "allowed": allowed or [],
            "terms": [label], "pattern": None, "min": None, "max": None}


_SURFACES = [{"code": "ZincPlated", "label": "아연도금"}, {"code": "Plain", "label": "무처리"}]

_BOLT_SPECS = [
    _spec("threadSize", "나사 규격", "string"),
    _spec("length", "길이", "decimal", canonical_unit="mm"),
    _spec("material", "재질", "concept", allowed=_MATERIALS),
    _spec("surfaceTreatment", "표면처리", "concept", required=False, allowed=_SURFACES),
]
STUB_SPECS: dict[str, list[dict[str, Any]]] = {
    "HexBolt": _BOLT_SPECS,
    "HexFlangeBolt": [*_BOLT_SPECS, _spec("flangeDiameter", "플랜지 지름", "decimal", canonical_unit="mm")],
}
STUB_KEY_PROPERTIES = [{"prop_key": key, "blocking": key != "length", "weight": 1.0, "tolerance": 0.0,
                        "tolerance_type": "abs"} for key in ("threadSize", "length", "material", "surfaceTreatment")]


@dataclass(frozen=True)
class StubSnapshot:
    version: str = STUB_VERSION
    classes: dict[str, tuple[str, str | None]] = field(default_factory=lambda: dict(STUB_CLASSES))
    specs: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: dict(STUB_SPECS))

    def _path(self, code: str) -> list[str]:
        path: list[str] = []
        current: str | None = code
        while current is not None:
            path.insert(0, current)
            current = self.classes[current][1]
        return path

    def leaf_classes(self) -> list[dict[str, Any]]:
        return [{"class_code": code, "label": label, "terms": [label], "path": self._path(code), "definition": "",
                 "distinguishing": []} for code, (label, _) in self.classes.items() if self.is_leaf(code)]

    def class_info(self, code: str) -> dict[str, Any] | None:
        if code not in self.classes:
            return None
        return {"class_code": code, "label": self.classes[code][0], "path": self._path(code)}

    def is_leaf(self, code: str) -> bool:
        return code in self.classes and all(parent != code for _, parent in self.classes.values())

    def property_specs(self, class_code: str) -> list[dict[str, Any]]:
        return [dict(spec) for spec in self.specs.get(class_code, [])]

    def key_properties(self, class_code: str) -> list[dict[str, Any]]:
        own = {spec["prop_key"] for spec in self.specs.get(class_code, [])}
        return [dict(kp) for kp in STUB_KEY_PROPERTIES if kp["prop_key"] in own]

    def part_label(self, class_code: str, values: dict[str, Any]) -> str:
        """클래스 라벨 뒤에 핵심 속성값을 key_properties 순서로 잇는다. 개념은 라벨, 숫자는 값 + 기준 단위, 없는 값은 건너뛴다."""
        info = self.class_info(class_code)
        specs = {s["prop_key"]: s for s in self.specs.get(class_code, [])}
        words = [info["label"] if info else class_code]
        for kp in self.key_properties(class_code):
            value = values.get(kp["prop_key"])
            if value is None:
                continue
            spec = specs[kp["prop_key"]]
            if spec["datatype"] == "concept":
                words.append(next((a["label"] for a in spec["allowed"] if a["code"] == value), str(value)))
            elif spec["datatype"] == "decimal":
                words.append(f"{float(value):g}{spec['canonical_unit'] or ''}")
            else:
                words.append(str(value))
        return " ".join(words)


@dataclass
class StubOntologySource:
    """current_version()은 current를, load(v)는 versions[v](없으면 기본 스냅샷)를 돌려준다."""

    current: str = STUB_VERSION
    versions: dict[str, StubSnapshot] = field(default_factory=dict)

    def current_version(self) -> str:
        return self.current

    def load(self, version: str) -> StubSnapshot:
        return self.versions.get(version) or StubSnapshot(version=version)
