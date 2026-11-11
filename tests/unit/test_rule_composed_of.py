"""composed_of 규칙(분류의 포함 관계·필요 수량·합산 균형). 픽스처 복사본에 시험용 분류·규칙을 더해 LLM·Neo4j 없이.

수량·분류 이름은 전부 시험용 가정이다(실제 제조 기준이 아니다).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology.compile import CompileError
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import diff_compiled
from registry.ontology.loader import graph_rows
from registry.ontology.rules import composed_of
from registry.ontology.rules.base import is_declarative, plugins
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml
from tests.structure_util import add_rules, add_structure, change_rule, compiled_robot, robot_composition

DOF = "degreesOfFreedom"
JOINTS = "jointsCovered"


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


@pytest.fixture
def robot(src: Path) -> CompiledOntology:
    return compiled_robot(src)


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _prepare(src: Path, *rules: dict[str, Any]) -> None:
    add_structure(src, stage_concepts=False)
    add_rules(src, *rules)


def _rule(rule_id: str, applies_to: str, *parts: dict[str, Any]) -> dict[str, Any]:
    return {"id": rule_id, "type": "composed_of", "applies_to": applies_to, "parts": list(parts)}


def _joint(count: Any) -> tuple[str, dict[str, Any]]:
    return ("JointModule", {JOINTS: count})


# ---------------------------------------------------------------- 등록·스냅샷


def test_the_plugin_is_registered_and_declarative() -> None:
    assert "composed_of" in plugins()
    assert is_declarative("composed_of")


def test_composition_rules_compile_and_do_not_run_in_registration(robot: CompiledOntology) -> None:
    rule = robot.rules["robot_arm_composition"]
    assert (rule.type, rule.applies_to) == ("composed_of", "RobotArm")
    assert rule.spec["parts"][0] == {"class": "JointModule", "qty": None, "balance": {"sum": JOINTS, "equals": DOF}}
    assert all("robot_arm_composition" not in c.rules and "joint_module_composition" not in c.rules
               for c in robot.classes.values())
    spec = composed_of.Spec.model_validate({"id": "r", "type": "composed_of", "applies_to": "RobotArm", "severity": "warning",
                                            "message": "m", "parts": [{"class": "JointModule", "qty": {"min": 1}}]})
    assert composed_of.evaluate(spec, {}) == []


def test_the_spec_keeps_the_yaml_field_names(robot: CompiledOntology) -> None:
    """스냅샷 spec은 YAML 필드 이름(class·qty·balance)으로 나간다. 스키마 화면과 Neo4j spec_json이 같은 이름을 본다."""
    part = robot.rules["robot_arm_composition"].spec["parts"][1]
    assert part["class"] == "ToolIOModule" and part["qty"] == {"min": 1, "max": 1}
    assert len(BASE.rules["robot_arm_composition"].spec["parts"]) == 1  # 기준 픽스처(실제 규칙)는 시험이 덮어쓰지 않는다


def test_no_lint_findings_from_the_new_rules(robot: CompiledOntology) -> None:
    assert not [w for w in robot.warnings if "Scheme:" in w or "Property:" in w]


def test_graph_rows_carry_the_rule_and_link_the_part_classes(robot: CompiledOntology) -> None:
    rows = graph_rows(robot)
    rule = next(r for r in rows["rules"] if r["id"] == "robot_arm_composition")
    assert rule["type"] == "composed_of" and '"class": "JointModule"' in rule["spec_json"]
    assert [(r["id"], r["class_code"]) for r in rows["applies_to"] if r["id"] == "robot_arm_composition"] == [
        ("robot_arm_composition", "RobotArm")]
    assert sorted(r["class_code"] for r in rows["with_class"] if r["id"] == "robot_arm_composition") == [
        "JointModule", "ToolIOModule"]


# ---------------------------------------------------------------- diff


def test_adding_a_composition_rule_is_a_minor_change(src: Path, robot: CompiledOntology) -> None:
    before = robot
    add_rules(src, _rule("arm_extra", "Equipment", {"class": "Fastener", "qty": {"min": 0}}))
    diff = diff_compiled(before, compile_dir(src))
    assert diff.level == "minor"
    assert [(c.kind, c.target) for c in diff.changes] == [("added", "Rule:arm_extra")]


def test_removing_a_composition_rule_is_minor(src: Path, robot: CompiledOntology) -> None:
    edit_yaml(src / "rules.yaml", lambda d: d["rules"].remove(
        next(r for r in d["rules"] if r["id"] == "joint_module_composition")))
    diff = diff_compiled(robot, compile_dir(src))
    assert diff.level == "minor"
    assert [(c.kind, c.target) for c in diff.changes] == [("removed", "Rule:joint_module_composition")]


def test_changing_the_parts_is_minor(src: Path, robot: CompiledOntology) -> None:
    change_rule(src, "joint_module_composition", parts=[{"class": "Fastener", "qty": {"min": 2}}])
    [change] = diff_compiled(robot, compile_dir(src)).changes
    assert (change.level, change.target) == ("minor", "Rule:joint_module_composition.spec")


def test_changing_only_the_message_is_a_patch(src: Path, robot: CompiledOntology) -> None:
    change_rule(src, "joint_module_composition", message="바뀐 문장")
    assert diff_compiled(robot, compile_dir(src)).level == "patch"


# ---------------------------------------------------------------- 컴파일 오류


def test_unknown_applies_to(src: Path) -> None:
    _prepare(src, _rule("rule_x", "Gearbox", {"class": "Fastener", "qty": {"min": 1}}))
    assert "applies_to 'Gearbox' 클래스가 없다" in _errors(src)


def test_unknown_part_class(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "Screwdriver", "qty": {"min": 1}}))
    assert "클래스 'Screwdriver'이(가) 없다" in _errors(src)


def test_unknown_balance_property(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "JointModule", "balance": {"sum": "noSuchProp", "equals": DOF}}))
    assert "속성 'noSuchProp'이(가) 없다" in _errors(src)


def test_balance_sum_must_be_decimal(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "JointModule", "balance": {"sum": "modelCode", "equals": DOF}}))
    assert "balance.sum modelCode은(는) decimal이어야 한다(string)" in _errors(src)


def test_balance_equals_must_be_decimal(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "JointModule", "balance": {"sum": JOINTS, "equals": "modelCode"}}))
    assert "balance.equals modelCode은(는) decimal이어야 한다(string)" in _errors(src)


def test_balance_sum_must_be_a_property_of_the_part_class(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "Fastener", "balance": {"sum": JOINTS, "equals": DOF}}))
    assert f"rules.rule_x: {JOINTS}은(는) Fastener의 속성이 아니다" in _errors(src)


def test_balance_equals_must_be_a_property_of_the_parent_class(src: Path) -> None:
    _prepare(src, _rule("rule_x", "JointModule", {"class": "ToolIOModule", "balance": {"sum": JOINTS, "equals": DOF}}))
    assert f"rules.rule_x: {DOF}은(는) JointModule의 속성이 아니다" in _errors(src)


def test_qty_min_above_max(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "ToolIOModule", "qty": {"min": 3, "max": 1}}))
    assert "min(3)이 max(1)보다 크다" in _errors(src)


def test_qty_must_not_be_negative(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "ToolIOModule", "qty": {"min": -1}}))
    assert "qty" in _errors(src)


def test_the_same_class_twice(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "ToolIOModule", "qty": {"min": 1}},
                        {"class": "ToolIOModule", "qty": {"max": 2, "min": 0}}))
    assert "parts에 같은 분류가 두 번 있다(ToolIOModule)" in _errors(src)


def test_a_part_needs_qty_or_balance(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "ToolIOModule"}))
    assert "ToolIOModule에 qty나 balance가 없다" in _errors(src)


def test_parts_must_not_be_empty(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm"))
    assert "parts" in _errors(src)


def test_unknown_fields_are_rejected(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "ToolIOModule", "qty": {"min": 1}, "joined_by": "Bolted"}))
    assert "joined_by" in _errors(src)


def test_two_declarations_for_one_class(src: Path) -> None:
    _prepare(src, *robot_composition(), _rule("again", "RobotArm", {"class": "ToolIOModule", "qty": {"min": 1}}))
    assert "RobotArm의 composed_of 선언이 둘 이상이다(again, robot_arm_composition)" in _errors(src)


def test_a_containment_cycle_between_classes(src: Path) -> None:
    _prepare(src, *robot_composition(), _rule("loop", "ToolIOModule", {"class": "JointModule", "qty": {"min": 0}}),
             _rule("loop_back", "HexBolt", {"class": "ToolIOModule", "qty": {"min": 0}}))
    # JointModule이 Fastener(하위 HexBolt 포함)를 포함하고, HexBolt -> ToolIOModule -> JointModule로 되돌아온다
    assert "포함 관계에 순환이 있다(JointModule -> HexBolt -> ToolIOModule -> JointModule)" in _errors(src)


def test_a_cycle_back_to_the_parent_is_reported_by_the_rules_on_it(src: Path) -> None:
    _prepare(src, *robot_composition(), _rule("loop", "ToolIOModule", {"class": "RobotArm", "qty": {"min": 0}}))
    errors = _errors(src)
    assert "rules.robot_arm_composition: 포함 관계에 순환이 있다(RobotArm -> ToolIOModule -> RobotArm)" in errors
    assert "rules.loop: 포함 관계에 순환이 있다(ToolIOModule -> RobotArm -> ToolIOModule)" in errors


def test_a_class_cannot_contain_itself(src: Path) -> None:
    _prepare(src, _rule("self", "JointModule", {"class": "JointModule", "qty": {"min": 1}}))
    assert "포함 관계에 순환이 있다(JointModule -> JointModule)" in _errors(src)


def test_a_cycle_through_the_class_hierarchy(src: Path) -> None:
    """조립품이 하위 분류(관절 모듈)를 포함하면, 관절 모듈이 선언을 물려받아 자기 자신을 포함하게 된다."""
    _prepare(src, _rule("rule_x", "Assembly", {"class": "JointModule", "qty": {"min": 1}}))
    assert "rules.rule_x: 포함 관계에 순환이 있다(JointModule -> JointModule)" in _errors(src)


def test_a_subclass_declaration_overrides_the_inherited_one_and_closes_the_cycle(src: Path) -> None:
    """같은 구조라도 포함되는 하위 분류(관절 모듈)가 자기 선언을 두면 가장 가까운 선언이 이기므로 자기 자신으로 되돌아오지 않는다."""
    _prepare(src, _rule("assembly", "Assembly", {"class": "JointModule", "qty": {"min": 1}}),
             _rule("joint", "JointModule", {"class": "Fastener", "qty": {"min": 1}}),
             _rule("tool", "ToolIOModule", {"class": "Fastener", "qty": {"min": 1}}))
    compile_dir(src)


# ---------------------------------------------------------------- 상속


def test_declarations_are_inherited_and_the_nearest_wins(src: Path) -> None:
    _prepare(src, _rule("assembly_rule", "Assembly", {"class": "Fastener", "qty": {"min": 1}}),
             _rule("tool_rule", "ToolIOModule", {"class": "Fastener", "qty": {"min": 2}}))
    snapshot = compile_dir(src)
    assert composed_of.composition_of(snapshot, "JointModule").id == "assembly_rule"  # type: ignore[union-attr]
    assert composed_of.composition_of(snapshot, "ToolIOModule").id == "tool_rule"  # type: ignore[union-attr]
    assert composed_of.composition_of(snapshot, "Assembly").id == "assembly_rule"  # type: ignore[union-attr]
    assert composed_of.composition_of(snapshot, "RobotArm") is None
    assert composed_of.composition_of(snapshot, "NoSuchClass") is None


def test_a_subclass_uses_the_inherited_declaration_when_judged(src: Path) -> None:
    _prepare(src, _rule("assembly_rule", "Assembly", {"class": "Fastener", "qty": {"min": 1}}))
    snapshot = compile_dir(src)
    result = composed_of.check_composition(snapshot, "JointModule", {}, [])
    assert result.rule_id == "assembly_rule" and [f.code for f in result.findings] == ["missing"]


# ---------------------------------------------------------------- 구성 판정


def _arm(robot: CompiledOntology, joints: list[tuple[str, dict[str, Any]]], dof: Any = 6,
         tools: int = 1) -> composed_of.Composition:
    children = [*joints, *[("ToolIOModule", {})] * tools]
    return composed_of.check_composition(robot, "RobotArm", {DOF: dof}, children)


def test_a_complete_arm_is_ok(robot: CompiledOntology) -> None:
    result = _arm(robot, [_joint(2), _joint(2), _joint(2)])
    assert result.ok and result.rule_id == "robot_arm_composition" and not result.unknown


def test_the_number_of_joint_modules_may_differ_when_the_joint_sum_matches(robot: CompiledOntology) -> None:
    """모델마다 관절 모듈 수가 다르다(6·6·4개). 수량이 아니라 담당 관절 수의 합이 자유도와 같으면 된다."""
    assert _arm(robot, [_joint(1)] * 6).ok
    assert _arm(robot, [_joint(2), _joint(2), _joint(1), _joint(1)]).ok
    assert _arm(robot, [_joint(2), _joint(2)], dof=4).ok


def test_balance_mismatch_reports_both_sums(robot: CompiledOntology) -> None:
    result = _arm(robot, [_joint(2), _joint(2)])
    [finding] = result.findings
    assert (finding.code, finding.part_class) == ("balance_mismatch", "JointModule")
    assert finding.expected == f"{DOF} 6" and finding.actual == f"JointModule의 {JOINTS} 합 4"
    assert not result.ok


def test_no_joint_modules_at_all_is_a_balance_mismatch_when_the_arm_has_freedom(robot: CompiledOntology) -> None:
    assert [f.code for f in _arm(robot, []).findings] == ["balance_mismatch"]


def test_numbers_are_compared_by_value(robot: CompiledOntology) -> None:
    assert _arm(robot, [_joint(3.0), _joint(3)], dof=6.00).ok


@pytest.mark.parametrize(("tools", "codes"), [(0, ["missing"]), (1, []), (2, ["excess"])])
def test_qty_range_with_min_and_max(robot: CompiledOntology, tools: int, codes: list[str]) -> None:
    assert [f.code for f in _arm(robot, [_joint(6)], tools=tools).findings] == codes


def test_qty_without_max_has_no_upper_bound(robot: CompiledOntology) -> None:
    fasteners = [("HexBolt", {})] * 50
    assert composed_of.check_composition(robot, "JointModule", {}, fasteners).ok
    missing = composed_of.check_composition(robot, "JointModule", {}, [])
    assert [(f.code, f.part_class) for f in missing.findings] == [("missing", "Fastener")]
    assert "1개 이상 필요한데 0개" in missing.findings[0].message


def test_children_of_a_subclass_count_toward_the_part(robot: CompiledOntology) -> None:
    """상위 분류(Fastener)는 하위(볼트·너트·와셔)를 모두 받는다."""
    children = [("HexBolt", {}), ("HexNut", {}), ("FlatWasher", {})]
    assert composed_of.check_composition(robot, "JointModule", {}, children).ok


def test_unknown_when_a_value_is_missing_is_not_a_violation(robot: CompiledOntology) -> None:
    result = _arm(robot, [_joint(3), ("JointModule", {})])  # 한 모듈의 담당 관절 수를 모른다
    assert result.ok and result.unknown == ("JointModule",)
    result = _arm(robot, [_joint(3), _joint(3)], dof=None)  # 부모의 자유도를 모른다
    assert result.ok and result.unknown == ("JointModule",)
    assert _arm(robot, [_joint("many"), _joint(3)]).unknown == ("JointModule",)  # 숫자가 아닌 값은 모른다로 본다


def test_missing_and_balance_are_reported_together(robot: CompiledOntology) -> None:
    result = _arm(robot, [_joint(1)], tools=0)
    assert sorted(f.code for f in result.findings) == ["balance_mismatch", "missing"]


def test_a_child_outside_every_part_is_listed_but_is_not_a_violation(robot: CompiledOntology) -> None:
    result = _arm(robot, [_joint(6), ("HexBolt", {}), ("HexBolt", {})])
    assert result.ok and result.undeclared == ("HexBolt",)


def test_a_class_without_a_declaration_is_never_judged(robot: CompiledOntology) -> None:
    result = composed_of.check_composition(robot, "HexBolt", {}, [("HexNut", {})])
    assert result.rule_id is None and result.ok and not result.findings
    assert composed_of.check_composition(robot, "NoSuchClass", {}, []).rule_id is None


def test_a_child_counts_only_toward_its_most_specific_part(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "Fastener", "qty": {"min": 0, "max": 1}},
                        {"class": "HexBolt", "qty": {"min": 2}}))
    snapshot = compile_dir(src)
    assert composed_of.check_composition(snapshot, "RobotArm", {}, [("HexBolt", {}), ("HexBolt", {})]).ok
    result = composed_of.check_composition(snapshot, "RobotArm", {}, [("HexBolt", {}), ("HexNut", {}), ("HexNut", {})])
    assert sorted((f.code, f.part_class) for f in result.findings) == [("excess", "Fastener"), ("missing", "HexBolt")]


def test_a_part_with_both_qty_and_balance_checks_both(src: Path) -> None:
    _prepare(src, _rule("rule_x", "RobotArm", {"class": "JointModule", "qty": {"min": 2},
                                          "balance": {"sum": JOINTS, "equals": DOF}}))
    snapshot = compile_dir(src)
    assert composed_of.check_composition(snapshot, "RobotArm", {DOF: 6}, [_joint(3), _joint(3)]).ok
    result = composed_of.check_composition(snapshot, "RobotArm", {DOF: 6}, [_joint(6)])
    assert [f.code for f in result.findings] == ["missing"]


def test_a_larger_unit_inside_a_smaller_one_is_not_rejected_by_this_rule(src: Path) -> None:
    """제작 단위 같은 특성의 순서는 강제하지 않는다. 포함 관계가 비순환이면 통과한다(단계 모순은 process_flow가 본다)."""
    _prepare(src, _rule("rule_x", "JointModule", {"class": "RobotArm", "qty": {"min": 1}}))
    compile_dir(src)
