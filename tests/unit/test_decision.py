"""decision.py 순수 함수(그래프 없이 dict 입출력)."""

from __future__ import annotations

from typing import Any

import pytest

from registry import decision as d
from registry import lifecycle
from registry.agent_review import RULE_VERSION
from registry.decision import HUMAN_BLANK_NOTE
from registry.issues import make_issue
from registry.nodes import NODE_WRITES
from registry.ontology.compiled import CompiledOntology
from registry.state import merge_issues
from tests.ontology_util import BASE, FakeOntologySource, with_property, without_class
from tests.scenarios import PART_VALUES, dup, stub_value

NEW_VERSION = "0.4.0"
SNAPSHOT = BASE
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
        "review_id": "01JREVIEW", "doc_id": "01JDOC", "ontology_version": BASE.version, "class_code": "HexBolt",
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
def source() -> FakeOntologySource:
    return FakeOntologySource()


def _decide(state: dict[str, Any], decision: dict[str, Any], source: FakeOntologySource) -> dict[str, Any]:
    return d.apply_decision(state, decision, source.current_version(), source.load)


# ---------------------------------------------------------------- ① 재개마다 reserve·register를 비운다

@pytest.mark.parametrize("decision", [
    {"action": "approve", "reviewer": "kim"},
    {"action": "edit", "reviewer": "kim", "edits": {"length": "30"}},
    {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"},
    {"action": "reject", "reviewer": "kim", "reject_reason": "NOT_PART"},
    {"action": "approve", "reviewer": "kim", "review_round": 9},  # 계약 위반이어도 비운다
    {"action": "auto_hold", "reviewer": "auto"},
    {"action": "recheck", "reviewer": "kim"},
])
def test_every_resume_clears_reserve_and_register(state: dict[str, Any], source: FakeOntologySource,
                                                  decision: dict[str, Any]) -> None:
    delta = _decide(state, decision, source)
    assert delta["issues_by_stage"]["reserve"] == []
    assert delta["issues_by_stage"]["register"] == []


# ---------------------------------------------------------------- ⑤ 재고정

def test_approve_same_version_is_not_repinned(state: dict[str, Any], source: FakeOntologySource) -> None:
    delta = _decide(state, {"action": "approve", "reviewer": "kim"}, source)
    assert delta["repinned"] is False
    assert "ontology_version" not in delta


def test_approve_new_version_repins_then_next_resume_resets(state: dict[str, Any], source: FakeOntologySource) -> None:
    source.versions[NEW_VERSION] = with_property(BASE, NEW_VERSION, "HexBolt", "flangeDiameter")
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "approve", "reviewer": "kim"}, source)
    assert delta["repinned"] is True
    assert delta["ontology_version"] == NEW_VERSION
    assert "flangeDiameter" in [s["prop_key"] for s in delta["property_specs"]]  # 새 스냅샷으로 다시 계산
    assert [i["code"] for i in delta["issues_by_stage"]["review"]] == ["ontology_changed"]

    after = _apply(state, {**delta, "review_round": 1})
    again = _decide(after, {"action": "approve", "reviewer": "kim"}, source)
    assert again["repinned"] is False
    assert again["issues_by_stage"]["review"] == []


def test_class_removed_in_new_version(state: dict[str, Any], source: FakeOntologySource) -> None:
    source.versions[NEW_VERSION] = without_class(BASE, NEW_VERSION, "HexBolt")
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
    assert [p.prop_key for p in payload.properties] == [s["prop_key"] for s in SPECS]
    assert "class_removed:-" in payload.approve_blockers


# ---------------------------------------------------------------- ② 계약 검증

@pytest.mark.parametrize("decision", [
    {"action": "approve", "reviewer": "kim", "review_round": 2},  # 현재 라운드는 1
    {"action": "edit", "reviewer": "kim", "edits": {"nope": 1}},
    {"action": "set_class", "reviewer": "kim", "class_code": "Bolt"},  # 리프가 아님
    {"action": "approve"},  # reviewer 없음(계약 형식)
])
def test_invalid_decision_changes_nothing_else(state: dict[str, Any], source: FakeOntologySource,
                                               decision: dict[str, Any]) -> None:
    delta = _decide(state, decision, source)
    assert set(delta) == {"issues_by_stage", "repinned", "decision"}
    assert [i["code"] for i in delta["issues_by_stage"]["review"]] == ["invalid_decision"]
    assert set(delta["issues_by_stage"]) == {"review", "reserve", "register"}


def test_action_not_in_allowed_actions_is_invalid(state: dict[str, Any], source: FakeOntologySource) -> None:
    before_extract = {**state, "property_specs": []}
    delta = _decide(before_extract, {"action": "approve", "reviewer": "kim"}, source)
    issue = delta["issues_by_stage"]["review"][0]
    assert issue["data"]["allowed_actions"] == ["set_class", "reject"]
    assert issue["message"] == "지금은 승인을(를) 할 수 없습니다. 할 수 있는 조치: 클래스 지정, 반려"


@pytest.mark.parametrize(("decision", "message"), [
    ({"action": "set_class", "class_code": "Bolt"}, "볼트(Bolt)은(는) 하위 분류가 있어 고를 수 없습니다"),
    ({"action": "set_class", "class_code": "Rivet"}, "Rivet은(는) 없는 분류입니다"),
    ({"action": "edit", "edits": {"flangeDiameter": 17}},
     "플랜지 지름은(는) 이 클래스의 속성이 아니라 수정을 반영하지 않았습니다"),  # 다른 클래스의 속성은 라벨로
    ({"action": "edit", "edits": {"nope": 1}}, "nope은(는) 이 클래스의 속성이 아니라 수정을 반영하지 않았습니다"),
    ({"action": "approve", "review_round": 3},
     "지난 검토 화면(라운드 3)에서 내린 결정이라 반영하지 않았습니다. 최신 화면(라운드 1)을 보고 다시 결정해 주세요"),
])
def test_invalid_decision_messages_are_for_reviewers(state: dict[str, Any], source: FakeOntologySource,
                                                    decision: dict[str, Any], message: str) -> None:
    delta = _decide(state, {"reviewer": "kim", **decision}, source)
    assert delta["issues_by_stage"]["review"][0]["message"] == message


def test_current_round_is_accepted(state: dict[str, Any], source: FakeOntologySource) -> None:
    delta = _decide(state, {"action": "approve", "reviewer": "kim", "review_round": 1}, source)
    assert delta["issues_by_stage"]["review"] == []


# ---------------------------------------------------------------- ③ edit, ④ set_class, reject

def test_edits_merge_by_key_over_two_rounds(state: dict[str, Any], source: FakeOntologySource) -> None:
    first = _decide(state, {"action": "edit", "reviewer": "kim", "edits": {"length": "30", "material": "SUS316"}},
                    source)
    state = _apply(state, {**first, "review_round": 1})
    second = _decide(state, {"action": "edit", "reviewer": "lee", "edits": {"length": None}}, source)
    overrides = second["overrides"]
    assert set(overrides) == {"length", "material"}
    assert overrides["material"]["raw_value"] == "SUS316"
    assert overrides["length"]["value"] is None
    assert overrides["length"]["presence"] == "not_found"  # null은 '근거 부족으로 값 없음'(D24)
    assert overrides["length"]["evidence"]["methods"] == ["human"]
    assert overrides["length"]["evidence"]["confidence"] == 1.0


def test_edit_keeps_evidence_location_of_extracted_value(state: dict[str, Any], source: FakeOntologySource) -> None:
    state["extracted"]["length"]["evidence"] |= {"raw_text": "M8-30", "block_id": "b2"}
    delta = _decide(state, {"action": "edit", "reviewer": "kim", "edits": {"length": "30"}}, source)
    assert delta["overrides"]["length"]["evidence"]["raw_text"] == "M8-30"
    assert delta["overrides"]["length"]["evidence"]["block_id"] == "b2"


def test_blank_edit_drops_quote_but_keeps_location(state: dict[str, Any], source: FakeOntologySource) -> None:
    """D24: 비운 칸은 not_found라 원문 인용을 남기지 않는다(Evidence 불변식). 위치(block_id)는 남기고 note로 표시한다."""
    state["extracted"]["length"]["evidence"] |= {"raw_text": "M8-30", "block_id": "b2"}
    delta = _decide(state, {"action": "edit", "reviewer": "kim", "edits": {"length": None}}, source)
    evidence = delta["overrides"]["length"]["evidence"]
    assert (evidence["raw_text"], evidence["block_id"]) == (None, "b2")
    assert evidence["note"] == HUMAN_BLANK_NOTE


def test_set_class_clears_per_invalidation_table(state: dict[str, Any], source: FakeOntologySource) -> None:
    state["overrides"] = {"length": {}}
    delta = _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"}, source)
    for stage in lifecycle.INVALIDATION["set_class"]:
        assert delta["issues_by_stage"][stage] == []
    assert delta["class_code"] == "HexFlangeBolt"
    assert delta["extracted"] == {} and delta["extraction_attempts"] == [] and delta["overrides"] == {}
    assert delta["quote_overrides"] == {}  # 견적 수정값(원칙 5의 예외)도 같이 비운다
    assert delta["property_specs"] == [] and delta["retry_count"] == 0 and delta["retry_targets"] == []


def test_reject_sets_status(state: dict[str, Any], source: FakeOntologySource) -> None:
    delta = _decide(state, {"action": "reject", "reviewer": "kim", "reject_reason": "NOT_PART"}, source)
    assert delta["status"] == "rejected"


def test_auto_hold_skips_contract_check(state: dict[str, Any], source: FakeOntologySource) -> None:
    before_extract = {**state, "property_specs": []}  # allowed_actions에 auto_hold가 없어도
    delta = _decide(before_extract, {"action": "auto_hold", "reviewer": "auto"}, source)
    assert delta["status"] == "needs_review"
    assert delta["issues_by_stage"]["review"] == []


# ---------------------------------------------------------------- ④ set_class 재고정(CR-003 E5)

NEW_CLASS = "HexSocketBolt"
SET_CLASS_KEYS = {"issues_by_stage", "repinned", "decision", "class_code", "retry_count", "retry_targets", "extracted",
                  "extraction_attempts", "overrides", "quote_overrides", "property_specs", "ontology_version"}


def with_class_like(snapshot: CompiledOntology, version: str, code: str, like: str) -> CompiledOntology:
    """like와 같은 자리에 같은 속성을 가진 클래스 하나가 더해진 새 버전(새 버전에만 있는 클래스 시나리오)."""
    cls = snapshot.classes[like]
    added = cls.model_copy(update={"path": [*cls.path[:-1], code], "label": {"ko": code, "en": code}, "terms": []})
    return snapshot.model_copy(update={"version": version, "classes": {**snapshot.classes, code: added}})


def test_set_class_repins_to_current_version(state: dict[str, Any], source: FakeOntologySource) -> None:
    """(a) 고정 버전에 없고 현재 버전에만 있는 클래스도 고를 수 있고, 현재 버전으로 다시 고정한다."""
    source.versions[NEW_VERSION] = with_class_like(BASE, NEW_VERSION, NEW_CLASS, "HexBolt")
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": NEW_CLASS}, source)
    assert delta["class_code"] == NEW_CLASS
    assert delta["ontology_version"] == NEW_VERSION
    assert delta["repinned"] is False  # set_class는 extract로 가므로 repinned 분기와 무관하다
    [issue] = delta["issues_by_stage"]["review"]
    assert issue["code"] == "ontology_changed"
    assert issue["data"] == {"from": BASE.version, "to": NEW_VERSION}
    assert issue["message"] == f"검토 중 규칙 버전이 {BASE.version}에서 {NEW_VERSION}(으)로 바뀌어, 새 규칙으로 다시 확인한 화면입니다"
    for stage in lifecycle.INVALIDATION["set_class"]:
        assert delta["issues_by_stage"][stage] == []


def test_set_class_to_class_only_in_pinned_version_is_invalid(state: dict[str, Any],
                                                               source: FakeOntologySource) -> None:
    """(b) 고정 버전에만 있고 현재 버전에서 사라진 클래스는 unknown_class. 다시 고정하지 않는다."""
    source.versions[NEW_VERSION] = without_class(BASE, NEW_VERSION, "HexFlangeBolt")
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"}, source)
    assert set(delta) == {"issues_by_stage", "repinned", "decision"}
    [issue] = delta["issues_by_stage"]["review"]
    assert issue["code"] == "invalid_decision"
    assert issue["data"] == {"class_code": "HexFlangeBolt"}
    assert issue["message"] == "HexFlangeBolt은(는) 없는 분류입니다"


def test_set_class_same_version_has_no_ontology_changed(state: dict[str, Any], source: FakeOntologySource) -> None:
    """(c) 버전이 같으면 ontology_changed를 남기지 않는다."""
    delta = _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"}, source)
    assert delta["ontology_version"] == BASE.version
    assert delta["issues_by_stage"]["review"] == []


@pytest.mark.parametrize("current", [BASE.version, NEW_VERSION])
def test_set_class_clears_same_keys_plus_version(state: dict[str, Any], source: FakeOntologySource,
                                                 current: str) -> None:
    """(d) 비우는 키는 전과 같고 ontology_version만 더해진다. 모두 review가 쓸 수 있는 키다."""
    source.current = current
    delta = _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"}, source)
    assert set(delta) == SET_CLASS_KEYS
    assert SET_CLASS_KEYS <= NODE_WRITES["review"]
    assert delta["extracted"] == {} and delta["extraction_attempts"] == [] and delta["overrides"] == {}
    assert delta["property_specs"] == [] and delta["retry_count"] == 0 and delta["retry_targets"] == []


def test_edit_labels_still_come_from_pinned_version(state: dict[str, Any], source: FakeOntologySource) -> None:
    """set_class 밖의 계약 검증은 고정 버전 그대로다. 현재 버전에서 사라진 클래스의 속성 라벨도 고정 버전으로 보인다."""
    source.versions[NEW_VERSION] = without_class(BASE, NEW_VERSION, "HexFlangeBolt")
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "edit", "reviewer": "kim", "edits": {"flangeDiameter": 17}}, source)
    assert delta["issues_by_stage"]["review"][0]["message"] == (
        "플랜지 지름은(는) 이 클래스의 속성이 아니라 수정을 반영하지 않았습니다")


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
    out = d.auto_decide(_clean(state, duplicates=[dup("F-1", "suspected"), dup("P-00000000001"), dup("B-2")]))
    assert out == {"action": "approve", "link_to": "P-00000000001", "reviewer": "auto", "review_round": 1}


def test_auto_holds_document_supplier_part_confirmed(state: dict[str, Any]) -> None:
    out = d.auto_decide(_clean(state, duplicates=[dup("P-00000000001", via="supplier_part_no", source="document")]))
    assert out["action"] == "auto_hold"
    out = d.auto_decide(_clean(state, duplicates=[dup("P-00000000001", via="supplier_part_no", source="input")]))
    assert out["link_to"] == "P-00000000001"


def test_auto_registers_new_otherwise(state: dict[str, Any]) -> None:
    out = d.auto_decide(_clean(state, duplicates=[dup("F-1", "suspected")]))
    assert out["action"] == "approve" and out["link_to"] is None


# ---------------------------------------------------------------- agent_decide(CR-013 8단계, review_mode="agent")


def _agent(state: dict[str, Any]) -> dict[str, Any] | None:
    """노드와 같이 build_payload의 JSON 모양을 agent_decide에 넣는다."""
    payload = d.build_payload(state, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    return d.agent_decide(payload.model_dump(mode="json", by_alias=True))  # type: ignore[return-value]


def test_agent_approves_a_clean_new_part_and_leaves_the_basis_as_comment(state: dict[str, Any]) -> None:
    out = _agent(_clean(state, duplicates=[]))
    assert out is not None
    assert {k: out[k] for k in ("action", "link_to", "reviewer", "review_round")} == {
        "action": "approve", "link_to": None, "reviewer": d.AGENT_REVIEWER, "review_round": 1}
    assert out["comment"].startswith(f"에이전트 자동 등록(규칙 {RULE_VERSION}): 중복 후보 0건 → 신규 등록")
    assert d.apply_decision(_clean(state, duplicates=[]), out, BASE.version, FakeOntologySource().load)[
        "issues_by_stage"]["review"] == []  # 계약 검증을 통과한다(invalid_decision 없음)


@pytest.mark.parametrize("extra", [
    {"duplicates": [dup("F-1", "suspected")]},  # 의심 중복만
    {"duplicates": [dup("P-00000000001"), dup("P-00000000002")]},  # 점수가 같은 확정 중복
    {"review_round": 1},  # 처음 검토가 아님(현재 라운드 2)
])
def test_agent_leaves_everything_else_to_a_human(state: dict[str, Any], extra: dict[str, Any]) -> None:
    assert _agent(_clean(state, **{"duplicates": [], **extra})) is None


def test_agent_links_to_the_top_confirmed_duplicate(state: dict[str, Any]) -> None:
    """11/09 범위 확장: 연결 조건을 지키는 확정 중복이면 그 품번에 연결 승인한다(근거는 연결 문장)."""
    out = _agent(_clean(state, duplicates=[dup("P-00000000001"), dup("F-1", "suspected")]))
    assert out is not None and (out["action"], out["link_to"], out["reviewer"]) == ("approve", "P-00000000001", "agent")
    assert "확정 중복 P-00000000001에 연결" in out["comment"] and "의심 후보 1건 함께 있음" in out["comment"]


def test_agent_approves_new_when_every_suspected_candidate_differs(state: dict[str, Any]) -> None:
    """CR-013-2(D39): 의심 후보가 모두 핵심 속성이 다르면(상한 없음) 신규 승인이다(link_to null)."""
    differs = {**dup("F-1", "suspected"), "conflicts": {"length": {"doc": 20.0, "part": 30.0}}}
    out = _agent(_clean(state, duplicates=[differs]))
    assert out is not None and (out["action"], out["link_to"], out["reviewer"]) == ("approve", None, "agent")
    assert "의심 후보 1건 모두 핵심 속성이 다름 → 신규 등록(F-1: " in out["comment"]
    assert _agent(_clean(state, duplicates=[{**differs, "capped": True}])) is None  # 같은지 모르면 사람


def test_agent_leaves_issues_to_a_human(state: dict[str, Any]) -> None:
    assert _agent({**state, "duplicates": []}) is None  # state 픽스처에는 이슈가 있다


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


@pytest.mark.parametrize(("extra", "expected"), [
    ({"supplier": "ACME", "supplier_part_no": "-"}, None),
    ({"supplier": "ACME", "supplier_part_no": "/", "doc_supplier_part_no": DOC,
      "decision": {"confirm_doc_supplier_part_no": True}},
     {"supplier": "ACME", "supplier_part_no": "SP-9", "source": "document"}),
    ({"supplier": "ACME", "doc_supplier_part_no": {**DOC, "value": "."},
      "decision": {"confirm_doc_supplier_part_no": True}}, None),
])
def test_separator_only_supplier_part_no_is_not_written(extra: dict[str, Any], expected: dict[str, str] | None) -> None:
    """비교 키가 빈 협력사 품번('-'·'/'·'.')은 저장하지 않는다. 입력이 그렇다면 확인된 문서값을 쓴다."""
    assert d.supplier_part_to_write(extra) == expected


# ---------------------------------------------------------------- build_payload

def test_payload_shows_returned_issues_but_does_not_block(state: dict[str, Any]) -> None:
    returned = {**state, "issues_by_stage": {"reserve": state["issues_by_stage"]["reserve"]}}
    payload = d.build_payload(returned, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    assert [i.code for i in payload.issues] == ["link_not_found"]
    assert payload.approve_blockers == []
    assert payload.allowed_actions == ["approve", "edit", "set_class", "reject"]
    assert payload.review_round == 1
    assert payload.class_info.path_labels == ["기계 부품", "체결 부품", "볼트", "육각볼트"]


def test_payload_property_status_and_source(state: dict[str, Any]) -> None:
    state["overrides"] = {"material": state["extracted"]["material"]}
    payload = d.build_payload(state, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    props = {p.prop_key: p for p in payload.properties}
    assert props["length"].status == "error"
    assert props["material"].source == "override"
    assert [a.code for a in props["material"].allowed] == ["SCM435", "SS400", "SUS304", "SUS316",
                                                           "SWCH10A"]  # 선택 불가 Stainless·CarbonSteel 제외(KAN-121)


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
    b10234 = {**dup("P-00000000001", "suspected"), "capped": True}
    f2001 = {**dup("P-00000000003", "suspected", class_code="HexFlangeBolt", part_values={**PART_VALUES, "length": 25.0}),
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


def test_payload_class_capped_defaults_for_old_checkpoints(state: dict[str, Any]) -> None:
    """KAN-115 전 체크포인트의 후보에는 class_capped가 없다. payload는 False로 채우고, 있으면 그대로 보인다."""
    old = {k: v for k, v in dup("P-00000000001", "suspected").items() if k != "class_capped"}
    sibling = {**dup("P-00000000003", "suspected", class_code="HexFlangeBolt"), "class_capped": True}
    payload = d.build_payload({**state, "duplicates": [old, sibling]}, SNAPSHOT, review_no="rv-0003", doc_no="doc-0003")
    assert [v.class_capped for v in payload.duplicates] == [False, True]


def test_payload_label_skips_missing_part_values(state: dict[str, Any]) -> None:
    candidate = dup("B-1", part_values={"threadSize": "M8", "length": None, "material": "SUS304",
                                        "surfaceTreatment": None})
    payload = d.build_payload({**state, "duplicates": [candidate]}, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    assert payload.duplicates[0].label == "육각볼트 M8 SUS304"
    assert payload.duplicates[0].key_values["length"].part is None


# ---------------------------------------------------------------- recheck(CR-004 D6·D7)

def test_recheck_after_extract_changes_only_common_part(state: dict[str, Any], source: FakeOntologySource) -> None:
    decision = {"action": "recheck", "reviewer": "kim", "review_round": 1}
    delta = _decide(state, decision, source)
    assert set(delta) == {"issues_by_stage", "repinned", "decision"}  # 값·명세·사람 수정값·클래스·버전은 그대로
    assert delta["repinned"] is False and delta["decision"] == decision
    assert delta["issues_by_stage"] == {"reserve": [], "register": [], "review": []}


def test_recheck_does_not_repin_on_new_version(state: dict[str, Any], source: FakeOntologySource) -> None:
    source.versions[NEW_VERSION] = with_property(BASE, NEW_VERSION, "HexBolt", "flangeDiameter")
    source.current = NEW_VERSION
    delta = _decide(state, {"action": "recheck", "reviewer": "kim"}, source)
    assert set(delta) == {"issues_by_stage", "repinned", "decision"} and delta["repinned"] is False
    assert delta["issues_by_stage"]["review"] == []  # 승인 때 기존 repin이 새 버전으로 다시 확인한다(6.4절)


def test_recheck_before_extract_is_invalid(state: dict[str, Any], source: FakeOntologySource) -> None:
    before_extract = {**state, "property_specs": []}
    delta = _decide(before_extract, {"action": "recheck", "reviewer": "kim"}, source)
    issue = delta["issues_by_stage"]["review"][0]
    assert issue["code"] == "invalid_decision" and issue["data"]["allowed_actions"] == ["set_class", "reject"]
    assert issue["message"] == "지금은 중복 다시 확인을(를) 할 수 없습니다. 할 수 있는 조치: 클래스 지정, 반려"


def test_recheck_with_stale_round_is_invalid(state: dict[str, Any], source: FakeOntologySource) -> None:
    delta = _decide(state, {"action": "recheck", "reviewer": "kim", "review_round": 2}, source)
    issue = delta["issues_by_stage"]["review"][0]
    assert issue["code"] == "invalid_decision" and issue["data"] == {"review_round": 2, "current_round": 1}


def test_contract_check_uses_resume_actions(state: dict[str, Any], source: FakeOntologySource) -> None:
    """추출 뒤 recheck는 허용(resume_actions)이고 payload의 allowed_actions에는 여전히 없다(gold 고정, D7)."""
    assert "recheck" in lifecycle.resume_actions(state)
    payload = d.build_payload(state, SNAPSHOT, review_no="rv-0001", doc_no="doc-0001")
    assert payload.allowed_actions == ["approve", "edit", "set_class", "reject"]


def test_auto_never_decides_recheck(state: dict[str, Any]) -> None:
    for extra in ({}, {"issues_by_stage": {}}, {"property_specs": []}):
        assert d.auto_decide({**state, **extra})["action"] != "recheck"
