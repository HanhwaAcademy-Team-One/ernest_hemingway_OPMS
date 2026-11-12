"""속성 정의 문장(0.21.0)과 그 값 범위·형식·관계·가상 사양서 생성기.

속성 정의는 선택 필드라 정의가 없는 원본(0.19.0 고정 사본)의 해시·JSON은 그대로다(test_snapshot_compat이 바이트까지 본다).
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from registry.config import PROJECT_ROOT
from registry.ontology.compiled import CompiledOntology
from registry.ontology.validation import validate
from tests.ontology_util import BASE, legacy_snapshot

SCRIPTS = PROJECT_ROOT / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_every_property_has_a_definition() -> None:
    missing = [key for key, prop in BASE.properties.items() if not prop.definition.strip()]
    assert missing == []


def test_definition_survives_json_roundtrip_and_hash_covers_it() -> None:
    again = CompiledOntology.from_json(BASE.to_json())
    assert again == BASE
    assert again.properties["pitch"].definition == "이웃한 나사산 사이의 거리"
    assert '"definition"' in BASE.to_json()


def test_legacy_snapshot_has_no_property_definition_key() -> None:
    snap = legacy_snapshot()
    assert all(not p.definition for p in snap.properties.values())
    assert '"definition": ""' not in str(snap.content()["properties"])


@pytest.mark.parametrize("value", ["8.8", "10.9", "12.9", "8", "10", "A2-70", "A4-80", "C1-50"])
def test_strength_grade_accepts_standard_notations(value: str) -> None:
    assert re.match(BASE.properties["strengthGrade"].pattern or "", value)


@pytest.mark.parametrize("value", ["9.9X", "A9-70", "", "8.88", "SUS"])
def test_strength_grade_rejects_other_notations(value: str) -> None:
    assert not re.match(BASE.properties["strengthGrade"].pattern or "", value)


def test_positive_dimension_floors_flag_zero_and_negative() -> None:
    values = {"threadSize": "M8", "innerDiameter": 8.4, "outerDiameter": 16.0, "thickness": 0.0, "material": "SUS304",
              "surfaceTreatment": "ZincPlated"}
    issues = validate(BASE, "FlatWasher", values)
    assert [(i["code"], i["prop_key"]) for i in issues] == [("out_of_range", "thickness")]
    assert validate(BASE, "FlatWasher", {**values, "thickness": 1.6}) == []


def test_nut_washer_relation_is_declared_like_the_rule() -> None:
    pairs = {(p.from_class, p.to_class) for p in BASE.relations["matesWith"].pairs}
    assert {("Bolt", "Nut"), ("Bolt", "Washer"), ("Nut", "Washer")} <= pairs


def test_new_standard_values_are_selectable_concepts() -> None:
    for code in ("NickelPlated", "BlackOxide", "Dacromet", "Anodized", "Passivated"):
        assert BASE.concepts[code].selectable and BASE.concepts[code].scheme == "surface_treatment"
    # 재질은 늘리지 않았다: Stainless·CarbonSteel 아래에 개념을 더하면 'STS'·'Stainless' 같은 모호한 원문의 후보(gold spec_03)가 바뀐다
    assert {c for c, v in BASE.concepts.items() if v.broader == "Stainless"} == {"SUS304", "SUS316"}


def test_generator_makes_95_percent_success_and_varied_failures() -> None:
    gen = _load("gen_ontology_samples")
    rows = gen.build(gen.load_ontology(), 200)
    failures = [r for r in rows if r.expected == "failure"]
    assert (len(rows), len(failures)) == (200, 10)
    assert len({r.kind for r in failures}) == 10  # 실패 종류는 모두 다르다
    assert len({r.file for r in failures}) == 3  # 볼트·너트·와셔에 고루 있다


def test_generator_is_deterministic_and_scales() -> None:
    gen = _load("gen_ontology_samples")
    onto = gen.load_ontology()
    first = [(r.no, r.cells, r.kind) for r in gen.build(onto, 200)]
    assert first == [(r.no, r.cells, r.kind) for r in gen.build(onto, 200)]
    rows = gen.build(onto, 400)
    assert sum(r.expected == "failure" for r in rows) == 20


def test_generated_rows_match_their_intent_under_the_real_rules(tmp_path: Path) -> None:
    gen, check = _load("gen_ontology_samples"), _load("check_generated_samples")
    gen.write(gen.build(gen.load_ontology(), 200), tmp_path)
    sys.argv = ["check_generated_samples", "--dir", str(tmp_path)]
    assert check.main() == 0
