"""값 정규화 순수 함수(registry.normalizing, CR-005 PS4). 노드 없이 tests/fixtures/ontology 스냅샷으로 직접 부른다."""

from __future__ import annotations

from typing import Any

import pytest

from registry.config import NormalizeSettings, Settings
from registry.normalizing import (clean_text, is_null_token, normalize_concept, normalize_decimal, normalize_string,
                                  round_value)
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
