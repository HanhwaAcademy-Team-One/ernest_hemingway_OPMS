"""견적(협력사·단가) 순수 규칙(quote_rules). 기준 스냅샷만 쓰고 Neo4j·LLM은 없다."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from registry import quote_rules as q
from registry.config import Settings
from registry.state import PropValue
from tests.ontology_util import BASE

SUPPLIERS = [{"code": "SupplierA", "name": "가상 협력사 A"}, {"code": "SupplierB", "name": "가상 협력사 B"}]


def doc(key: str, value: str | None, *, presence: str = "stated", methods: list[str] | None = None,
        note: str | None = None) -> PropValue:
    """extract가 남긴 견적 원문 값 한 칸."""
    return {"prop_key": key, "value": value, "unit": None, "raw_value": value, "raw_unit": None, "candidates": None,
            "presence": presence,  # type: ignore[typeddict-item]
            "evidence": {"raw_text": value, "block_id": "b4", "methods": methods or ["llm"], "confidence": 1.0,
                         "trace_id": None, "note": note}}


def normalized(settings: Settings, doc_quote: dict[str, PropValue], overrides: dict[str, PropValue] | None = None,
               ) -> tuple[dict[str, PropValue], list[tuple[str, str, dict[str, Any] | None]]]:
    return q.normalize_quote(doc_quote, overrides, BASE, settings.normalize)


def issues_of(settings: Settings, doc_quote: dict[str, PropValue], overrides: dict[str, PropValue] | None = None) -> list[str]:
    quote, _ = normalized(settings, doc_quote, overrides)
    found = q.quote_issues(quote, BASE, settings.quote.amount_tolerance_ratio)
    return sorted(f"{i['code']}:{i['prop_key']}" for i in found)


# ---------------------------------------------------------------- 정규화

@pytest.mark.parametrize(("text", "expected"), [
    ("120", "120"), ("120.00", "120"), ("12,500", "12500"), ("1,234,567.50", "1234567.5"), ("0.50", "0.5"), ("+7", "7"),
    ("12,50", None),  # 쉼표 뒤가 세 자리가 아니면 소수 쉼표인지 모른다
    ("12,500원", None), ("$12", None), ("협의", None), ("1e3", None), ("NaN", None), ("", None), ("1" * 40, None),
])
def test_parse_number_is_canonical_or_none(text: str, expected: str | None) -> None:
    assert q.parse_number(text) == expected


def test_numbers_and_currency_are_normalized_with_evidence(settings: Settings) -> None:
    quote, found = normalized(settings, {"unit_price": doc("unit_price", "12,500"), "currency": doc("currency", "원"),
                                         "quantity": doc("quantity", "1,000"), "amount": doc("amount", "12,500,000")})
    assert list(quote) == list(q.QUOTE_KEYS)
    assert [quote[k]["value"] for k in q.QUOTE_KEYS] == ["12500", "KRW", "1000", "12500000"]
    assert quote["unit_price"]["raw_value"] == "12,500" and quote["currency"]["raw_value"] == "원"
    assert quote["unit_price"]["evidence"]["methods"] == ["llm", "code"] and found == []


def test_unresolved_currency_is_none_with_raw_value(settings: Settings) -> None:
    quote, found = normalized(settings, {"unit_price": doc("unit_price", "10"), "currency": doc("currency", "$")})
    assert quote["currency"]["value"] is None and quote["currency"]["raw_value"] == "$" and found == []


def test_currency_list_comes_from_the_snapshot_not_the_code(settings: Settings) -> None:
    allowed = {item["code"] for item in BASE.allowed(q.CURRENCY_PROP)}
    assert allowed == {"KRW", "USD", "EUR", "JPY", "CNY"}
    for code in allowed:
        quote, _ = normalized(settings, {"currency": doc("currency", code.lower())})
        assert quote["currency"]["value"] == code


def test_null_token_is_no_value_and_unparsable_keeps_raw(settings: Settings) -> None:
    quote, _ = normalized(settings, {"unit_price": doc("unit_price", "-"), "amount": doc("amount", "협의")})
    assert quote["unit_price"]["value"] is None and quote["unit_price"]["raw_value"] is None
    assert quote["amount"]["value"] is None and quote["amount"]["raw_value"] == "협의"


def test_human_override_wins_per_key_and_keeps_methods(settings: Settings) -> None:
    human = doc("currency", "USD", methods=["human"])
    quote, _ = normalized(settings, {"unit_price": doc("unit_price", "10"), "currency": doc("currency", "원")}, {"currency": human})
    assert (quote["unit_price"]["value"], quote["currency"]["value"]) == ("10", "USD")
    assert quote["currency"]["evidence"]["methods"] == ["human", "code"]


def test_human_blank_is_not_found_and_stays_none(settings: Settings) -> None:
    blank: PropValue = {**doc("unit_price", None, presence="not_found", methods=["human"]), "raw_value": None}
    quote, _ = normalized(settings, {"unit_price": doc("unit_price", "10")}, {"unit_price": blank})
    assert quote["unit_price"]["value"] is None and quote["unit_price"]["presence"] == "not_found"
    assert issues_of(settings, {"unit_price": doc("unit_price", "10")}, {"unit_price": blank}) == []


def test_stated_none_is_no_value(settings: Settings) -> None:
    quote, _ = normalized(settings, {"currency": doc("currency", "없음", presence="stated_none")})
    assert quote["currency"]["value"] is None


# ---------------------------------------------------------------- 이슈

def test_price_without_currency_is_currency_unknown(settings: Settings) -> None:
    assert issues_of(settings, {"unit_price": doc("unit_price", "120")}) == ["currency_unknown:currency"]
    assert issues_of(settings, {"unit_price": doc("unit_price", "120"), "currency": doc("currency", "$")}) == [
        "currency_unknown:currency"]


def test_currency_unknown_is_only_for_a_price(settings: Settings) -> None:
    assert issues_of(settings, {"currency": doc("currency", "$")}) == []
    assert issues_of(settings, {"quantity": doc("quantity", "10"), "amount": doc("amount", "100")}) == []
    assert issues_of(settings, {}) == []


@pytest.mark.parametrize("price", ["0", "0.00", "-5", "-0.01"])
def test_non_positive_price(settings: Settings, price: str) -> None:
    assert issues_of(settings, {"unit_price": doc("unit_price", price), "currency": doc("currency", "KRW")}) == [
        "price_not_positive:unit_price"]


def test_price_floor_comes_from_the_relation_constraint() -> None:
    assert q.price_floor(BASE) == Decimal(0)  # SUPPLIES.unitPrice.min_exclusive: 0


def test_amount_mismatch_needs_all_three_and_a_difference(settings: Settings) -> None:
    base = {"unit_price": doc("unit_price", "120"), "currency": doc("currency", "KRW"), "quantity": doc("quantity", "1,000")}
    assert issues_of(settings, {**base, "amount": doc("amount", "120,000")}) == []
    assert issues_of(settings, {**base, "amount": doc("amount", "132,000")}) == ["amount_mismatch:amount"]  # 부가세 10%
    assert issues_of(settings, {**base}) == []  # 금액이 없으면 보지 않는다
    assert issues_of(settings, {k: v for k, v in {**base, "amount": doc("amount", "1")}.items() if k != "quantity"}) == []


def test_amount_tolerance_is_relative_to_the_amount_from_settings(settings: Settings) -> None:
    ratio = settings.quote.amount_tolerance_ratio
    base = {"unit_price": doc("unit_price", "100"), "currency": doc("currency", "KRW"), "quantity": doc("quantity", "100")}
    inside = str(Decimal(10000) * (1 + Decimal(str(ratio)) / 2))
    outside = str(Decimal(10000) * (1 + Decimal(str(ratio)) * 3))
    assert issues_of(settings, {**base, "amount": doc("amount", inside)}) == []
    assert issues_of(settings, {**base, "amount": doc("amount", outside)}) == ["amount_mismatch:amount"]


def test_unreadable_number_is_a_format_issue_at_the_ontology_level(settings: Settings) -> None:
    quote, _ = normalized(settings, {"unit_price": doc("unit_price", "협의")})
    found = q.quote_issues(quote, BASE, settings.quote.amount_tolerance_ratio)
    assert [(i["code"], i["prop_key"], i["level"]) for i in found] == [("format", "unit_price", BASE.severity_defaults["format"])]


def test_issue_levels_come_from_settings(settings: Settings) -> None:
    quote, _ = normalized(settings, {"unit_price": doc("unit_price", "-1"), "quantity": doc("quantity", "2"),
                                     "amount": doc("amount", "9")})
    levels = {i["code"]: i["level"] for i in q.quote_issues(quote, BASE, settings.quote.amount_tolerance_ratio)}
    assert levels == {"currency_unknown": settings.issue_levels["currency_unknown"],
                      "price_not_positive": settings.issue_levels["price_not_positive"],
                      "amount_mismatch": settings.issue_levels["amount_mismatch"]}
    assert (levels["currency_unknown"], levels["price_not_positive"], levels["amount_mismatch"]) == ("error", "error", "warning")


# ---------------------------------------------------------------- 협력사 이름 → 코드

@pytest.mark.parametrize(("name", "code"), [
    ("SupplierA", "SupplierA"), ("supplier-a", "SupplierA"), ("  SUPPLIER A ", "SupplierA"), ("가상 협력사 B", "SupplierB"),
    ("가상협력사b", "SupplierB"), ("가상 협력사 C", None), ("", None), (None, None), ("---", None),
])
def test_match_supplier(name: str | None, code: str | None) -> None:
    assert q.match_supplier(name, SUPPLIERS) == code


def test_match_supplier_refuses_an_ambiguous_name() -> None:
    twins = [{"code": "X1", "name": "한화"}, {"code": "X2", "name": "한화"}]
    assert q.match_supplier("한화", twins) is None
    assert q.match_supplier("X1", twins) == "X1"
