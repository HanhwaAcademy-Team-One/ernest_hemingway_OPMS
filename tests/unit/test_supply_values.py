"""협력사 단가·통화·코드의 저장 정규형(supply.py, KAN-supplier-price 3·6절). 두 저장소가 같은 문자열을 저장·비교하는 근거다."""

from __future__ import annotations

from decimal import Decimal

import pytest

from registry.stores.product_repo import SupplyWrite
from registry.supply import (
    MAX_PRICE_FRACTION_DIGITS, MAX_PRICE_INTEGER_DIGITS, InvalidSupplyValue, check_supplier_code, check_supplier_name,
    normalize_currency, normalize_unit_price,
)


@pytest.mark.parametrize(("given", "expected"), [
    ("120", "120"),  # 정수
    ("120.00", "120"),  # 후행 0과 소수점
    ("12.340", "12.34"),
    ("0.50", "0.5"),
    ("0.5", "0.5"),
    ("100", "100"),  # 정수의 0은 지우지 않는다
    ("1.2E+2", "120"),  # 지수 표기 입력
    ("1E3", "1000"),
    ("1.5e-3", "0.0015"),
    ("0", "0"),
    ("0.00", "0"),
    ("-0", "0"),  # 음의 0도 하나로
    ("  12.5 ", "12.5"),
    (Decimal("120.00"), "120"),
    (Decimal("1E+2"), "100"),
    (7, "7"),
    ("12345678901234567890.123456789", "12345678901234567890.123456789"),  # 컨텍스트 정밀도(28자리)를 넘는 큰 소수도 그대로
    ("1000000000000.100000000000", "1000000000000.1"),
])
def test_normalize_unit_price(given: Decimal | str | int, expected: str) -> None:
    assert normalize_unit_price(given) == expected


def test_normal_form_is_idempotent_and_equal_values_share_one_string() -> None:
    forms = {normalize_unit_price(v) for v in ("12.30", "12.3", Decimal("1.23E+1"), "0012.3000")}
    assert forms == {"12.3"}
    assert normalize_unit_price("12.3") == "12.3"


@pytest.mark.parametrize("given", [1.5, True, None, "abc", "", "1,000", "NaN", "Infinity", "-Infinity", "1E+999999999",
                                   "1E-999999999", "1" + "0" * MAX_PRICE_INTEGER_DIGITS, "0." + "0" * MAX_PRICE_FRACTION_DIGITS + "1"])
def test_normalize_unit_price_refuses(given: object) -> None:
    with pytest.raises(InvalidSupplyValue):
        normalize_unit_price(given)  # type: ignore[arg-type]


def test_limits_are_inclusive_at_the_edge() -> None:
    top = "9" * MAX_PRICE_INTEGER_DIGITS
    low = "0." + "0" * (MAX_PRICE_FRACTION_DIGITS - 1) + "1"
    assert normalize_unit_price(top) == top and normalize_unit_price(low) == low


def test_normalize_currency() -> None:
    assert normalize_currency("krw") == "KRW" and normalize_currency(" USD ") == "USD"
    for bad in ("", "   "):
        with pytest.raises(InvalidSupplyValue):
            normalize_currency(bad)


@pytest.mark.parametrize("code", ["SupplierA", "A-1", "협력사1", "a.b_c"])
def test_supplier_code_accepts(code: str) -> None:
    assert check_supplier_code(code) == code


@pytest.mark.parametrize("code", ["", " A", "A ", "A B", "A|B", "A\tB", "A\nB", "A\x00B"])
def test_supplier_code_refuses(code: str) -> None:
    with pytest.raises(InvalidSupplyValue):
        check_supplier_code(code)


def test_supplier_name_is_stripped_and_required() -> None:
    assert check_supplier_name("  가상 협력사 ") == "가상 협력사"
    with pytest.raises(InvalidSupplyValue):
        check_supplier_name("  ")


def test_supply_write_of_normalizes_and_direct_construction_requires_normal_form() -> None:
    w = SupplyWrite.of("SupplierA", "120.00", " krw ")
    assert (w.supplier, w.unit_price, w.currency, w.accept_change, w.source) == ("SupplierA", "120", "KRW", False, "document")
    assert SupplyWrite("SupplierA", "120", "KRW") == w
    for kwargs in ({"unit_price": "120.00", "currency": "KRW"}, {"unit_price": "120", "currency": "krw"},
                   {"unit_price": "120", "currency": "KRW", "source": "seed"}):
        with pytest.raises(InvalidSupplyValue):
            SupplyWrite(supplier="SupplierA", **kwargs)
    with pytest.raises(InvalidSupplyValue):
        SupplyWrite("A|B", "120", "KRW")
