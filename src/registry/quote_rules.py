"""견적(협력사·단가) 순수 규칙(KAN-supplier-price 5절). State와 스냅샷만 받는 함수라 노드가 변환·이슈 변환만 한다.

- 입력은 doc_quote(LLM이 읽은 원문 값)와 quote_overrides(사람 수정값, 원칙 5의 예외)다. 키는 unit_price·currency·quantity·amount.
- normalize_quote: quote_overrides > doc_quote를 키 단위로 병합해 정규화한다. 단가·수량·금액은 supply.normalize_unit_price의 정규형 문자열
  (float 금지), 통화는 온톨로지 스냅샷의 개념 코드 또는 None이다(원칙 14: 해소되지 않거나 모호한 원문은 raw_value와 candidates).
  통화 목록은 스냅샷에서 읽으므로 코드에 두지 않는다
- quote_issues: validate 단계 이슈. 단가가 있는데 통화를 못 정하면 currency_unknown, 단가가 양수가 아니면 price_not_positive,
  수량·단가·금액이 모두 있고 허용오차를 넘게 다르면 amount_mismatch. 등급은 settings.issue_levels, 허용오차는 settings.quote
- match_supplier: 문서에서 읽은 협력사 이름을 마스터 협력사 코드로 찾는다(코드 또는 이름이 정규화 후 하나로 일치할 때만)
가격은 부품 속성이 아니다. :Part·normalized·edits에 넣지 않고 중복 판정에도 쓰지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from registry.config import NormalizeSettings
from registry.issues import make_issue
from registry.normalizing import clean_text, is_null_token
from registry.ontology.compiled import CompiledOntology
from registry.ontology.terms import normalize_term
from registry.state import Issue, PropValue
from registry.supply import InvalidSupplyValue, normalize_unit_price

UNIT_PRICE = "unit_price"
CURRENCY = "currency"
QUANTITY = "quantity"
AMOUNT = "amount"
QUOTE_KEYS: tuple[str, ...] = (UNIT_PRICE, CURRENCY, QUANTITY, AMOUNT)
NUMERIC_KEYS: tuple[str, ...] = (UNIT_PRICE, QUANTITY, AMOUNT)
# 검토 화면의 표시 이름. 키는 State quote의 고정 키이고 온톨로지의 클래스·속성 이름이 아니다
QUOTE_LABELS: dict[str, str] = {UNIT_PRICE: "단가", CURRENCY: "통화", QUANTITY: "수량", AMOUNT: "금액"}

# 온톨로지의 이름. 통화는 속성 currency(체계 currency)로 해소하고, 단가의 하한은 저장형 관계 SUPPLIES의 속성 unitPrice 제약에서 읽는다
CURRENCY_PROP = "currency"
SUPPLY_RELATION = "SUPPLIES"
UNIT_PRICE_PROP = "unitPrice"

# 천 단위 쉼표는 허용하고 그 밖의 문자(통화 기호·단위)는 받지 않는다. '12,50'처럼 쉼표 뒤가 세 자리가 아니면 읽지 않는다(소수 쉼표인지 모른다)
_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")

QuoteResult = tuple[dict[str, PropValue], list[tuple[str, str, dict[str, Any] | None]]]


def raw_of(pv: PropValue) -> str | None:
    """정규화 전 값. 추출값은 raw_value = value, 사람 값은 raw_value = str(value)다."""
    if pv.get("raw_value") is not None:
        return pv["raw_value"]
    return None if pv.get("value") is None else str(pv["value"])


def merge_quote(doc_quote: Mapping[str, PropValue] | None, overrides: Mapping[str, PropValue] | None) -> dict[str, PropValue]:
    """사람 값이 문서 값을 키 단위로 덮는다. 순서는 QUOTE_KEYS다."""
    merged = {**(doc_quote or {}), **(overrides or {})}
    return {key: merged[key] for key in QUOTE_KEYS if key in merged}


def parse_number(text: str) -> str | None:
    """정규형 십진 문자열. 숫자로 읽을 수 없거나 저장 상한(supply)을 넘으면 None."""
    if _NUMBER.fullmatch(text) is None:
        return None
    try:
        return normalize_unit_price(text.replace(",", ""))
    except InvalidSupplyValue:
        return None


def _normalize_one(key: str, pv: PropValue, snapshot: CompiledOntology, cfg: NormalizeSettings,
                   ) -> tuple[str | None, list[str] | None, list[str], bool, list[tuple[str, str, dict[str, Any] | None]]]:
    """(값, 후보, 메모, null 표기, 이슈). 이슈는 (코드, 메시지, data)."""
    if pv["presence"] == "stated_none":
        return None, None, ["원문이 해당 없음을 명시"], False, []
    raw = raw_of(pv)
    if raw is None:
        return None, None, [], False, []
    text = clean_text(raw)
    if is_null_token(text, cfg):
        return None, None, [f"null 표기 '{text}'을(를) 값 없음으로 읽음"], True, []
    if key == CURRENCY:
        found = snapshot.resolve_term(CURRENCY_PROP, text)
        if found["code"] is not None:
            return found["code"], None, [], False, []
        if found["ambiguous"]:
            candidates = list(found["candidates"])
            return None, candidates, [], False, [
                ("ambiguous", f"통화 '{text}'은(는) {'·'.join(candidates)} 중 하나입니다", {"candidates": candidates})]
        return None, None, [], False, []
    if len(text) > cfg.max_value_length:
        return None, None, [f"{cfg.max_value_length}자를 넘어 숫자로 읽지 않았습니다"], False, []
    return parse_number(text), None, [], False, []


def normalize_quote(doc_quote: Mapping[str, PropValue] | None, overrides: Mapping[str, PropValue] | None,
                    snapshot: CompiledOntology, cfg: NormalizeSettings) -> QuoteResult:
    """quote와 normalize 단계 이슈 재료. raw_value·raw_unit에는 정규화 전 값을 남기고 methods에 "code"를 더한다."""
    quote: dict[str, PropValue] = {}
    issues: list[tuple[str, str, dict[str, Any] | None]] = []
    for key, pv in merge_quote(doc_quote, overrides).items():
        value, candidates, notes, null_token, found = _normalize_one(key, pv, snapshot, cfg)
        evidence = pv["evidence"]
        methods = evidence["methods"] if "code" in evidence["methods"] else [*evidence["methods"], "code"]
        note = "; ".join(n for n in [evidence.get("note"), *notes] if n) or None
        quote[key] = {"prop_key": key, "value": value, "unit": None, "raw_value": None if null_token else raw_of(pv),
                      "raw_unit": pv.get("raw_unit"), "candidates": candidates, "presence": pv["presence"],
                      "evidence": {**evidence, "methods": methods, "note": note}}
        issues += [(code, message, {**(data or {}), "quote_key": key}) for code, message, data in found]
    return quote, issues


def decimal_of(pv: Mapping[str, Any] | None) -> Decimal | None:
    """정규화한 숫자 값(정규형 문자열)을 Decimal로. 값이 없으면 None."""
    value = (pv or {}).get("value")
    return None if value is None else Decimal(str(value))


def price_floor(snapshot: CompiledOntology) -> Decimal:
    """단가가 이 값보다 커야 한다. 저장형 관계의 unitPrice 제약(min_exclusive)에서 읽고, 없으면 0(양수)이다."""
    for attr in snapshot.stored_relation_attributes(SUPPLY_RELATION):
        if attr["prop_key"] == UNIT_PRICE_PROP and attr["min_exclusive"] is not None:
            return Decimal(str(attr["min_exclusive"]))
    return Decimal(0)


def has_price(quote: Mapping[str, PropValue] | None) -> bool:
    return decimal_of((quote or {}).get(UNIT_PRICE)) is not None


def quote_issues(quote: Mapping[str, PropValue], snapshot: CompiledOntology, tolerance_ratio: float) -> list[Issue]:
    """validate 단계의 견적 이슈(순서: 형식, 통화, 단가, 금액)."""
    issues: list[Issue] = []
    format_level = snapshot.severity_defaults.get("format", "error")
    for key in NUMERIC_KEYS:  # 값이 적혀 있는데 숫자로 못 읽음
        pv = quote.get(key)
        if pv is not None and pv["presence"] == "stated" and pv["value"] is None and pv["raw_value"] is not None:
            issues.append(make_issue("validate", "format", key, f"견적의 {key} '{pv['raw_value']}'을(를) 숫자로 읽을 수 없습니다",
                                     level=format_level, data={"quote_key": key}))
    price = decimal_of(quote.get(UNIT_PRICE))
    currency = quote.get(CURRENCY)
    if price is not None and (currency is None or currency["value"] is None):
        raw = (currency or {}).get("raw_value")
        issues.append(make_issue("validate", "currency_unknown", CURRENCY,
                                 f"단가가 있으나 통화를 정할 수 없습니다{f'(원문 {raw!r})' if raw else '(문서에 통화가 없음)'}. 통화를 지정해 주세요",
                                 data={"raw_value": raw, "candidates": (currency or {}).get("candidates")}))
    floor = price_floor(snapshot)
    if price is not None and price <= floor:
        issues.append(make_issue("validate", "price_not_positive", UNIT_PRICE, f"단가 {quote[UNIT_PRICE]['value']}이(가) 양수가 아닙니다",
                                 data={"unit_price": quote[UNIT_PRICE]["value"]}))
    quantity, amount = decimal_of(quote.get(QUANTITY)), decimal_of(quote.get(AMOUNT))
    if price is not None and quantity is not None and amount is not None:
        expected = quantity * price
        if abs(expected - amount) > Decimal(str(tolerance_ratio)) * abs(amount):
            issues.append(make_issue(
                "validate", "amount_mismatch", AMOUNT, f"수량 {quantity} × 단가 {price} = {expected}인데 금액은 {amount}입니다",
                data={"quantity": str(quantity), "unit_price": str(price), "amount": str(amount), "expected": str(expected)}))
    return issues



def match_supplier(name: str | None, suppliers: Sequence[Mapping[str, Any]]) -> str | None:
    """문서에서 읽은 협력사 이름의 마스터 코드. 코드나 이름이 정규화(normalize_term) 후 일치하는 협력사가 정확히 하나일 때만 돌려준다."""
    key = normalize_term(name or "")
    if not key:
        return None
    codes = {str(s["code"]) for s in suppliers
             if key in (normalize_term(str(s["code"])), normalize_term(str(s.get("name") or "")))}
    return next(iter(codes)) if len(codes) == 1 else None
