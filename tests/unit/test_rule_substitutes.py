"""substitutes 규칙(대체: 플랜지볼트가 볼트+평와셔를 대신, 나비볼트는 공구 불필요). 픽스처 온톨로지로 LLM·Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from registry.ontology.compile import CompileError
from registry.ontology.diff import diff_compiled
from registry.ontology.loader import graph_rows
from registry.ontology.rules import substitutes
from registry.ontology.rules.base import is_declarative
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml

BOLT = {"threadSize": "M8", "pitch": 1.25, "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
        "strengthGrade": "A2-70"}
FLANGE = {**BOLT, "flangeDiameter": 17.0}
FLAT = {"threadSize": "M8", "innerDiameter": 8.4, "outerDiameter": 16.0, "thickness": 1.6}
NUT = {"threadSize": "M8", "pitch": 1.25, "material": "SUS304", "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70"}
FB = "flange_bolt_for_bolt_washer"


def judge(rule_id: str, replacement: tuple[str, dict[str, Any]], original: tuple[str, dict[str, Any]],
          absorbed: list[tuple[str, dict[str, Any]]] | None = None) -> substitutes.Substitution:
    return substitutes.judge_substitution(BASE, rule_id, replacement, original, absorbed or [])


def kinds(result: substitutes.Substitution) -> list[tuple[str, str]]:
    return [(r.kind, r.subject) for r in result.reasons]


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _rule(src: Path, rule_id: str = FB, **change: Any) -> None:
    def edit(d: dict[str, Any]) -> None:
        rule = next(r for r in d["rules"] if r["id"] == rule_id)
        for key, value in change.items():
            rule.pop(key, None) if value is None else rule.__setitem__(key, value)

    edit_yaml(src / "rules.yaml", edit)


# ---------------------------------------------------------------- 플랜지볼트 ← 볼트 + 평와셔

def test_flange_bolt_replaces_bolt_and_flat_washer() -> None:
    result = judge(FB, ("HexFlangeBolt", FLANGE), ("HexBolt", BOLT), [("FlatWasher", FLAT)])
    assert result == substitutes.Substitution("ok", ())


@pytest.mark.parametrize("washer_class", ["SpringWasher", "ToothLockWasher"])
def test_flange_bolt_cannot_replace_a_lock_washer(washer_class: str) -> None:
    """풀림방지·톱니와셔는 풀림 방지를 한다. 플랜지는 하중 분산만 하므로 대신하지 못한다."""
    result = judge(FB, ("HexFlangeBolt", FLANGE), ("HexBolt", BOLT), [(washer_class, FLAT)])
    assert result.verdict == "no" and kinds(result) == [("not_absorbable", washer_class)]
    assert "풀림 방지" in result.reasons[0].detail


def test_flange_must_cover_the_washer() -> None:
    result = judge(FB, ("HexFlangeBolt", {**FLANGE, "flangeDiameter": 15.0}), ("HexBolt", BOLT),
                   [("FlatWasher", FLAT)])
    assert result.verdict == "no" and kinds(result) == [("cover_short", "flangeDiameter")]
    assert judge(FB, ("HexFlangeBolt", {**FLANGE, "flangeDiameter": 16.0}), ("HexBolt", BOLT),
                 [("FlatWasher", FLAT)]).verdict == "ok"      # 같으면 덮는다


def test_unknown_when_a_size_needed_for_covering_is_missing() -> None:
    result = judge(FB, ("HexFlangeBolt", FLANGE), ("HexBolt", BOLT), [("FlatWasher", {"threadSize": "M8"})])
    assert result.verdict == "unknown" and kinds(result) == [("cover_unknown", "flangeDiameter")]


def test_the_bolt_alone_without_a_washer_is_judged_on_the_bolt() -> None:
    assert judge(FB, ("HexFlangeBolt", FLANGE), ("HexBolt", BOLT)).verdict == "ok"


# ---------------------------------------------------------------- same · confirm · 특성

@pytest.mark.parametrize(("change", "verdict", "expected"), [
    ({"pitch": 1.0}, "no", [("same_differs", "pitch")]),                       # 가는 나사
    ({"threadSize": "M10"}, "no", [("same_differs", "threadSize")]),
    ({"length": None}, "unknown", [("same_missing", "length")]),
    ({"material": "SCM435"}, "conditional", [("confirm_differs", "material")]),
    ({"surfaceTreatment": "Plain", "material": "SCM435"}, "conditional",
     [("confirm_differs", "material"), ("confirm_differs", "surfaceTreatment")]),
    ({"strengthGrade": None}, "conditional", [("confirm_missing", "strengthGrade")]),
])
def test_same_and_confirm_properties(change: dict[str, Any], verdict: str, expected: list[tuple[str, str]]) -> None:
    result = judge(FB, ("HexFlangeBolt", {**FLANGE, **change}), ("HexBolt", BOLT), [("FlatWasher", FLAT)])
    assert result.verdict == verdict and sorted(kinds(result)) == sorted(expected)


def test_a_missing_original_value_is_not_a_reason_to_hold_back() -> None:
    """원품에 값이 없으면 견줄 것이 없다. 대신하는 쪽에 값이 있는 것은 문제가 아니다."""
    original = {k: v for k, v in BOLT.items() if k != "strengthGrade"}
    assert judge(FB, ("HexFlangeBolt", FLANGE), ("HexBolt", original), [("FlatWasher", FLAT)]).verdict == "ok"


def test_numbers_are_compared_by_value() -> None:
    result = judge(FB, ("HexFlangeBolt", {**FLANGE, "length": 30, "pitch": 1.250}), ("HexBolt", BOLT), [("FlatWasher", FLAT)])
    assert result.verdict == "ok"


def test_worse_verdict_wins() -> None:
    """no > unknown > conditional."""
    base = ("HexFlangeBolt", {**FLANGE, "material": "SCM435"})                        # conditional
    assert judge(FB, base, ("HexBolt", BOLT), [("FlatWasher", FLAT)]).verdict == "conditional"
    missing = ("HexFlangeBolt", {**FLANGE, "material": "SCM435", "length": None})     # + unknown
    assert judge(FB, missing, ("HexBolt", BOLT), [("FlatWasher", FLAT)]).verdict == "unknown"
    wrong = ("HexFlangeBolt", {**FLANGE, "material": "SCM435", "length": None, "pitch": 1.0})  # + no
    assert judge(FB, wrong, ("HexBolt", BOLT), [("FlatWasher", FLAT)]).verdict == "no"


# ---------------------------------------------------------------- 나비볼트·나비너트: 공구 불필요

def test_wing_bolt_for_hex_bolt_is_conditional_because_no_tool_is_needed_and_strength_is_not_stated() -> None:
    wing = {k: v for k, v in BOLT.items() if k != "strengthGrade"}                   # 나비볼트는 보통 강도 등급이 없다
    result = judge("wing_bolt_for_hex_bolt", ("WingBolt", wing), ("HexBolt", BOLT))
    assert result.verdict == "conditional"
    assert sorted(kinds(result)) == [("confirm_missing", "strengthGrade"), ("trait_changed", "tool_requirement")]
    [trait] = [r for r in result.reasons if r.kind == "trait_changed"]
    assert trait.detail == "공구 필요 → 공구 불필요"


def test_hex_bolt_for_wing_bolt_loses_the_tool_free_handling() -> None:
    wing = {k: v for k, v in BOLT.items() if k != "strengthGrade"}
    result = judge("hex_bolt_for_wing_bolt", ("HexBolt", BOLT), ("WingBolt", wing))
    assert result.verdict == "conditional" and kinds(result) == [("trait_changed", "tool_requirement")]
    assert result.reasons[0].detail == "공구 불필요 → 공구 필요"


def test_wing_nut_and_hex_nut() -> None:
    wing = {k: v for k, v in NUT.items() if k != "strengthGrade"}
    assert kinds(judge("wing_nut_for_hex_nut", ("WingNut", wing), ("HexNut", NUT))) == [
        ("confirm_missing", "strengthGrade"), ("trait_changed", "tool_requirement")]
    assert judge("hex_nut_for_wing_nut", ("HexNut", NUT), ("WingNut", wing)).reasons[0].detail == "공구 불필요 → 공구 필요"


def test_flange_nut_replaces_nut_and_flat_washer_but_not_a_lock_washer() -> None:
    flange_nut = {**NUT, "flangeDiameter": 17.0}
    assert judge("flange_nut_for_nut_washer", ("HexFlangeNut", flange_nut), ("HexNut", NUT), [("FlatWasher", FLAT)]).verdict == "ok"
    assert judge("flange_nut_for_nut_washer", ("HexFlangeNut", flange_nut), ("HexNut", NUT),
                 [("SpringWasher", FLAT)]).verdict == "no"


def test_a_rule_that_does_not_absorb_anything_says_so() -> None:
    result = judge("wing_bolt_for_hex_bolt", ("WingBolt", BOLT), ("HexBolt", BOLT), [("FlatWasher", FLAT)])
    assert ("not_absorbable", "FlatWasher") in kinds(result) and result.verdict == "no"


def test_other_class_pairs_are_not_applicable() -> None:
    result = judge(FB, ("HexNut", NUT), ("HexBolt", BOLT))
    assert result.verdict == "no" and kinds(result) == [("not_applicable", "HexNut → HexBolt")]
    assert judge(FB, ("HexBolt", BOLT), ("HexFlangeBolt", FLANGE)).verdict == "no"   # 방향이 반대다


def test_substitution_has_a_direction() -> None:
    """플랜지볼트가 육각볼트를 대신하는 규칙은 있어도, 그 반대(육각볼트가 플랜지볼트를 대신)는 규칙이 없다."""
    assert [o.rule_id for o in substitutes.replacements_for(BASE, "HexBolt")] == [FB, "wing_bolt_for_hex_bolt"]
    assert [o.rule_id for o in substitutes.replacements_for(BASE, "HexFlangeBolt")] == []
    assert [o.rule_id for o in substitutes.replacements_for(BASE, "WingBolt")] == ["hex_bolt_for_wing_bolt"]


def test_what_a_class_can_replace() -> None:
    [option] = substitutes.replaceable_by(BASE, "HexFlangeBolt")
    assert (option.rule_id, option.original, option.absorbs) == (FB, "HexBolt", ("FlatWasher",))
    assert substitutes.replaceable_by(BASE, "SpringWasher") == []


def test_evaluate_never_raises_issues_in_registration() -> None:
    assert is_declarative("substitutes") and all(FB not in c.rules for c in BASE.classes.values())
    spec = substitutes.Spec.model_validate({"id": "r", "type": "substitutes", "applies_to": "HexFlangeBolt",
                                            "replaces": "HexBolt", "severity": "warning", "message": "m"})
    assert substitutes.evaluate(spec, BOLT) == []


# ---------------------------------------------------------------- 컴파일: 기능이 맞아야 흡수할 수 있다

@pytest.mark.parametrize("washer", ["LockWasher", "SpringWasher", "ToothLockWasher"])
def test_absorbing_a_lock_washer_is_a_compile_error(src: Path, washer: str) -> None:
    """특수 와셔는 대체가 안 된다는 것을 데이터가 아니라 컴파일러가 막는다."""
    _rule(src, absorbs=[{"class": "FlatWasher"}, {"class": washer}])
    assert f"{washer}의 기능(풀림 방지)을 HexFlangeBolt가 하지 않는다" in _errors(src)


def test_absorbing_a_class_without_a_declared_function_is_an_error(src: Path) -> None:
    _rule(src, absorbs=[{"class": "HexNut"}])
    assert "HexNut에 기능(class_trait, 체계 function)이 선언돼 있지 않아" in _errors(src)


def test_declaring_the_function_makes_the_absorption_valid(src: Path) -> None:
    """데이터를 바꾸면 결과가 바뀐다: 플랜지가 풀림 방지도 한다고 선언하면 풀림방지와셔를 흡수할 수 있다."""
    _rule(src, "flange_bolt_function", values=["LoadDistribution", "AntiLoosening"])
    _rule(src, absorbs=[{"class": "FlatWasher"}, {"class": "LockWasher"}])
    compiled = compile_dir(src)
    result = substitutes.judge_substitution(compiled, FB, ("HexFlangeBolt", FLANGE), ("HexBolt", BOLT),
                                            [("SpringWasher", {**FLAT})])
    assert result.verdict == "ok"


def test_cover_properties_must_belong_to_the_right_classes(src: Path) -> None:
    _rule(src, absorbs=[{"class": "FlatWasher", "cover": {"prop": "thickness", "at_least": "flangeDiameter"}}])
    errors = _errors(src)
    assert "thickness은(는) HexFlangeBolt의 속성이 아니다" in errors and "flangeDiameter은(는) FlatWasher의 속성이 아니다" in errors


def test_cover_properties_must_be_decimal(src: Path) -> None:
    _rule(src, absorbs=[{"class": "FlatWasher", "cover": {"prop": "threadSize", "at_least": "outerDiameter"}}])
    assert "cover의 threadSize은(는) decimal이어야 한다" in _errors(src)


def test_same_properties_must_belong_to_both_classes(src: Path) -> None:
    _rule(src, same=["threadSize", "wingSpan"])                       # wingSpan은 나비 부품의 속성이다
    errors = _errors(src)
    assert "wingSpan은(는) HexFlangeBolt의 속성이 아니다" in errors and "wingSpan은(는) HexBolt의 속성이 아니다" in errors


def test_unknown_classes_and_properties(src: Path) -> None:
    _rule(src, replaces="Screw", absorbs=[{"class": "Gasket"}])
    errors = _errors(src)
    assert "클래스 'Screw'이(가) 없다" in errors and "클래스 'Gasket'이(가) 없다" in errors
    _rule(src, replaces="HexBolt", absorbs=None, same=["pich"])
    assert "속성 'pich'이(가) 없다" in _errors(src)


@pytest.mark.parametrize("change", [
    {"replaces": "HexFlangeBolt"},                                    # 자기 자신
    {"confirm": ["pitch"]},                                           # same과 겹침
    {"same": ["pitch", "pitch"]},
    {"absorbs": [{"class": "FlatWasher"}, {"class": "FlatWasher"}]},
    {"absorbs": [{"class": "HexBolt"}]},                              # 대신 받는 쪽을 또 흡수
])
def test_spec_rejects_inconsistent_definitions(change: dict[str, Any]) -> None:
    raw = {"id": "r", "type": "substitutes", "applies_to": "HexFlangeBolt", "replaces": "HexBolt", "same": ["threadSize", "pitch"],
           "confirm": ["material"], "severity": "warning", "message": "m"}
    with pytest.raises(ValidationError):
        substitutes.Spec.model_validate({**raw, **change})


# ---------------------------------------------------------------- 변경 이력과 Neo4j 행

def test_changing_what_is_absorbed_is_a_minor_change(src: Path) -> None:
    _rule(src, absorbs=None)
    [change] = diff_compiled(BASE, compile_dir(src)).changes
    assert (change.level, change.target) == ("minor", f"Rule:{FB}.spec")


def test_graph_rows_link_the_rule_to_every_class_it_relates() -> None:
    rows = graph_rows(BASE)
    related = sorted(r["class_code"] for r in rows["with_class"] if r["id"] == FB)
    assert related == ["FlatWasher", "HexBolt"]
    assert not [r for r in rows["with_class"] if r["id"] in {"bolt_tool", "flat_washer_function"}]   # 특성 규칙은 한 분류뿐
    assert {r["class_code"] for r in rows["applies_to"] if r["id"] == FB} == {"HexFlangeBolt"}
