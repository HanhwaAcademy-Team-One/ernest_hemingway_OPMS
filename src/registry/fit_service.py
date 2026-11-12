"""적합성 판정(fit_check) 서비스(A-42·A-43). 요청 값을 기준 단위로 정규화하고, 규칙 판정(순수 함수 judge_fit)을 부르고,
계약 모델(FitJudgementView)로 바꾼다. 읽기 전용이고 운영 DB·Neo4j·체크포인터를 쓰지 않는다(스냅샷 하나만 본다).

- 값 정규화는 추출·검색과 같은 함수(registry.normalizing)를 쓴다: 단위 변환(inch -> mm), 반올림, null 표기, 길이 상한.
  호출하는 쪽(PDM)이 단위를 바꾸거나 판단하지 않는다(CLAUDE.md '화면에서 판단하지 않는다')
- 판정은 fit_check 규칙 데이터만 본다. 분류·속성 이름으로 분기하지 않는다(원칙 1). 문장은 fit_text가 코드와 한글 라벨로 만든다(LLM 아님)
- 요청 본문의 텍스트는 신뢰할 수 없는 데이터다(원칙 16): 길이는 계약·normalize.max_value_length가 막고, 응답에는 정규형 숫자와 서버 문장만 싣는다
  (client_ref만 호출자가 준 그대로 돌려준다)
이 모듈은 registry.api·langgraph·neo4j·sqlalchemy를 import하지 않는다. 오류는 예외로 던지고 라우트가 HTTP로 바꾼다.
"""

from __future__ import annotations

from collections.abc import Mapping

from registry.config import NormalizeSettings, Settings
from registry.contracts import (
    FitAgainstIn, FitJudgeBatchIn, FitJudgeBatchOut, FitJudgeIn, FitJudgementView, FitMissingView, FitOperandView,
    FitReasonView, FitRuleView, FitValueIn,
)
from registry.fit_text import VERDICT_TEXTS, reason_text, rule_labels
from registry.normalizing import clean_text, is_null_token, normalize_decimal
from registry.ontology.compiled import CompiledOntology
from registry.ontology.rules import fit_check
from registry.ontology.rules.fit_check import FitReason, Operand, RuleResult, UnknownClass

Operands = dict[str, Operand]


class BatchTooLarge(ValueError):
    """항목 수가 settings.api.fit_batch_max를 넘었다(계약 경계 FIT_BATCH_MAX보다 운영 상한을 낮춘 경우)."""

    def __init__(self, size: int, limit: int) -> None:
        super().__init__(f"항목 {size}개가 상한 {limit}개를 넘는다")
        self.size, self.limit = size, limit


class ItemError(Exception):
    """항목 하나를 판정할 수 없다. index는 배치 안의 위치(단건이면 None), cause는 fit_check의 UnknownClass·RuleNotFound·RuleNotApplicable."""

    def __init__(self, index: int | None, cause: Exception) -> None:
        super().__init__(str(cause))
        self.index, self.cause = index, cause


# ---------------------------------------------------------------- 값 정규화


def operand_of(snapshot: CompiledOntology, key: str, given: FitValueIn, cfg: NormalizeSettings) -> Operand | None:
    """요청 값 하나 -> 정규형 Operand. 스냅샷에 없거나 decimal이 아닌 속성이면 None(규칙이 볼 수 없는 키라 무시한다)."""
    prop = snapshot.properties.get(key)
    if prop is None or prop.datatype != "decimal":
        return None
    text = clean_text(given.value)
    if len(text) > cfg.max_value_length:  # 자르지 않고 읽을 수 없는 값으로 본다(원칙 4)
        return Operand(None, problem="unreadable")
    if is_null_token(text, cfg):
        return Operand(None, problem="missing")
    spec = {"prop_key": key, "label": prop.label.get("ko") or key, "datatype": "decimal",
            "canonical_unit": prop.canonical_unit, "assume_unit": prop.assume_unit}
    result = normalize_decimal(text, clean_text(given.unit) if given.unit else None, spec, snapshot, cfg)
    if any(code == "unit_unconvertible" for code, _, _ in result.issues):
        return Operand(None, problem="unit_unconvertible")
    if not isinstance(result.value, float):  # 숫자로 읽지 못함(정수부 상한 초과 포함)
        return Operand(None, problem="unreadable")
    return Operand(result.value, approximate=given.approximate)


def operands_of(snapshot: CompiledOntology, given: Mapping[str, FitValueIn], cfg: NormalizeSettings) -> Operands:
    out: Operands = {}
    for key, value in given.items():
        operand = operand_of(snapshot, key, value, cfg)
        if operand is not None:
            out[key] = operand
    return out


# ---------------------------------------------------------------- 판정 -> 계약 모델


def _prop_label(snapshot: CompiledOntology, key: str) -> str:
    prop = snapshot.properties.get(key)
    return (prop.label.get("ko") or key) if prop else key


def _operand_view(snapshot: CompiledOntology, key: str, class_code: str | None, value: float | None,
                  approximate: bool) -> FitOperandView:
    return FitOperandView(prop_key=key, label=_prop_label(snapshot, key), class_code=class_code, value=value,
                          approximate=approximate)


def _rule_view(snapshot: CompiledOntology, result: RuleResult) -> FitRuleView:
    spec, judged = result.spec, result.judgement
    unit = rule_labels(snapshot, spec).unit or None
    return FitRuleView(
        rule_id=result.rule_id, verdict=judged.verdict, severity=spec.severity, message=spec.message, op=spec.op,
        margin_add=spec.margin.add, warn_within=spec.warn_within, tol=spec.tol, unit=unit,
        subject=_operand_view(snapshot, spec.subject.prop, None, judged.left, result.left.approximate),
        against=_operand_view(snapshot, spec.against.key, spec.against.cls, judged.right, result.right.approximate),
        required=judged.required, gap=judged.gap)


def _reason_views(snapshot: CompiledOntology, result: RuleResult) -> list[FitReasonView]:
    labels = rule_labels(snapshot, result.spec)
    return [FitReasonView(rule_id=result.rule_id, code=r.code,
                          text=reason_text(r, result.spec, labels), prop_key=r.prop, left=r.left, right=r.right,
                          required=r.required, gap=r.gap, unit=labels.unit or None)
            for r in result.judgement.reasons]


def _no_rule_view(snapshot: CompiledOntology, class_code: str) -> FitReasonView:
    reason = FitReason("no_rule")
    cls = snapshot.classes[class_code]
    return FitReasonView(rule_id=None, code="no_rule", text=reason_text(reason, None, None, cls.label.get("ko") or class_code),
                         prop_key=None, left=None, right=None, required=None, gap=None, unit=None)


def _missing(snapshot: CompiledOntology, results: tuple[RuleResult, ...]) -> list[FitMissingView]:
    keys = dict.fromkeys(k for r in results for k in r.judgement.missing)
    return [FitMissingView(prop_key=k, label=_prop_label(snapshot, k)) for k in keys]


def _against(snapshot: CompiledOntology, against: FitAgainstIn | None, cfg: NormalizeSettings
             ) -> tuple[str, Operands] | None:
    if against is None:
        return None
    if against.class_code not in snapshot.classes:
        raise UnknownClass(against.class_code)
    return against.class_code, operands_of(snapshot, against.values, cfg)


def judge_item(snapshot: CompiledOntology, body: FitJudgeIn, settings: Settings) -> FitJudgementView:
    """A-42. 분류가 스냅샷에 없으면 UnknownClass, 규칙이 없으면 RuleNotFound, 분류가 규칙과 맞지 않으면 RuleNotApplicable."""
    cfg = settings.normalize
    outcome = fit_check.judge_fit(snapshot, body.class_code, operands_of(snapshot, body.values, cfg),
                                  operands_of(snapshot, body.context, cfg), body.rule_id,
                                  against=_against(snapshot, body.against, cfg))
    reasons = [v for r in outcome.results for v in _reason_views(snapshot, r)]
    if not outcome.results:  # 적용할 규칙이 없다: 맞는지 알 수 없다
        reasons = [_no_rule_view(snapshot, body.class_code)]
    return FitJudgementView(
        client_ref=body.client_ref, ontology_version=snapshot.version, class_code=body.class_code,
        verdict=outcome.verdict, summary=VERDICT_TEXTS[outcome.verdict], reasons=reasons,
        missing=_missing(snapshot, outcome.results), rules=[_rule_view(snapshot, r) for r in outcome.results])


def judge_batch(snapshot: CompiledOntology, body: FitJudgeBatchIn, settings: Settings) -> FitJudgeBatchOut:
    """A-43. 항목 순서 그대로 판정한다. 한 항목이라도 판정할 수 없으면(없는 분류·규칙) 어느 항목인지 알리고 전체를 거절한다."""
    limit = settings.api.fit_batch_max
    if len(body.items) > limit:
        raise BatchTooLarge(len(body.items), limit)
    items: list[FitJudgementView] = []
    for index, item in enumerate(body.items):
        try:
            items.append(judge_item(snapshot, item, settings))
        except (fit_check.UnknownClass, fit_check.RuleNotFound, fit_check.RuleNotApplicable) as exc:
            raise ItemError(index, exc) from exc
    return FitJudgeBatchOut(ontology_version=snapshot.version, items=items)
