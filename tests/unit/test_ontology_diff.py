"""스냅샷 비교, 버전 올림 수준, 제품 보호 검사(PRD 10.2·10.4절). Neo4j 없이."""

from __future__ import annotations

from pathlib import Path

import pytest

from registry.ontology.diff import PartUsage, bump_of, constraint_impacts, diff_compiled, protection_violations
from registry.ontology.loader import graph_rows
from tests.ontology_util import FIXTURE_DIR, compile_dir, copy_fixture, edit_yaml, replace_text

BASE = compile_dir(FIXTURE_DIR)


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def test_no_change_is_none() -> None:
    assert diff_compiled(BASE, BASE).level == "none"


def test_new_term_is_patch(src: Path) -> None:
    with (src / "vocab" / "terms.csv").open("a", encoding="utf-8") as fh:
        fh.write("class,HexBolt,육각 머리 볼트,ko\n")
    assert diff_compiled(BASE, compile_dir(src)).level == "patch"


def test_constraint_change_is_minor(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    assert diff_compiled(BASE, compile_dir(src)).level == "minor"


def test_canonical_unit_change_is_major(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("canonical_unit", "cm"))
    replace_text(src / "units.csv", "length,mm,mm,1", "length,mm,cm,0.1")
    replace_text(src / "units.csv", "length,cm,mm,10", "length,cm,cm,1")
    replace_text(src / "units.csv", "length,m,mm,1000", "length,m,cm,100")
    replace_text(src / "units.csv", "length,inch,mm,25.4", "length,inch,cm,2.54")
    replace_text(src / "units.csv", "length,in,mm,25.4", "length,in,cm,2.54")
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["pitch"].__setitem__("canonical_unit", "cm"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["widthAcrossFlats"].__setitem__("canonical_unit", "cm"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["flangeDiameter"].__setitem__("canonical_unit", "cm"))
    diff = diff_compiled(BASE, compile_dir(src))
    assert diff.level == "major"
    assert any(c.target == "Property:length.canonical_unit" for c in diff.changes)


def test_new_class_is_minor_and_removed_concept_is_major(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "SocketBolt", {"parent": "Bolt", "label": {"ko": "소켓볼트"}}))
    assert diff_compiled(BASE, compile_dir(src)).level == "minor"
    replace_text(src / "vocab" / "concepts.csv", "surface_treatment,ZincChromate,아연도금+크로메이트,,true,false\n", "")
    replace_text(src / "vocab" / "terms.csv", "concept,ZincChromate,ZnCr,en\n", "")
    assert diff_compiled(BASE, compile_dir(src)).level == "major"


@pytest.mark.parametrize(("old", "new", "level"), [
    ("0.3.0", "0.3.0", "none"), ("0.3.0", "0.3.1", "patch"), ("0.3.0", "0.4.0", "minor"),
    ("0.3.9", "1.0.0", "major"), ("0.3.0", "0.2.9", "lower"), ("0.10.0", "0.9.0", "lower"),
])
def test_bump_of(old: str, new: str, level: str) -> None:
    assert bump_of(old, new) == level


def test_protection_blocks_used_concept_removal(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "material,SUS304,SUS304,Stainless,true,false\n", "")
    for line in ("concept,SUS304,STS304,ko\n", "concept,SUS304,Stainless 304,en\n", "concept,SUS304,SS304,en\n",
                 "concept,SUS304,스텐304,ko\n"):
        replace_text(src / "vocab" / "terms.csv", line, "")
    new = compile_dir(src)
    usage = PartUsage(concepts={"SUS304": ["P-00000000001", "P-00000000003"]})
    assert ["개념 SUS304 삭제: 품목 2건(예: P-00000000001, P-00000000003)이 쓴다"] == protection_violations(BASE, new, usage)
    assert protection_violations(BASE, new, PartUsage()) == []  # 쓰는 품목이 없으면 막지 않는다


def test_protection_blocks_property_meaning_changes(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("datatype", "string"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].pop("canonical_unit"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].pop("assume_unit"))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"].__setitem__("length", {"required": True}))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].pop("tolerance"))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].pop("tolerance_type"))
    violations = protection_violations(BASE, compile_dir(src), PartUsage(properties={"length": ["P-00000000001"]}))
    assert any("length의 datatype" in v for v in violations)
    assert any("length의 canonical_unit" in v for v in violations)


def test_protection_blocks_blocking_set_change(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][2].__setitem__("blocking", True))
    violations = protection_violations(BASE, compile_dir(src), PartUsage(classes={"HexBolt": ["P-00000000001"]}))
    assert violations == ["클래스 HexBolt 계열의 블로킹 속성 변경(['threadSize']→['material', 'threadSize']): "
                          "품목 1건(예: P-00000000001)"]


def test_constraint_impacts_count_parts() -> None:
    src_parts = [("P-00000000001", "HexBolt", {"length": 30}), ("P-00000000002", "HexBolt", {"length": 40}),
                 ("P-00000000003", "HexFlangeBolt", {"length": 25})]
    new = BASE.model_copy(deep=True)
    hexbolt = new.classes["HexBolt"]
    hexbolt.properties["length"] = hexbolt.properties["length"].model_copy(update={"max": 35.0})
    impacts = constraint_impacts(BASE, new, src_parts)
    assert impacts == ["HexBolt.length (required=True, min=3.0, max=300.0 → required=True, min=3.0, max=35.0): "
                       "기존 품목 1건(예: P-00000000002)이 규칙에 맞지 않게 됨"]


def test_graph_rows_keep_declared_constraints_and_terms() -> None:
    rows = graph_rows(BASE)
    length = next(r for r in rows["has_property"] if r["class_code"] == "Bolt" and r["prop"] == "length")
    assert length["props"] == {"required": True, "min": 3.0, "max": 300.0}
    assert {"class_code": "Bolt", "prop": "threadSize",
            "props": {"blocking": True, "weight": 1.0, "tolerance": None, "tolerance_type": None}} in rows["key_property"]
    assert not any(r["class_code"] == "HexBolt" for r in rows["key_property"])  # 정의한 클래스에만
    assert {"norm": "sts", "type": "concept", "code": "Stainless"} in rows["denotes"]
    assert {"class_code": "HexFlangeBolt", "prop": "flangeDiameter"} in rows["distinguished_by"]
