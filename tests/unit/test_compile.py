"""컴파일러: 검사, 상속 펼치기, 해시(PRD 10.2절). Neo4j 없이."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.ontology.compile import CompileError, compile_ontology
from registry.ontology.compiled import CompiledOntology
from tests.ontology_util import FIXTURE_DIR, compile_dir, copy_fixture, edit_yaml, replace_text


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


# ---------------------------------------------------------------- 실제 원본

def test_real_ontology_compiles_with_settings(settings: Settings) -> None:
    """severity_defaults와 settings.issue_levels에 같은 이슈 코드가 없다(겹치면 컴파일 오류)."""
    compiled = compile_ontology(PROJECT_ROOT / "ontology", issue_levels=settings.issue_levels)
    assert compiled.version == "0.23.0"  # 짝(mates_with)·분류 특성·대체 규칙(0.13.0) + 부품 관계 matesWith·나사 방향(KAN-126, 0.14.0) + 소켓 헤드 캡 볼트 SocketHeadBolt(PDM 시연, 0.15.0) + 로봇 부품급 Cover·LocatingPin·Cable·Connector(0.16.0) + 로봇 장비급·구조 Equipment·Assembly 계열과 분류 특성(0.17.0) + 구조 규칙 composed_of·process_flow(0.18.0) + 적합성 규칙 fit_check와 문맥 속성 holeDepth(0.19.0) + 머리 모양 headType·고정 값 fixed·버튼/접시 머리 볼트(0.20.0) + 속성 정의 문장·강도 등급 형식·치수 하한·표면처리 개념·너트-와셔 짝(0.21.0) + 관계 matesWith에 케이블-커넥터 쌍(pinCount, 0.22.0) + 볼트·너트 핵심 속성에 강도 등급(KAN-131, 0.23.0)
    assert not set(compiled.severity_defaults) & set(settings.issue_levels)
    assert compiled.warnings == []


def test_fixture_is_copy_of_real_ontology() -> None:
    """tests/fixtures/ontology는 ontology/의 복사본이다. 원본을 고치면 같은 커밋에서 복사본도 고친다."""
    assert compile_dir(FIXTURE_DIR).hash == compile_dir(PROJECT_ROOT / "ontology").hash


def test_severity_overlap_with_settings_is_error(src: Path) -> None:
    with pytest.raises(CompileError, match="양쪽에 있다"):
        compile_ontology(src, issue_levels={"format"})


# ---------------------------------------------------------------- 검사

def test_cycle(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["MechanicalPart"].__setitem__("parent", "HexBolt"))
    assert "순환" in _errors(src)


def test_missing_references(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexBolt"].__setitem__("parent", "Screw"))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"].__setitem__("headHeight", {"required": True}))
    replace_text(src / "vocab" / "terms.csv", "concept,SUS304,STS304,ko", "concept,SUS999,STS304,ko")
    errors = _errors(src)
    assert "'Screw'" in errors and "headHeight" in errors and "'SUS999'" in errors


@pytest.mark.parametrize("key", ["blocking_key", "created_by_review", "part_no", "record_origin"])
def test_reserved_property_keys(src: Path, key: str) -> None:
    edit_yaml(src / "properties.yaml",
              lambda d: d["properties"].__setitem__(key, {"label": {"ko": "예약"}, "datatype": "string"}))
    assert f"properties.{key}: 예약 키" in _errors(src)


def test_bad_regex(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["threadSize"].__setitem__("pattern", "^M[0-9+$"))
    assert "잘못된 정규식" in _errors(src)


def test_decimal_blocking_property(src: Path) -> None:
    def make_length_blocking(d: dict[str, Any]) -> None:
        d["classes"]["Bolt"]["key_properties"][1]["blocking"] = True

    edit_yaml(src / "classes.yaml", make_length_blocking)
    assert "블로킹 속성은 string·concept만" in _errors(src)


def test_canonical_unit_missing_from_units(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("canonical_unit", "furlong"))
    assert "units.csv에 없다" in _errors(src)


def test_concept_broader_cycle(src: Path) -> None:
    """Stainless → Grp → Stainless(둘 다 선택 불가). 막지 않으면 resolve_term('material', '스텐')이 RecursionError로 죽는다."""
    replace_text(src / "vocab" / "concepts.csv", "material,Stainless,스테인리스(강종 미상),,false,false",
                 "material,Stainless,스테인리스(강종 미상),Grp,false,false\nmaterial,Grp,그룹,Stainless,false,false")
    errors = _errors(src)
    assert "concepts.csv: BROADER 순환 Stainless -> Grp -> Stainless" in errors
    assert "concepts.csv: BROADER 순환 SUS304 -> Stainless -> Grp -> Stainless" in errors


def test_two_none_concepts_in_scheme(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "ZincChromate,아연도금+크로메이트,,true,false",
                 "ZincChromate,아연도금+크로메이트,,true,true")
    assert "is_none 개념이 둘 이상" in _errors(src)


def test_unknown_rule_type_and_bad_rule_values(src: Path) -> None:
    def break_rules(d: dict[str, Any]) -> None:
        # 원본에 conditional_in 규칙이 없다(KAN-104에서 m8_pitch를 피치 표로 옮김). 값이 틀린 규칙을 직접 넣는다
        d["rules"].append({"id": "bad_values", "type": "conditional_in", "applies_to": "Bolt", "severity": "warning",
                           "message": "x", "when": {"prop": "threadSize", "in": ["M8"]},
                           "then": {"prop": "pitch", "in": ["보통"]}})
        d["rules"].append({"id": "x", "type": "range_between", "applies_to": "Bolt", "severity": "warning",
                           "message": "x"})

    edit_yaml(src / "rules.yaml", break_rules)
    errors = _errors(src)
    assert "range_between" in errors and "숫자가 아니다" in errors


def test_ambiguous_term_is_warning(src: Path) -> None:
    replace_text(src / "vocab" / "terms.csv", "concept,SUS316,STS316,ko", "concept,SUS316,STS304,ko")
    compiled = compile_dir(src)
    assert any("sts304" in w for w in compiled.warnings)


# ---------------------------------------------------------------- 펼치기

def test_sibling_markers() -> None:
    compiled = compile_dir(FIXTURE_DIR)
    # 형제 리프의 구분 속성 중 자기에게 없는 것. SocketHeadBolt(PDM 시연, 0.15.0)이 형제로 늘어 socketSize가 더해졌다
    assert compiled.classes["HexBolt"].sibling_markers == ["flangeDiameter", "socketSize"]
    assert compiled.classes["HexFlangeBolt"].sibling_markers == ["socketSize"]
    assert compiled.classes["SocketHeadBolt"].sibling_markers == ["flangeDiameter"]


def test_child_constraint_overrides_only_written_fields(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["HexBolt"].__setitem__("length", {"max": 100}))
    length = compile_dir(src).classes["HexBolt"].properties["length"]
    assert (length.required, length.min, length.max) == (True, 3, 100)
    assert compile_dir(src).classes["HexFlangeBolt"].properties["length"].max is None


def test_family_root_and_inherited_key_properties() -> None:
    compiled = compile_dir(FIXTURE_DIR)
    for code in ("HexBolt", "HexFlangeBolt"):
        cls = compiled.classes[code]
        assert cls.family_root == "Bolt"
        assert [kp.prop for kp in cls.key_properties] == ["threadSize", "length", "material", "surfaceTreatment", "pitch",
                                                          "strengthGrade"]
    assert compiled.classes["Fastener"].family_root is None
    assert compiled.classes["HexBolt"].path == ["MechanicalPart", "Fastener", "Bolt", "HexBolt"]


def test_required_properties_and_rules_per_leaf() -> None:
    compiled = compile_dir(FIXTURE_DIR)
    required = {p for p, e in compiled.classes["HexBolt"].properties.items() if e.required}
    assert required == {"threadSize", "length", "material", "surfaceTreatment", "strengthGrade", "pitch",
                        "threadDirection"}  # 나사 방향(KAN-126)
    flange = {p for p, e in compiled.classes["HexFlangeBolt"].properties.items() if e.required}
    assert flange == required | {"flangeDiameter"}
    assert compiled.classes["HexBolt"].rules == ["length_over_300"]  # m8_pitch는 피치 표로 옮겼다(KAN-104)


def test_terms_include_codes_labels_and_csv() -> None:
    compiled = compile_dir(FIXTURE_DIR)
    assert set(compiled.classes["HexBolt"].terms) == {"육각볼트", "hexbolt", "bolthex", "6각볼트"}
    assert [t.code for t in compiled.terms["sts"].targets] == ["Stainless"]
    assert compiled.units["inch"].factor == 25.4


# ---------------------------------------------------------------- 해시와 직렬화

def test_hash_ignores_csv_row_order_and_comments(src: Path) -> None:
    before = compile_dir(src).hash
    terms = src / "vocab" / "terms.csv"
    header, *rows = terms.read_text(encoding="utf-8").splitlines()
    random.Random(7).shuffle(rows)
    terms.write_text("\n".join([header, "# 행 순서를 섞었다", *rows]) + "\n", encoding="utf-8")
    assert compile_dir(src).hash == before


def test_hash_ignores_version_but_not_content(src: Path) -> None:
    before = compile_dir(src).hash
    edit_yaml(src / "ontology.yaml", lambda d: d.__setitem__("version", "0.3.1"))
    assert compile_dir(src).hash == before
    replace_text(src / "vocab" / "terms.csv", "class,HexBolt,6각볼트,ko", "class,HexBolt,육각 보울트,ko")
    assert compile_dir(src).hash != before


def test_json_round_trip() -> None:
    compiled = compile_dir(FIXTURE_DIR)
    assert CompiledOntology.from_json(compiled.to_json()) == compiled
