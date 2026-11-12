"""챗봇의 읽기 전용 스키마 사실에 클래스가 고정한 개념(fixed, CR-NEXT)이 서버 값 그대로 보인다.

데이터는 tests/fixtures/ontology_head(HexBolt = Hex)를 컴파일한 스키마 뷰다. 고정이 없는 기준 스냅샷은 사실·간선이 그대로다
(기존 챗봇 시험이 본다).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from registry.api.ontology_views import schema_view
from registry.chat.skills.ontology_graph import HAS_PROPERTY, Node, build_graph, neighbors
from registry.chat.skills.ontology_relations import attr_text
from registry.chat.skills.ontology_rules import OntologyRulesSkill
from registry.chat.skills.registry import SkillRegistry
from registry.contracts import OntologySchemaView
from tests.chat_fakes import check_result, demo_source, run_skill, skill_ctx
from tests.ontology_util import head_snapshot

registry = SkillRegistry()
registry.register(OntologyRulesSkill())


@lru_cache(maxsize=1)
def head_view() -> OntologySchemaView:
    return schema_view(head_snapshot())


def run(args: dict[str, Any]) -> Any:
    view = head_view()
    result = run_skill(registry, "ontology_rules", args, skill_ctx(demo_source(schemas={view.version: view}, versions=[])))
    check_result(result)
    return result


def test_property_facts_include_the_fixed_concept_as_name_and_code() -> None:
    result = run({"class_code": "HexBolt", "property": "headType"})
    facts = {f.label: f.value.value for f in result.facts}
    concept = next(c for c in head_view().concepts if c.code == "Hex")
    assert facts["고정 값"] == f"{concept.pref_label} (Hex)"


def test_property_without_a_fixed_value_has_no_such_fact() -> None:
    result = run({"class_code": "HexBolt", "property": "length"})
    assert "고정 값" not in {f.label for f in result.facts}


def test_has_property_edge_carries_fixed_and_reads_as_text() -> None:
    graph = build_graph(head_view())
    edge = next(s.edge for s in neighbors(graph, Node("class", "HexBolt"), [HAS_PROPERTY], "out") if s.to.code == "headType")
    assert dict(edge.attrs)["fixed"] == "Hex"
    assert "고정 값 Hex" in attr_text(edge.attrs)
