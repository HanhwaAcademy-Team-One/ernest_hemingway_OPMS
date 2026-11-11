"""mates_with 규칙(볼트·너트·와셔 짝). 픽스처 온톨로지(ontology/와 같은 내용)로 LLM·Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from registry.ontology.compile import CompileError
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import diff_compiled
from registry.ontology.loader import graph_rows
from registry.ontology.rules import mates_with
from registry.ontology.rules.mates_with import Judgement
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml

SPEC = mates_with.Spec.model_validate({
    "id": "r", "type": "mates_with", "applies_to": "Bolt", "with": "Nut", "blocking": "threadSize", "match": ["pitch"],
    "severity": "warning", "message": "m"})


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _rule(src: Path, **change: Any) -> None:
    def edit(d: dict[str, Any]) -> None:
        rule = next(r for r in d["rules"] if r["id"] == "bolt_nut")
        for key, value in change.items():
            if value is None:
                rule.pop(key, None)
            else:
                rule[key] = value

    edit_yaml(src / "rules.yaml", edit)


# ---------------------------------------------------------------- judge: 두 품목의 값을 견준다

@pytest.mark.parametrize(("a", "b", "verdict", "props"), [
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.25}, "fits", ()),
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.0}, "mismatch", ("pitch",)),
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M10", "pitch": 1.25}, "unrelated", ()),
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8"}, "unknown", ("pitch",)),
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": None}, "unknown", ("pitch",)),
    ({"threadSize": "M8"}, {"threadSize": "M8"}, "unknown", ("pitch",)),
    ({"pitch": 1.25}, {"threadSize": "M8", "pitch": 1.25}, "unknown", ("threadSize",)),
    ({"threadSize": "M8", "pitch": 1}, {"threadSize": "M8", "pitch": 1.0}, "fits", ()),  # 숫자는 값으로 견준다
    ({"threadSize": "M3", "pitch": 0.5}, {"threadSize": "M3", "pitch": 0.50}, "fits", ()),
])
def test_judge(a: dict[str, Any], b: dict[str, Any], verdict: str, props: tuple[str, ...]) -> None:
    assert mates_with.judge(SPEC, a, b) == Judgement(verdict, props)
    assert mates_with.judge(SPEC, b, a) == Judgement(verdict, props)  # 대칭이다


def test_different_blocking_is_unrelated_even_if_other_values_differ() -> None:
    """호칭이 다르면 피치가 달라도 '어긋남'이 아니다(애초에 짝 후보가 아니다)."""
    assert mates_with.judge(SPEC, {"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M3", "pitch": 0.5}).verdict == "unrelated"


def test_mismatch_lists_every_differing_property_but_ignores_unknown_ones() -> None:
    spec = mates_with.Spec.model_validate({**SPEC.model_dump(by_alias=True), "match": ["pitch", "material", "length"]})
    a = {"threadSize": "M8", "pitch": 1.25, "material": "SUS304", "length": None}
    b = {"threadSize": "M8", "pitch": 1.0, "material": "SCM435", "length": 30}
    assert mates_with.judge(spec, a, b) == Judgement("mismatch", ("pitch", "material"))


def test_no_match_properties_means_blocking_alone_decides() -> None:
    spec = mates_with.Spec.model_validate({**SPEC.model_dump(by_alias=True), "match": []})
    assert mates_with.judge(spec, {"threadSize": "M8"}, {"threadSize": "M8"}).verdict == "fits"
    assert mates_with.judge(spec, {"threadSize": "M8"}, {"threadSize": "M6"}).verdict == "unrelated"


def test_evaluate_never_raises_issues_in_registration() -> None:
    """품목 하나로는 짝을 알 수 없다. 등록 검증(validate)에 이슈를 만들지 않는다."""
    assert mates_with.evaluate(SPEC, {"threadSize": "M8", "pitch": 1.25}) == []


# ---------------------------------------------------------------- Spec 형식

@pytest.mark.parametrize("change", [
    {"with": "Bolt"},                       # 같은 분류끼리
    {"match": ["threadSize"]},              # blocking이 match에 또
    {"match": ["pitch", "pitch"]},          # match 중복
])
def test_spec_rejects_inconsistent_definitions(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        mates_with.Spec.model_validate({**SPEC.model_dump(by_alias=True), **change})


# ---------------------------------------------------------------- 컴파일

def test_real_ontology_has_three_mating_rules_and_they_are_not_validation_rules() -> None:
    mates = {k: v for k, v in BASE.rules.items() if v.type == "mates_with"}
    assert sorted(mates) == ["bolt_nut", "bolt_washer", "nut_washer"]
    assert mates["bolt_nut"].spec == {"with": "Nut", "blocking": "threadSize", "match": ["pitch"]}
    assert mates["bolt_washer"].spec == {"with": "Washer", "blocking": "threadSize", "match": []}
    assert BASE.classes["HexBolt"].rules == ["length_over_300"]  # 짝 규칙은 클래스의 검증 규칙(rules)에 들어가지 않는다
    assert BASE.classes["Nut"].rules == [] and BASE.classes["Washer"].rules == []


def test_compiled_snapshot_round_trips_through_json() -> None:
    again = CompiledOntology.from_json(BASE.to_json())
    assert again.rules["bolt_nut"] == BASE.rules["bolt_nut"] and again.hash == BASE.hash


def test_with_class_must_exist(src: Path) -> None:
    _rule(src, **{"with": "Screw"})
    assert "rules.bolt_nut: 클래스 'Screw'이(가) 없다" in _errors(src)


def test_properties_must_belong_to_both_classes(src: Path) -> None:
    """flangeDiameter는 HexFlangeNut의 속성이라 Nut에는 없다. 한쪽이라도 없으면 오류."""
    _rule(src, match=["pitch", "flangeDiameter"])
    errors = _errors(src)
    assert "flangeDiameter은(는) Nut의 속성이 아니다" in errors and "Bolt의 속성이 아니다" in errors


def test_unknown_property(src: Path) -> None:
    _rule(src, match=["pich"])
    assert "속성 'pich'이(가) 없다" in _errors(src)


def test_blocking_must_not_be_decimal(src: Path) -> None:
    """실수 동등 비교를 필수 조건으로 쓰지 않는다(클래스의 블로킹 속성과 같은 제한)."""
    _rule(src, blocking="length", match=["pitch"])
    assert "blocking length은(는) decimal이다" in _errors(src)


def test_pair_rule_is_not_listed_on_classes_but_changes_hash(src: Path) -> None:
    before = compile_dir(src)
    _rule(src, match=[])
    after = compile_dir(src)
    assert after.hash != before.hash and after.classes == before.classes


# ---------------------------------------------------------------- 분류 계층을 따라간 규칙 찾기

@pytest.mark.parametrize(("class_code", "expected"), [
    ("HexBolt", [("bolt_nut", "Nut"), ("bolt_washer", "Washer")]),
    ("Bolt", [("bolt_nut", "Nut"), ("bolt_washer", "Washer")]),
    ("WingNut", [("bolt_nut", "Bolt"), ("nut_washer", "Washer")]),
    ("ToothLockWasher", [("bolt_washer", "Bolt"), ("nut_washer", "Nut")]),
    ("Fastener", []),                       # 상위 분류는 짝이 아니다(규칙은 아래로만 내려간다)
    ("MechanicalPart", []),
    ("NoSuchClass", []),
])
def test_partners_follow_the_class_hierarchy(class_code: str, expected: list[tuple[str, str]]) -> None:
    assert [(p.rule_id, p.partner_class) for p in mates_with.partners(BASE, class_code)] == expected


BOLT = {"threadSize": "M8", "pitch": 1.25}


@pytest.mark.parametrize(("class_a", "a", "class_b", "b", "expected"), [
    ("HexBolt", BOLT, "HexNut", {"threadSize": "M8", "pitch": 1.25}, {"bolt_nut": Judgement("fits")}),
    ("HexBolt", BOLT, "WingNut", {"threadSize": "M8", "pitch": 1.0}, {"bolt_nut": Judgement("mismatch", ("pitch",))}),
    ("HexFlangeNut", {"threadSize": "M8", "pitch": 1.25}, "HexFlangeBolt", BOLT, {"bolt_nut": Judgement("fits")}),  # 순서 무관
    ("HexBolt", BOLT, "HexNut", {"threadSize": "M10", "pitch": 1.5}, {"bolt_nut": Judgement("unrelated")}),
    ("HexBolt", BOLT, "SpringWasher", {"threadSize": "M8"}, {"bolt_washer": Judgement("fits")}),
    ("HexNut", {"threadSize": "M8", "pitch": 1.25}, "ToothLockWasher", {"threadSize": "M8"}, {"nut_washer": Judgement("fits")}),
    ("HexBolt", BOLT, "HexBolt", BOLT, {}),                      # 볼트끼리는 짝 규칙이 없다
    ("HexNut", BOLT, "SpringWasher", {"threadSize": "M6"}, {"nut_washer": Judgement("unrelated")}),
])
def test_judge_pair_uses_the_rules_that_apply_to_both_classes(
        class_a: str, a: dict[str, Any], class_b: str, b: dict[str, Any], expected: dict[str, Judgement]) -> None:
    assert mates_with.judge_pair(BASE, class_a, a, class_b, b) == expected


# ---------------------------------------------------------------- 변경 이력과 Neo4j 행

def test_adding_the_rules_is_a_minor_change_and_message_edit_is_patch(src: Path) -> None:
    without = BASE.model_copy(update={"rules": {k: v for k, v in BASE.rules.items() if v.type != "mates_with"}})
    diff = diff_compiled(without, BASE)
    assert diff.level == "minor"
    assert {c.target for c in diff.changes} == {"Rule:bolt_nut", "Rule:bolt_washer", "Rule:nut_washer"}
    _rule(src, message="수정")
    assert [(c.level, c.target) for c in diff_compiled(BASE, compile_dir(src)).changes] == [("patch", "Rule:bolt_nut.message")]


def test_changing_the_match_properties_is_a_minor_change(src: Path) -> None:
    _rule(src, match=[])
    [change] = diff_compiled(BASE, compile_dir(src)).changes
    assert (change.level, change.target) == ("minor", "Rule:bolt_nut.spec")


def test_graph_rows_link_the_rule_to_both_classes() -> None:
    rows = graph_rows(BASE)
    mating = {"bolt_nut", "bolt_washer", "nut_washer"}
    assert {(r["id"], r["class_code"]) for r in rows["applies_to"] if r["id"] in mating} == {
        ("bolt_nut", "Bolt"), ("bolt_washer", "Bolt"), ("nut_washer", "Nut")}
    assert sorted((r["id"], r["class_code"]) for r in rows["with_class"] if r["id"] in mating) == [
        ("bolt_nut", "Nut"), ("bolt_washer", "Washer"), ("nut_washer", "Washer")]
    rule = next(r for r in rows["rules"] if r["id"] == "bolt_nut")
    assert rule["type"] == "mates_with" and '"with": "Nut"' in rule["spec_json"]
    assert not [r for r in rows["with_class"] if r["id"] == "length_over_300"]  # 짝 규칙이 아닌 규칙은 둘째 분류가 없다
