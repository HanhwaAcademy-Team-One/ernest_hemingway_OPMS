"""제안 관계 그래프 빌더(CR-010 G1~G12, 4.3절 proposals/graph.py). tests/fixtures/ontology와 너트 제안으로 본다.

너트: MechanicalPart·Fastener(ancestor), Bolt(sibling), Nut(new, family_root), HexNut(new, target, leaf), threadSize existing +
key·blocking·reused, nutHeight new. 형제 리프 변경 → changed(compare와 같음). 표기 충돌 → collision·collides_with(컴파일 실패라
덮어 그리기). 이미 있는 nutHeight(두 버전) → existing + already_present + not_additive, check_ok 거짓. 검사 출처 check_basis·
check_base. edited 우선. 상한을 넘어도 A는 남고 B부터 more로(고아 노드·slot 구멍 없음). 입력 순서를 섞어도 같은 JSON.
"""

from __future__ import annotations

import json
import random
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from registry.api.ontology_views import change_view as api_change_view
from registry.config import Settings
from registry.contracts import GraphNodeView
from registry.ontology.compare import compare
from registry.ontology.compile import compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of
from registry.ontology.spec import ClassSpec, ConstraintSpec, KeyPropertySpec, Label
from registry.proposals.check import apply_draft, check_proposal, check_with_virtual, source_of
from registry.proposals.digest import content_digest
from registry.proposals.draft import ProposalDraft, new_codes
from registry.proposals.graph import build_graph, change_view
from registry.proposals import graph_types
from registry.proposals.graph_types import BuiltGraph, ProposalNotReady
from registry.proposals.records import ProposalRecord
from tests.proposal_util import BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)
from tests.proposal_util import compiled, nut_draft

QUOTE = {"block_id": "b3", "quote": "품명=육각너트"}


@pytest.fixture
def base(settings: Settings) -> CompiledOntology:
    return compiled(FIXTURE_DIR, settings)


@pytest.fixture
def nut(settings: Settings, base: CompiledOntology) -> dict[str, Any]:
    return nut_draft(settings, base).model_dump(mode="json")


def record(body: dict[str, Any], current: CompiledOntology, settings: Settings, *, edited: dict[str, Any] | None = None,
           check: dict[str, Any] | None = None, **changes: Any) -> ProposalRecord:
    """생성 때처럼 base_version = current.version, check_result = 그때의 검사(주지 않으면 계산)."""
    draft = ProposalDraft.model_validate(body)
    if check is None:
        check = check_proposal(draft, src=source_of(current), current=current, history=codes_of(current),
                               settings=settings).model_dump(mode="json")
    rec = ProposalRecord(
        proposal_id="01JD3A9Z8K7M6N5P4Q3R2S1T0V", proposal_key="k", review_id="R1", doc_id="D1", review_round=1,
        base_version=current.version, prompt_version="1", status="draft", requested_by="kim",
        requested_at="2026-11-02T00:00:00+00:00", request_count=1, last_requested_by="kim",
        last_requested_at="2026-11-02T00:00:00+00:00", draft=body, edited=edited, check_result=check,
        llm_output=None, new_codes=new_codes(draft, current), target_class=draft.target_class, error_code=None,
        error=None, decided_by=None, decided_at=None, decision_reason=None, target_version=None, applied_version=None,
        superseded_by=None, trace_id=None, updated_at="2026-11-02T00:00:00+00:00")
    return replace(rec, **changes)


def build(rec: ProposalRecord, current: CompiledOntology, settings: Settings,
          history: CodeHistory | None = None) -> BuiltGraph:
    return build_graph(rec, current, settings=settings, history=history if history is not None else codes_of(current))


def nodes(g: BuiltGraph) -> dict[str, GraphNodeView]:
    return {n.id: n for n in g.nodes}


def edge_ids(g: BuiltGraph) -> set[str]:
    return {e.id for e in g.edges}


def new_class(code: str, parent: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "parent": parent, "label_ko": code, "label_en": None, "definition": f"{code} 정의", "terms": [],
            "key_properties": [], "distinguishing": [], "quote": QUOTE, **extra}


def assert_well_formed(g: BuiltGraph) -> None:
    """간선 끝이 모두 노드, 클래스 차선에 고아 없음(루트만 layer 0), 리프 slot 연속 정수, 같은 layer slot 엄격 증가, 차선 정렬."""
    by_id = nodes(g)
    assert len(by_id) == len(g.nodes)
    assert all(e.source in by_id and e.target in by_id for e in g.edges)
    assert [e.id for e in g.edges] == sorted(e.id for e in g.edges)
    lanes = ["class", "property", "concept", "term"]
    assert [(lanes.index(n.lane), n.order) for n in g.nodes] == sorted((lanes.index(n.lane), n.order) for n in g.nodes)
    for lane in lanes:
        orders = [n.order for n in g.nodes if n.lane == lane]
        assert orders == list(range(len(orders)))
    classes = [n for n in g.nodes if n.lane == "class"]
    parent_of = {e.source: e.target for e in g.edges if e.kind == "subclass_of"}
    has_child = set(parent_of.values())
    for n in classes:
        assert n.layer is not None and n.slot is not None
        if n.kind == "class" and n.id not in parent_of:
            assert n.layer == 0, f"고아 노드 {n.id}"
        if n.id in parent_of:
            assert by_id[parent_of[n.id]].layer == n.layer - 1
    leaves = sorted(n.slot for n in classes if n.id not in has_child and n.slot is not None)
    assert leaves == [float(i) for i in range(len(leaves))]
    for layer in {n.layer for n in classes}:
        slots = [n.slot for n in sorted(classes, key=lambda n: n.order) if n.layer == layer]
        assert slots == sorted(slots) and len(set(slots)) == len(slots)


# ---------------------------------------------------------------- 너트


def test_nut_proposal_nodes_and_flags(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    g = build(record(nut, base, settings), base, settings)
    by_id = nodes(g)
    expected = {
        "Class:MechanicalPart": ("existing", ["ancestor"], 0, 0.5),
        "Class:Fastener": ("existing", ["ancestor"], 1, 0.5),
        "Class:Bolt": ("existing", ["family_root", "sibling"], 2, 0.0),
        "Class:Nut": ("new", ["family_root", "ancestor"], 2, 1.0),
        "Class:HexNut": ("new", ["target", "leaf"], 3, 1.0),
    }
    assert {i: (n.status, n.flags, n.layer, n.slot) for i, n in by_id.items() if n.lane == "class"} == expected
    assert [n.id for n in g.nodes if n.lane == "class"] == list(expected)  # 깊이 우선 전위
    thread, height = by_id["Property:threadSize"], by_id["Property:nutHeight"]
    assert (thread.status, thread.flags) == ("existing", ["key", "blocking", "required", "reused"])
    assert (height.status, height.datatype, height.canonical_unit) == ("new", "decimal", "mm")
    assert height.quote is not None and "reused" not in height.flags
    assert [n.id for n in g.nodes if n.lane == "property"] == [
        "Property:threadSize", "Property:nutHeight", "Property:material", "Property:surfaceTreatment"]  # 핵심 속성 순서
    hex_nut = by_id["Class:HexNut"]
    assert hex_nut.quote is not None and hex_nut.definition and not hex_nut.effective_partial
    assert [(r.prop, r.declared_at, r.key, r.blocking, r.required, r.status) for r in hex_nut.effective or []] == [
        ("threadSize", "Nut", True, True, True, "existing"), ("nutHeight", "Nut", True, False, False, "new"),
        ("material", "Nut", True, False, False, "existing"),
        ("surfaceTreatment", "Nut", True, False, False, "existing")]
    assert by_id["Class:Bolt"].effective is None and by_id["Class:Bolt"].quote is None
    term = by_id["Term:6각너트"]
    assert (term.status, term.label, term.flags) == ("new", "6각너트", [])
    assert g.basis.model_dump() == {"base_version": base.version, "basis_version": base.version, "stale": False,
                                    "virtual_compiled": True, "check_ok": True, "required_bump": "minor"}
    assert not g.truncated
    assert_well_formed(g)


def test_nut_proposal_edges(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    g = build(record(nut, base, settings), base, settings)
    edges = {e.id: (e.status, e.required, e.blocking) for e in g.edges}
    assert edges["subclass_of:Class:Nut->Class:Fastener"] == ("new", None, None)
    assert edges["subclass_of:Class:Bolt->Class:Fastener"] == ("existing", None, None)
    assert edges["declares:Class:Nut->Property:threadSize"] == ("new", True, None)
    assert edges["declares:Class:Nut->Property:material"] == ("new", False, None)
    assert edges["key_property:Class:Nut->Property:threadSize"] == ("new", None, True)
    assert edges["uses_scheme:Property:material->Scheme:material"] == ("existing", None, None)
    assert edges["labels:Term:6각너트->Class:HexNut"] == ("new", None, None)
    assert "in_scheme:Concept:SUS304->Scheme:material" in edges
    assert not any(i.startswith("declares:Class:Bolt") for i in edges)  # 형제의 제약은 그리지 않는다


def test_changes_are_the_cr007_comparison(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    rec = record(nut, base, settings)
    g = build(rec, base, settings)
    _check, virtual = check_with_virtual(ProposalDraft.model_validate(nut), src=source_of(base), current=base,
                                         history=codes_of(base), settings=settings)
    assert virtual is not None
    result = compare(base, virtual, max_changes=settings.ontology_versions.max_diff_changes)
    assert list(g.changes) == [api_change_view(c) for c in result.changes]
    assert (g.total_changes, g.changes_truncated) == (result.total_changes, result.truncated)
    assert [change_view(c) for c in result.changes] == [api_change_view(c) for c in result.changes]
    small = settings.model_copy(update={"ontology_versions": settings.ontology_versions.model_copy(
        update={"max_diff_changes": 2})})
    cut = build(rec, base, small)
    assert len(cut.changes) == 2 and cut.changes_truncated and cut.total_changes == result.total_changes


def test_content_digest_is_the_record_digest(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    rec = record(nut, base, settings)
    assert build(rec, base, settings).content_digest == content_digest(rec)


def test_no_body_is_not_ready(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    rec = replace(record(nut, base, settings), draft=None, status="running")
    with pytest.raises(ProposalNotReady):
        build(rec, base, settings)


def test_non_canonical_stored_body_is_a_domain_error(nut: dict[str, Any], base: CompiledOntology,
                                                     settings: Settings) -> None:
    """B3-FIX-A R1: 저장된 본문을 정규형으로 읽지 못하면 pydantic ValidationError가 아니라 ProposalBodyInvalid(오류 수)다.
    API는 이 예외만 409 PROPOSAL_BODY_INVALID로 바꾸고, 그 밖의 ValidationError(계약 모델 조립 결함)는 500으로 둔다."""
    rec = replace(record(nut, base, settings), draft={"classes": "x"})
    with pytest.raises(graph_types.ProposalBodyInvalid) as caught:
        build(rec, base, settings)
    assert caught.value.proposal_id == rec.proposal_id and caught.value.errors >= 1
    assert not isinstance(caught.value, ValidationError)


# ---------------------------------------------------------------- changed·충돌·이미 있음·이력


def socket_bolt() -> dict[str, Any]:
    return {
        "target_class": "SocketBolt", "reason": "육각 구멍 볼트다.",
        "classes": [new_class("SocketBolt", "Bolt", distinguishing=["socketSize"])],
        "properties": [{"key": "socketSize", "label_ko": "육각 구멍 크기", "label_en": None, "datatype": "string",
                        "canonical_unit": None, "scheme": None, "quote": QUOTE}],
        "constraints": [{"class_code": "SocketBolt", "prop": "socketSize", "required": True,
                         "suggested_required": True, "reused": False}],
        "concepts": [],
    }


def test_sibling_leaves_whose_markers_change_are_changed(base: CompiledOntology, settings: Settings) -> None:
    g = build(record(socket_bolt(), base, settings), base, settings)
    by_id = nodes(g)
    assert g.basis.check_ok and g.basis.virtual_compiled
    for sibling in ("Class:HexBolt", "Class:HexFlangeBolt"):
        assert by_id[sibling].status == "changed" and "sibling" in by_id[sibling].flags
    changed_in_compare = {(c.section, c.code) for c in g.changes if c.kind == "changed"}
    assert {("class", n.code) for n in g.nodes if n.status == "changed"} == changed_in_compare
    socket = by_id["Class:SocketBolt"]
    assert socket.flags == ["target", "leaf"] and by_id["Class:Bolt"].flags == ["family_root", "ancestor"]
    # 목표 클래스의 형제 표지(flangeDiameter)가 보이고, 그 형제의 구분 간선도 보인다
    assert "sibling_marker" in by_id["Property:flangeDiameter"].flags
    assert "distinguished_by:Class:HexFlangeBolt->Property:flangeDiameter" in edge_ids(g)
    assert {e.id: e.status for e in g.edges}["distinguished_by:Class:SocketBolt->Property:socketSize"] == "new"
    assert_well_formed(g)


def test_virtual_compile_failure_reason_reaches_the_findings(base: CompiledOntology, settings: Settings) -> None:
    """구분 속성 없는 형제 새 리프: 가상 컴파일 실패의 구체적 이유(L5)가 노드의 검사 결과로 오고 사람이 할 일 문구가 붙는다.
    웹은 계약을 늘리지 않고 이 findings를 배너에 모아 보인다."""
    body = socket_bolt()
    body["classes"][0]["distinguishing"] = []
    body["constraints"] = []
    g = build(record(body, base, settings), base, settings)
    assert not g.basis.virtual_compiled and not g.basis.check_ok
    reasons = [f for n in g.nodes for f in n.findings if f.code == "lint:L5"] + [f for f in g.findings if f.code == "lint:L5"]
    assert [(f.source, f.severity, f.target) for f in reasons] == [("check_basis", "error", "Class:SocketBolt")]
    assert "HexBolt" in reasons[0].message and "구분 속성을 추가해 제안을 다시 만드세요" in reasons[0].message


def test_term_collision_draws_the_partner_and_overlays(nut: dict[str, Any], base: CompiledOntology,
                                                       settings: Settings) -> None:
    nut["classes"][1]["terms"] = ["6각너트", "6각볼트"]  # HexBolt의 표기와 같다(L4 → 컴파일 실패)
    g = build(record(nut, base, settings), base, settings)
    by_id = nodes(g)
    term = by_id["Term:6각볼트"]
    assert term.status == "new" and term.flags == ["collision"]
    partner = by_id["Class:HexBolt"]
    assert partner.status == "existing" and "collision" in partner.flags
    assert "collides_with:Term:6각볼트->Class:HexBolt" in edge_ids(g)
    assert "subclass_of:Class:HexBolt->Class:Bolt" in edge_ids(g)  # 상대도 경로와 함께(고아 없음)
    assert [(f.source, f.code) for f in term.findings] == [("check_basis", "lint:L4")]
    # 덮어 그리기 모드(G10): 변경 목록 없음, 새 클래스 유효 속성은 부분
    assert not g.basis.virtual_compiled and not g.basis.check_ok and g.basis.required_bump is None
    assert (g.changes, g.total_changes, g.changes_truncated) == ((), 0, False)
    hex_nut = by_id["Class:HexNut"]
    assert hex_nut.effective_partial and by_id["Class:Nut"].effective_partial
    assert [r.prop for r in hex_nut.effective or []] == ["threadSize", "nutHeight", "material", "surfaceTreatment"]
    assert hex_nut.status == "new" and hex_nut.flags == ["target", "leaf"]
    assert_well_formed(g)


def test_label_collision_is_drawn_as_a_term(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    nut["classes"][1]["label_en"] = "Hex bolt"  # 라벨이 HexBolt의 표기와 같다
    g = build(record(nut, base, settings), base, settings)
    by_id = nodes(g)
    assert by_id["Term:hexbolt"].label == "Hex bolt" and "collision" in by_id["Term:hexbolt"].flags
    assert "collides_with:Term:hexbolt->Class:HexBolt" in edge_ids(g)


def two_versions(base: CompiledOntology, nut: dict[str, Any], settings: Settings) -> CompiledOntology:
    """0.4.0: 너트 제안 뒤 nutHeight 속성만 먼저 생긴 현재 버전."""
    only_height = {**nut, "classes": [], "constraints": [], "target_class": None}
    src = apply_draft(source_of(base), ProposalDraft.model_validate(only_height))
    src = src.model_copy(update={"meta": src.meta.model_copy(update={"version": "0.4.0"})})
    return compile_source(src, issue_levels=settings.issue_levels)


def test_code_already_present_in_the_current_version(nut: dict[str, Any], base: CompiledOntology,
                                                     settings: Settings) -> None:
    rec = record(nut, base, settings)  # 0.3.0에서 만든 제안
    current = two_versions(base, nut, settings)
    g = build(rec, current, settings)
    height = nodes(g)["Property:nutHeight"]
    assert height.status == "existing" and "already_present" in height.flags
    assert [(f.source, f.severity, f.code) for f in height.findings] == [("check_basis", "error", "not_additive")]
    assert g.basis.stale and g.basis.basis_version == "0.4.0" and g.basis.base_version == base.version
    assert not g.basis.check_ok
    assert nodes(g)["Class:HexNut"].status == "new"
    assert_well_formed(g)


def test_retired_code_is_attached_to_its_node(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    history = codes_of(base) | CodeHistory(classes=frozenset({"HexNut"}))
    g = build(record(nut, base, settings), base, settings, history=history)
    assert [(f.code, f.target) for f in nodes(g)["Class:HexNut"].findings] == [("retired_code", "Class:HexNut")]
    assert not g.basis.check_ok


def test_findings_basis_and_stored_base(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    draft = ProposalDraft.model_validate(nut)
    basis_check = check_proposal(draft, src=source_of(base), current=base, history=codes_of(base),
                                 settings=settings).model_dump(mode="json")
    extra = [{"code": "no_evidence", "target": "Class:Washer", "message": "인용이 원문 블록에 없다"},
             {"code": "limit", "target": "Document", "message": "블록 2개가 빠졌다"}]
    stored = {**basis_check, "warnings": [*basis_check["warnings"], *extra]}
    g = build(record(nut, base, settings, check=stored), base, settings)
    basis_items = [(f.code, f.target, f.message) for n in g.nodes for f in n.findings if f.source == "check_basis"]
    basis_items += [(f.code, f.target, f.message) for f in g.findings if f.source == "check_basis"]
    assert sorted(basis_items, key=str) == sorted(
        [(i["code"], i["target"], i["message"]) for i in basis_check["errors"] + basis_check["warnings"]], key=str)
    assert [(f.source, f.severity, f.code, f.target) for f in g.findings if f.source == "check_base"] == [
        ("check_base", "warning", "no_evidence", "Class:Washer"), ("check_base", "warning", "limit", "Document")]
    nut_node = nodes(g)["Class:Nut"]
    assert [f.code for f in nut_node.findings] == ["tolerance_missing"]  # 저장된 같은 항목은 check_base로 겹치지 않는다


def test_edited_body_wins(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    edited = json.loads(json.dumps(nut))
    edited["classes"][1]["terms"] = ["육각 넛트"]
    g = build(record(nut, base, settings, edited=edited), base, settings)
    assert "Term:육각넛트" in nodes(g) and "Term:6각너트" not in nodes(g)


def test_new_concept_with_broader_chain(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    nut["concepts"] = [{"scheme": "material", "code": "SUS430", "pref_label": "SUS430", "broader": "Stainless",
                        "quote": QUOTE}]
    g = build(record(nut, base, settings), base, settings)
    by_id = nodes(g)
    assert by_id["Concept:SUS430"].status == "new" and by_id["Concept:SUS430"].quote is not None
    assert by_id["Concept:Stainless"].flags == []  # 선택 불가 상위(사슬이라 보인다)
    assert "broader:Concept:SUS430->Concept:Stainless" in edge_ids(g)
    material = [n.id for n in g.nodes if n.lane == "concept" and (n.scheme == "material" or n.id == "Scheme:material")]
    # 체계 → 깊이 1(코드순) → 깊이 2(new → existing, 코드순)
    assert material == ["Scheme:material", "Concept:SCM435", "Concept:Stainless", "Concept:SUS430", "Concept:SUS304",
                        "Concept:SUS316"]
    assert_well_formed(g)


# ---------------------------------------------------------------- 부모 순환(B3-FIX-A D1)


@pytest.mark.parametrize("pairs", [
    [("CycA", "CycB"), ("CycB", "CycA")],                    # 두 클래스 순환
    [("SelfP", "SelfP")],                                     # 자기 부모
    [("CycA", "CycC"), ("CycB", "CycA"), ("CycC", "CycB")],  # 세 클래스 순환
    [("CycA", "CycB"), ("CycB", "CycA"), ("Kid", "CycA")],   # 순환 아래 자식
], ids=["two", "self", "three", "child"])
def test_parent_cycle_is_drawn_in_overlay_mode(nut: dict[str, Any], base: CompiledOntology, settings: Settings,
                                               pairs: list[tuple[str, str]]) -> None:
    """LLM이 낸 순환 제안은 컴파일 오류로 invalid로 저장된다. 덮어 그리기 모드가 그 제안을 그려야 한다(500이 아니다).
    부모를 만들지 못한 클래스는 루트(부모 없음, layer 0)로 두고, 그 클래스 아래는 그 루트에서 이어진다."""
    body = dict(nut, classes=[new_class(c, p) for c, p in pairs], constraints=[], target_class=pairs[0][0])
    g = build(record(body, base, settings), base, settings)
    assert not g.basis.virtual_compiled and not g.basis.check_ok
    codes = {c for c, _p in pairs}
    classes = [n for n in nodes(g).values() if n.kind == "class" and n.code in codes]
    assert {n.code for n in classes} == codes and any(n.layer == 0 for n in classes)
    assert_well_formed(g)
    assert dump(g) == dump(build(record(body, base, settings), base, settings))  # 순환을 끊는 자리도 결정적이다


# ---------------------------------------------------------------- 접기(G5)


def limits(settings: Settings, **values: int) -> Settings:
    return settings.model_copy(update={"proposal_review": settings.proposal_review.model_copy(update=values)})


def context(n: GraphNodeView) -> bool:
    """등급 B가 될 수 있는 기존 문맥(4.3절 세 묶음): 기존 형제, 체계의 기존 선택 가능 개념, 물려받은 일반 속성."""
    if n.status != "existing" or set(n.flags) & {"target", "ancestor", "already_present", "collision"}:
        return False
    if n.kind == "property":
        return not set(n.flags) & {"key", "blocking", "distinguishing", "sibling_marker", "reused"}
    return "sibling" in n.flags or (n.kind == "concept" and "selectable" in n.flags)


def grade_a(g: BuiltGraph) -> set[str]:
    """그 밖은 모두 A다(25 v2 S3). 판단에 필요한 노드: 새·변경·이미 있음·목표·조상·충돌·핵심 속성·체계 …"""
    return {n.id for n in g.nodes if n.kind != "more" and not context(n)}


def many_siblings(base: CompiledOntology, settings: Settings, count: int) -> CompiledOntology:
    """Fastener 아래 기존 계열 루트 리프 count개(Pin00 …)를 더한 현재 버전."""
    src = source_of(base)
    keys = [KeyPropertySpec(prop="threadSize", blocking=True), KeyPropertySpec(prop="material")]
    classes = {f"Pin{i:02d}": ClassSpec(parent="Fastener", label=Label(ko=f"핀{i:02d}", en=None),
                                        definition="핀", key_properties=keys, distinguishing_properties=[])
               for i in range(count)}
    constraints = {code: {"threadSize": ConstraintSpec(required=True), "material": ConstraintSpec(required=False)}
                   for code in classes}
    src = src.model_copy(update={"classes": {**src.classes, **classes},
                                 "constraints": {**src.constraints, **constraints}})
    return compile_source(src, issue_levels=settings.issue_levels)


def test_siblings_beyond_the_cap_fold_into_more(nut: dict[str, Any], base: CompiledOntology,
                                                settings: Settings) -> None:
    current = many_siblings(base, settings, 5)
    g = build(record(nut, current, settings), current, limits(settings, max_siblings=2), )
    by_id = nodes(g)
    siblings = [n.id for n in g.nodes if "sibling" in n.flags]
    assert siblings == ["Class:Bolt", "Class:Pin00"]  # 코드순 앞 두 개
    more = by_id["More:Class:Fastener:class"]
    assert (more.kind, more.hidden_count, more.label, more.lane, more.layer) == ("more", 4, "외 4개", "class", 2)
    children = [n.id for n in sorted(g.nodes, key=lambda n: n.order) if n.layer == 2]
    assert children == ["Class:Bolt", "Class:Pin00", "Class:Nut", "More:Class:Fastener:class"]  # 기존 → 새 → more
    assert not any(e.source.startswith("More:") or e.target.startswith("More:") for e in g.edges)
    assert_well_formed(g)


def test_concepts_beyond_the_cap_fold_per_scheme(nut: dict[str, Any], base: CompiledOntology,
                                                 settings: Settings) -> None:
    g = build(record(nut, base, settings), base, limits(settings, max_concepts_per_scheme=1))
    by_id = nodes(g)
    assert by_id["More:Scheme:material:concept"].hidden_count == 2
    assert by_id["More:Scheme:surface_treatment:concept"].hidden_count == 2
    concept_lane = [n.id for n in g.nodes if n.lane == "concept"]
    assert concept_lane == ["Scheme:material", "Concept:SCM435", "More:Scheme:material:concept",
                            "Scheme:surface_treatment", "Concept:Plain", "More:Scheme:surface_treatment:concept"]


@pytest.mark.parametrize(("max_nodes", "truncated"), [(17, False), (15, False), (14, False), (13, True)])
def test_node_limit_folds_context_and_keeps_grade_a(nut: dict[str, Any], base: CompiledOntology, settings: Settings,
                                                    max_nodes: int, truncated: bool) -> None:
    """너트 그래프는 18노드(A 11 + B 7: 형제 Bolt, 두 체계의 기존 개념 6). B를 모두 접으면 A 11 + more 3 = 14."""
    rec = record(nut, base, settings)
    full = build(rec, base, settings)
    assert len(full.nodes) == 18 and len(grade_a(full)) == 11
    g = build(rec, base, limits(settings, max_nodes=max_nodes))
    assert grade_a(full) <= set(nodes(g))  # new·changed·target·조상·충돌은 남는다
    assert g.truncated == truncated
    assert len(g.nodes) <= max_nodes or truncated
    hidden = sum(n.hidden_count or 0 for n in g.nodes if n.kind == "more")
    assert len([n for n in g.nodes if n.kind != "more"]) + hidden == len(full.nodes)
    assert_well_formed(g)


def test_grade_a_alone_over_the_limit_is_truncated(nut: dict[str, Any], base: CompiledOntology,
                                                   settings: Settings) -> None:
    current = many_siblings(base, settings, 3)
    nut["classes"][1]["terms"] = ["6각너트", "6각볼트", "플랜지볼트"]
    rec = record(nut, current, settings)
    full = build(rec, current, settings)
    g = build(rec, current, limits(settings, max_nodes=3, max_edges=1))
    assert g.truncated
    assert grade_a(full) <= set(nodes(g))
    assert {"Class:HexBolt", "Class:HexFlangeBolt", "Term:6각볼트", "Term:플랜지볼트"} <= set(nodes(g))
    assert not any(n.id.startswith("Class:Pin") for n in g.nodes)  # 기존 형제는 모두 접혔다
    assert_well_formed(g)


def test_edge_limit_also_folds(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    rec = record(nut, base, settings)
    full = build(rec, base, settings)
    g = build(rec, base, limits(settings, max_edges=len(full.edges) - 3))
    assert len(g.edges) <= len(full.edges) - 3 and not g.truncated
    assert grade_a(full) <= set(nodes(g))


# ---------------------------------------------------------------- 결정성(G11, 25 S6)


def dump(g: BuiltGraph) -> str:
    return json.dumps({"nodes": [n.model_dump(mode="json") for n in g.nodes],
                       "edges": [e.model_dump(mode="json") for e in g.edges],
                       "findings": [f.model_dump(mode="json") for f in g.findings],
                       "changes": [c.model_dump(mode="json") for c in g.changes],
                       "basis": g.basis.model_dump(mode="json"), "truncated": g.truncated}, ensure_ascii=False)


def shuffled(body: dict[str, Any], seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    out = json.loads(json.dumps(body))
    for key in ("classes", "properties", "constraints", "concepts"):
        rng.shuffle(out[key])
    for c in out["classes"]:
        rng.shuffle(c["terms"])
    return out


def test_same_input_gives_identical_json(nut: dict[str, Any], base: CompiledOntology, settings: Settings) -> None:
    rec = record(nut, base, settings)
    assert dump(build(rec, base, settings)) == dump(build(rec, base, settings))


@pytest.mark.parametrize("seed", range(5))
def test_input_order_does_not_change_the_graph(nut: dict[str, Any], base: CompiledOntology, settings: Settings,
                                               seed: int) -> None:
    nut["classes"][1]["terms"] = ["6각너트", "육각 넛트", "HEX-NUT"]
    nut["concepts"] = [{"scheme": "material", "code": "SUS430", "pref_label": "SUS430", "broader": "Stainless",
                        "quote": QUOTE}]
    current = many_siblings(base, settings, 4)
    small = limits(settings, max_siblings=2, max_nodes=18)
    check = record(nut, current, settings).check_result
    reference = dump(build(record(nut, current, settings, check=check), current, small))
    assert dump(build(record(shuffled(nut, seed), current, settings, check=check), current, small)) == reference


def _pitch_not_key(base: CompiledOntology, settings: Settings) -> CompiledOntology:
    """피치가 Bolt 핵심 속성이 되면(KAN-104) 원본에 물려받는 일반 속성이 없다. 피치를 일반 속성으로 되돌린 기준."""
    src = source_of(base)
    bolt = src.classes["Bolt"]
    keys = [kp for kp in bolt.key_properties or [] if kp.prop != "pitch"]
    classes = {**src.classes, "Bolt": bolt.model_copy(update={"key_properties": keys})}
    return compile_source(src.model_copy(update={"classes": classes}), issue_levels=settings.issue_levels)


def test_inherited_general_properties_fold_into_the_reference_class_more(base: CompiledOntology,
                                                                         settings: Settings) -> None:
    base = _pitch_not_key(base, settings)
    g = build(record(socket_bolt(), base, settings), base, limits(settings, max_nodes=1))
    by_id = nodes(g)
    assert g.truncated
    assert "Property:pitch" not in by_id  # 물려받은 일반 속성(핵심·블로킹·구분이 아님)
    more = by_id["More:Class:SocketBolt:property"]
    assert (more.lane, more.hidden_count) == ("property", 1)
    assert [n.id for n in g.nodes if n.lane == "property"][-1] == more.id
    assert {"Property:threadSize", "Property:socketSize", "Property:flangeDiameter"} <= set(by_id)
    assert not any("pitch" in e.id for e in g.edges)  # 접힌 노드의 간선은 뺀다
    assert_well_formed(g)
