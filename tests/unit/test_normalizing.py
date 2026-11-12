"""값 정규화 순수 함수(registry.normalizing, CR-005 PS4). 노드 없이 tests/fixtures/ontology 스냅샷으로 직접 부른다."""

from __future__ import annotations

import math
import sys
from decimal import localcontext
from typing import Any

import pytest

from registry.config import NormalizeSettings, Settings
from registry.normalizing import (MAX_DECIMAL_PLACES, MAX_INTEGER_DIGITS, TOO_LARGE_NOTE, clean_text,
                                  fits_round_context, is_null_token, is_too_large, normalize_concept, normalize_decimal,
                                  normalize_string, round_value)
from tests.ontology_util import BASE

SPECS = {s["prop_key"]: s for s in BASE.property_specs("HexBolt")}


@pytest.fixture
def cfg(settings: Settings) -> NormalizeSettings:
    return settings.normalize


def decimal(text: str, cfg: NormalizeSettings, key: str = "length", raw_unit: str | None = None,
            **spec_changes: Any) -> tuple[Any, Any, list[str], list[str]]:
    result = normalize_decimal(text, raw_unit, {**SPECS[key], **spec_changes}, BASE, cfg)
    return result.value, result.unit, [code for code, _, _ in result.issues], result.notes


# ---------------------------------------------------------------------------- 공통


def test_clean_text_is_nfkc_and_collapses_spaces() -> None:
    assert clean_text("  Ａ2-70 \t  x ") == "A2-70 x"


def test_null_token_is_case_insensitive_and_whole_value(cfg: NormalizeSettings) -> None:
    assert is_null_token("N/A", cfg) and is_null_token("None", cfg)
    assert not is_null_token("Na2", cfg)


def test_round_value_is_half_up() -> None:
    assert round_value(2.675, 2) == 2.68 and round_value(-0.125, 2) == -0.13


# ---------------------------------------------------------------------------- decimal


@pytest.mark.parametrize(("text", "raw_unit", "expected"), [("30 mm", None, 30.0), ("3 cm", None, 30.0),
                                                            ("L=30mm", None, 30.0), ("0.98", "inch", 24.89)])
def test_decimal_unit_conversion(cfg: NormalizeSettings, text: str, raw_unit: str | None, expected: float) -> None:
    assert decimal(text, cfg, raw_unit=raw_unit)[:3] == (expected, "mm", [])


@pytest.mark.parametrize(("text", "raw_unit"), [("1/2", "inch"), ("1-1/2", "inch"), ("½", "inch"), ("1,000", "mm"),
                                                ("30~35", "mm"), ("30-35", "mm"), ("30±0.5", "mm"), ("2x30", "mm"),
                                                ("3 cm", "mm"), ("30 mm", "inch")])
def test_decimal_with_text_left_after_the_number_is_not_read(cfg: NormalizeSettings, text: str, raw_unit: str) -> None:
    """단위를 따로 받은 값에서 숫자 뒤 글자를 버리고 첫 숫자만 읽지 않는다(1/2 inch가 25.4 mm가 되지 않는다)."""
    value, unit, issues, notes = decimal(clean_text(text), cfg, raw_unit=raw_unit)
    assert (value, unit, issues) == (clean_text(text), None, []) and "숫자로 읽지 않았습니다" in notes[0]


@pytest.mark.parametrize(("text", "raw_unit", "expected"), [("30mm", "mm", 30.0), ("30 (mm)", "mm", 30.0),
                                                            ("30.", "mm", 30.0), ('2"', "inch", 50.8),
                                                            ("1 in", "inch", 25.4), ("30 MM", "mm", 30.0)])
def test_decimal_with_the_same_unit_repeated_is_read(cfg: NormalizeSettings, text: str, raw_unit: str,
                                                     expected: float) -> None:
    """값에 붙은 단위가 따로 받은 단위와 같거나(표기·배율) 구두점뿐이면 전과 같이 읽는다."""
    assert decimal(text, cfg, raw_unit=raw_unit)[:3] == (expected, "mm", [])


def test_missing_unit_is_assumed_with_issue_only_without_assume_unit(cfg: NormalizeSettings) -> None:
    value, unit, issues, notes = decimal("13", cfg, key="widthAcrossFlats")
    assert (value, unit, issues) == (13.0, "mm", ["unit_assumed"]) and "기준 단위" in notes[0]
    assert decimal("30", cfg)[:3] == (30.0, "mm", [])


def test_unconvertible_unit_has_no_value(cfg: NormalizeSettings) -> None:
    assert decimal("30 furlong", cfg)[:3] == (None, None, ["unit_unconvertible"])


def test_decimal_without_canonical_unit_keeps_unit(cfg: NormalizeSettings) -> None:
    assert decimal("1.005 N", cfg, canonical_unit=None)[:3] == (1.01, "N", [])


def test_not_a_number_is_left_as_text(cfg: NormalizeSettings) -> None:
    assert decimal("thirty", cfg)[:3] == ("thirty", None, [])


# ---------------------------------------------------------------------------- concept


@pytest.mark.parametrize(("key", "text", "code"), [("material", "STS304", "SUS304"),
                                                   ("surfaceTreatment", "Zn", "ZincPlated")])
def test_concept_term_resolves_to_code(key: str, text: str, code: str) -> None:
    result = normalize_concept(text, SPECS[key], BASE)
    assert (result.value, result.candidates, result.issues) == (code, None, [])


def test_ambiguous_concept_keeps_candidates() -> None:
    result = normalize_concept("STS", SPECS["material"], BASE)
    assert result.value is None and result.candidates == ["SUS304", "SUS316"]
    assert [code for code, _, _ in result.issues] == ["ambiguous"]


def test_unknown_concept_is_none_without_issue() -> None:
    result = normalize_concept("SUS999", SPECS["material"], BASE)
    assert (result.value, result.candidates, result.issues) == (None, None, [])


# ---------------------------------------------------------------------------- string


def test_string_matching_pattern_is_kept() -> None:
    assert normalize_string("M8", SPECS["threadSize"], BASE).value == "M8"


def test_value_pattern_inference() -> None:
    result = normalize_string("8mm", SPECS["threadSize"], BASE)
    assert result.value == "M8" and [code for code, _, _ in result.issues] == ["inferred"] and result.notes


def test_string_not_matching_any_pattern_is_left_for_format() -> None:
    result = normalize_string("eight", SPECS["threadSize"], BASE)
    assert (result.value, result.issues) == ("eight", [])


# ---------------------------------------------------------------------------- 큰 수(BUG-003, PS21)

TOO_LARGE = 10**MAX_INTEGER_DIGITS  # 정수부 16자리의 가장 작은 값


def test_integer_digit_limit_is_the_float_digit_count() -> None:
    assert MAX_INTEGER_DIGITS == sys.float_info.dig == 15


@pytest.mark.parametrize(("text", "expected"), [("999999999999999", 999999999999999.0),
                                                ("-999999999999999 mm", -999999999999999.0),
                                                ("0000000000000001234.5", 1234.5),  # 앞 0은 자릿수가 아니다
                                                ("999999999999 m", 999999999999000.0)])  # 변환 뒤 15자리
def test_up_to_15_integer_digits_is_a_number(cfg: NormalizeSettings, text: str, expected: float) -> None:
    assert decimal(text, cfg)[:3] == (expected, "mm", [])


@pytest.mark.parametrize("text", [str(TOO_LARGE), f"-{TOO_LARGE} mm", "1" + "0" * 26 + " mm", "9" * 64,
                                  "99999999999999 m",  # 정수부 14자리 m → mm 17자리
                                  "1000000000000 m",  # 변환 뒤 정확히 10**15
                                  "999999999999999 m"])
def test_over_15_integer_digits_is_left_as_text(cfg: NormalizeSettings, text: str) -> None:
    value, unit, issues, notes = decimal(text, cfg)
    assert (value, unit, issues) == (text, None, [])  # 원문 그대로. validate가 format으로 알린다
    assert notes == [TOO_LARGE_NOTE] and "15자리" in TOO_LARGE_NOTE


def test_large_number_without_canonical_unit_is_left_as_text(cfg: NormalizeSettings) -> None:
    assert decimal(f"{TOO_LARGE} N", cfg, canonical_unit=None)[:3] == (f"{TOO_LARGE} N", None, [])


@pytest.mark.parametrize("value", [float(TOO_LARGE), -float(TOO_LARGE), 1e300, math.inf, -math.inf, math.nan])
def test_is_too_large_by_number_not_string(value: float) -> None:
    assert is_too_large(value)


@pytest.mark.parametrize("value", [999999999999999.0, -999999999999999.0, 0.0, 1e-300])
def test_is_not_too_large(value: float) -> None:
    assert not is_too_large(value)


def test_round_value_does_not_depend_on_thread_context() -> None:
    with localcontext() as local:
        local.prec = 3  # 스레드 문맥을 바꿔도 반올림 정밀도는 ROUND_CONTEXT가 정한다
        assert round_value(123456.789, 2) == 123456.79
        assert round_value(999999999999999.9, 0) == float(TOO_LARGE)  # 올림수로 16자리가 되어도 예외 없음
        assert round_value(999999999999999.9, MAX_DECIMAL_PLACES) == 999999999999999.9


def test_round_context_fits_max_decimal_places() -> None:
    assert fits_round_context(MAX_DECIMAL_PLACES) and fits_round_context(0)
    assert not fits_round_context(MAX_DECIMAL_PLACES + 1)


# ---------------------------------------------------------------------------- 길이 상한(max_value_length)

LONG_LABEL = "Overall nominal length measured from under the head to tip"


@pytest.mark.parametrize("text", [f"{LONG_LABEL}: 1.5 inch", f"{LONG_LABEL}: 125 mm", f"{LONG_LABEL} e: 125 mm"])
def test_decimal_over_max_value_length_is_left_as_text_not_truncated(cfg: NormalizeSettings, text: str) -> None:
    """상한을 넘는 원문은 잘라 읽지 않는다(잘리면 단위·숫자가 사라진 값이 된다). 원문 그대로 두고 validate가 format으로 알린다."""
    assert len(text) > cfg.max_value_length
    assert decimal(text, cfg)[:3] == (text, None, [])


def test_decimal_at_max_value_length_is_read(cfg: NormalizeSettings) -> None:
    tail = ": 125 mm"
    text = "L" * (cfg.max_value_length - len(tail)) + tail
    assert decimal(text, cfg)[:3] == (125.0, "mm", [])
