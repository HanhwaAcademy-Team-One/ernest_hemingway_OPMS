"""부품 속성 검색 테스트(CR-005 U2)가 함께 쓰는 검색용 스냅샷·품목 표·요청 표. 단위(메모리)와 Neo4j 테스트가 같은 표를 쓴다.

검색용 스냅샷 = tests/fixtures/ontology + 아래 변형(원본은 바꾸지 않는다):
- Standoff(Fastener 아래 리프): 계열 뿌리. 블로킹 threadSize(string)·material(concept), widthAcrossFlats 상대 허용오차 0.05
- 계열이 없는 클래스(Spacer)는 컴파일이 막으므로(L1) with_spacer()가 스냅샷을 고쳐 만든다(메모리 단위 테스트만)
- material 체계에 code "NA" 개념(settings.normalize.null_tokens의 "na"와 같은 표기, PS24)
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from registry.config import Settings
from registry.contracts import EqualsCriterionIn, PartSearchIn, RangeCriterionIn
from registry.ontology.compiled import CompiledOntology
from tests.ontology_util import compile_dir, copy_fixture, edit_yaml

NUT = {"parent": "Fastener", "label": {"ko": "스탠드오프", "en": "Standoff"}, "definition": "육각 기둥에 암나사가 있는 체결 부품",
       "key_properties": [{"prop": "threadSize", "blocking": True, "weight": 1},
                          {"prop": "material", "blocking": True, "weight": 1},
                          {"prop": "widthAcrossFlats", "weight": 1, "tolerance": 0.05, "tolerance_type": "relative"}]}
NA_CONCEPT = "material,NA,NA 합금,,true,false\n"


def _edit(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].update({"Standoff": NUT}))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"].update({
        "Standoff": {"threadSize": {"required": True}, "material": {"required": True},
                "widthAcrossFlats": {"required": True}, "strengthGrade": {"required": False}},
    }))
    concepts = src / "vocab" / "concepts.csv"
    concepts.write_text(concepts.read_text(encoding="utf-8").rstrip("\n") + "\n" + NA_CONCEPT, encoding="utf-8")


@lru_cache(maxsize=1)
def search_snapshot() -> CompiledOntology:
    with tempfile.TemporaryDirectory() as tmp:
        src = copy_fixture(Path(tmp) / "ontology")
        _edit(src)
        return compile_dir(src)


@lru_cache(maxsize=1)
def with_spacer() -> CompiledOntology:
    """search_snapshot + 계열이 없는 리프 Spacer(Fastener 아래, 속성 material·length). 컴파일이 막는 상태를 고쳐 만든다."""
    snapshot = search_snapshot()
    nut = snapshot.classes["Standoff"]
    props = {k: nut.properties["material"] if k == "material" else snapshot.classes["HexBolt"].properties[k]
             for k in ("material", "length")}
    spacer = nut.model_copy(update={"label": {"ko": "스페이서", "en": "Spacer"}, "path": ["MechanicalPart", "Fastener", "Spacer"],
                                    "family_root": None, "key_properties": [], "properties": props, "declared": {},
                                    "distinguishing": [], "own_distinguishing": [], "sibling_markers": [],
                                    "terms": []})
    return snapshot.model_copy(update={"classes": {**snapshot.classes, "Spacer": spacer}})


@dataclass(frozen=True)
class PartRow:
    part_no: str
    class_code: str
    values: dict[str, Any]
    created_at: str | None  # ISO. None이면 시각이 없는 품목(created_ms None, 맨 뒤)


# 대소문자만 다른 블로킹 값(m8), 허용오차 경계(30·30.2·30.21), 상대 허용오차, 여러 계열, 계열 없는 클래스, 값 없음 품목.
# 시각은 소수 자릿수가 다르다(문자열 정렬이면 09:00:00Z가 09:00:00.5Z보다 뒤로 간다)
PARTS: tuple[PartRow, ...] = (
    PartRow("T-B1", "HexBolt", {"threadSize": "M8", "length": 30.0, "material": "SUS304",
                                "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70"}, "2026-10-01T09:00:00Z"),
    PartRow("T-B2", "HexBolt", {"threadSize": "M8", "length": 30.2, "material": "SUS316", "surfaceTreatment": "Plain",
                                "strengthGrade": "a2-70"}, "2026-10-01T09:00:00.5Z"),
    PartRow("T-B3", "HexFlangeBolt", {"threadSize": "M8", "length": 30.21, "material": "SUS304",
                                      "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70",
                                      "flangeDiameter": 17.0}, "2026-10-01T09:00:00.25Z"),
    PartRow("T-B4", "HexBolt", {"threadSize": "m8", "length": 30.0, "material": "SUS304",
                                "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70"}, "2026-10-02T09:00:00Z"),
    PartRow("T-B5", "HexBolt", {"threadSize": "M10", "length": 40.0, "material": "SCM435", "surfaceTreatment": "Plain",
                                "strengthGrade": "10.9"}, "2026-10-03T09:00:00.123Z"),
    PartRow("T-B6", "HexBolt", {"threadSize": "M8", "material": "SUS304", "surfaceTreatment": "ZincPlated"}, None),
    PartRow("T-N1", "Standoff", {"threadSize": "M8", "material": "SUS304", "widthAcrossFlats": 13.0},
            "2026-10-04T09:00:00Z"),
    PartRow("T-N2", "Standoff", {"threadSize": "M8", "material": "SUS316", "widthAcrossFlats": 13.6},
            "2026-10-04T09:00:00.1Z"),
    PartRow("T-N3", "Standoff", {"threadSize": "M8", "material": "NA", "widthAcrossFlats": 14.0}, "2026-10-04T09:00:01Z"),
    PartRow("T-N4", "Standoff", {"threadSize": "m8", "material": "SUS304", "widthAcrossFlats": 13.0},
            "2026-10-05T09:00:00Z"),
    PartRow("T-W1", "Spacer", {"material": "SUS304", "length": 2.0}, "2026-10-06T09:00:00Z"),
    PartRow("T-W2", "Spacer", {"material": "SCM435"}, "2026-10-06T09:00:00Z"),
)


def eq(prop_key: str, value: str) -> EqualsCriterionIn:
    return EqualsCriterionIn(kind="equals", prop_key=prop_key, value=value)


def rng(prop_key: str, low: str | None = None, high: str | None = None) -> RangeCriterionIn:
    return RangeCriterionIn(kind="range", prop_key=prop_key, min=low, max=high)


# 불변식(PS20) 요청 표: 블로킹 있음·없음, 개념 그룹, 상위 분류, 여러 계열, 계열 없는 클래스
REQUESTS: tuple[tuple[str, list[Any]], ...] = (
    ("Bolt", [eq("threadSize", "M8")]),
    ("Bolt", [eq("threadSize", "m8"), eq("length", "30"), eq("material", "Stainless")]),
    ("Bolt", [eq("threadSize", "M8"), eq("strengthGrade", "A2-70")]),
    ("HexBolt", [rng("length", "25", "35"), eq("strengthGrade", "a2-70")]),
    ("Fastener", [eq("threadSize", "M8"), eq("material", "SUS304")]),
    ("Fastener", [eq("threadSize", "M8"), eq("material", "Stainless")]),
    ("Fastener", [eq("material", "Stainless")]),
    ("Standoff", [eq("threadSize", "M8"), eq("material", "스텐"), eq("widthAcrossFlats", "13")]),
    ("MechanicalPart", [eq("material", "SUS304"), rng("length", None, "3 cm")]),
    ("Fastener", [eq("threadSize", "M8"), eq("material", "NA")]),
)
MODES = ("all", "similar")


def request(class_code: str, criteria: list[Any], mode: str, size: int = 100) -> PartSearchIn:
    return PartSearchIn(class_code=class_code, criteria=criteria, mode=mode, size=size)  # type: ignore[arg-type]


def with_search(settings: Settings, **changes: Any) -> Settings:
    """part_search 절만 바꾼 settings(max_blocking_keys=0이면 강제 전체 훑기)."""
    return settings.model_copy(update={"part_search": settings.part_search.model_copy(update=changes)})


def outcome(result: Any) -> dict[str, Any]:
    """불변식 비교 대상: items(품번·점수·일치)·순서·total. scanned는 계획에 따라 다르다."""
    return {"items": [(i["part_no"], i["score"], i["hits"]) for i in result.items], "total": result.total}


def memory_repo(snapshot: CompiledOntology, parts: tuple[PartRow, ...] = PARTS) -> Any:
    """PARTS를 넣은 메모리 저장소. blocking_key는 등록과 같이 snapshot.blocking_key()로 만든다(스냅샷에 없는 클래스는 뺀다)."""
    from registry.origin import ORIGIN_SEED
    from registry.stores.memory_product_repo import InMemoryProductRepo, _Part
    from tests.conftest import part_no_format

    repo = InMemoryProductRepo(fmt=part_no_format())
    for row in parts:
        if row.class_code in snapshot.classes:
            repo.master.parts[row.part_no] = _Part(row.part_no, row.class_code, dict(row.values),
                                                   snapshot.blocking_key(row.class_code, row.values), None,
                                                   created_at=row.created_at or "", record_origin=ORIGIN_SEED)
    return repo
