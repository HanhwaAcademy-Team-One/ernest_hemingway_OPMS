"""스냅샷 비교, 버전 올림 수준, 제품 보호 검사(PRD 10.2·10.4절). Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology import queries
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import (
    Change, CodeHistory, Diff, PartUsage, bump_of, bump_sufficient, codes_of, diff_compiled, expand_nested, history_of,
    protection_violations, retired_codes, revalidation_impacts, revived_codes, version_key,
)
from registry.ontology.loader import Report, _revived, graph_rows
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
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["nutHeight"].__setitem__("canonical_unit", "cm"))
    for key in ("innerDiameter", "outerDiameter", "thickness", "freeHeight", "wingSpan", "socketSize",
                "pinDiameter", "reach", "repeatability",
                "mountingBoltLength", "holeDepth"):  # 와셔 치수(KAN-115), 날개 폭(KAN-121), 육각구멍 크기(PDM 시연), 핀 지름(0.16.0), 작업 반경·반복정밀도·설치 볼트 길이(0.17.0), 홈 깊이 문맥값(0.19.0)
        edit_yaml(src / "properties.yaml", lambda d, k=key: d["properties"][k].__setitem__("canonical_unit", "cm"))
    diff = diff_compiled(BASE, compile_dir(src))
    assert diff.level == "major"
    assert any(c.target == "Property:length.canonical_unit" for c in diff.changes)


def test_new_class_is_minor_and_removed_concept_is_major(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "SocketBolt", {"parent": "Bolt", "label": {"ko": "소켓볼트"}}))
    assert diff_compiled(BASE, compile_dir(src)).level == "minor"
    replace_text(src / "vocab" / "concepts.csv", "surface_treatment,ZincChromate,아연도금+크로메이트,,true,false\n", "")
    replace_text(src / "vocab" / "terms.csv", "concept,ZincChromate,ZnCr,en\n", "")
    replace_text(src / "vocab" / "terms.csv", "concept,ZincChromate,황색아연도금,ko\n", "")  # KAN-121
    replace_text(src / "vocab" / "terms.csv", "concept,ZincChromate,황색크로메이트,ko\n", "")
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


def _drop_tolerance(key_properties: list[dict[str, Any]], prop: str) -> None:
    for key in key_properties:
        if key["prop"] == prop:
            key.pop("tolerance")
            key.pop("tolerance_type")


def test_protection_blocks_property_meaning_changes(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("datatype", "string"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].pop("canonical_unit"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].pop("assume_unit"))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"].__setitem__("length", {"required": True}))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].pop("tolerance"))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].pop("tolerance_type"))
    # 길이가 decimal이 아니면 길이와 홈 깊이를 비교하는 적합성 규칙(0.19.0)이 컴파일 오류라 함께 뺀다
    edit_yaml(src / "rules.yaml", lambda d: d.__setitem__("rules", [r for r in d["rules"] if r["id"] != "bolt_length_vs_hole_depth"]))
    for code in ("Cover", "LocatingPin", "Cable"):  # 길이를 쓰는 로봇 부품급 분류(0.16.0)도 같은 변경에 맞춘다(decimal이 아니면 tolerance·min이 컴파일 오류)
        edit_yaml(src / "classes.yaml", lambda d, c=code: _drop_tolerance(d["classes"][c]["key_properties"], "length"))
        edit_yaml(src / "constraints.yaml", lambda d, c=code: d["constraints"][c]["length"].pop("min", None))
    violations = protection_violations(BASE, compile_dir(src), PartUsage(properties={"length": ["P-00000000001"]}))
    assert any("length의 datatype" in v for v in violations)
    assert any("length의 canonical_unit" in v for v in violations)


def test_protection_blocks_blocking_set_change(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][2].__setitem__("blocking", True))
    violations = protection_violations(BASE, compile_dir(src), PartUsage(classes={"HexBolt": ["P-00000000001"]}))
    assert violations == ["클래스 HexBolt 계열의 블로킹 속성 변경(['threadSize']→['material', 'threadSize']): "
                          "품목 1건(예: P-00000000001)"]


def test_revalidation_counts_parts_broken_by_changed_range() -> None:
    """바뀐 범위 제약에 새로 걸리는 기존 품목만 센다(옛 constraint_impacts 사례를 revalidation_impacts로 옮김).
    두 버전 모두에서 걸리는 필수 누락(값이 length뿐)은 새로 생긴 위반이 아니라 빠진다."""
    src_parts = [("P-00000000001", "HexBolt", {"length": 30}), ("P-00000000002", "HexBolt", {"length": 40}),
                 ("P-00000000003", "HexFlangeBolt", {"length": 25})]
    new = BASE.model_copy(deep=True)
    hexbolt = new.classes["HexBolt"]
    hexbolt.properties["length"] = hexbolt.properties["length"].model_copy(update={"max": 35.0})
    impacts = revalidation_impacts(BASE, new, src_parts)
    assert impacts == ["HexBolt.length(out_of_range): 기존 품목 1건(예: P-00000000002)이 규칙에 맞지 않게 됨"]


def test_graph_rows_keep_declared_constraints_and_terms() -> None:
    rows = graph_rows(BASE)
    length = next(r for r in rows["has_property"] if r["class_code"] == "Bolt" and r["prop"] == "length")
    assert length["props"] == {"required": True, "min": 3.0}
    assert {"class_code": "Bolt", "prop": "threadSize",
            "props": {"blocking": True, "weight": 1.0, "tolerance": None, "tolerance_type": None}} in rows["key_property"]
    assert not any(r["class_code"] == "HexBolt" for r in rows["key_property"])  # 정의한 클래스에만
    assert {"norm": "sts", "type": "concept", "code": "Stainless"} in rows["denotes"]
    assert {"class_code": "HexFlangeBolt", "prop": "flangeDiameter"} in rows["distinguished_by"]


# ---------------------------------------------------------------- 보호 확장: selectable true→false(CR-003 E15, 점검 G8)


def test_protection_blocks_used_concept_becoming_unselectable(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "material,SUS316,SUS316,Stainless,true,false",
                 "material,SUS316,SUS316,Stainless,false,false")
    new = compile_dir(src)
    usage = PartUsage(concepts={"SUS316": ["P-00000000002"]})
    assert protection_violations(BASE, new, usage) == [
        "개념 SUS316이(가) 선택할 수 없게 됨(selectable true→false): 품목 1건(예: P-00000000002)이 쓴다"]
    assert protection_violations(BASE, new, PartUsage()) == []  # 쓰는 품목이 없으면 막지 않는다
    assert protection_violations(new, BASE, usage) == []  # false→true는 고를 수 있는 값을 넓힐 뿐이다


# ---------------------------------------------------------------- 재검증 보고(CR-003 K4)

GOOD = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
        "strengthGrade": "A2-70", "pitch": 1.25}
META = {"part_no": "P-00000000001", "created_at": "2026-01-01T00:00:00Z", "record_origin": "seed",
        "blocking_key": "Bolt|threadSize=M8", "rev": 1}


def test_revalidation_reports_new_pattern_violations(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["threadSize"].__setitem__("pattern", "^M1[0-9]$"))
    parts = [("P-00000000001", "HexBolt", {**GOOD, **META}), ("P-00000000002", "HexBolt", {**GOOD, "threadSize": "M12"})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.threadSize(format): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_revalidation_reports_values_no_longer_allowed(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "material,SUS316,SUS316,Stainless,true,false",
                 "material,SUS316,SUS316,Stainless,false,false")
    parts = [("P-00000000002", "HexBolt", {**GOOD, "material": "SUS316"}), ("P-00000000001", "HexBolt", GOOD)]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.material(not_in_allowed): 기존 품목 1건(예: P-00000000002)이 규칙에 맞지 않게 됨"]


def test_revalidation_reports_rule_that_became_error(src: Path) -> None:
    """경고 규칙을 오류로 올리면 그 규칙에 걸려 있던 기존 품목을 알린다(rules[0] = length_over_300)."""
    edit_yaml(src / "rules.yaml", lambda d: d["rules"][0].__setitem__("severity", "error"))
    parts = [("P-00000000001", "HexBolt", {**GOOD, "length": 400.0})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.length(cross_rule, 규칙 length_over_300): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_revalidation_reports_pitch_table_that_became_error(src: Path) -> None:
    """피치 표 검사(KAN-104)의 등급은 constraints의 severity로 올린다. 표에 없는 피치만 알리고 가는 나사(1.0)는 그대로다."""
    edit_yaml(src / "constraints.yaml",
              lambda d: d["constraints"]["Bolt"]["pitch"].__setitem__("severity", {"cross_rule": "error"}))
    parts = [("P-00000000001", "HexBolt", {**GOOD, "pitch": 2.0}), ("P-00000000002", "HexBolt", {**GOOD, "pitch": 1.0})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.pitch(cross_rule): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_revalidation_ignores_violations_that_already_existed(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    missing = {k: v for k, v in GOOD.items() if k != "strengthGrade"}  # 옛 버전에서도 필수 누락
    parts = [("P-00000000001", "HexBolt", missing), ("P-00000000003", "HexFlangeBolt", {**GOOD, "length": 150.0})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexFlangeBolt.length(out_of_range): 기존 품목 1건(예: P-00000000003)이 규칙에 맞지 않게 됨"]
    assert revalidation_impacts(None, BASE, parts) == []  # 처음 sync는 비교할 옛 버전이 없다


def test_revalidation_drops_reserved_keys_before_validate() -> None:
    """:Part 메타 필드는 속성값이 아니다. 같은 이름의 속성이 명세에 있어도 그 값으로 채우지 않는다(loader._usage와 같은 처리)."""
    sample = BASE.properties["strengthGrade"]
    hexbolt = BASE.classes["HexBolt"]
    eff = hexbolt.properties["strengthGrade"]
    new = BASE.model_copy(update={
        "properties": {**BASE.properties, "record_origin": sample.model_copy(update={"terms": []})},
        "classes": {**BASE.classes, "HexBolt": hexbolt.model_copy(
            update={"properties": {**hexbolt.properties, "record_origin": eff}})}})
    impacts = revalidation_impacts(BASE, new, [("P-00000000001", "HexBolt", {**GOOD, **META})])
    assert impacts == ["HexBolt.record_origin(missing_required): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_impacts_do_not_block_sync() -> None:
    report = Report(current_version="0.3.0", new_version="0.4.0", diff=Diff(), required="minor", actual="minor",
                    unchanged=False, impacts=["HexBolt.length(out_of_range)"], warnings=["지워졌던 코드 Class:Spacer"])
    assert report.problems == []
    assert {"  영향: HexBolt.length(out_of_range)", "  경고: 지워졌던 코드 Class:Spacer"} <= set(report.lines())


# ---------------------------------------------------------------- 코드 이력(CR-003 E18·E19)


def _with_class(snapshot: CompiledOntology, version: str, code: str) -> CompiledOntology:
    classes = {**snapshot.classes, code: snapshot.classes["HexBolt"]}
    return snapshot.model_copy(update={"version": version, "classes": classes})


def test_codes_of() -> None:
    codes = codes_of(BASE)
    assert codes.classes == {"MechanicalPart", "Fastener", "Bolt", "HexBolt", "HexFlangeBolt", "Nut", "HexNut", "HexFlangeNut",
                             "Washer", "FlatWasher", "LockWasher", "SpringWasher",  # 와셔 계열(KAN-115)
                             "HandTightBolt", "HandTightNut", "WingBolt", "WingNut", "ToothLockWasher",  # KAN-121
                             "SocketHeadBolt",  # 소켓 헤드 캡 볼트(PDM 시연, 0.15.0)
                             "ButtonHeadBolt", "CountersunkHeadBolt",  # 버튼·접시 머리 볼트(머리 모양 고정, 0.20.0)
                             "Cover", "LocatingPin", "ElectricalPart", "Cable", "Connector",  # 로봇 부품급(0.16.0)
                             "Equipment", "RobotArm", "RobotController", "OperatingDevice", "TeachPendant",  # 로봇 장비급(0.17.0)
                             "Assembly", "JointModule", "ToolIOModule"}  # 조립품(0.17.0)
    # nutHeight(KAN-112), 와셔 치수 4개(KAN-115), toothType·wingSpan(KAN-121), threadDirection(KAN-126), socketSize(PDM 시연),
    # pinDiameter·cableFunction·pinCount·connectorSeries(로봇 부품급, 0.16.0), 장비·모듈 속성 17개(sourcing 포함, 0.17.0), 홈 깊이 문맥값 holeDepth(0.19.0), 머리 모양 headType(0.20.0)
    assert codes.properties == set(BASE.properties) and len(codes.properties) == 40
    assert codes.concepts == {"Stainless", "SUS304", "SUS316", "SCM435", "ZincPlated", "ZincChromate", "Plain",
                              "NickelPlated", "BlackOxide", "Dacromet", "Anodized", "Passivated",  # 표면처리 보강(0.21.0)
                              "Coarse", "Fine",  # 나사 계열(KAN-104, 피치 표의 열)
                              "CarbonSteel", "SS400", "SWCH10A", "External", "Internal",  # 탄소강, 톱니 종류(KAN-121)
                              "LoadDistribution", "AntiLoosening", "ToolRequired", "ToolFree",  # 분류의 기능·체결 방식(class_trait)
                              "RightHand", "LeftHand",  # 나사 방향(KAN-126)
                              "Power", "ToolIO", "EtherCAT", "RobotLink", "PendantLink",  # 케이블 용도(0.16.0)
                              "System", "Unit", "Module", "Component", "StandardPart",  # 제작 단위 assembly_level(0.17.0)
                              "Make", "Buy",  # 조달 방식 sourcing
                              "Procurement", "Fabrication", "Finishing", "SubAssembly", "FinalAssembly", "Inspection",
                              "Packaging",  # 만드는 단계 process_stage
                              "Hex", "HexFlange", "Socket", "Button", "Countersunk", "Carriage", "Eye", "U", "Anchor", "Wing"}  # 머리 모양 head_type(0.20.0)
    assert codes.schemes == {"material", "surface_treatment", "thread_series", "tooth_type", "function", "tool_requirement",
                             "thread_direction", "cable_function", "assembly_level", "sourcing", "process_stage", "head_type"}
    assert CodeHistory(classes=frozenset({"Nut"}), schemes=frozenset({"finish"})).targets() == ["Class:Nut", "Scheme:finish"]


def test_retired_codes() -> None:
    v4 = _with_class(BASE, "0.4.0", "Spacer")
    history = history_of([BASE, v4])
    assert retired_codes(history, v4) == CodeHistory()
    assert retired_codes(history, BASE.model_copy(update={"version": "1.0.0"})).targets() == ["Class:Spacer"]
    assert not retired_codes(codes_of(BASE), BASE)


def test_revived_codes() -> None:
    v4, v5 = _with_class(BASE, "0.4.0", "Spacer"), BASE.model_copy(update={"version": "1.0.0"})
    history = history_of([BASE, v4, v5])
    assert revived_codes(history, v5, _with_class(BASE, "1.1.0", "Spacer")).targets() == ["Class:Spacer"]
    assert revived_codes(history, v4, _with_class(BASE, "0.5.0", "Spacer")) == CodeHistory()  # 지운 적이 없다
    assert revived_codes(history, v5, _with_class(BASE, "1.1.0", "Nut")) == CodeHistory()  # 처음 쓰는 코드
    assert revived_codes(CodeHistory(), None, BASE) == CodeHistory()  # 처음 sync


class _SnapshotsTx:
    """ALL_VERSION_SNAPSHOTS만 답하는 가짜 트랜잭션(loader._revived 확인용)."""

    def __init__(self, snapshots: list[CompiledOntology]) -> None:
        self.snapshots = snapshots

    def run(self, query: str, **_: Any) -> list[dict[str, str]]:
        assert query == queries.ALL_VERSION_SNAPSHOTS
        return [{"version": s.version, "snapshot": s.to_json()} for s in self.snapshots]


def test_sync_warns_revived_codes() -> None:
    v4, v5 = _with_class(BASE, "0.4.0", "Spacer"), BASE.model_copy(update={"version": "1.0.0"})
    tx = _SnapshotsTx([BASE, v4, v5])
    warnings = _revived(tx, v5, _with_class(BASE, "1.1.0", "Spacer"))  # type: ignore[arg-type]
    assert len(warnings) == 1 and "Class:Spacer" in warnings[0]
    assert _revived(tx, v5, BASE) == []  # type: ignore[arg-type]


# ---------------------------------------------------------------- 구조 필드·펼치기·버전 키·올림 충분(CR-007 V8·V9·V12)


def _replace(snapshot: CompiledOntology, **sections: Any) -> CompiledOntology:
    return snapshot.model_copy(update=sections)


def _only(diff: Diff, target: str) -> Change:
    found = [c for c in diff.changes if c.target == target]
    assert len(found) == 1, (target, [c.target for c in diff.changes])
    return found[0]


def _fields(change: Change) -> tuple[Any, ...]:
    return (change.level, change.kind, change.section, change.code, change.field, change.before_present,
            change.after_present)


@pytest.mark.parametrize(("section", "attr", "prefix", "key", "removed_level"), [
    ("class", "classes", "Class", "HexBolt", "major"),
    ("property", "properties", "Property", "length", "major"),
    ("concept", "concepts", "Concept", "SUS304", "major"),
    ("unit", "units", "Unit", "mm", "minor"),
    ("rule", "rules", "Rule", "length_over_300", "minor"),
])
def test_top_level_add_remove_have_structured_fields(section: str, attr: str, prefix: str, key: str,
                                                     removed_level: str) -> None:
    items = getattr(BASE, attr)
    added = _replace(BASE, **{attr: {**items, f"{key}X": items[key]}})
    change = _only(diff_compiled(BASE, added), f"{prefix}:{key}X")
    assert _fields(change) == ("minor", "added", section, f"{key}X", None, False, False)
    change = _only(diff_compiled(added, BASE), f"{prefix}:{key}X")
    assert _fields(change) == (removed_level, "removed", section, f"{key}X", None, False, False)


@pytest.mark.parametrize(("section", "attr", "prefix", "key", "name", "value", "level"), [
    ("class", "classes", "Class", "HexBolt", "definition", "바뀐 정의", "patch"),
    ("property", "properties", "Property", "length", "canonical_unit", "cm", "major"),
    ("concept", "concepts", "Concept", "SUS304", "pref_label", "STS304", "patch"),
    ("unit", "units", "Unit", "mm", "factor", 2.0, "minor"),
    ("rule", "rules", "Rule", "length_over_300", "message", "바뀐 메시지", "patch"),
])
def test_field_change_has_structured_fields(section: str, attr: str, prefix: str, key: str, name: str, value: Any,
                                            level: str) -> None:
    items = getattr(BASE, attr)
    new = _replace(BASE, **{attr: {**items, key: items[key].model_copy(update={name: value})}})
    change = _only(diff_compiled(BASE, new), f"{prefix}:{key}.{name}")  # target 문자열은 그대로다
    assert _fields(change) == (level, "changed", section, key, name, True, True)
    assert change.after == value


def test_leaf_to_branch_gives_two_rows_with_distinct_fields(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "MiniHexBolt", {"parent": "HexBolt", "label": {"ko": "소형육각볼트"}}))
    changes = diff_compiled(BASE, compile_dir(src)).changes
    rows = [c for c in changes if c.code == "HexBolt" and c.field in ("leaf", "leaf_to_branch")]
    assert [(c.field, c.level, c.target) for c in rows] == [
        ("leaf", "minor", "Class:HexBolt.leaf"), ("leaf_to_branch", "major", "Class:HexBolt.leaf(리프→비리프)")]
    assert all(c.section == "class" for c in rows)


def test_blocking_set_row_is_distinct_from_key_properties_row(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][2].__setitem__("blocking", True))
    rows = [c for c in diff_compiled(BASE, compile_dir(src)).changes if c.code == "HexBolt"]
    assert [(c.field, c.level, c.target) for c in rows] == [
        ("key_properties", "minor", "Class:HexBolt.key_properties"), ("blocking_set", "major", "Class:HexBolt.blocking")]
    assert rows[1].before == ["threadSize"] and rows[1].after == ["material", "threadSize"]


def test_severity_defaults_and_first_sync_have_structured_fields() -> None:
    new = _replace(BASE, severity_defaults={**BASE.severity_defaults, "cross_rule": "error"})
    change = _only(diff_compiled(BASE, new), "severity_defaults")
    assert _fields(change) == ("minor", "changed", "severity_defaults", None, None, True, True)
    first = _only(diff_compiled(None, BASE), "OntologyVersion:0.3.0")
    assert _fields(first) == ("minor", "added", "version", "0.3.0", None, False, False)


def test_diff_add_requires_structured_keywords() -> None:
    with pytest.raises(TypeError):
        Diff().add("minor", "added", "Class:X")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        Diff().add("minor", "added", "Class:X", section="class", code="X")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        Diff().add("minor", "added", "Class:X", None, None, "class", "X", None)  # type: ignore[misc]
    diff = Diff()
    diff.add("minor", "added", "Class:X", section="class", code="X", field=None)
    assert diff.changes[0].before_present and diff.changes[0].describe() == "[minor] added Class:X"


def _changed(before: Any, after: Any, *, name: str | None = "properties", level: str = "minor") -> Change:
    target = f"Class:HexBolt.{name}" if name else "severity_defaults"
    return Change(level, "changed", target, before, after, section="class", code="HexBolt",  # type: ignore[arg-type]
                  field=name)


def test_expand_nested_splits_leaves_and_keeps_one_sided_keys() -> None:
    before = {"length": {"max": 300.0, "min": 3.0}, "pitch": {"max": None}, "old": {"x": 1}}
    after = {"length": {"max": 100.0, "min": 3.0}, "pitch": {"max": None}, "new": {"x": 2}}
    out = expand_nested([_changed(before, after)])
    assert [(c.kind, c.field, c.target, c.before, c.after, c.before_present, c.after_present) for c in out] == [
        ("changed", "properties.length.max", "Class:HexBolt.properties.length.max", 300.0, 100.0, True, True),
        ("added", "properties.new", "Class:HexBolt.properties.new", None, {"x": 2}, False, True),
        ("removed", "properties.old", "Class:HexBolt.properties.old", {"x": 1}, None, True, False),
    ]
    assert all((c.level, c.section, c.code) == ("minor", "class", "HexBolt") for c in out)  # 물려받는다


def test_expand_nested_keeps_lists_non_dicts_and_order() -> None:
    lists = _changed(["a"], ["a", "b"], name="rules", level="patch")
    scalar = _changed("볼트", "육각볼트", name="definition", level="patch")
    added = Change("minor", "added", "Class:X", section="class", code="X", field=None, before_present=False,
                   after_present=False)
    nested = _changed({"b": 1, "a": 1}, {"b": 2, "a": 2})
    out = expand_nested([lists, scalar, added, nested])
    assert out[:3] == [lists, scalar, added]
    assert [c.field for c in out[3:]] == ["properties.a", "properties.b"]  # 입력 순서 안에서 키순


def test_expand_nested_two_levels_and_parent_without_field() -> None:
    deep = expand_nested([_changed({"length": {"severity": {"format": "error"}}},
                                   {"length": {"severity": {"format": "warning"}}})])
    assert [(c.field, c.before, c.after) for c in deep] == [("properties.length.severity.format", "error", "warning")]
    new = _replace(BASE, severity_defaults={**BASE.severity_defaults, "missing_required": "warning"})
    out = expand_nested(diff_compiled(BASE, new).changes)
    assert [(c.section, c.code, c.field, c.target, c.level) for c in out] == [
        ("severity_defaults", None, "missing_required", "severity_defaults.missing_required", "minor")]


def test_expand_nested_does_not_change_levels_of_real_diff(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    diff = diff_compiled(BASE, compile_dir(src))
    out = expand_nested(diff.changes)
    assert {c.level for c in out} == {c.level for c in diff.changes}
    assert ("Bolt", "properties.length.max", None, 100.0) in [(c.code, c.field, c.before, c.after) for c in out]
    assert ("Bolt", "declared.length.max") in [(c.code, c.field) for c in out]


def test_version_key() -> None:
    assert version_key("0.10.0") > version_key("0.9.0")
    assert version_key("1.2.3") == (1, 2, 3)
    for bad in ("1.2", "1.2.3.4", "a.b.c", "", "1..2"):
        with pytest.raises(ValueError):
            version_key(bad)


REQUIRED = ("none", "patch", "minor", "major")
ACTUAL = ("none", "patch", "minor", "major", "lower")


@pytest.mark.parametrize("same_hash", [True, False])
@pytest.mark.parametrize("actual", ACTUAL)
@pytest.mark.parametrize("required", REQUIRED)
def test_bump_sufficient_matches_sync_report(required: str, actual: str, same_hash: bool) -> None:
    """sync의 버전 판정(Report.problems, 보호 위반 없음)과 모든 조합에서 같다: 문제가 없음 ⇔ 참."""
    report = Report(current_version="0.3.0", new_version="0.4.0", diff=Diff(), required=required, actual=actual,
                    unchanged=same_hash)
    assert bump_sufficient(required, actual, same_hash=same_hash) is (report.problems == [])  # type: ignore[arg-type]
