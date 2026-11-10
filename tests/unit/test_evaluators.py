"""평가자 5종(PRD 12절, Step 9). 일부러 틀린 출력에 점수가 내려가는지."""

from __future__ import annotations

from typing import Any

import pytest

from eval.build_dataset import gold_examples
from eval.evaluators import (
    class_match,
    duplicate_verdict_accuracy,
    issue_f1,
    no_fabrication,
    prop_accuracy,
)

EXAMPLES = {e["metadata"]["spec"]: e for e in gold_examples()}


def perfect(ref: dict[str, Any]) -> dict[str, Any]:
    return {"class_code": ref["class_code"], "props": dict(ref["props"]), "issue_codes": list(ref["expected_issue_codes"]),
            "duplicate_of": ref["duplicate_of"], "duplicate_verdict": ref["duplicate_verdict"]}


def score(result: dict[str, Any], key: str) -> float:
    rows = result.get("results", [result])
    return next(r["score"] for r in rows if r["key"] == key)


def test_dataset_has_twelve_specs_without_checkpoints() -> None:
    assert len(EXAMPLES) == 12  # 단일 형식 12(spec_11 스프링핀은 KAN-115, spec_12~14 나비·톱니와셔는 KAN-121)
    for e in EXAMPLES.values():
        assert set(e["outputs"]) == {"class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict"}
        assert set(e["inputs"]) == {"source_path", "supplier", "supplier_part_no"}


@pytest.mark.parametrize("spec", sorted(EXAMPLES))
def test_perfect_output_scores_full(spec: str) -> None:
    ref = EXAMPLES[spec]["outputs"]
    out = perfect(ref)
    assert score(class_match(out, ref), "class_match") == 1.0
    assert score(prop_accuracy(out, ref), "prop_accuracy") == 1.0
    assert score(issue_f1(out, ref), "issue_f1") == 1.0
    assert score(duplicate_verdict_accuracy(out, ref), "duplicate_verdict_accuracy") == 1.0
    assert score(no_fabrication(out, ref), "no_fabrication") == 0.0


def test_wrong_output_scores_low() -> None:
    ref = EXAMPLES["spec_02_hexbolt_variant"]["outputs"]
    out = {"class_code": "HexFlangeBolt", "props": {**ref["props"], "threadSize": "M10", "length": 31},
           "issue_codes": ["format:threadSize"], "duplicate_of": None, "duplicate_verdict": None}
    assert score(class_match(out, ref), "class_match") == 0.0
    acc = prop_accuracy(out, ref)
    assert score(acc, "prop_accuracy") == pytest.approx((len(ref["props"]) - 2) / len(ref["props"]))  # 둘만 틀림
    assert score(acc, "prop:threadSize") == 0.0 and score(acc, "prop:material") == 1.0
    assert score(issue_f1(out, ref), "issue_f1") == 0.0
    assert score(duplicate_verdict_accuracy(out, ref), "duplicate_verdict_accuracy") == 0.0


def test_value_for_gold_null_is_fabrication() -> None:
    ref = EXAMPLES["spec_03_bom_sts"]["outputs"]
    nulls = [k for k, v in ref["props"].items() if v is None]
    assert nulls  # material(모호)·strengthGrade(표기 없음)
    out = perfect(ref)
    out["props"][nulls[0]] = "SUS304"
    assert score(no_fabrication(out, ref), "no_fabrication") == pytest.approx(1 / len(nulls))
    assert score(prop_accuracy(out, ref), "prop_accuracy") < 1.0


def test_everything_duplicate_of_b10234_is_penalised() -> None:
    always = [duplicate_verdict_accuracy({"duplicate_of": "P-00000000001", "duplicate_verdict": "confirmed"}, e["outputs"])["score"]
              for e in EXAMPLES.values()]
    assert sum(always) / len(always) <= 0.25  # spec_05만 맞다


def test_numbers_compare_by_value_not_type() -> None:
    ref = {"props": {"length": 30}}
    assert score(prop_accuracy({"props": {"length": 30.0}}, ref), "prop_accuracy") == 1.0
    assert score(prop_accuracy({"props": {"length": "30"}}, ref), "prop_accuracy") == 0.0


def test_low_confidence_spec_expects_no_props() -> None:
    ref = EXAMPLES["spec_07_not_a_part"]["outputs"]
    assert ref["props"] == {}
    assert score(prop_accuracy({"props": {}}, ref), "prop_accuracy") == 1.0
    assert score(prop_accuracy({"props": {"length": 3}}, ref), "prop_accuracy") == 0.0


def test_fields_missing_from_the_answer_are_not_scored() -> None:
    """KAN-113 data/gold_kan113은 이슈 코드·중복 판정 기대값을 적지 않는다. 그 평가자는 점수를 내지 않는다."""
    from eval.evaluators import duplicate_verdict_accuracy, issue_f1

    out = {"issue_codes": ["low_confidence:-"], "duplicate_of": "P-00000000001", "duplicate_verdict": "confirmed"}
    ref = {"class_code": "HexBolt", "props": {}, "same_part_as": None}
    assert issue_f1(out, ref)["score"] is None
    assert duplicate_verdict_accuracy(out, ref)["score"] is None
