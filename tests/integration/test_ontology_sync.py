"""registry ontology sync·diff(PRD 10.4절). testcontainers Neo4j."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology import loader
from registry.ontology.compiled import CompiledOntology
from registry.stores.neo4j_client import Neo4jClient
from tests.ontology_util import compile_dir, copy_fixture, edit_yaml, replace_text, set_version

pytestmark = pytest.mark.neo4j

CLEAN = loader.GitState(commit="0" * 40, dirty=False)

# 시드 제품을 sync 보호 검사용으로 직접 넣는다(seed load는 Step 2b). 개념형 값은 HAS_VALUE도 함께 만든다
INSERT_TEST_PART = """
MATCH (c:Class {code: $class_code})
CREATE (p:Part {part_no: $part_no, record_origin: 'seed'})-[:INSTANCE_OF]->(c)
SET p += $values
WITH p
UNWIND $concepts AS cv
MATCH (x:Concept {code: cv.code})
CREATE (p)-[:HAS_VALUE {prop: cv.prop}]->(x)
"""
SEED = [
    ("P-00000000001", "HexBolt", {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
                            "strengthGrade": "A2-70"}),
    ("P-00000000003", "HexFlangeBolt", {"threadSize": "M8", "length": 25.0, "material": "SUS304",
                                 "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70", "flangeDiameter": 17.0}),
]
CONCEPT_PROPS = ("material", "surfaceTreatment")


def _sync(client: Neo4jClient, compiled: CompiledOntology, **kwargs: Any) -> loader.Report:
    options = {"git": CLEAN, "applied_by": "test", "allow_dirty": False, "app_env": "test"} | kwargs
    return loader.sync(client, compiled, **options)


def _insert_seed(client: Neo4jClient) -> None:
    def write(tx: Any) -> None:
        for part_no, class_code, values in SEED:
            concepts = [{"prop": p, "code": values[p]} for p in CONCEPT_PROPS]
            tx.run(INSERT_TEST_PART, part_no=part_no, class_code=class_code, values=values, concepts=concepts).consume()
    client.write(write)


def _current(client: Neo4jClient) -> dict[str, Any]:
    return client.read(lambda tx: tx.run(
        "MATCH (v:OntologyVersion {current: true}) RETURN v.version AS version, v.hash AS hash, "
        "v.git_dirty AS git_dirty, v.git_commit AS git_commit, v.snapshot AS snapshot").single().data())


def _count(client: Neo4jClient, query: str) -> int:
    return client.read(lambda tx: tx.run(query).single()[0])


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


@pytest.fixture
def synced(clean_neo4j: Neo4jClient, src: Path) -> Neo4jClient:
    _sync(clean_neo4j, compile_dir(src))
    _insert_seed(clean_neo4j)
    return clean_neo4j


def test_sync_builds_graph_and_is_idempotent(clean_neo4j: Neo4jClient, src: Path) -> None:
    compiled = compile_dir(src)
    first = _sync(clean_neo4j, compiled)
    assert not first.unchanged and first.current_version is None
    assert _count(clean_neo4j, "MATCH (c:Class) RETURN count(c)") == 33  # 볼트 8 + 너트 5 + 와셔 5 + 상위 2(KAN-112·115·121, 볼트에 소켓 헤드 캡 볼트 PDM 시연, 버튼·접시 머리 볼트 0.20.0) + 로봇 부품급 5(Cover·LocatingPin·ElectricalPart·Cable·Connector, 0.16.0) + 로봇 장비급·구조 8(Equipment·RobotArm·RobotController·OperatingDevice·TeachPendant·Assembly·JointModule·ToolIOModule, 0.17.0)
    path = clean_neo4j.read(lambda tx: tx.run(
        "MATCH p = (:Class {code: 'HexBolt'})-[:SUBCLASS_OF*]->(:Class {code: 'MechanicalPart'}) "
        "RETURN [n IN nodes(p) | n.code] AS codes").single()["codes"])
    assert path == ["HexBolt", "Bolt", "Fastener", "MechanicalPart"]
    assert _count(clean_neo4j, "MATCH (:Term {norm: 'sts'})-[:DENOTES]->(:Concept {code: 'Stainless'}) RETURN count(*)") == 1
    assert _count(clean_neo4j, "MATCH (:Class {code: 'Bolt'})-[r:KEY_PROPERTY]->(:Property) RETURN count(r)") == 6  # 강도 등급(KAN-131)
    sev = clean_neo4j.read(lambda tx: tx.run(
        "MATCH (:Class {code: 'Bolt'})-[r:HAS_PROPERTY]->(:Property {key: 'length'}) RETURN r.min AS min, r.max AS max"
    ).single().data())
    assert sev == {"min": 3.0, "max": None}

    before = _count(clean_neo4j, "MATCH (n) RETURN count(n)"), _count(clean_neo4j, "MATCH ()-[r]->() RETURN count(r)")
    second = _sync(clean_neo4j, compiled)
    assert second.unchanged
    after = _count(clean_neo4j, "MATCH (n) RETURN count(n)"), _count(clean_neo4j, "MATCH ()-[r]->() RETURN count(r)")
    assert before == after


def test_same_version_with_different_content_is_refused(synced: Neo4jClient, src: Path) -> None:
    before = _current(synced)["hash"]
    replace_text(src / "vocab" / "terms.csv", "class,HexBolt,6각볼트,ko", "class,HexBolt,육각 머리 볼트,ko")
    with pytest.raises(loader.SyncRefused, match="버전을 올려라"):
        _sync(synced, compile_dir(src))
    assert _current(synced)["hash"] == before


def test_bump_lower_than_required_is_refused_then_applied(synced: Neo4jClient, src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    set_version(src, "0.3.1")
    with pytest.raises(loader.SyncRefused, match="실제 patch, 필요 minor"):
        _sync(synced, compile_dir(src))
    set_version(src, "0.4.0")
    report = _sync(synced, compile_dir(src))
    assert _current(synced)["version"] == "0.4.0"
    assert _count(synced, "MATCH (v:OntologyVersion) RETURN count(v)") == 2  # 옛 버전도 지우지 않는다
    assert report.current_version == "0.3.0"


def test_removing_concept_used_by_seed_is_refused(synced: Neo4jClient, src: Path) -> None:
    before = _current(synced)["hash"]
    replace_text(src / "vocab" / "concepts.csv", "material,SUS304,SUS304,Stainless,true,false\n", "")
    for line in ("concept,SUS304,STS304,ko\n", "concept,SUS304,Stainless 304,en\n", "concept,SUS304,SS304,en\n",
                 "concept,SUS304,스텐304,ko\n"):
        replace_text(src / "vocab" / "terms.csv", line, "")
    set_version(src, "1.0.0")
    with pytest.raises(loader.SyncRefused, match="개념 SUS304 삭제: 품목 2건"):
        _sync(synced, compile_dir(src))
    assert _current(synced)["hash"] == before
    assert _count(synced, "MATCH (:Concept {code: 'SUS304'}) RETURN count(*)") == 1


@pytest.mark.parametrize("change", ["remove", "datatype", "canonical_unit"])
def test_changing_property_with_values_is_refused(synced: Neo4jClient, src: Path, change: str) -> None:
    def remove_widths(d: dict[str, Any]) -> None:  # 시드가 값을 가진 속성 하나: flangeDiameter(P-00000000003)
        if change == "remove":
            d["properties"].pop("flangeDiameter")
        elif change == "datatype":
            d["properties"]["flangeDiameter"] = {"label": {"ko": "플랜지 지름"}, "datatype": "string"}
        else:
            d["properties"]["flangeDiameter"]["canonical_unit"] = "cm"

    edit_yaml(src / "properties.yaml", remove_widths)
    if change == "datatype":  # 0.21.0: 플랜지 지름에 하한(min)이 있어 string으로 바꾸면 컴파일이 먼저 실패한다. 하한을 함께 뺀다
        for cls in ("HexFlangeBolt", "HexFlangeNut"):
            edit_yaml(src / "constraints.yaml", lambda d, cls=cls: d["constraints"][cls]["flangeDiameter"].pop("min"))
    if change in ("remove", "datatype"):  # 0.13.0 대체 규칙(플랜지 지름 ≥ 와셔 외경)이 이 속성을 참조해 컴파일이 먼저 실패한다
        edit_yaml(src / "rules.yaml", lambda d: d.__setitem__(
            "rules", [r for r in d["rules"] if r["id"] not in ("flange_bolt_for_bolt_washer", "flange_nut_for_nut_washer")]))
    if change == "remove":
        edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["HexFlangeBolt"].pop("flangeDiameter"))
        edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexFlangeBolt"].pop("distinguishing_properties"))
        edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["HexFlangeNut"].pop("flangeDiameter"))
        edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexFlangeNut"].pop("distinguishing_properties"))
        replace_text(src / "vocab" / "terms.csv", "property,flangeDiameter,플랜지 경,ko\n", "")
    if change == "canonical_unit":
        with (src / "units.csv").open("a", encoding="utf-8") as fh:
            fh.write("length,cmx,cm,1\n")
    set_version(src, "1.0.0")
    with pytest.raises(loader.SyncRefused, match="flangeDiameter"):
        _sync(synced, compile_dir(src))


def test_length_change_is_refused(synced: Neo4jClient, src: Path) -> None:
    """시드가 값을 가진 length의 canonical_unit(mm→cm) 변경은 30이 30cm로 재해석되므로 막는다."""
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("canonical_unit", "cm"))
    # 적합성 규칙 bolt_length_vs_hole_depth(0.19.0)가 length와 holeDepth의 기준 단위가 같기를 요구하므로 문맥값도 같이 바꾼다
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["holeDepth"].__setitem__("canonical_unit", "cm"))
    with (src / "units.csv").open("a", encoding="utf-8") as fh:
        fh.write("length,cmy,cm,1\n")
    set_version(src, "1.0.0")
    with pytest.raises(loader.SyncRefused, match="속성 length의 canonical_unit 변경"):
        _sync(synced, compile_dir(src))


def test_moving_used_concept_to_other_scheme_is_refused(synced: Neo4jClient, src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "surface_treatment,ZincPlated,아연도금,,true,false",
                 "material,ZincPlated,아연도금,,true,false")
    set_version(src, "1.0.0")
    with pytest.raises(loader.SyncRefused, match="개념 ZincPlated의 체계 변경"):
        _sync(synced, compile_dir(src))


def test_changing_blocking_set_of_used_family_is_refused(synced: Neo4jClient, src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][2].__setitem__("blocking", True))
    set_version(src, "1.0.0")
    with pytest.raises(loader.SyncRefused, match="블로킹 속성 변경"):
        _sync(synced, compile_dir(src))


def test_diff_reports_impacted_parts(synced: Neo4jClient, src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 28))
    set_version(src, "0.4.0")
    report = loader.diff(synced, compile_dir(src))
    assert report.required == "minor" and not report.problems
    assert any("P-00000000001" in line for line in report.impacts)
    assert _current(synced)["version"] == "0.3.0"  # diff는 쓰지 않는다


def test_stored_snapshot_round_trips(synced: Neo4jClient, src: Path) -> None:
    stored = CompiledOntology.from_json(_current(synced)["snapshot"])
    assert stored == compile_dir(src)


def test_dirty_tree_is_refused_unless_dev_allow_dirty(clean_neo4j: Neo4jClient, src: Path) -> None:
    compiled = compile_dir(src)
    dirty = loader.GitState(commit="1" * 40, dirty=True)
    with pytest.raises(loader.SyncRefused, match="커밋하지 않은"):
        _sync(clean_neo4j, compiled, git=dirty)
    with pytest.raises(loader.SyncRefused, match="APP_ENV=dev"):
        _sync(clean_neo4j, compiled, git=dirty, allow_dirty=True, app_env="test")
    assert _count(clean_neo4j, "MATCH (v:OntologyVersion) RETURN count(v)") == 0
    _sync(clean_neo4j, compiled, git=dirty, allow_dirty=True, app_env="dev")
    current = _current(clean_neo4j)
    assert current["git_dirty"] is True and current["git_commit"] == "1" * 40
