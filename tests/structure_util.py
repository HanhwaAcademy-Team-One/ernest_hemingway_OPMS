"""composed_of·process_flow 시험이 쓰는 도구. 기준 픽스처 복사본에 시험용 분류·속성·개념·규칙을 더한다.

분류·단계 이름과 수량은 전부 시험용 가정이다(실제 제조 기준이 아니다). 실제 ontology/는 쓰지 않는다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from registry.ontology.compiled import CompiledOntology
from tests.ontology_util import compile_dir, edit_yaml

STAGES = ["Procurement", "Fabrication", "Finishing", "SubAssembly", "FinalAssembly", "Inspection", "Packaging"]
RULE_BASE: dict[str, Any] = {"severity": "warning", "message": "m"}


def add_structure(src: Path, *, stage_concepts: bool = True) -> None:
    """Equipment ⊃ RobotArm, Assembly ⊃ JointModule·ToolIOModule 분류와 jointsCovered·degreesOfFreedom(decimal)·modelCode(string)
    속성을 더한다. stage_concepts이면 개념 체계 process_stage(STAGES)도 더한다."""
    def props(d: dict[str, Any]) -> None:
        d["properties"]["modelCode"] = {"label": {"ko": "모델 코드"}, "datatype": "string"}
        d["properties"]["jointsCovered"] = {"label": {"ko": "담당 관절 수"}, "datatype": "decimal"}
        d["properties"]["degreesOfFreedom"] = {"label": {"ko": "자유도"}, "datatype": "decimal"}

    def classes(d: dict[str, Any]) -> None:
        def root(parent: str, ko: str, prop: str) -> dict[str, Any]:
            return {"parent": parent, "label": {"ko": ko}, "definition": f"{ko}(시험용)",
                    "key_properties": [{"prop": "modelCode", "blocking": True}, {"prop": prop}]}

        def leaf(parent: str, ko: str) -> dict[str, Any]:
            return {"parent": parent, "label": {"ko": ko}, "definition": f"{ko}(시험용)"}

        d["classes"]["Equipment"] = root("MechanicalPart", "장비", "degreesOfFreedom")
        d["classes"]["RobotArm"] = leaf("Equipment", "로봇 팔")
        d["classes"]["Assembly"] = root("MechanicalPart", "조립품", "jointsCovered")
        d["classes"]["JointModule"] = {**leaf("Assembly", "관절 모듈"), "distinguishing_properties": ["jointsCovered"]}
        d["classes"]["ToolIOModule"] = leaf("Assembly", "툴 I/O 모듈")

    def constraints(d: dict[str, Any]) -> None:
        d["constraints"]["Equipment"] = {"modelCode": {"required": True}, "degreesOfFreedom": {"required": False}}
        d["constraints"]["Assembly"] = {"modelCode": {"required": True}, "jointsCovered": {"required": False}}

    edit_yaml(src / "properties.yaml", props)
    edit_yaml(src / "classes.yaml", classes)
    edit_yaml(src / "constraints.yaml", constraints)
    if stage_concepts:
        with (src / "vocab" / "concepts.csv").open("a", encoding="utf-8", newline="") as f:
            f.write("".join(f"process_stage,{code},{code},,true,false\n" for code in STAGES))


def add_rules(src: Path, *rules: dict[str, Any]) -> None:
    edit_yaml(src / "rules.yaml", lambda d: d["rules"].extend({**RULE_BASE, **r} for r in rules))


def change_rule(src: Path, rule_id: str, **change: Any) -> None:
    def edit(d: dict[str, Any]) -> None:
        next(r for r in d["rules"] if r["id"] == rule_id).update(change)

    edit_yaml(src / "rules.yaml", edit)


def robot_composition() -> list[dict[str, Any]]:
    """시험용 구성 규칙 둘: 로봇 팔(관절 수의 합 = 자유도, 툴 I/O 모듈 1개)과 관절 모듈(체결 부품 1개 이상)."""
    return [
        {"id": "robot_arm_composition", "type": "composed_of", "applies_to": "RobotArm",
         "parts": [{"class": "JointModule", "balance": {"sum": "jointsCovered", "equals": "degreesOfFreedom"}},
                   {"class": "ToolIOModule", "qty": {"min": 1, "max": 1}}]},
        {"id": "joint_module_composition", "type": "composed_of", "applies_to": "JointModule",
         "parts": [{"class": "Fastener", "qty": {"min": 1}}]},
    ]


def stage_traits() -> list[dict[str, Any]]:
    """분류의 process_stage 특성(class_trait): 체결 부품 구매, 조립품 모듈 조립, 로봇 팔 최종 조립."""
    def trait(rule_id: str, cls: str, *values: str) -> dict[str, Any]:
        return {"id": rule_id, "type": "class_trait", "applies_to": cls, "trait": "process_stage", "values": list(values)}

    return [trait("fastener_stage", "Fastener", "Procurement"), trait("assembly_stage", "Assembly", "SubAssembly"),
            trait("robot_arm_stage", "RobotArm", "FinalAssembly")]


def robot_flow(**change: Any) -> dict[str, Any]:
    return {"id": "robot_flow", "type": "process_flow", "applies_to": "Equipment", "stages": list(STAGES), **change}


def compiled_robot(src: Path, *, flow: bool = False) -> CompiledOntology:
    """구조를 더하고(구성 규칙, flow이면 단계 특성·흐름도) 컴파일한다."""
    add_structure(src, stage_concepts=flow)  # 단계 체계는 쓰는 규칙이 있을 때만 더한다(안 쓰면 lint W1)
    add_rules(src, *robot_composition())
    if flow:
        add_rules(src, *stage_traits(), robot_flow())
    return compile_dir(src)
