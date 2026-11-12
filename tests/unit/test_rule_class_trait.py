"""class_trait 규칙(분류의 기능·체결 방식). 픽스처 온톨로지(ontology/와 같은 내용)로 LLM·Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology.compile import CompileError
from registry.ontology.rules import class_trait
from registry.ontology.rules.base import is_declarative, rule_schemes
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _add(src: Path, **rule: Any) -> None:
    base = {"type": "class_trait", "severity": "warning", "message": "m"}
    edit_yaml(src / "rules.yaml", lambda d: d["rules"].append({**base, **rule}))


def _change(src: Path, rule_id: str, **change: Any) -> None:
    def edit(d: dict[str, Any]) -> None:
        next(r for r in d["rules"] if r["id"] == rule_id).update(change)

    edit_yaml(src / "rules.yaml", edit)


# 체결 부품 계열이 물려받는 제작 단위·조달·단계 특성(0.17.0, rules.yaml fastener_*)
FASTENER = {"assembly_level": ("StandardPart",), "sourcing": ("Buy",), "process_stage": ("Procurement",)}


@pytest.mark.parametrize(("class_code", "expected"), [
    ("FlatWasher", {"function": ("LoadDistribution",), **FASTENER}),
    ("SpringWasher", {"function": ("AntiLoosening",), **FASTENER}),         # LockWasher의 선언을 물려받는다
    ("ToothLockWasher", {"function": ("AntiLoosening",), **FASTENER}),
    ("HexFlangeBolt", {"function": ("LoadDistribution",), "tool_requirement": ("ToolRequired",), **FASTENER}),
    ("HexBolt", {"tool_requirement": ("ToolRequired",), **FASTENER}),
    ("WingBolt", {"tool_requirement": ("ToolFree",), **FASTENER}),         # 조상(Bolt)의 '공구 필요'를 HandTightBolt가 덮어쓴다
    ("WingNut", {"tool_requirement": ("ToolFree",), **FASTENER}),
    ("HexNut", {"tool_requirement": ("ToolRequired",), **FASTENER}),
    ("MechanicalPart", {}),
    ("NoSuchClass", {}),
])
def test_traits_are_inherited_and_the_nearest_declaration_wins(class_code: str, expected: dict[str, tuple[str, ...]]) -> None:
    assert class_trait.traits_of(BASE, class_code) == expected


def test_functions_of() -> None:
    assert class_trait.functions_of(BASE, "FlatWasher") == {"LoadDistribution"}
    assert class_trait.functions_of(BASE, "HexFlangeNut") == {"LoadDistribution"}
    assert class_trait.functions_of(BASE, "SpringWasher") == {"AntiLoosening"}
    assert class_trait.functions_of(BASE, "HexBolt") == frozenset()


def test_trait_rules_are_declarative_and_do_not_run_in_registration() -> None:
    assert is_declarative("class_trait")
    assert all("bolt_tool" not in c.rules and "flat_washer_function" not in c.rules for c in BASE.classes.values())
    assert class_trait.evaluate(class_trait.Spec.model_validate(
        {"id": "r", "type": "class_trait", "applies_to": "Bolt", "trait": "function", "values": ["LoadDistribution"],
         "severity": "warning", "message": "m"}), {"threadSize": "M8"}) == []


def test_the_schemes_used_by_trait_rules_are_not_reported_as_unused() -> None:
    """lint W1(어느 속성도 쓰지 않는 체계)에서 규칙이 쓰는 체계는 뺀다. 실제 원본은 경고가 없다."""
    assert {"function", "tool_requirement"} <= rule_schemes(BASE)
    assert not [w for w in BASE.warnings if "Scheme:" in w]


def test_unknown_scheme(src: Path) -> None:
    _add(src, id="x", applies_to="Bolt", trait="no_such_scheme", values=["ToolFree"])
    assert "개념 체계 'no_such_scheme'이(가) concepts.csv에 없다" in _errors(src)


def test_value_must_be_a_concept_of_that_scheme(src: Path) -> None:
    _add(src, id="x", applies_to="FlatWasher", trait="function", values=["ToolFree"])   # 다른 체계의 개념
    assert "'ToolFree'은(는) 체계 function의 개념이 아니다" in _errors(src)


def test_same_class_and_scheme_declared_twice(src: Path) -> None:
    _add(src, id="bolt_tool_again", applies_to="Bolt", trait="tool_requirement", values=["ToolFree"])
    assert "Bolt의 tool_requirement 선언이 둘 이상이다(bolt_tool, bolt_tool_again)" in _errors(src)


def test_unknown_class(src: Path) -> None:
    _change(src, "bolt_tool", applies_to="Screw")
    assert "applies_to 'Screw' 클래스가 없다" in _errors(src)


def test_values_must_not_be_empty(src: Path) -> None:
    _change(src, "bolt_tool", values=[])
    assert "values" in _errors(src)
