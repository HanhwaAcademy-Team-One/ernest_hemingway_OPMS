"""적합성 판정의 문장 틀(fit_text): 모든 이유 코드·판정·연산자에 작업자용 문장이 있고, 계약의 닫힌 집합과 같다."""

from __future__ import annotations

import inspect
import typing

import pytest

from registry import contracts as c
from registry.fit_text import REASON_TEXTS, SHORTFALL_TEXTS, VERDICT_TEXTS, number, reason_text, rule_labels
from registry.ontology.compiled import CompiledOntology
from registry.ontology.rules import fit_check
from registry.ontology.rules.fit_check import FitReason, judge
from tests.fit_util import CONTEXT_RULE, STACK_RULE, context_rule, fit_snapshot, stack_rule


@pytest.fixture(scope="module")
def fit(tmp_path_factory: pytest.TempPathFactory) -> CompiledOntology:
    return fit_snapshot(tmp_path_factory.mktemp("fit") / "o", context_rule(), stack_rule())


def test_the_reason_codes_are_a_closed_set_shared_with_the_contract() -> None:
    assert typing.get_args(c.FitReasonCode) == fit_check.REASON_CODES == typing.get_args(fit_check.ReasonCode)
    assert typing.get_args(c.FitVerdict) == typing.get_args(fit_check.Verdict)
    assert typing.get_args(c.FitOp) == fit_check.OPS == typing.get_args(fit_check.Op)
    assert typing.get_args(c.FitReasonView.model_fields["code"].annotation) == fit_check.REASON_CODES


def test_every_reason_code_has_a_sentence() -> None:
    assert set(REASON_TEXTS) == set(fit_check.REASON_CODES)
    assert all(text for code, text in REASON_TEXTS.items() if code != "shortfall")   # shortfall은 연산자별 틀


def test_every_operator_has_a_shortfall_sentence() -> None:
    assert set(SHORTFALL_TEXTS) == set(fit_check.OPS)
    assert all(SHORTFALL_TEXTS.values())


def test_every_verdict_has_a_sentence() -> None:
    assert set(VERDICT_TEXTS) == set(typing.get_args(fit_check.Verdict))
    assert all(VERDICT_TEXTS.values())


def test_every_sentence_is_plain_korean_without_leftover_placeholders(fit: CompiledOntology) -> None:
    """어떤 코드·연산자도 틀의 자리가 남지 않고 한글 문장으로 나온다. 규칙이 없는 이유(no_rule)도 같다."""
    spec = fit_check.fit_specs(fit)[0][1]
    labels = rule_labels(fit, spec)
    reasons = [FitReason(code, "length", "left", 16.0, 16.0, 18.0, -2.0) for code in fit_check.REASON_CODES
               if code != "no_rule"]
    texts = [reason_text(r, spec, labels) for r in reasons]
    texts += [reason_text(FitReason("shortfall", "length", "left", 16.0, 16.0, 16.0, -1.0), spec.model_copy(update={"op": op}),
                          labels) for op in fit_check.OPS]
    texts.append(reason_text(FitReason("no_rule"), None, None, "와셔"))
    for text in texts:
        assert "{" not in text and "}" not in text, text
        assert any("가" <= ch <= "힣" for ch in text), text


def test_shortfall_sentence_names_the_labels_and_numbers(fit: CompiledOntology) -> None:
    spec = fit_check.fit_specs(fit)[0][1]
    assert fit_check.fit_specs(fit)[0][0] == CONTEXT_RULE
    result = judge(spec, fit_check.Operand(16.0), fit_check.Operand(16.0))
    text = reason_text(result.reasons[0], spec, rule_labels(fit, spec))
    assert text == "볼트 길이 16 mm은(는) 18 mm 이상이어야 하는데 2 mm 모자랍니다(홈 깊이 16 mm + 여유 2 mm)"


def test_class_based_labels_name_both_classes(fit: CompiledOntology) -> None:
    spec = dict(fit_check.fit_specs(fit))[STACK_RULE]
    labels = rule_labels(fit, spec)
    assert (labels.left, labels.right, labels.unit) == ("볼트 길이", "와셔 두께", "mm")


@pytest.mark.parametrize(("value", "text"), [(18.0, "18"), (0.5, "0.5"), (19.05, "19.05"), (100.0, "100"), (1e-05, "0.00001"),
                                              (123456789.0, "123456789"), (0.0, "0"), (-2.0, "-2")])
def test_numbers_have_no_trailing_zeros_or_exponent(value: float, text: str) -> None:
    assert number(value) == text


def test_the_text_never_takes_request_text() -> None:
    """문장 함수는 숫자와 스냅샷 라벨만 받는다(요청 원문을 받는 자리가 없다: 신뢰할 수 없는 입력)."""
    params = set(inspect.signature(reason_text).parameters)
    assert params == {"reason", "spec", "labels", "class_label"}
