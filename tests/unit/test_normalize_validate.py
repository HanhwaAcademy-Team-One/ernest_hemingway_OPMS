"""normalize·validate 노드(PRD 7절, Step 6). 규칙은 tests/fixtures/ontology, LLM·Neo4j 없이 노드 함수를 직접 부른다."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Literal

import pytest
from langgraph.runtime import Runtime

from registry.context import RegistryContext
from registry.nodes.normalize import normalize
from registry.nodes.validate import validate
from registry.state import PropValue
from tests.ontology_util import BASE, FakeOntologySource, compile_dir, copy_fixture, edit_yaml, set_version

Presence = Literal["stated", "stated_none", "not_found"]


def pv(key: str, value: str | float | None, unit: str | None = None, *, presence: Presence = "stated",
       method: Literal["llm", "human"] = "llm", block: str | None = "b1") -> PropValue:
    raw = None if value is None else str(value)
    return {"prop_key": key, "value": value, "unit": unit, "raw_value": raw, "raw_unit": unit, "candidates": None,
            "presence": presence if value is not None or presence != "stated" else "not_found",
            "evidence": {"raw_text": raw, "block_id": block, "methods": [method], "confidence": 0.9, "trace_id": None,
                         "note": None}}


def state_of(*props: PropValue, class_code: str = "HexBolt", **extra: Any) -> dict[str, Any]:
    return {"ontology_version": BASE.version, "class_code": class_code, "property_specs": BASE.property_specs(class_code),
            "extracted": {p["prop_key"]: p for p in props}, "blocks": [], **extra}


def run_normalize(ctx: RegistryContext, state: dict[str, Any]) -> dict[str, Any]:
    out = normalize(state, Runtime(context=ctx))
    return {**state, **out, "issues_by_stage": {**state.get("issues_by_stage", {}), **out["issues_by_stage"]}}


def run_both(ctx: RegistryContext, state: dict[str, Any]) -> dict[str, Any]:
    state = run_normalize(ctx, state)
    out = validate(state, Runtime(context=ctx))
    return {**state, **out, "issues_by_stage": {**state["issues_by_stage"], **out["issues_by_stage"]}}


def codes(state: dict[str, Any], stage: str) -> list[str]:
    return sorted(f"{i['code']}:{i['prop_key'] or '-'}" for i in state["issues_by_stage"][stage])


# ---------------------------------------------------------------------------- decimal


def test_inch_length_is_converted_and_keeps_raw(ctx: RegistryContext) -> None:
    out = run_normalize(ctx, state_of(pv("length", "0.98", "inch"), class_code="HexFlangeBolt"))
    length = out["normalized"]["length"]
    assert (length["value"], length["unit"]) == (24.89, "mm")
    assert (length["raw_value"], length["raw_unit"]) == ("0.98", "inch")
    assert length["evidence"]["methods"] == ["llm", "code"]
    assert codes(out, "normalize") == []


@pytest.mark.parametrize(("text", "unit", "expected"), [("L=30mm", None, 30.0), ("30.0", None, 30.0),
                                                        ("30 mm", None, 30.0), ("3 cm", None, 30.0), ("30", "mm", 30.0)])
def test_decimal_text_forms(ctx: RegistryContext, text: str, unit: str | None, expected: float) -> None:
    out = run_normalize(ctx, state_of(pv("length", text, unit)))
    assert (out["normalized"]["length"]["value"], out["normalized"]["length"]["unit"]) == (expected, "mm")
    assert codes(out, "normalize") == []


def test_missing_unit_is_assumed_quietly_only_for_assume_unit(ctx: RegistryContext) -> None:
    out = run_normalize(ctx, state_of(pv("length", "400"), pv("pitch", "1.5"), pv("widthAcrossFlats", "13")))
    assert codes(out, "normalize") == ["unit_assumed:widthAcrossFlats"]
    for key in ("length", "pitch", "widthAcrossFlats"):
        assert out["normalized"][key]["unit"] == "mm"
        assert "기준 단위" in out["normalized"][key]["evidence"]["note"]


def test_unconvertible_unit_blocks_without_missing_required(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("length", "30 furlong", method="human")))
    assert codes(out, "normalize") == ["unit_unconvertible:length"]
    assert out["normalized"]["length"]["value"] is None and out["normalized"]["length"]["raw_value"] == "30 furlong"
    assert "missing_required:length" not in codes(out, "validate")


def test_text_that_is_not_a_number_is_left_for_format(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("length", "thirty")))
    assert out["normalized"]["length"]["value"] == "thirty"
    assert "format:length" in codes(out, "validate")


def test_too_many_integer_digits_is_format_without_exception(ctx: RegistryContext) -> None:
    """BUG-003: 정수부 16자리 이상은 숫자로 읽지 않고(예외 없음) 기존 validate format이 알린다. 새 이슈 코드는 없다."""
    for text in ("1" + "0" * 15, "1" + "0" * 26 + " mm"):
        out = run_both(ctx, state_of(pv("length", text)))
        length = out["normalized"]["length"]
        assert (length["value"], length["raw_value"]) == (text, text)
        assert "정수부가 15자리를 넘어" in length["evidence"]["note"]
        assert codes(out, "normalize") == []
        formats = [i["message"] for i in out["issues_by_stage"]["validate"] if i["code"] == "format"]
        assert formats == [f"길이 '{text}'이(가) 숫자가 아닙니다"]


@pytest.mark.parametrize(("text", "unit"), [("1/2", "inch"), ("1,000", "mm"), ("30~35", "mm"), ("3 cm", "mm")])
def test_decimal_with_text_left_after_the_number_is_format_and_retried(ctx: RegistryContext, text: str, unit: str) -> None:
    """추출이 값과 단위를 나눠 준 경우: 숫자 뒤 글자를 버리고 첫 숫자만 읽으면 1/2 inch가 25.4 mm가 된다.
    원문을 두고 format으로 알리며(재추출 대상), 값·단위 원문은 그대로 남는다."""
    out = run_both(ctx, state_of(pv("length", text, unit)))
    length = out["normalized"]["length"]
    assert (length["value"], length["unit"]) == (text, None)
    assert (length["raw_value"], length["raw_unit"]) == (text, unit)
    assert "숫자로 읽지 않았습니다" in length["evidence"]["note"]
    assert codes(out, "normalize") == [] and "format:length" in codes(out, "validate")
    assert out["retry_targets"] == ["length"]


def test_decimal_over_max_value_length_is_format_not_a_truncated_number(ctx: RegistryContext) -> None:
    """상한(normalize.max_value_length)을 넘는 값을 잘라 읽으면 inch가 사라져 1.5 mm가 된다. 원문을 두고 format으로 알린다."""
    text = "Overall nominal length measured from under the head to tip: 1.5 inch"
    out = run_both(ctx, state_of(pv("length", text)))
    assert (out["normalized"]["length"]["value"], out["normalized"]["length"]["unit"]) == (text, None)
    assert "format:length" in codes(out, "validate")


# ---------------------------------------------------------------------------- string


def test_thread_size_in_mm_is_inferred_not_format(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("threadSize", "8mm")))
    assert out["normalized"]["threadSize"]["value"] == "M8"
    assert out["normalized"]["threadSize"]["raw_value"] == "8mm"
    assert codes(out, "normalize") == ["inferred:threadSize"]
    assert "format:threadSize" not in codes(out, "validate")


def test_lowercase_thread_size_is_not_inferred(ctx: RegistryContext) -> None:
    out = run_normalize(ctx, state_of(pv("threadSize", "m 8")))
    assert out["normalized"]["threadSize"]["value"] == "M8" and codes(out, "normalize") == []


def test_string_is_nfkc_and_space_cleaned(ctx: RegistryContext) -> None:
    out = run_normalize(ctx, state_of(pv("strengthGrade", " Ａ2-70  ")))
    assert out["normalized"]["strengthGrade"]["value"] == "A2-70"


# ---------------------------------------------------------------------------- stated_none, null 표기


@pytest.mark.parametrize("text", ["없음", "-"])
def test_stated_none_concept_is_the_none_concept(ctx: RegistryContext, text: str) -> None:
    out = run_normalize(ctx, state_of(pv("surfaceTreatment", text, presence="stated_none")))
    assert out["normalized"]["surfaceTreatment"]["value"] == "Plain"
    assert out["normalized"]["surfaceTreatment"]["raw_value"] == text


def test_null_token_string_is_null_and_still_missing(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("strengthGrade", "None")))
    grade = out["normalized"]["strengthGrade"]
    assert grade["value"] is None and grade["raw_value"] is None and "null 표기" in grade["evidence"]["note"]
    assert "missing_required:strengthGrade" in codes(out, "validate")


@pytest.mark.parametrize("text", ["Na2", "None304", "n/a-1"])
def test_partial_null_token_is_kept(ctx: RegistryContext, text: str) -> None:
    out = run_normalize(ctx, state_of(pv("strengthGrade", text)))
    assert out["normalized"]["strengthGrade"]["value"] == text


# ---------------------------------------------------------------------------- concept


@pytest.mark.parametrize(("text", "code"), [("STS304", "SUS304"), ("Stainless 304", "SUS304"), ("Zn", "ZincPlated"),
                                            ("아연도금", "ZincPlated")])
def test_concept_terms_resolve_to_codes(ctx: RegistryContext, text: str, code: str) -> None:
    key = "surfaceTreatment" if code.startswith("Zinc") else "material"
    out = run_normalize(ctx, state_of(pv(key, text)))
    assert out["normalized"][key]["value"] == code and out["normalized"][key]["candidates"] is None


@pytest.mark.parametrize("text", ["STS", "Stainless"])
def test_ambiguous_concept_keeps_candidates_and_is_unresolved(ctx: RegistryContext, text: str) -> None:
    out = run_both(ctx, state_of(pv("material", text, method="human")))
    material = out["normalized"]["material"]
    assert material["value"] is None and material["raw_value"] == text
    assert material["candidates"] == ["SUS304", "SUS316"]
    assert codes(out, "normalize") == ["ambiguous:material"]
    assert "unresolved_concept:material" in codes(out, "validate")


def test_unknown_concept_text_is_unresolved_without_normalize_issue(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("material", "SUS999")))
    assert out["normalized"]["material"]["value"] is None and out["normalized"]["material"]["candidates"] is None
    assert codes(out, "normalize") == []
    assert "unresolved_concept:material" in codes(out, "validate")


def test_human_values_go_through_the_same_rules(ctx: RegistryContext) -> None:
    state = state_of(pv("length", "30", "mm"), overrides={"length": pv("length", 2, method="human")})
    out = run_both(ctx, state)
    length = out["normalized"]["length"]
    assert (length["value"], length["raw_value"]) == (2.0, "2")
    assert length["evidence"]["methods"] == ["human", "code"]
    assert "out_of_range:length" in codes(out, "validate")


def test_human_blank_concept_is_not_the_none_concept(ctx: RegistryContext) -> None:
    """D24: 검토자가 비운 개념형 칸(null, not_found)은 is_none 개념(Plain)으로 채우지 않고 필수값 누락으로 남긴다.
    원문의 '해당 없음'(LLM stated_none → Plain)은 test_stated_none_concept_is_the_none_concept가 본다."""
    blank = pv("surfaceTreatment", None, presence="not_found", method="human", block=None)
    out = run_both(ctx, state_of(pv("surfaceTreatment", "Zn"), overrides={"surfaceTreatment": blank}))
    treatment = out["normalized"]["surfaceTreatment"]
    assert treatment["value"] is None and treatment["presence"] == "not_found"
    assert treatment["evidence"]["methods"][0] == "human"
    assert "missing_required:surfaceTreatment" in codes(out, "validate")


def test_property_outside_the_specs_passes_through_to_unknown_property(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("flangeDiameter", "17", "mm")))  # HexBolt에는 없는 속성
    assert out["normalized"]["flangeDiameter"]["value"] == "17"
    assert "unknown_property:flangeDiameter" in codes(out, "validate")


# ---------------------------------------------------------------------------- validate: class_inconsistent, 재추출 대상


def test_class_inconsistent_only_when_distinguishing_property_is_optional(ctx: RegistryContext,
                                                                         tmp_path: Path) -> None:
    src = copy_fixture(tmp_path / "ontology")  # HexFlangeBolt의 flangeDiameter를 선택 속성으로 바꾼 임시 원본
    edit_yaml(src / "constraints.yaml",
              lambda d: d["constraints"]["HexFlangeBolt"]["flangeDiameter"].__setitem__("required", False))
    set_version(src, "0.3.9")
    snapshot = compile_dir(src)
    optional_ctx = dataclasses.replace(ctx, ontology=FakeOntologySource(current="0.3.9", versions={"0.3.9": snapshot}))
    props = [pv("threadSize", "M8"), pv("length", "25"), pv("material", "SUS304"), pv("surfaceTreatment", "Zn"),
             pv("strengthGrade", "A2-70"), pv("pitch", "1.25"),
             pv("threadDirection", None)]  # 추출이 못 찾음으로 돌려준 나사 방향 → 관례로 오른나사(KAN-126)
    optional = run_both(optional_ctx, {**state_of(*props, class_code="HexFlangeBolt"), "ontology_version": "0.3.9",
                                       "property_specs": snapshot.property_specs("HexFlangeBolt")})
    assert codes(optional, "validate") == ["class_inconsistent:flangeDiameter"]
    assert optional["issues_by_stage"]["validate"][0]["level"] == "warning"
    required = run_both(ctx, state_of(*props, class_code="HexFlangeBolt"))
    assert codes(required, "validate") == ["missing_required:flangeDiameter"]


SEEN = [{"block_id": "b9", "kind": "text", "text": "※ 강도 구분: A4-80", "page": None, "sheet": None, "cell": None}]
COMPLETE = [pv("threadSize", "M10"), pv("length", "50"), pv("material", "SUS316"), pv("surfaceTreatment", "Zn")]


def test_missing_required_is_retried_only_when_the_document_mentions_it(ctx: RegistryContext) -> None:
    seen = run_both(ctx, state_of(*COMPLETE, blocks=SEEN, retry_count=0))
    assert seen["retry_targets"] == ["strengthGrade"]
    unseen = run_both(ctx, state_of(*COMPLETE, retry_count=0))
    assert "missing_required:strengthGrade" in codes(unseen, "validate") and unseen["retry_targets"] == []


@pytest.mark.parametrize("extra", [{"retry_count": 1}, {"overrides": {"length": pv("length", "50", method="human")}}])
def test_no_retry_after_max_retry_or_human_values(ctx: RegistryContext, extra: dict[str, Any]) -> None:
    out = run_both(ctx, state_of(*COMPLETE, blocks=SEEN, **extra))
    assert "missing_required:strengthGrade" in codes(out, "validate") and out["retry_targets"] == []


def test_format_errors_and_evidence_mismatch_warnings_are_retried(ctx: RegistryContext) -> None:
    mismatch = {"stage": "extract", "level": "warning", "prop_key": "surfaceTreatment", "code": "evidence_mismatch",
                "message": "", "data": None}
    state = state_of(pv("threadSize", "M10"), pv("length", "fifty"), pv("material", "SUS316"),
                     pv("surfaceTreatment", "Zn"), pv("strengthGrade", "A4-80"),
                     issues_by_stage={"extract": [mismatch]}, retry_count=0)
    assert run_both(ctx, state)["retry_targets"] == ["length", "surfaceTreatment"]


def test_unresolved_concept_and_out_of_range_are_not_retried(ctx: RegistryContext) -> None:
    out = run_both(ctx, state_of(pv("threadSize", "M10"), pv("length", "2"), pv("material", "STS"),
                                 pv("surfaceTreatment", "Zn"), pv("strengthGrade", "A4-80"), retry_count=0))
    assert {"out_of_range:length", "unresolved_concept:material"} <= set(codes(out, "validate"))
    assert out["retry_targets"] == []
