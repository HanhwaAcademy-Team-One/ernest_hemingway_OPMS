"""협력사·단가의 검토 결정(KAN-supplier-price 5절): supplies_to_write·supplier_unconfirmed·apply_decision(quote_edits)·auto_decide,
register의 price_conflict 처리, 이슈 수명(무효화 표에 새 행이 필요 없다는 근거). 그래프 없이 dict 입출력."""

from __future__ import annotations

from typing import Any

import pytest
from langgraph.graph import END

from registry import decision as d
from registry import lifecycle, routing
from registry.contracts import ReviewDecisionIn
from registry.issues import ISSUE_CODES, issue_kind, make_issue
from registry.nodes.register import returned_issue
from registry.state import merge_issues
from registry.stores.product_repo import RegisterResult
from tests.ontology_util import FakeOntologySource
from tests.unit.test_decision import SPECS, state as base_state  # noqa: F401  (fixture)
from tests.unit.test_quote_rules import SUPPLIERS, doc

QUOTE_CODES = ("currency_unknown", "price_not_positive", "amount_mismatch", "supplier_unmatched", "price_conflict")


def quoted(**extra: Any) -> dict[str, Any]:
    """견적이 정규화된 State 조각: 업로드 협력사 없음, 문서 협력사 '가상 협력사 A', 단가 120 KRW."""
    quote = {"unit_price": {**doc("unit_price", "120"), "value": "120"}, "currency": {**doc("currency", "KRW"), "value": "KRW"}}
    return {"doc_supplier": {"value": "가상 협력사 A", "raw_text": "가상 협력사 A", "block_id": "b3", "confidence": 1.0},
            "quote": quote, "decision": {"action": "approve", "reviewer": "kim"}, **extra}


# ---------------------------------------------------------------- supplies_to_write

def test_input_supplier_writes_without_confirmation() -> None:
    state = quoted(supplier="SupplierB")
    assert d.supplies_to_write(state, SUPPLIERS) == {"supplier": "SupplierB", "unit_price": "120", "currency": "KRW",
                                                    "accept_change": False, "source": "document"}


def test_document_supplier_needs_confirmation_and_a_master_match() -> None:
    assert d.supplies_to_write(quoted(), SUPPLIERS) is None  # 확인 전에는 저장하지 않는다
    confirmed = quoted(decision={"action": "approve", "reviewer": "kim", "confirm_doc_supplier": True})
    assert d.supplies_to_write(confirmed, SUPPLIERS)["supplier"] == "SupplierA"  # type: ignore[index]
    assert d.supplies_to_write(confirmed, []) is None  # 마스터에 없으면 확인해도 저장하지 않는다
    state = quoted(decision={"action": "approve", "reviewer": "kim", "confirm_doc_supplier": True})
    state["doc_supplier"]["value"] = "미등록상사"
    assert d.supplies_to_write(state, SUPPLIERS) is None


def test_input_supplier_wins_over_the_document_supplier() -> None:
    state = quoted(supplier="SupplierB", decision={"action": "approve", "reviewer": "kim", "confirm_doc_supplier": True})
    assert d.supplies_to_write(state, SUPPLIERS)["supplier"] == "SupplierB"  # type: ignore[index]


@pytest.mark.parametrize("missing", ["unit_price", "currency"])
def test_no_price_or_no_currency_writes_nothing(missing: str) -> None:
    state = quoted(supplier="SupplierA")
    state["quote"] = {**state["quote"], missing: {**state["quote"][missing], "value": None}}
    assert d.supplies_to_write(state, SUPPLIERS) is None
    assert d.supplies_to_write({"supplier": "SupplierA", "quote": {}}, SUPPLIERS) is None
    assert d.supplies_to_write({"supplier": "SupplierA"}, SUPPLIERS) is None  # 견적이 없는 문서


def test_source_is_input_only_when_a_human_changed_the_price_or_currency() -> None:
    state = quoted(supplier="SupplierA")
    assert d.supplies_to_write({**state, "quote_overrides": {"amount": doc("amount", "1")}}, SUPPLIERS)["source"] == "document"  # type: ignore[index]
    for key in ("unit_price", "currency"):
        assert d.supplies_to_write({**state, "quote_overrides": {key: doc(key, "1")}}, SUPPLIERS)["source"] == "input"  # type: ignore[index]


def test_accept_price_change_flag_is_passed_on() -> None:
    state = quoted(supplier="SupplierA", decision={"action": "approve", "reviewer": "kim", "accept_price_change": True})
    assert d.supplies_to_write(state, SUPPLIERS)["accept_change"] is True  # type: ignore[index]


# ---------------------------------------------------------------- 협력사 미확인과 auto 모드

@pytest.mark.parametrize(("state", "expected"), [
    (quoted(), True),
    (quoted(supplier="SupplierA"), False),  # 업로드에서 정했다
    ({**quoted(), "quote": {}}, False),  # 저장할 단가가 없다
    ({k: v for k, v in quoted().items() if k != "doc_supplier"}, False),  # 문서에 협력사가 없다
])
def test_supplier_unconfirmed(state: dict[str, Any], expected: bool) -> None:
    assert d.supplier_unconfirmed(state) is expected


def _clean(state: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {**state, "issues_by_stage": {}, "duplicates": [], "review_round": 0, **extra}


def test_auto_mode_holds_an_unconfirmed_document_supplier(base_state: dict[str, Any]) -> None:  # noqa: F811
    assert d.auto_decide(_clean(base_state, **quoted()))["action"] == "auto_hold"
    assert d.auto_decide(_clean(base_state, **quoted(supplier="SupplierA")))["action"] == "approve"
    assert d.auto_decide(_clean(base_state))["action"] == "approve"  # 견적이 없는 문서는 그대로


# ---------------------------------------------------------------- apply_decision: quote_edits

def _decide(state: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    source = FakeOntologySource()
    return d.apply_decision(state, decision, source.current_version(), source.load)


def test_quote_edit_becomes_a_human_value_with_the_document_evidence(base_state: dict[str, Any]) -> None:  # noqa: F811
    state = {**base_state, "doc_quote": {"currency": doc("currency", "원")}}
    delta = _decide(state, {"action": "edit", "reviewer": "kim", "quote_edits": {"currency": "USD", "unit_price": "9"}})
    assert "overrides" not in delta  # 속성 수정이 없으면 건드리지 않는다
    human = delta["quote_overrides"]
    assert (human["currency"]["value"], human["currency"]["raw_value"], human["currency"]["evidence"]["methods"]) == (
        "USD", "USD", ["human"])
    assert human["currency"]["evidence"]["block_id"] == "b4"  # 검토자가 무엇을 고쳤는지 문서에서 찾게 근거 블록은 남긴다
    assert human["unit_price"]["presence"] == "stated"


def test_quote_edit_blank_is_not_found_and_merges_with_earlier_rounds(base_state: dict[str, Any]) -> None:  # noqa: F811
    earlier = {"currency": doc("currency", "USD", methods=["human"])}
    delta = _decide({**base_state, "quote_overrides": earlier},
                    {"action": "edit", "reviewer": "kim", "quote_edits": {"unit_price": None}})
    assert set(delta["quote_overrides"]) == {"currency", "unit_price"}  # 라운드 사이에 키 단위로 병합
    blank = delta["quote_overrides"]["unit_price"]
    assert (blank["presence"], blank["value"], blank["raw_value"], blank["evidence"]["raw_text"]) == ("not_found", None, None, None)


def test_edit_with_both_property_and_quote_edits(base_state: dict[str, Any]) -> None:  # noqa: F811
    delta = _decide(base_state, {"action": "edit", "reviewer": "kim", "edits": {"length": "30"}, "quote_edits": {"amount": "1"}})
    assert set(delta["overrides"]) == {"length"} and set(delta["quote_overrides"]) == {"amount"}


def test_unknown_quote_edit_key_is_not_applied(base_state: dict[str, Any]) -> None:  # noqa: F811
    delta = _decide(base_state, {"action": "edit", "reviewer": "kim", "quote_edits": {"discount": "5"}})
    assert "quote_overrides" not in delta
    [issue] = delta["issues_by_stage"]["review"]
    assert (issue["code"], issue["data"]) == ("invalid_decision", {"unknown": ["discount"]})


def test_edit_needs_edits_or_quote_edits() -> None:
    ReviewDecisionIn.model_validate({"action": "edit", "reviewer": "kim", "quote_edits": {"currency": "KRW"}})
    with pytest.raises(ValueError):
        ReviewDecisionIn.model_validate({"action": "edit", "reviewer": "kim"})
    with pytest.raises(ValueError):
        ReviewDecisionIn.model_validate({"action": "edit", "reviewer": "kim", "edits": {}, "quote_edits": {}})


def test_new_decision_fields_default_to_off() -> None:
    decision = ReviewDecisionIn.model_validate({"action": "approve", "reviewer": "kim"})
    assert (decision.confirm_doc_supplier, decision.accept_price_change, decision.quote_edits) == (False, False, {})


def test_set_class_and_approve_keep_or_clear_quote_overrides_as_designed(base_state: dict[str, Any]) -> None:  # noqa: F811
    state = {**base_state, "quote_overrides": {"currency": doc("currency", "USD", methods=["human"])}}
    assert _decide(state, {"action": "set_class", "reviewer": "kim", "class_code": "HexFlangeBolt"})["quote_overrides"] == {}
    for action in ({"action": "approve", "reviewer": "kim"}, {"action": "recheck", "reviewer": "kim"}):
        assert "quote_overrides" not in _decide(state, action)  # 재개 값이 다른 조치는 사람 값을 그대로 둔다


# ---------------------------------------------------------------- 이슈: 종류·수명·register

def test_quote_issue_codes_are_registered_with_levels_from_settings() -> None:
    from registry.config import get_settings

    levels = get_settings().issue_levels
    assert {code: levels[code] for code in QUOTE_CODES} == {"currency_unknown": "error", "price_not_positive": "error",
                                                           "amount_mismatch": "warning", "supplier_unmatched": "warning",
                                                           "price_conflict": "error"}
    assert [issue_kind(c) for c in QUOTE_CODES] == ["state", "state", "state", "state", "feedback"]


def test_new_invalidation_rows_are_not_needed() -> None:
    """견적 이슈의 단계는 모두 기존 사건이 비운다: price_conflict(register)는 resume, 나머지(extract·validate·dedupe)는 set_class.
    edit·recheck는 그 단계 노드가 다시 돌아 자기 단계를 교체한다."""
    assert set(ISSUE_CODES["price_conflict"].stages) <= set(lifecycle.INVALIDATION["resume"])
    for code in QUOTE_CODES:
        assert set(ISSUE_CODES[code].stages) <= set(lifecycle.INVALIDATION["set_class"]), code


def test_price_conflict_is_returned_but_does_not_block_approval() -> None:
    issue = make_issue("register", "price_conflict", None, "충돌")
    state = {"issues_by_stage": {"register": [issue]}}
    assert lifecycle.returned_issues(state) == [issue] and lifecycle.approve_blockers(state) == []
    blocking = make_issue("validate", "currency_unknown", "currency", "통화 불명")
    assert lifecycle.approve_blockers({"issues_by_stage": {"validate": [blocking]}}) == ["currency_unknown:currency"]


def test_quote_override_hides_the_extract_issue_of_that_key() -> None:
    mismatch = make_issue("extract", "evidence_mismatch", "unit_price", "근거 불일치")
    state = {"issues_by_stage": {"extract": [mismatch]}}
    assert lifecycle.active_issues(state) == [mismatch]
    assert lifecycle.active_issues({**state, "quote_overrides": {"unit_price": doc("unit_price", "1", methods=["human"])}}) == []


PRICE_CONFLICT_DATA = {"supplier": "SupplierA", "part_no": "P-00000000001", "existing_unit_price": "120",
                       "existing_currency": "KRW", "unit_price": "150", "currency": "KRW"}


def test_register_turns_price_conflict_into_a_feedback_issue() -> None:
    issue = returned_issue({"ontology_version": "0.3.0"}, "0.3.0", RegisterResult("rolled_back", "price_conflict", PRICE_CONFLICT_DATA))
    assert (issue["stage"], issue["code"], issue["level"], issue["data"]) == ("register", "price_conflict", "error", PRICE_CONFLICT_DATA)
    assert "120 KRW" in issue["message"] and "150 KRW" in issue["message"] and "SupplierA" in issue["message"]


def test_missing_supplier_keeps_the_revalidation_failed_handling() -> None:
    result = RegisterResult("rolled_back", "revalidation_failed", {"reason": "supplier_missing", "supplier": "Ghost"})
    issue = returned_issue({"ontology_version": "0.3.0"}, "0.3.0", result)
    assert issue["code"] == "revalidation_failed"


def test_router_sends_a_price_conflict_back_to_the_reviewer() -> None:
    """라우터는 노드가 남긴 결과(register_outcome)로만 분기한다. 이슈 코드를 보지 않는다."""
    human = {"decision": {"action": "approve", "reviewer": "kim"}, "register_outcome": "rolled_back"}
    assert routing.route_after_register(human) == "review"
    assert routing.route_after_register({**human, "decision": {"action": "approve", "reviewer": d.AGENT_REVIEWER}}) == "stage_review"
    assert routing.route_after_register({"register_outcome": "committed"}) == END
    assert routing.route_after_register({"register_outcome": "dry_run"}) == END


def test_merge_issues_keeps_other_stages(base_state: dict[str, Any]) -> None:  # noqa: F811
    """validate·dedupe의 견적 이슈는 자기 단계 목록으로만 교체된다(다른 단계 이슈를 비우지 않는다)."""
    new = {"validate": [make_issue("validate", "currency_unknown", "currency", "x")]}
    merged = merge_issues(base_state["issues_by_stage"], new)
    assert merged["register"] == base_state["issues_by_stage"]["register"] and merged["validate"] == new["validate"]
    assert SPECS  # 픽스처 모듈 import 유지
