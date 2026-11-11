"""fit_check 규칙(부품 간 속성 비교: 볼트 길이 >= 홈 깊이 + 여유). 규칙 컴파일 오류와 판정을 LLM·Neo4j 없이 확인한다.
규칙의 숫자는 모두 시험용 가정이다(출처·담당자 미지정). 실제 ontology/는 바꾸지 않고 기준 사본에 규칙을 얹어 쓴다(tests/fit_util)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology.compile import CompileError
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import diff_compiled
from registry.ontology.loader import graph_rows
from registry.ontology.rules import fit_check
from registry.ontology.rules.base import is_declarative, plugins
from registry.ontology.rules.fit_check import Operand, Spec, judge, judge_fit
from tests.fit_util import CONTEXT_RULE, STACK_RULE, add_rules, context_rule, fit_snapshot, stack_rule
from tests.ontology_util import BASE, compile_dir, copy_fixture


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


@pytest.fixture
def fit(tmp_path: Path) -> CompiledOntology:
    return fit_snapshot(tmp_path / "ontology", context_rule(), stack_rule())


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def spec(op: str = "ge", margin: float = 0.0, warn_within: float | None = None, tol: float | None = None) -> Spec:
    """컴파일 없이 판정 함수만 시험하려고 만든 규칙(Bolt.length op holeDepth + margin)."""
    raw: dict[str, Any] = {"id": "r", "type": "fit_check", "applies_to": "Bolt", "subject": {"prop": "length"}, "op": op,
                           "against": {"context": "holeDepth"}, "margin": {"add": margin}, "severity": "warning", "message": "m"}
    if warn_within is not None:
        raw["warn_within"] = warn_within
    if tol is not None:
        raw["tol"] = tol
    return Spec.model_validate(raw)


# ---------------------------------------------------------------- 플러그인 등록·선언형


def test_fit_check_is_registered_and_declarative() -> None:
    assert "fit_check" in plugins()
    assert is_declarative("fit_check")
    assert fit_check.evaluate(spec(), {"length": 1.0}) == []   # 등록 검증에는 걸리지 않는다


def test_the_rule_is_not_in_the_class_rule_list(fit: CompiledOntology) -> None:
    assert CONTEXT_RULE in fit.rules and STACK_RULE in fit.rules
    assert all(CONTEXT_RULE not in cls.rules and STACK_RULE not in cls.rules for cls in fit.classes.values())


def test_adding_the_rules_changes_nothing_else(fit: CompiledOntology) -> None:
    """기존 분류·규칙·속성은 그대로이고 선택 규칙(와셔 두께) 하나만 더해진다(품목관리에 영향 없음).
    기준 사본(0.19.0)에는 holeDepth와 문맥 규칙이 이미 들어 있다."""
    changes = diff_compiled(BASE, fit).changes
    assert {c.target for c in changes} == {f"Rule:{STACK_RULE}"}
    assert all(fit.classes[code] == cls for code, cls in BASE.classes.items())
    assert all(fit.rules[rid] == rule for rid, rule in BASE.rules.items())


def test_snapshot_json_roundtrip_keeps_the_rules(fit: CompiledOntology) -> None:
    again = CompiledOntology.from_json(fit.to_json())
    assert again == fit
    assert judge_fit(again, "HexBolt", {"length": 16.0}, {"holeDepth": 16.0}).verdict == "no"


def test_graph_rows_link_only_a_class_based_rule_to_the_other_class(fit: CompiledOntology) -> None:
    rows = graph_rows(fit)
    assert {r["class_code"] for r in rows["with_class"] if r["id"] == STACK_RULE} == {"Washer"}
    assert not [r for r in rows["with_class"] if r["id"] == CONTEXT_RULE]   # 문맥 기반은 다른 분류가 없다
    assert {r["class_code"] for r in rows["applies_to"] if r["id"] == CONTEXT_RULE} == {"Bolt"}


# ---------------------------------------------------------------- 컴파일러 검사


def test_a_valid_rule_compiles_and_keeps_the_against_shape(fit: CompiledOntology) -> None:
    assert fit.rules[CONTEXT_RULE].spec["against"] == {"class": None, "prop": None, "context": "holeDepth"}
    assert fit.rules[STACK_RULE].spec["against"] == {"class": "Washer", "prop": "thickness", "context": None}


@pytest.mark.parametrize(("change", "needle"), [
    ({"applies_to": "NoSuchClass"}, "applies_to 'NoSuchClass' 클래스가 없다"),
    ({"subject": {"prop": "noSuchProp"}}, "속성 'noSuchProp'이(가) 없다"),
    ({"subject": {"prop": "thickness"}}, "thickness은(는) Bolt의 속성이 아니다"),   # 볼트에 없는 속성
    ({"subject": {"prop": "material"}}, "material은(는) decimal이어야 한다(concept)"),
    ({"against": {"context": "noSuchContext"}}, "문맥 키 'noSuchContext'이(가) properties.yaml에 없다"),
    ({"against": {"context": "material"}}, "material은(는) decimal이어야 한다(concept)"),
    ({"against": {"class": "NoSuchClass", "prop": "thickness"}}, "클래스 'NoSuchClass'이(가) 없다"),
    ({"against": {"class": "Washer", "prop": "noSuchProp"}}, "속성 'noSuchProp'이(가) 없다"),
    ({"against": {"class": "Washer", "prop": "thickness", "context": "holeDepth"}}, "class+prop과 context 중 하나만"),
    ({"against": {}}, "class+prop 또는 context가 있어야"),
    ({"against": {"class": "Washer"}}, "class와 prop은 함께 있어야"),
    ({"against": {"prop": "thickness"}}, "class와 prop은 함께 있어야"),
    ({"op": "between"}, "op"),
    ({"op": "ge", "tol": 0.1}, "tol은 op가 eq일 때만"),
    ({"margin": {"add": -1.0}}, "margin"),
    ({"warn_within": -0.5}, "warn_within"),
    ({"unknownField": 1}, "unknownField"),
])
def test_a_malformed_rule_is_a_compile_error(src: Path, change: dict[str, Any], needle: str) -> None:
    add_rules(src, context_rule(**change))
    assert needle in _errors(src)


def test_context_key_without_a_unit_is_an_error(src: Path) -> None:
    add_rules(src, context_rule(), hole_depth=False,
              properties={"holeDepth": {"label": {"ko": "홈 깊이"}, "datatype": "decimal"}})
    assert "holeDepth에 기준 단위(canonical_unit)가 없다" in _errors(src)


def test_different_canonical_units_are_an_error(src: Path) -> None:
    add_rules(src, context_rule(), hole_depth=False,
              properties={"holeDepth": {"label": {"ko": "홈 깊이"}, "datatype": "decimal", "canonical_unit": "cm"}})
    assert "length(mm)와(과) holeDepth(cm)의 기준 단위가 다르다" in _errors(src)


def test_class_based_rule_needs_a_decimal_property_on_the_other_class(src: Path) -> None:
    add_rules(src, stack_rule(against={"class": "ToothLockWasher", "prop": "toothType"}))
    assert "toothType은(는) decimal이어야 한다(concept)" in _errors(src)


def test_two_rules_for_the_same_comparison_are_an_error(src: Path) -> None:
    add_rules(src, context_rule(), context_rule(id="another_depth_rule", op="gt"))
    errors = _errors(src)
    assert "같은 비교(Bolt.length ~ 문맥 holeDepth)를 하는 규칙이 둘 이상이다(another_depth_rule, bolt_length_vs_hole_depth)" in errors


def test_the_same_pair_on_other_classes_or_context_keys_is_allowed(src: Path) -> None:
    other = {"label": {"ko": "다른 깊이"}, "datatype": "decimal", "canonical_unit": "mm"}
    add_rules(src, context_rule(), context_rule(id="hex_depth", applies_to="HexBolt"),
              context_rule(id="other_depth", against={"context": "otherDepth"}), properties={"otherDepth": other})
    assert {"hex_depth", "other_depth", CONTEXT_RULE} <= set(compile_dir(src).rules)


def test_two_rules_with_the_same_id_are_an_error(src: Path) -> None:
    add_rules(src, context_rule(), context_rule(id=CONTEXT_RULE, op="gt"))
    assert f"id {CONTEXT_RULE}이(가) 두 번 있다" in _errors(src)


# ---------------------------------------------------------------- lint W1: 문맥에만 쓰는 속성


def test_a_context_only_property_is_not_a_w1_warning(fit: CompiledOntology) -> None:
    assert "holeDepth" in fit.properties
    assert not any("Property:holeDepth" in w for w in fit.warnings)


def test_an_unused_property_still_warns(src: Path) -> None:
    """문맥 규칙이 없으면 같은 속성은 '어느 리프의 유효 속성도 아니다'로 경고한다(예외는 규칙의 context에만 적용된다)."""
    add_rules(src)   # holeDepth만 더하고 규칙은 더하지 않는다
    assert any("Property:holeDepth" in w and "어느 리프의 유효 속성도 아니다" in w for w in compile_dir(src).warnings)


def test_other_unused_properties_still_warn_next_to_a_context_property(src: Path) -> None:
    extra = {"label": {"ko": "안 쓰는 값"}, "datatype": "decimal", "canonical_unit": "mm"}
    add_rules(src, context_rule(), properties={"neverUsed": extra})
    warnings = compile_dir(src).warnings
    assert any("Property:neverUsed" in w for w in warnings)
    assert not any("Property:holeDepth" in w for w in warnings)


# ---------------------------------------------------------------- 판정: 연산자 × 4종

# (op, margin, warn_within, tol, left, right, verdict, gap)
CASES: list[tuple[str, float, float | None, float | None, float, float, str, float]] = [
    # ge: 기준 = 오른쪽 + 2.0, 빠듯함 <= 1.0
    ("ge", 2.0, 1.0, None, 15.0, 16.0, "no", -3.0),
    ("ge", 2.0, 1.0, None, 17.99, 16.0, "no", -0.01),
    ("ge", 2.0, 1.0, None, 18.0, 16.0, "conditional", 0.0),   # 경계는 만족하지만 여유가 빠듯하다
    ("ge", 2.0, 1.0, None, 19.0, 16.0, "conditional", 1.0),   # 여유 = warn_within은 조건부
    ("ge", 2.0, 1.0, None, 19.01, 16.0, "ok", 1.01),
    ("ge", 2.0, None, None, 18.0, 16.0, "ok", 0.0),            # warn_within이 없으면 빠듯함이 없다
    # gt: 같으면 만족하지 않는다
    ("gt", 0.0, None, None, 16.0, 16.0, "no", 0.0),
    ("gt", 0.0, None, None, 16.01, 16.0, "ok", 0.01),
    ("gt", 0.0, 0.5, None, 16.4, 16.0, "conditional", 0.4),
    # le: 여유 = 기준 - 왼쪽
    ("le", 0.0, None, None, 16.0, 16.0, "ok", 0.0),
    ("le", 0.0, None, None, 16.01, 16.0, "no", -0.01),
    ("le", 1.0, 0.5, None, 16.7, 16.0, "conditional", 0.3),
    ("le", 1.0, 0.5, None, 15.0, 16.0, "ok", 2.0),
    # lt
    ("lt", 0.0, None, None, 16.0, 16.0, "no", 0.0),
    ("lt", 0.0, None, None, 15.99, 16.0, "ok", 0.01),
    # eq: 여유 = tol - |차이|
    ("eq", 0.0, None, None, 16.0, 16.0, "ok", 0.0),
    ("eq", 0.0, None, None, 16.01, 16.0, "no", -0.01),
    ("eq", 0.0, None, 0.5, 16.5, 16.0, "ok", 0.0),
    ("eq", 0.0, None, 0.5, 15.5, 16.0, "ok", 0.0),
    ("eq", 0.0, None, 0.5, 16.51, 16.0, "no", -0.01),
    ("eq", 2.0, None, 0.5, 18.4, 16.0, "ok", 0.1),             # 기준 = 오른쪽 + 여유
    ("eq", 0.0, 0.2, 0.5, 16.4, 16.0, "conditional", 0.1),
]


@pytest.mark.parametrize(("op", "margin", "warn", "tol", "left", "right", "verdict", "gap"), CASES)
def test_verdict_by_operator(op: str, margin: float, warn: float | None, tol: float | None, left: float, right: float,
                             verdict: str, gap: float) -> None:
    result = judge(spec(op, margin, warn, tol), Operand(left), Operand(right))
    assert result.verdict == verdict
    assert result.gap == pytest.approx(gap, abs=1e-9)
    assert result.required == pytest.approx(right + margin)
    assert (result.left, result.right) == (left, right)
    assert [r.code for r in result.reasons] == {"no": ["shortfall"], "conditional": ["thin_margin"], "ok": []}[verdict]
    assert result.missing == ()


def test_every_operator_has_each_of_the_three_computed_verdicts() -> None:
    """판정 4종(ok·conditional·no·unknown) × 연산자 5개가 표에 모두 있다(unknown은 값이 비어 있을 때라 연산자와 무관하다)."""
    seen = {(op, verdict) for op, _, _, _, _, _, verdict, _ in CASES}
    assert {(op, v) for op in fit_check.OPS for v in ("ok", "no")} <= seen
    assert {(op, "conditional") for op in ("ge", "gt", "le", "eq")} <= seen
    for op in fit_check.OPS:
        assert judge(spec(op), Operand(None), Operand(1.0)).verdict == "unknown"


def test_the_boundary_is_not_blurred_by_float_noise() -> None:
    """0.1 + 0.2는 float로 0.30000000000000004다. 십진수로 계산하므로 경계값이 만족한다."""
    result = judge(spec("ge", margin=0.2), Operand(0.3), Operand(0.1))
    assert (result.verdict, result.gap) == ("ok", 0.0)


def test_the_shortfall_reason_carries_the_numbers() -> None:
    [reason] = judge(spec("ge", 2.0, 1.0), Operand(16.0), Operand(16.0)).reasons
    assert (reason.code, reason.prop, reason.side) == ("shortfall", "length", "left")
    assert (reason.left, reason.right, reason.required, reason.gap) == (16.0, 16.0, 18.0, -2.0)


# ---------------------------------------------------------------- 알 수 없음(추측해 채우지 않는다)


@pytest.mark.parametrize(("left", "right", "missing", "codes"), [
    (Operand(None), Operand(16.0), ("length",), ["value_missing"]),
    (Operand(16.0), Operand(None), ("holeDepth",), ["value_missing"]),
    (Operand(None), Operand(None), ("length", "holeDepth"), ["value_missing", "value_missing"]),
    (Operand(None, problem="unreadable"), Operand(16.0), ("length",), ["value_unreadable"]),
    (Operand(16.0), Operand(None, problem="unit_unconvertible"), ("holeDepth",), ["unit_unconvertible"]),
])
def test_a_missing_value_is_unknown_not_a_guess(left: Operand, right: Operand, missing: tuple[str, ...],
                                                codes: list[str]) -> None:
    result = judge(spec("ge", 2.0, 1.0), left, right)
    assert result.verdict == "unknown"
    assert result.missing == missing
    assert [r.code for r in result.reasons] == codes
    assert (result.required, result.gap) == (None, None)


def test_the_value_that_is_there_is_kept_when_the_other_is_missing() -> None:
    result = judge(spec("ge", 2.0), Operand(16.0), Operand(None))
    assert (result.left, result.right) == (16.0, None)


# ---------------------------------------------------------------- CAD 근사 치수는 단정하지 않는다


@pytest.mark.parametrize(("left", "right", "verdict", "codes"), [
    (Operand(20.0, approximate=True), Operand(16.0), "conditional", ["approximate_value"]),            # 통과 -> 조건부
    (Operand(18.5, approximate=True), Operand(16.0), "conditional", ["thin_margin", "approximate_value"]),
    (Operand(10.0, approximate=True), Operand(16.0), "unknown", ["approximate_value"]),                # 실패 -> 알 수 없음
    (Operand(20.0), Operand(16.0, approximate=True), "conditional", ["approximate_value"]),           # 오른쪽(문맥)이 근사
    (Operand(20.0, approximate=True), Operand(16.0, approximate=True), "conditional",
     ["approximate_value", "approximate_value"]),
    (Operand(10.0), Operand(16.0, approximate=True), "unknown", ["approximate_value"]),
])
def test_an_approximate_value_is_never_a_pass_or_a_fail(left: Operand, right: Operand, verdict: str,
                                                        codes: list[str]) -> None:
    result = judge(spec("ge", 2.0, 1.0), left, right)
    assert result.verdict == verdict
    assert [r.code for r in result.reasons] == codes
    assert "shortfall" not in [r.code for r in result.reasons]   # 실패로 단정하지 않는다
    assert result.required == 18.0   # 숫자는 참고로 남긴다


def test_approximate_reason_names_the_side() -> None:
    [reason] = judge(spec("ge", 2.0, 1.0), Operand(20.0), Operand(16.0, approximate=True)).reasons
    assert (reason.side, reason.prop) == ("right", "holeDepth")


def test_a_missing_value_beats_the_approximate_flag() -> None:
    result = judge(spec(), Operand(None, approximate=True), Operand(16.0))
    assert [r.code for r in result.reasons] == ["value_missing"]


# ---------------------------------------------------------------- 스냅샷을 훑는 judge_fit


def test_judge_fit_follows_the_class_hierarchy(fit: CompiledOntology) -> None:
    """Bolt에 선언한 규칙은 하위 분류(HexBolt)의 부품에도 적용된다."""
    outcome = judge_fit(fit, "HexBolt", {"length": 16.0}, {"holeDepth": 16.0})
    assert outcome.verdict == "no"
    assert [r.rule_id for r in outcome.results] == [CONTEXT_RULE]   # 분류 기반 규칙은 상대 부품이 없으면 건너뛴다
    assert judge_fit(fit, "Bolt", {"length": 20.0}, {"holeDepth": 16.0}).verdict == "ok"


def test_a_class_without_a_rule_has_no_results(fit: CompiledOntology) -> None:
    outcome = judge_fit(fit, "FlatWasher", {"thickness": 1.6}, {"holeDepth": 16.0})
    assert (outcome.verdict, outcome.results) == ("unknown", ())


def test_unknown_class_is_an_error(fit: CompiledOntology) -> None:
    with pytest.raises(fit_check.UnknownClass):
        judge_fit(fit, "NoSuchClass", {}, {})


def test_rule_id_selects_one_rule(fit: CompiledOntology) -> None:
    outcome = judge_fit(fit, "HexBolt", {"length": 20.0}, {"holeDepth": 16.0}, CONTEXT_RULE)
    assert [r.rule_id for r in outcome.results] == [CONTEXT_RULE]
    with pytest.raises(fit_check.RuleNotFound):
        judge_fit(fit, "HexBolt", {}, {}, "no_such_rule")
    with pytest.raises(fit_check.RuleNotFound):
        judge_fit(fit, "HexBolt", {}, {}, "length_over_300")   # fit_check가 아닌 규칙
    with pytest.raises(fit_check.RuleNotApplicable):
        judge_fit(fit, "FlatWasher", {}, {}, CONTEXT_RULE)    # 분류가 맞지 않는다


def test_a_missing_context_value_is_unknown(fit: CompiledOntology) -> None:
    outcome = judge_fit(fit, "HexBolt", {"length": 20.0}, {})
    assert outcome.verdict == "unknown"
    assert outcome.results[0].judgement.missing == ("holeDepth",)


def test_plain_numbers_are_accepted_as_operands(fit: CompiledOntology) -> None:
    assert judge_fit(fit, "HexBolt", {"length": 20.0}, {"holeDepth": 16.0}).results[0].left == Operand(20.0)
    assert judge_fit(fit, "HexBolt", {"length": None}, {"holeDepth": 16.0}).verdict == "unknown"


def test_class_based_rule_uses_the_other_part(fit: CompiledOntology) -> None:
    """와셔를 끼우면 볼트 길이에 와셔 두께가 더해진다: 길이 >= 와셔 두께 + 여유."""
    washer = ("FlatWasher", {"thickness": 1.6})
    ok = judge_fit(fit, "HexBolt", {"length": 4.0}, None, STACK_RULE, against=washer)
    assert (ok.verdict, ok.results[0].judgement.required) == ("ok", 3.6)
    short = judge_fit(fit, "HexBolt", {"length": 3.0}, None, STACK_RULE, against=washer)
    assert (short.verdict, short.results[0].judgement.gap) == ("no", -0.6)


def test_class_based_rule_without_the_other_part_is_unknown_when_asked_for(fit: CompiledOntology) -> None:
    outcome = judge_fit(fit, "HexBolt", {"length": 4.0}, None, STACK_RULE)
    assert outcome.verdict == "unknown" and outcome.results[0].judgement.missing == ("thickness",)


def test_class_based_rules_run_without_rule_id_only_when_the_other_part_fits(fit: CompiledOntology) -> None:
    both = judge_fit(fit, "HexBolt", {"length": 20.0}, {"holeDepth": 16.0}, against=("FlatWasher", {"thickness": 1.6}))
    assert [r.rule_id for r in both.results] == [CONTEXT_RULE, STACK_RULE]   # 규칙 id순
    nut = judge_fit(fit, "HexBolt", {"length": 20.0}, {"holeDepth": 16.0}, against=("HexNut", {}))
    assert [r.rule_id for r in nut.results] == [CONTEXT_RULE]
    with pytest.raises(fit_check.RuleNotApplicable):
        judge_fit(fit, "HexBolt", {}, {}, STACK_RULE, against=("HexNut", {}))


def test_worst_verdict_wins_across_rules(fit: CompiledOntology) -> None:
    """문맥 규칙은 통과(20 >= 18)지만 와셔 규칙은 실패(20 < 25.6 + 2)면 전체는 실패다."""
    outcome = judge_fit(fit, "HexBolt", {"length": 20.0}, {"holeDepth": 16.0}, against=("FlatWasher", {"thickness": 25.6}))
    assert {r.rule_id: r.judgement.verdict for r in outcome.results} == {CONTEXT_RULE: "ok", STACK_RULE: "no"}
    assert outcome.verdict == "no"


def test_verdict_ranking_puts_unknown_above_conditional(fit: CompiledOntology) -> None:
    outcome = judge_fit(fit, "HexBolt", {"length": 18.0}, {"holeDepth": 16.0}, against=("FlatWasher", {}))
    assert {r.rule_id: r.judgement.verdict for r in outcome.results} == {CONTEXT_RULE: "conditional", STACK_RULE: "unknown"}
    assert outcome.verdict == "unknown"
