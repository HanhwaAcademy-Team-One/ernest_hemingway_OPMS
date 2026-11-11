"""process_flow 규칙(제조 단계 순서, 구조-단계 일관성, 제작 경로 계산). 픽스처 복사본에 시험용 분류·규칙을 더해 LLM·Neo4j 없이.

단계·분류 이름은 전부 시험용 가정이다(실제 제조 기준이 아니다).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology.compile import CompileError
from registry.ontology.compiled import CompiledOntology, CompiledRule
from registry.ontology.diff import diff_compiled
from registry.ontology.loader import graph_rows
from registry.ontology.rules import process_flow
from registry.ontology.rules.base import is_declarative, plugins, rule_schemes
from tests.ontology_util import compile_dir, copy_fixture, edit_yaml
from tests.structure_util import (
    STAGES, add_rules, add_structure, change_rule, compiled_robot, robot_composition, robot_flow, stage_traits,
)

CONSISTENCY = "구조와 단계가 모순이다"


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


@pytest.fixture
def robot(src: Path) -> CompiledOntology:
    return compiled_robot(src, flow=True)


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _prepare(src: Path, *rules: dict[str, Any], composition: bool = True) -> None:
    add_structure(src)
    add_rules(src, *(robot_composition() if composition else []), *rules)


def _drop(src: Path, rule_id: str) -> None:
    edit_yaml(src / "rules.yaml", lambda d: d["rules"].remove(next(r for r in d["rules"] if r["id"] == rule_id)))


def _trait(rule_id: str, cls: str, *values: str) -> dict[str, Any]:
    return {"id": rule_id, "type": "class_trait", "applies_to": cls, "trait": "process_stage", "values": list(values)}


# ---------------------------------------------------------------- 등록·스냅샷


def test_the_plugin_is_registered_and_declarative(robot: CompiledOntology) -> None:
    assert "process_flow" in plugins()
    assert is_declarative("process_flow")
    assert all("robot_flow" not in c.rules for c in robot.classes.values())
    rule = robot.rules["robot_flow"]
    assert (rule.type, rule.applies_to, rule.spec["stages"]) == ("process_flow", "Equipment", STAGES)
    spec = process_flow.Spec.model_validate({"id": "r", "type": "process_flow", "applies_to": "Equipment", "stages": ["Procurement"],
                                             "severity": "warning", "message": "m"})
    assert process_flow.evaluate(spec, {}) == []


def test_graph_rows_carry_the_rule_without_a_second_class(robot: CompiledOntology) -> None:
    rows = graph_rows(robot)
    rule = next(r for r in rows["rules"] if r["id"] == "robot_flow")
    assert rule["type"] == "process_flow" and '"stages": ["Procurement"' in rule["spec_json"]
    assert [(r["id"], r["class_code"]) for r in rows["applies_to"] if r["id"] == "robot_flow"] == [("robot_flow", "Equipment")]
    assert not [r for r in rows["with_class"] if r["id"] == "robot_flow"]


def test_the_scheme_used_only_by_the_flow_is_not_reported_as_unused(src: Path) -> None:
    """lint W1(어느 속성도 쓰지 않는 체계): 단계 특성(class_trait)이 없어도 흐름 규칙이 process_stage 체계를 쓴다."""
    _prepare(src, robot_flow())
    snapshot = compile_dir(src)
    assert "process_stage" in rule_schemes(snapshot)
    assert not [w for w in snapshot.warnings if "Scheme:" in w]


def test_adding_a_flow_is_a_minor_change(src: Path) -> None:
    _prepare(src, *stage_traits())
    before = compile_dir(src)
    add_rules(src, robot_flow())
    diff = diff_compiled(before, compile_dir(src))
    assert diff.level == "minor"
    assert [(c.kind, c.target) for c in diff.changes] == [("added", "Rule:robot_flow")]


def test_changing_the_stage_list_is_minor_and_the_message_is_a_patch(src: Path, robot: CompiledOntology) -> None:
    change_rule(src, "robot_flow", message="바뀐 문장")
    assert diff_compiled(robot, compile_dir(src)).level == "patch"
    change_rule(src, "robot_flow", message="m", stages=[s for s in STAGES if s != "Packaging"])
    [change] = diff_compiled(robot, compile_dir(src)).changes
    assert (change.level, change.target) == ("minor", "Rule:robot_flow.spec")


# ---------------------------------------------------------------- 컴파일 오류: 단계 목록


def test_unknown_applies_to(src: Path) -> None:
    _prepare(src, robot_flow(applies_to="Gearbox"))
    assert "applies_to 'Gearbox' 클래스가 없다" in _errors(src)


def test_a_stage_must_be_a_concept(src: Path) -> None:
    _prepare(src, robot_flow(stages=["Procurement", "NoSuchStage"]))
    assert "rules.robot_flow: 단계 'NoSuchStage'은(는) 체계 process_stage의 개념이 아니다" in _errors(src)


def test_a_stage_must_belong_to_the_process_stage_scheme(src: Path) -> None:
    _prepare(src, robot_flow(stages=["Procurement", "ToolFree"]))  # 다른 체계의 개념
    assert "단계 'ToolFree'은(는) 체계 process_stage의 개념이 아니다" in _errors(src)


def test_the_scheme_must_exist(src: Path) -> None:
    add_structure(src, stage_concepts=False)
    path = src / "vocab" / "concepts.csv"  # 기준 사본에는 실제 process_stage 체계가 있어 이 시험은 먼저 빼 둔다
    path.write_text("".join(line for line in path.read_text(encoding="utf-8").splitlines(keepends=True)
                            if not line.startswith("process_stage,")), encoding="utf-8")
    add_rules(src, robot_flow(stages=["Procurement"]))
    assert "개념 체계 'process_stage'이(가) concepts.csv에 없다" in _errors(src)


def test_stages_must_not_repeat(src: Path) -> None:
    _prepare(src, robot_flow(stages=["Procurement", "Finishing", "Procurement"]))
    assert "stages에 같은 단계가 두 번 있다(Procurement)" in _errors(src)


def test_stages_must_not_be_empty(src: Path) -> None:
    _prepare(src, robot_flow(stages=[]))
    assert "stages" in _errors(src)


def test_two_flows_for_one_class(src: Path) -> None:
    _prepare(src, robot_flow(), robot_flow(id="robot_flow_again"))
    assert "Equipment의 process_flow 선언이 둘 이상이다(robot_flow, robot_flow_again)" in _errors(src)


def test_unknown_fields_are_rejected(src: Path) -> None:
    _prepare(src, robot_flow(order="strict"))
    assert "order" in _errors(src)


# ---------------------------------------------------------------- 컴파일 오류: 계열 분류의 단계 특성


def test_a_class_stage_outside_the_stage_list(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow(stages=[s for s in STAGES if s != "FinalAssembly"]))
    assert "RobotArm의 process_stage 'FinalAssembly'이(가) 이 흐름의 stages에 없다" in _errors(src)


def test_an_inherited_stage_outside_the_list_is_reported_once_per_declaration(src: Path) -> None:
    """부모의 선언을 물려받은 하위 분류마다 같은 오류를 내지 않는다."""
    _prepare(src, _trait("equipment_stage", "Equipment", "Packaging"), robot_flow(stages=["Procurement"]))
    errors = _errors(src).splitlines()
    assert len([e for e in errors if "stages에 없다" in e]) == 1


def test_classes_outside_the_family_may_use_other_stages(src: Path) -> None:
    """계열 밖 분류(조립품)의 단계는 이 흐름의 stages에 없어도 오류가 아니다(순서를 비교할 수 없어 건너뛴다)."""
    _prepare(src, *stage_traits(), robot_flow(stages=["FinalAssembly", "Inspection"]))
    compile_dir(src)


# ---------------------------------------------------------------- 컴파일 오류: 구조-단계 일관성


def test_a_parent_before_its_child_is_a_contradiction(src: Path) -> None:
    """로봇 팔(최종 조립)이 포함하는 조립품이 더 늦은 단계(포장)면 모순이다."""
    _prepare(src, *stage_traits(), robot_flow())
    change_rule(src, "assembly_stage", values=["Packaging"])
    errors = _errors(src)
    assert CONSISTENCY in errors
    assert "RobotArm(FinalAssembly)가 포함하는 JointModule(Packaging)가 더 늦은 단계다(composed_of robot_arm_composition)" in errors
    assert len([e for e in errors.splitlines() if CONSISTENCY in e]) == 1  # 조립품의 두 하위 분류가 같은 선언이라 한 번만


def test_the_contradiction_is_found_through_a_subclass_declaration(src: Path) -> None:
    _prepare(src, *stage_traits(), _trait("tool_stage", "ToolIOModule", "Inspection"), robot_flow())
    errors = _errors(src)
    assert "RobotArm(FinalAssembly)가 포함하는 ToolIOModule(Inspection)" in errors
    assert "JointModule" not in errors  # 관절 모듈은 조립품의 선언(모듈 조립)이라 모순이 없다


def test_the_same_stage_is_allowed(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow())
    change_rule(src, "assembly_stage", values=["FinalAssembly"])
    compile_dir(src)


def test_a_parent_spanning_stages_is_compared_by_its_last_and_the_child_by_its_first(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow())
    change_rule(src, "robot_arm_stage", values=["Fabrication", "FinalAssembly"])
    change_rule(src, "assembly_stage", values=["Fabrication", "Packaging"])  # 자식의 가장 앞 단계(가공)는 부모 마지막 이전
    compile_dir(src)
    change_rule(src, "robot_arm_stage", values=["Fabrication"])  # 부모의 모든 단계가 자식의 모든 단계보다 앞선다
    change_rule(src, "assembly_stage", values=["SubAssembly", "Packaging"])
    assert CONSISTENCY in _errors(src)


def test_a_missing_stage_on_either_side_is_not_compared(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow())
    _drop(src, "assembly_stage")
    compile_dir(src)  # 자식 쪽 단계가 없다
    _drop(src, "robot_arm_stage")
    add_rules(src, _trait("assembly_stage", "Assembly", "Packaging"))
    compile_dir(src)  # 부모 쪽 단계가 없다


def test_a_child_whose_stage_is_not_in_the_list_is_skipped(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow(stages=[s for s in STAGES if s != "Procurement"]))
    compile_dir(src)  # 체결 부품(구매)은 이 흐름의 단계가 아니라 순서를 비교하지 않는다


def test_the_check_applies_to_the_nearest_flow_only(src: Path) -> None:
    """로봇 팔이 자기 흐름을 가지면 장비 흐름은 로봇 팔을 보지 않는다. 로봇 팔 흐름의 순서로 판단한다."""
    _prepare(src, *stage_traits(), robot_flow(),
             robot_flow(id="arm_flow", applies_to="RobotArm", stages=["SubAssembly", "FinalAssembly"]))
    compile_dir(src)
    change_rule(src, "arm_flow", stages=["FinalAssembly", "SubAssembly"])  # 순서를 뒤집으면 팔이 모듈보다 앞선다
    assert CONSISTENCY in _errors(src)


# ---------------------------------------------------------------- 분류별 흐름·단계 찾기


def test_flow_of_follows_the_hierarchy_and_the_nearest_wins(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow(),
             robot_flow(id="arm_flow", applies_to="RobotArm", stages=["SubAssembly", "FinalAssembly"]))
    snapshot = compile_dir(src)
    assert process_flow.flow_of(snapshot, "Equipment").id == "robot_flow"  # type: ignore[union-attr]
    assert process_flow.flow_of(snapshot, "RobotArm").id == "arm_flow"  # type: ignore[union-attr]
    assert process_flow.flow_of(snapshot, "JointModule") is None
    assert process_flow.flow_of(snapshot, "NoSuchClass") is None


def test_stages_of_are_inherited_from_class_traits(robot: CompiledOntology) -> None:
    assert process_flow.stages_of(robot, "HexBolt") == ("Procurement",)
    assert process_flow.stages_of(robot, "JointModule") == ("SubAssembly",)
    assert process_flow.stages_of(robot, "Equipment") == ()


# ---------------------------------------------------------------- 제작 경로 계산


def _steps(route: process_flow.Route | None) -> list[tuple[str, tuple[str, ...]]]:
    assert route is not None
    return [(s.stage, s.classes) for s in route.steps]


def test_the_route_is_derived_from_the_containment_graph(robot: CompiledOntology) -> None:
    """규격품 구매 -> 모듈 조립 -> 최종 조립. 같은 단계 안에서는 자식을 가진 쪽(관절 모듈)이 뒤다."""
    route = process_flow.derive_route(robot, "RobotArm")
    assert route is not None and route.flow_id == "robot_flow" and route.unplaced == ()
    assert _steps(route) == [("Procurement", ("Fastener",)), ("SubAssembly", ("ToolIOModule", "JointModule")),
                             ("FinalAssembly", ("RobotArm",))]


def test_a_child_in_the_same_stage_comes_before_its_parent(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow())
    change_rule(src, "fastener_stage", values=["SubAssembly"])
    route = process_flow.derive_route(compile_dir(src), "RobotArm")
    assert _steps(route) == [("SubAssembly", ("Fastener", "ToolIOModule", "JointModule")), ("FinalAssembly", ("RobotArm",))]


def test_a_class_in_two_stages_is_in_both_steps_in_the_flow_order(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow())
    change_rule(src, "fastener_stage", values=["Finishing", "Procurement"])  # 선언 순서가 아니라 흐름의 순서를 따른다
    route = process_flow.derive_route(compile_dir(src), "RobotArm")
    assert [s for s, _ in _steps(route)] == ["Procurement", "Finishing", "SubAssembly", "FinalAssembly"]
    assert dict(_steps(route))["Procurement"] == dict(_steps(route))["Finishing"] == ("Fastener",)


def test_classes_without_a_stage_are_listed_as_unplaced(src: Path) -> None:
    _prepare(src, *stage_traits(), robot_flow())
    _drop(src, "assembly_stage")
    route = process_flow.derive_route(compile_dir(src), "RobotArm")
    assert route is not None and route.unplaced == ("JointModule", "ToolIOModule")
    assert _steps(route) == [("Procurement", ("Fastener",)), ("FinalAssembly", ("RobotArm",))]


def test_a_class_without_a_flow_has_no_route(robot: CompiledOntology) -> None:
    assert process_flow.derive_route(robot, "JointModule") is None  # 조립품은 장비 계열이 아니다
    assert process_flow.derive_route(robot, "HexBolt") is None
    assert process_flow.derive_route(robot, "NoSuchClass") is None


def test_a_class_without_composition_is_a_route_of_itself(robot: CompiledOntology) -> None:
    route = process_flow.derive_route(robot, "Equipment")
    assert route is not None and route.steps == () and route.unplaced == ("Equipment",)


def test_the_route_ends_even_if_a_snapshot_has_a_containment_cycle(robot: CompiledOntology) -> None:
    """컴파일이 순환을 막지만 스냅샷이 임의여도 끝난다."""
    loop = CompiledRule(type="composed_of", applies_to="ToolIOModule", severity="warning", message="m",
                        spec={"parts": [{"class": "RobotArm", "qty": {"min": 1}}]})
    cyclic = robot.model_copy(update={"rules": {**robot.rules, "loop_rule": loop}})
    route = process_flow.derive_route(cyclic, "RobotArm")
    assert route is not None and route.steps[-1].stage == "FinalAssembly"
