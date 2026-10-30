"""decision.py 순수 함수(그래프 없이 dict 입출력)."""

from __future__ import annotations

from typing import Any

import pytest

from registry import decision as d
from registry import lifecycle
from registry.issues import make_issue
from registry.nodes.extract import stub_value
from registry.ontology.stub import STUB_CLASSES, STUB_VERSION, StubOntologySource, StubSnapshot
from registry.state import merge_issues
from tests.scenarios import PART_VALUES, dup

NEW_VERSION = "0.0.1-stub"
SNAPSHOT = StubSnapshot()
SPECS = SNAPSHOT.property_specs("HexBolt")


def _apply(state: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    """LangGraph가 하는 대로 변경분을 합친다(issues_by_stage만 리듀서)."""
    merged = {**state, **delta}
    merged["issues_by_stage"] = merge_issues(state.get("issues_by_stage", {}), delta.get("issues_by_stage", {}))
    return merged


@pytest.fixture
def state() -> dict[str, Any]:
    extracted = {s["prop_key"]: stub_value(s) for s in SPECS}
    return {
        "review_id": "01JREVIEW", "doc_id": "01JDOC", "ontology_version": STUB_VERSION, "class_code": "HexBolt",
        "class_confidence": 0.9, "property_specs": SPECS, "extracted": extracted, "normalized": extracted,
        "overrides": {}, "review_round": 0, "retry_count": 1, "retry_targets": [], "blocks": [],
        "extraction_attempts": [{"retry_count": 0, "props": extracted, "trace_id": None}],
        "issues_by_stage": {
            "reserve": [make_issue("reserve", "link_not_found", None, "없는 품번")],
            "register": [make_issue("register", "revalidation_failed", "length", "재검증 실패")],
            "validate": [make_issue("validate", "missing_required", "length", "길이 없음", level="error")],
        },
    }


@pytest.fixture
def source() -> StubOntologySource:
    return StubOntologySource()


def _decide(state: dict[str, Any], decision: dict[str, Any], source: StubOntologySource) -> dict[str, Any]:
    return d.apply_decision(state, decision, source.current_version(), source.load)


# ---------------------------------------------------------------- ① 재개마다 reserve·register를 비운다

@pytest.mark.parametrize("decision", [
    {"action": "approve", "reviewer": "kim"},
    {"action": "edit", "reviewer": "kim", "edits": {"length": "30"}},
    {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"},
    {"action": "reject", "reviewer": "kim", "reject_reason": "NOT_PART"},
    {"action": "approve", "reviewer": "kim", "review_round": 9},  # 계약 위반이어도 비운다
    {"action": "auto_hold", "reviewer": "auto"},
])
def test_every_resume_clears_reserve_and_register(state: dict[str, Any], source: StubOntologySource,
                                                  decision: dict[str, Any]) -> None:
    delta = _decide(state, decision, source)
    assert delta["issues_by_stage"]["reserve"] == []
    assert delta["issues_by_stage"]["register"] == []


# ---------------------------------------------------------------- ⑤ 재고정

def test_approve_same_version_is_not_repinned(state: dict[str, Any], source: StubOntologySource) -> None:
    delta = _decide(state, {"action": "approve", "reviewer": "kim"}, source)
    assert delta["repinned"] is False
    assert "ontology_version" not in delta


def test_approve_new_version_repins_then_next_resume_resets(state: dict[str, Any], source: StubOntologySource) -> None:
    new_specs = {**SNAPSHOT.specs, "HexBolt": [*SPECS, {**SPECS[0], "prop_key": "strengthGrade", "label": "강도"}]}
    source.versions[NEW_VERSION] = StubSnapshot(version=NEW_VERSION, specs=new_specs)
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "approve", "reviewer": "kim"}, source)
    assert delta["repinned"] is True
    assert delta["ontology_version"] == NEW_VERSION
    assert [s["prop_key"] for s in delta["property_specs"]][-1] == "strengthGrade"
    assert [i["code"] for i in delta["issues_by_stage"]["review"]] == ["ontology_changed"]

    after = _apply(state, {**delta, "review_round": 1})
    again = _decide(after, {"action": "approve", "reviewer": "kim"}, source)
    assert again["repinned"] is False
    assert again["issues_by_stage"]["review"] == []


def test_class_removed_in_new_version(state: dict[str, Any], source: StubOntologySource) -> None:
    classes = {k: v for k, v in STUB_CLASSES.items() if k != "HexBolt"}
    source.versions[NEW_VERSION] = StubSnapshot(version=NEW_VERSION, classes=classes)
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "approve", "reviewer": "kim"}, source)
    assert delta["repinned"] is False
    assert delta["property_specs"] == []
    assert {i["code"] for i in delta["issues_by_stage"]["review"]} == {"ontology_changed", "class_removed"}

    after = _apply(state, {**delta, "review_round": 1})
    assert lifecycle.allowed_actions(after) == ["set_class", "reject"]
    payload = d.build_payload(after, source.load(NEW_VERSION), review_no="rv-0001", doc_no="doc-0001")
    assert payload.class_info.code == "HexBolt"
    assert payload.class_info.label == "HexBolt"  # 스냅샷에 없는 클래스는 코드로 대신한다
    assert [p.prop_key for p in payload.properties] == ["threadSize", "length", "material", "surfaceTreatment"]
    assert "class_removed:-" in payload.approve_blockers


# ---------------------------------------------------------------- ② 계약 검증

@pytest.mark.parametrize("decision", [
    {"action": "approve", "reviewer": "kim", "review_round": 2},  # 현재 라운드는 1
    {"action": "edit", "reviewer": "kim", "edits": {"nope": 1}},
    {"action": "set_class", "reviewer": "kim", "class_code": "Bolt"},  # 리프가 아님
    {"action": "approve"},  # reviewer 없음(계약 형식)
])
def test_invalid_decision_changes_nothing_else(state: dict[str, Any], source: StubOntologySource,
                                               decision: dict[str, Any]) -> None:
    delta = _decide(state, decision, source)
    assert set(delta) == {"issues_by_stage", "repinned", "decision"}
    assert [i["code"] for i in delta["issues_by_stage"]["review"]] == ["invalid_decision"]
    assert set(delta["issues_by_stage"]) == {"review", "reserve", "register"}


def test_action_not_in_allowed_actions_is_invalid(state: dict[str, Any], source: StubOntologySource) -> None:
    before_extract = {**state, "property_specs": []}
    delta = _decide(before_extract, {"action": "approve", "reviewer": "kim"}, source)
    issue = delta["issues_by_stage"]["review"][0]
    assert issue["data"]["allowed_actions"] == ["set_class", "reject"]
    assert issue["message"] == "지금은 승인을(를) 할 수 없습니다. 할 수 있는 조치: 클래스 지정, 반려"


@pytest.mark.parametrize(("decision", "message"), [
    ({"action": "set_class", "class_code": "Bolt"}, "볼트(Bolt)은(는) 하위 분류가 있어 고를 수 없습니다"),
    ({"action": "set_class", "class_code": "Nut"}, "Nut은(는) 없는 분류입니다"),
    ({"action": "edit", "edits": {"flangeDiameter": 17}},
     "플랜지 지름은(는) 이 클래스의 속성이 아니라 수정을 반영하지 않았습니다"),  # 다른 클래스의 속성은 라벨로
    ({"action": "edit", "edits": {"nope": 1}}, "nope은(는) 이 클래스의 속성이 아니라 수정을 반영하지 않았습니다"),
    ({"action": "approve", "review_round": 3},
     "지난 검토 화면(라운드 3)에서 내린 결정이라 반영하지 않았습니다. 최신 화면(라운드 1)을 보고 다시 결정해 주세요"),
])
def test_invalid_decision_messages_are_for_reviewers(state: dict[str, Any], source: StubOntologySource,
                                                    decision: dict[str, Any], message: str) -> None:
    delta = _decide(state, {"reviewer": "kim", **decision}, source)
    assert delta["issues_by_stage"]["review"][0]["message"] == message


def test_current_round_is_accepted(state: dict[str, Any], source: StubOntologySource) -> None:
    delta = _decide(state, {"action": "approve", "reviewer": "kim", "review_round": 1}, source)
    assert delta["issues_by_stage"]["review"] == []


# ---------------------------------------------------------------- ③ edit, ④ set_class, reject

def test_edits_merge_by_key_over_two_rounds(state: dict[str, Any], source: StubOntologySource) -> None:
    first = _decide(state, {"action": "edit", "reviewer": "kim", "edits": {"length": "30", "material": "SUS316"}},
                    source)
    state = _apply(state, {**first, "review_round": 1})
    second = _decide(state, {"action": "edit", "reviewer": "lee", "edits": {"length": None}}, source)
    overrides = second["overrides"]
    assert set(overrides) == {"length", "material"}
    assert overrides["material"]["raw_value"] == "SUS316"
    assert overrides["length"]["value"] is None
    assert overrides["length"]["presence"] == "stated_none"  # null은 '값 없음으로 확정'
    assert overrides["length"]["evidence"]["methods"] == ["human"]
    assert overrides["length"]["evidence"]["confidence"] == 1.0


def test_edit_keeps_evidence_location_of_extracted_value(state: dict[str, Any], source: StubOntologySource) -> None:
    state["extracted"]["length"]["evidence"] |= {"raw_text": "M8-30", "block_id": "b2"}
    delta = _decide(state, {"action": "edit", "reviewer": "kim", "edits": {"length": "30"}}, source)
    assert delta["overrides"]["length"]["evidence"]["raw_text"] == "M8-30"
    assert delta["overrides"]["length"]["evidence"]["block_id"] == "b2"


def test_set_class_clears_per_invalidation_table(state: dict[str, Any], source: StubOntologySource) -> None:
    state["overrides"] = {"length": {}}
    delta = _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"}, source)
    for stage in lifecycle.INVALIDATION["set_class"]:
        assert delta["issues_by_stage"][stage] == []
    assert delta["class_code"] == "HexFlangeBolt"
    assert delta["extracted"] == {} and delta["extraction_attempts"] == [] and delta["overrides"] == {}
    assert delta["property_specs"] == [] and delta["retry_count"] == 0 and delta["retry_targets"] == []


def test_reject_sets_status(state: dict[str, Any], source: StubOntologySource) -> None:
    delta = _decide(state, {"action": "reject", "reviewer": "kim", "reject_reason": "NOT_PART"}, source)
    assert delta["status"] == "rejected"


def test_auto_hold_skips_contract_check(state: dict[str, Any], source: StubOntologySource) -> None:
    before_extract = {**state, "property_specs": []}  # allowed_actions에 auto_hold가 없어도
    delta = _decide(before_extract, {"action": "auto_hold", "reviewer": "auto"}, source)
    assert delta["status"] == "needs_review"
    assert delta["issues_by_stage"]["review"] == []


# ---------------------------------------------------------------- auto_decide

def _clean(state: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {**state, "issues_by_stage": {}, **extra}


def test_auto_holds_returned_case(state: dict[str, Any]) -> None:
    returned = {**state, "issues_by_stage": {"reserve": state["issues_by_stage"]["reserve"]}}
    assert lifecycle.approve_blockers(returned) == []  # 승인을 막지는 않지만
    assert d.auto_decide(returned)["action"] == "auto_hold"  # 되돌아온 건은 자동으로 반복하지 않는다


def test_auto_holds_on_blockers_or_without_approve(state: dict[str, Any]) -> None:
    blocked = {**state, "issues_by_stage": {"validate": state["issues_by_stage"]["validate"]}}
    assert d.auto_decide(blocked)["action"] == "auto_hold"
    assert d.auto_decide(_clean(state, property_specs=[]))["action"] == "auto_hold"


def test_auto_links_top_confirmed(state: dict[str, Any]) -> None:
    out = d.auto_decide(_clean(state, duplicates=[dup("F-1", "suspected"), dup("B-10234"), dup("B-2")]))
    assert out == {"action": "approve", "link_to": "B-10234", "reviewer": "auto", "review_round": 1}


def test_auto_holds_document_supplier_part_confirmed(state: dict[str, Any]) -> None:
    out = d.auto_decide(_clean(state, duplicates=[dup("B-10234", via="supplier_part_no", source="document")]))
    assert out["action"] == "auto_hold"
    out = d.auto_decide(_clean(state, duplicates=[dup("B-10234", via="supplier_part_no", source="input")]))
    assert out["link_to"] == "B-10234"


def test_auto_registers_new_otherwise(state: dict[str, Any]) -> None:
    out = d.auto_decide(_clean(state, duplicates=[dup("F-1", "suspected")]))
    assert out["action"] == "approve" and out["link_to"] is None


# ---------------------------------------------------------------- supplier_part_to_write

DOC = {"value": "SP-9", "raw_text": "SP-9", "block_id": "b1", "confidence": 0.9}


@pytest.mark.parametrize(("extra", "expected"), [
    ({"supplier": "ACME", "supplier_part_no": "SP-1"}, {"supplier": "ACME", "supplier_part_no": "SP-1", "source": "input"}),
    ({"supplier": "ACME", "supplier_part_no": "SP-1", "doc_supplier_part_no": DOC},
     {"supplier": "ACME", "supplier_part_no": "SP-1", "source": "input"}),
    ({"supplier": "ACME", "doc_supplier_part_no": DOC}, None),  # 확인 없음
    ({"supplier": "ACME", "doc_supplier_part_no": DOC, "decision": {"confirm_doc_supplier_part_no": True}},
     {"supplier": "ACME", "supplier_part_no": "SP-9", "source": "document"}),
    ({"supplier": None, "supplier_part_no": "SP-1"}, None),  # supplier가 없으면 저장하지 않는다
    ({"supplier": "ACME"}, None),
])
def test_supplier_part_to_write(extra: dict[str, Any], expected: dict[str, str] | None) -> None:
    assert d.supplier_part_to_write(extra) == expected


# ---------------------------------------------------------------- build_payload

def test_payload_shows_returned_issues_but_does_not_block(state: dict[str, Any]) -> None:
    returned = {**state, "issues_by_stage": {"reserve": state["issues_by_stage"]["reserve"]}}
    payload = d.build_payload(returned, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    assert [i.code for i in payload.issues] == ["link_not_found"]
    assert payload.approve_blockers == []
    assert payload.allowed_actions == ["approve", "edit", "set_class", "reject"]
    assert payload.review_round == 1
    assert payload.class_info.path_labels == ["기계부품", "체결부품", "볼트", "육각볼트"]


def test_payload_property_status_and_source(state: dict[str, Any]) -> None:
    state["overrides"] = {"material": state["extracted"]["material"]}
    payload = d.build_payload(state, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    props = {p.prop_key: p for p in payload.properties}
    assert props["length"].status == "error"
    assert props["material"].source == "override"
    assert props["material"].allowed[0].code == "SUS304"


def _pv(key: str, value: Any, raw: Any = None, candidates: list[str] | None = None) -> dict[str, Any]:
    pv = stub_value({"prop_key": key, "allowed": []})
    return {**pv, "value": value, "raw_value": raw if raw is not None else str(value), "candidates": candidates,
            "presence": "stated"}


def test_payload_duplicates_match_prd_section9_example(state: dict[str, Any]) -> None:
    """PRD 9절 spec_03 첫 검토 예시의 duplicates: label과 key_values를 DupCandidate.part_values로 만든다."""
    state["normalized"] = {
        "threadSize": _pv("threadSize", "M8"), "length": _pv("length", 30.0),
        "material": _pv("material", None, raw="STS", candidates=["SUS304", "SUS316"]),
        "surfaceTreatment": _pv("surfaceTreatment", "ZincPlated"),
    }
    b10234 = {**dup("B-10234", "suspected"), "capped": True}
    f2001 = {**dup("F-2001", "suspected", class_code="HexFlangeBolt", part_values={**PART_VALUES, "length": 25.0}),
             "matched": {"threadSize": True, "length": False, "material": True, "surfaceTreatment": True},
             "conflicts": {"length": {"doc": 30, "part": 25}}}
    payload = d.build_payload({**state, "duplicates": [b10234, f2001]}, SNAPSHOT, review_no="rv-0003",
                              doc_no="doc-0003")
    first, second = payload.duplicates
    assert first.label == "육각볼트 M8 30mm SUS304 아연도금"
    assert {k: v.model_dump() for k, v in first.key_values.items()} == {
        "threadSize": {"doc": "M8", "part": "M8"}, "length": {"doc": 30, "part": 30},
        "material": {"doc": "STS", "part": "SUS304"}, "surfaceTreatment": {"doc": "ZincPlated", "part": "ZincPlated"},
    }
    assert second.label == "육각플랜지볼트 M8 25mm SUS304 아연도금"
    assert second.key_values["length"].model_dump() == {"doc": 30, "part": 25}
    assert second.conflicts["length"].model_dump() == {"doc": 30, "part": 25}


def test_payload_label_skips_missing_part_values(state: dict[str, Any]) -> None:
    candidate = dup("B-1", part_values={"threadSize": "M8", "length": None, "material": "SUS304",
                                        "surfaceTreatment": None})
    payload = d.build_payload({**state, "duplicates": [candidate]}, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    assert payload.duplicates[0].label == "육각볼트 M8 SUS304"
    assert payload.duplicates[0].key_values["length"].part is None
