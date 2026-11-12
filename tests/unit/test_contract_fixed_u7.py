"""계약 7(머리 모양 CR U7): 읽기 전용 응답 셋에 선택 필드 fixed가 서버 값 그대로 실린다.

- ProposedConstraintView(제안 제약)·SchemaEffectivePropertyView(스키마 열람)·GraphEffectiveProperty(제안 그래프)
- 고정 값이 없는 스냅샷·옛 제안 행은 None이고, 옛(계약 6) 모양의 응답 dict도 새 모델이 그대로 읽는다(필드가 선택이라 하위 호환)
- 규칙은 tests/fixtures/ontology_head(HexBolt = Hex 등)다. 화면은 이 값을 그리기만 한다
"""

from __future__ import annotations

from typing import Any

import pytest

from registry import contracts as c
from registry.api.ontology_views import schema_view
from registry.api.views import _constraint
from registry.config import Settings
from registry.contract_examples import nut_proposal, ontology_schema_small
from registry.proposals.graph import build_graph
from registry.ontology.diff import codes_of
from tests.ontology_util import BASE, head_snapshot, legacy_snapshot
from tests.unit.test_proposal_fixed import build as build_draft_from, head_constraint, new_leaf, output
from tests.unit.test_proposal_graph import record

HEAD = head_snapshot()


def _fixed_of(view: c.OntologySchemaView, code: str) -> dict[str, str | None]:
    cls = next(k for k in view.classes if k.code == code)
    return {p.prop_key: p.fixed for p in cls.properties}


def test_schema_view_carries_fixed_from_the_snapshot() -> None:
    view = schema_view(HEAD)
    hex_bolt = _fixed_of(view, "HexBolt")
    assert hex_bolt["headType"] == "Hex"
    assert {k: v for k, v in hex_bolt.items() if k != "headType"} == {k: None for k in hex_bolt if k != "headType"}
    assert _fixed_of(view, "SocketHeadBolt")["headType"] == "Socket"
    assert _fixed_of(view, "Bolt")["headType"] is None  # 고정하지 않은 클래스(부모)는 None
    c.OntologySchemaView.model_validate(view.model_dump())  # 왕복


def test_schema_view_without_fixed_values_is_all_none() -> None:
    view = schema_view(legacy_snapshot())  # 고정 값이 없던 0.19.0 스냅샷
    assert all(p.fixed is None for k in view.classes for p in k.properties)


def test_schema_view_carries_only_the_fixed_values_of_the_real_ontology() -> None:
    """0.20.0: 소켓·버튼·접시 머리 볼트만 머리 모양을 고정한다. 나머지 클래스의 속성은 모두 None이다."""
    got = {(k.code, p.prop_key): p.fixed for k in schema_view(BASE).classes for p in k.properties if p.fixed is not None}
    assert got == {("SocketHeadBolt", "headType"): "Socket", ("ButtonHeadBolt", "headType"): "Button",
                   ("CountersunkHeadBolt", "headType"): "Countersunk"}


def test_proposed_constraint_view_carries_fixed_and_defaults_to_none() -> None:
    row = {"class_code": "CarriageBolt", "prop": "headType", "required": False, "suggested_required": False,
           "reused": True, "fixed": "Carriage"}
    assert _constraint(row).fixed == "Carriage"
    old = {k: v for k, v in row.items() if k != "fixed"}  # 옛 제안 행(fixed 없음)
    assert _constraint(old).fixed is None


def test_graph_effective_rows_carry_fixed(settings: Settings) -> None:
    out = output(constraints=[head_constraint("CarriageBolt", "Carriage")])
    draft = build_draft_from(out, settings).draft
    rec = record(draft.model_dump(mode="json"), HEAD, settings)
    graph = build_graph(rec, HEAD, settings=settings, history=codes_of(HEAD))
    node = next(n for n in graph.nodes if n.id == "Class:CarriageBolt")
    rows = {r.prop: r.fixed for r in node.effective or []}
    assert rows["headType"] == "Carriage"
    assert all(v is None for k, v in rows.items() if k != "headType")


def test_graph_effective_rows_without_fixed_are_none(settings: Settings) -> None:
    out = output(classes=[new_leaf()], constraints=[head_constraint(fixed=None)])
    draft = build_draft_from(out, settings).draft
    graph = build_graph(record(draft.model_dump(mode="json"), HEAD, settings), HEAD, settings=settings, history=codes_of(HEAD))
    node = next(n for n in graph.nodes if n.id == "Class:CarriageBolt")
    assert [r.fixed for r in node.effective or [] if r.prop == "headType"] == [None]


@pytest.mark.parametrize(("model", "payload"), [
    (c.ProposedConstraintView, {"class_code": "A", "prop": "p", "required": True, "suggested_required": True, "reused": True}),
    (c.SchemaEffectivePropertyView, {"prop_key": "p", "required": True, "min": None, "max": None, "severity": {}}),
    (c.GraphEffectiveProperty, {"prop": "p", "label": "p", "required": True, "min": None, "max": None, "declared_at": "A",
                                "key": False, "blocking": False, "distinguishing": False, "status": "new"}),
])
def test_contract_6_shaped_response_validates_against_contract_7(model: Any, payload: dict[str, Any]) -> None:
    """직전 계약(6)의 응답 모양(fixed 없음)을 새 모델이 그대로 읽는다. 응답 스키마에서는 기본값 있는 필드도 필수로 내보낸다."""
    assert model.model_validate(payload).fixed is None
    assert "fixed" in model.model_json_schema(mode="serialization")["required"]


def test_examples_show_a_fixed_value_where_it_makes_sense() -> None:
    proposal = nut_proposal()
    assert [r["fixed"] for r in proposal["constraints"]] == [None, None, None, "Hex"]
    c.OntologyProposalView.model_validate(proposal)
    small = ontology_schema_small()
    assert all(p["fixed"] is None for k in small["classes"] for p in k["properties"])
    c.OntologySchemaView.model_validate(small)
