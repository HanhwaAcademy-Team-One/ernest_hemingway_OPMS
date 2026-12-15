"""CompiledOntology 읽기 API와 validate(PRD 10.5절). tests/fixtures/ontology를 컴파일해 쓴다. Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology.source import FileOntologySource, OntologySnapshot, OntologyVersionNotFound
from registry.stores.seed import read_seed
from tests.ontology_util import BASE, FIXTURE_DIR, compile_dir, copy_fixture, edit_yaml

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
B10234 = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
          "strengthGrade": "A2-70", "pitch": 1.25, "threadDirection": "RightHand"}  # 나사 방향은 필수(KAN-126)


def _codes(issues: list[dict[str, Any]]) -> list[str]:
    return sorted(f"{i['code']}:{i['prop_key']}" for i in issues)


def test_compiled_satisfies_snapshot_protocol() -> None:
    snapshot: OntologySnapshot = BASE
    assert snapshot.is_leaf("HexBolt")


# ---------------------------------------------------------------- 클래스·명세

def test_required_properties() -> None:
    required = {s["prop_key"] for s in BASE.property_specs("HexBolt") if s["required"]}
    assert required == {"threadSize", "length", "material", "surfaceTreatment", "strengthGrade", "pitch",
                        "threadDirection"}  # 나사 방향(KAN-126)
    flange = {s["prop_key"] for s in BASE.property_specs("HexFlangeBolt") if s["required"]}
    assert flange == required | {"flangeDiameter"}


def test_property_specs_put_key_properties_first_and_list_allowed_concepts() -> None:
    specs = BASE.property_specs("HexBolt")
    assert [s["prop_key"] for s in specs][:4] == ["threadSize", "length", "material", "surfaceTreatment"]
    material = next(s for s in specs if s["prop_key"] == "material")
    assert material["allowed"] == [{"code": "SCM435", "label": "SCM435"}, {"code": "SS400", "label": "SS400"},
                                   {"code": "SUS304", "label": "SUS304"}, {"code": "SUS316", "label": "SUS316"},
                                   {"code": "SWCH10A", "label": "SWCH10A"}]  # 탄소강 강종(KAN-121)
    length = next(s for s in specs if s["prop_key"] == "length")
    assert (length["canonical_unit"], length["assume_unit"], length["min"], length["max"]) == ("mm", True, 3, None)
    assert BASE.property_specs("Nope") == []


def test_class_navigation() -> None:
    assert BASE.descendants("Bolt") == ["Bolt", "ButtonHeadBolt", "CountersunkHeadBolt", "HandTightBolt", "HexBolt", "HexFlangeBolt",
                                        "SocketHeadBolt", "WingBolt"]  # 손조임·나비(KAN-121), 소켓 헤드(PDM 시연), 버튼·접시 머리(0.20.0)
    assert BASE.family_root("HexFlangeBolt") == "Bolt"
    assert BASE.is_leaf("HexBolt") and not BASE.is_leaf("Bolt") and not BASE.is_leaf("Nope")
    assert [c["class_code"] for c in BASE.leaf_classes()] == [
        "ButtonHeadBolt", "Cable", "Connector", "CountersunkHeadBolt", "Cover", "FlatWasher", "HexBolt", "HexFlangeBolt", "HexFlangeNut", "HexNut", "JointModule",
        "LocatingPin", "RobotArm", "RobotController", "SocketHeadBolt", "SpringWasher", "TeachPendant", "ToolIOModule",
        "ToothLockWasher", "WingBolt", "WingNut"]  # 케이블·커넥터·커버·위치 결정 핀(로봇 부품급, 0.16.0), 장비·모듈(0.17.0)
    assert BASE.descendants("Nut") == ["Nut", "HandTightNut", "HexFlangeNut", "HexNut",
                                       "WingNut"] and BASE.family_root("HexNut") == "Nut"
    assert BASE.family_root("ToothLockWasher") == "ToothLockWasher"  # 톱니 종류까지 비교하는 자기 계열(KAN-121)
    assert BASE.descendants("Washer") == ["Washer", "FlatWasher", "LockWasher", "SpringWasher",
                                          "ToothLockWasher"]  # 와셔 계열(KAN-115), 톱니와셔(KAN-121)
    assert BASE.family_root("SpringWasher") == "Washer"
    info = BASE.class_info("HexBolt")
    assert info is not None and info["path_labels"] == ["기계 부품", "체결 부품", "볼트", "육각볼트"]
    assert BASE.class_info("Nope") is None
    assert BASE.sibling_markers("HexBolt") == ["flangeDiameter", "socketSize"]  # 소켓 헤드 캡 볼트(PDM 시연)가 형제로 늘었다


def test_key_properties_and_blocking_key() -> None:
    kps = BASE.key_properties("HexBolt")
    assert [k["prop_key"] for k in kps] == ["threadSize", "length", "material", "surfaceTreatment", "pitch", "strengthGrade"]
    assert kps[1] == {"prop_key": "length", "blocking": False, "weight": 1.0, "tolerance": 0.2,
                      "tolerance_type": "absolute"}
    assert BASE.blocking_key("HexBolt", B10234) == "Bolt|threadSize=M8"
    assert BASE.blocking_key("HexBolt", {**B10234, "threadSize": None}) is None
    assert BASE.blocking_key("Fastener", B10234) is None


def test_part_label() -> None:
    assert BASE.part_label("HexBolt", B10234) == "육각볼트 M8 30mm SUS304 아연도금 1.25mm A2-70"
    assert BASE.part_label("HexFlangeBolt", {**B10234, "length": 24.89}) == "육각플랜지볼트 M8 24.89mm SUS304 아연도금 1.25mm A2-70"
    assert BASE.part_label("HexBolt", {"threadSize": "M8"}) == "육각볼트 M8"  # 값이 없는 속성은 건너뛴다


def test_project_and_unknown_property() -> None:
    kept, dropped = BASE.project("HexBolt", {"length": 30, "flangeDiameter": 17})
    assert kept == {"length": 30} and dropped == {"flangeDiameter": 17}
    issues = BASE.validate("HexBolt", {**B10234, "flangeDiameter": 17.0})
    assert [(i["code"], i["prop_key"], i["level"]) for i in issues] == [("unknown_property", "flangeDiameter", "warning")]


# ---------------------------------------------------------------- 값 해석

@pytest.mark.parametrize(("prop", "text", "code", "candidates"), [
    ("material", "STS304", "SUS304", []),
    ("material", "sts-304", "SUS304", []),
    ("material", "STS", None, ["SUS304", "SUS316"]),
    ("material", "Stainless", None, ["SUS304", "SUS316"]),  # 선택 불가 개념은 코드가 아니라 후보
    ("material", "SCM435", "SCM435", []),
    ("surfaceTreatment", "Zn", "ZincPlated", []),
    ("surfaceTreatment", "ZnCr", "ZincChromate", []),
    ("surfaceTreatment", "생지", "Plain", []),
])
def test_resolve_term(prop: str, text: str, code: str | None, candidates: list[str]) -> None:
    result = BASE.resolve_term(prop, text)
    assert result == {"code": code, "candidates": candidates, "ambiguous": bool(candidates)}


@pytest.mark.parametrize(("prop", "text"), [("material", "None"), ("material", "Zn"), ("length", "30")])
def test_resolve_term_unresolved(prop: str, text: str) -> None:
    assert BASE.resolve_term(prop, text) == {"code": None, "candidates": [], "ambiguous": False}


def test_resolve_term_survives_broader_cycle_in_snapshot() -> None:
    """순환은 compile이 막는다. 순환 검사 전에 만든 스냅샷(from_json)이 순환을 가져도 resolve_term은 끝난다(2차 방어)."""
    stainless = BASE.concepts["Stainless"]
    snapshot = BASE.model_copy(update={"concepts": {
        **BASE.concepts, "Stainless": stainless.model_copy(update={"broader": "Grp"}),
        "Grp": stainless.model_copy(update={"broader": "Stainless", "pref_label": "그룹", "terms": []})}})
    assert snapshot.resolve_term("material", "스텐") == {"code": None, "candidates": ["SUS304", "SUS316"],
                                                        "ambiguous": True}


def test_none_concept() -> None:
    assert BASE.none_concept("surfaceTreatment") == "Plain"
    assert BASE.none_concept("material") is None
    assert BASE.none_concept("length") is None


def test_apply_value_patterns() -> None:
    assert BASE.apply_value_patterns("threadSize", "8mm") == {"value": "M8", "inferred": True}
    assert BASE.apply_value_patterns("threadSize", "m8") == {"value": "M8", "inferred": False}
    assert BASE.apply_value_patterns("threadSize", "M 10") == {"value": "M10", "inferred": False}
    assert BASE.apply_value_patterns("threadSize", "eight") is None


def test_apply_value_patterns_truncates_long_input(settings: Any) -> None:
    """정규식 역추적을 막으려고 max_value_length로 자른 뒤 적용한다(잘린 값은 패턴에 맞지 않는다)."""
    long_value = "m" + "8" * (settings.normalize.max_value_length + 10)
    assert BASE.apply_value_patterns("threadSize", long_value) == {
        "value": "M" + "8" * (settings.normalize.max_value_length - 1), "inferred": False}


def test_convert_unit() -> None:
    assert BASE.convert_unit(0.98, "inch", "mm") == 24.892
    assert BASE.convert_unit(3, "cm", "mm") == 30
    assert BASE.convert_unit(30, "furlong", "mm") is None
    assert BASE.convert_unit(30, "mm", "cm") is None


def test_property_seen() -> None:
    assert BASE.property_seen("strengthGrade", ["※ 강도 구분: A4-80"])
    assert not BASE.property_seen("strengthGrade", ["BOLT, HEX M8-30 STS Zn"])
    assert BASE.property_seen("length", [{"block_id": "b1", "text": "전장 30mm"}])


# ---------------------------------------------------------------- validate

def test_seed_values_have_no_issues() -> None:
    _, parts = read_seed(SEED_DIR)
    for part in parts:
        values = {k: float(v) if isinstance(v, int) else v for k, v in part.props.items()}
        assert BASE.validate(part.class_code, values) == [], part.part_no


def test_missing_required() -> None:
    issues = BASE.validate("HexBolt", {**B10234, "strengthGrade": None})
    assert [(i["code"], i["prop_key"], i["level"]) for i in issues] == [("missing_required", "strengthGrade", "error")]


def test_unresolved_concept_is_not_missing_required() -> None:
    material = {"value": None, "raw_value": "STS", "candidates": ["SUS304", "SUS316"]}
    issues = BASE.validate("HexBolt", {**B10234, "material": material})
    assert [(i["code"], i["level"]) for i in issues] == [("unresolved_concept", "error")]


def test_non_selectable_concept_code_is_not_allowed() -> None:
    issues = BASE.validate("HexBolt", {**B10234, "material": "Stainless"})
    assert _codes(issues) == ["not_in_allowed:material"]
    assert issues[0]["level"] == "error"


def test_cross_rule_and_null_skip() -> None:
    issues = BASE.validate("HexBolt", {**B10234, "pitch": 1.5})
    assert [(i["code"], i["prop_key"], i["level"]) for i in issues] == [("cross_rule", "pitch", "warning")]
    # M8인데 피치 없음: 표 대조(cross_rule)는 하지 않고 필수 누락만 낸다
    assert [(i["code"], i["prop_key"], i["level"]) for i in BASE.validate("HexBolt", {**B10234, "pitch": None})] == [
        ("missing_required", "pitch", "error")]
    assert BASE.validate("HexBolt", {**B10234, "pitch": 1.25}) == []


def test_format_and_range() -> None:
    issues = BASE.validate("HexBolt", {**B10234, "threadSize": "8MM", "length": 2.0})
    assert [(i["code"], i["prop_key"], i["level"]) for i in issues] == [
        ("out_of_range", "length", "error"), ("format", "threadSize", "error")]
    assert _codes(BASE.validate("HexBolt", {**B10234, "length": "삼십"})) == ["format:length"]


@pytest.mark.parametrize(("bounds", "length", "text"), [
    ({}, 2.0, "길이 2mm이(가) 허용 범위(3mm 이상) 밖입니다"),                      # 지금 원본: 아래 한도만
    ({"max": 300}, 400.0, "길이 400mm이(가) 허용 범위(3~300mm) 밖입니다"),        # 양쪽 한도
    ({"min": None, "max": 300}, 400.0, "길이 400mm이(가) 허용 범위(300mm 이하) 밖입니다"),  # 위 한도만
])
def test_range_message_names_only_the_bounds_that_exist(tmp_path: Path, bounds: dict[str, Any], length: float,
                                                         text: str) -> None:
    """KAN-102: 위 한도를 지운 뒤 '허용 범위(3~mm)'처럼 빈 쪽이 보이지 않게 한다."""
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].update(bounds))
    [issue] = [i for i in compile_dir(src).validate("HexBolt", {**B10234, "length": length})
               if i["code"] == "out_of_range"]
    assert issue["message"] == text


def test_constraint_severity_override(tmp_path: Path) -> None:
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "constraints.yaml",
              lambda d: d["constraints"]["HexBolt"].__setitem__("length", {"severity": {"out_of_range": "warning"}}))
    issues = compile_dir(src).validate("HexBolt", {**B10234, "length": 2.0})
    assert [(i["code"], i["level"]) for i in issues] == [("out_of_range", "warning")]


# ---------------------------------------------------------------- 데이터만으로 클래스 추가

def test_new_class_needs_no_code_change(tmp_path: Path) -> None:
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "SocketBolt", {"parent": "Bolt", "label": {"ko": "소켓볼트", "en": "Socket bolt"}, "definition": "육각 구멍 머리 볼트"}))
    edit_yaml(src / "constraints.yaml",
              lambda d: d["constraints"].__setitem__("SocketBolt", {"strengthGrade": {"required": True}}))
    with (src / "vocab" / "terms.csv").open("a", encoding="utf-8") as fh:
        fh.write("class,SocketBolt,렌치볼트,ko\nclass,SocketBolt,Hex socket bolt,en\n")
    compiled = compile_dir(src)
    assert compiled.family_root("SocketBolt") == "Bolt"
    assert [k["prop_key"] for k in compiled.key_properties("SocketBolt")] == [
        "threadSize", "length", "material", "surfaceTreatment", "pitch", "strengthGrade"]
    assert {s["prop_key"] for s in compiled.property_specs("SocketBolt") if s["required"]} == {
        "threadSize", "length", "material", "surfaceTreatment", "strengthGrade", "pitch", "threadDirection"}
    assert "렌치볼트" in compiled.classes["SocketBolt"].terms
    assert compiled.descendants("Bolt") == ["Bolt", "ButtonHeadBolt", "CountersunkHeadBolt", "HandTightBolt", "HexBolt", "HexFlangeBolt",
                                            "SocketBolt", "SocketHeadBolt", "WingBolt"]


# ---------------------------------------------------------------- FileOntologySource

def test_file_ontology_source() -> None:
    source = FileOntologySource(FIXTURE_DIR)
    assert source.current_version() == "0.3.0"
    assert source.load("0.3.0") is source.load("0.3.0")
    with pytest.raises(OntologyVersionNotFound):
        source.load("9.9.9")
