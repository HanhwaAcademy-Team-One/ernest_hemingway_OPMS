"""적합성 판정(fit_check)의 이유·결과 문장 틀(코드 -> 작업자용 쉬운 한국어 문장). 서버가 코드와 온톨로지 한글 라벨로 만든다(LLM 아님).

문장은 이유 코드(fit_check.REASON_CODES)와 판정(Verdict)마다 틀이 하나씩이다. 모든 코드·판정·연산자에 틀이 있음은
tests/unit/test_fit_text.py가 고정한다. 틀에 넣는 값은 정규형 숫자와 스냅샷의 한글 라벨뿐이다. 요청 본문의 원문 텍스트는 쓰지 않는다
(신뢰할 수 없는 입력, CLAUDE.md 원칙 16). 숫자는 설계 기준이 아니라 호출한 값이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from registry.ontology.rules.fit_check import FitReason, Op, ReasonCode, Spec, Verdict

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

# 이유 코드 -> 문장 틀. shortfall은 연산자마다 다르다(SHORTFALL_TEXTS). 틀의 자리: left(왼쪽 이름)·value(왼쪽 값+단위)·required(기준+단위)·
# short(모자란 양+단위)·gap(여유+단위)·basis(기준 계산식)·label(이유가 가리키는 값의 이름)·unit(기준 단위)·class_label
REASON_TEXTS: dict[ReasonCode, str] = {
    "shortfall": "",  # 연산자별 틀(SHORTFALL_TEXTS)을 쓴다
    "thin_margin": "{left} {value}은(는) 기준 {required}을(를) 만족하지만 여유가 {gap}뿐입니다. 한 번 더 확인하세요",
    "value_missing": "{label} 값이 없어 판정할 수 없습니다. 값을 입력해 주세요",
    "value_unreadable": "{label} 값을 숫자로 읽을 수 없습니다. 숫자와 단위(예: 16 {unit})로 입력해 주세요",
    "approximate_value": "{label}은(는) 근사값이라 맞다·안 맞다를 단정할 수 없습니다. 실제 치수로 다시 확인하세요",
    "unit_unconvertible": "{label}의 단위를 {unit}(으)로 바꿀 수 없어 판정할 수 없습니다",
    "no_rule": "{class_label}에 적용할 적합성 규칙이 없어 판정할 수 없습니다",
}
SHORTFALL_TEXTS: dict[Op, str] = {
    "ge": "{left} {value}은(는) {required} 이상이어야 하는데 {short} 모자랍니다({basis})",
    "gt": "{left} {value}은(는) {required}보다 커야 하는데 그렇지 않습니다({basis})",
    "le": "{left} {value}은(는) {required} 이하여야 하는데 {short} 넘칩니다({basis})",
    "lt": "{left} {value}은(는) {required}보다 작아야 하는데 그렇지 않습니다({basis})",
    "eq": "{left} {value}은(는) {required}에 맞아야 하는데 허용 범위를 {short} 벗어납니다({basis})",
}
VERDICT_TEXTS: dict[Verdict, str] = {
    "ok": "맞습니다",
    "conditional": "조건부로 맞습니다. 확인이 필요합니다",
    "unknown": "알 수 없습니다. 값이나 규칙이 부족합니다",
    "no": "맞지 않습니다",
}


@dataclass(frozen=True)
class RuleLabels:
    """규칙 한 건의 문장에 쓰는 이름과 단위(스냅샷의 한글 라벨)."""

    left: str  # 예: "볼트 길이"
    right: str  # 예: "홈 깊이"(문맥) 또는 "와셔 두께"(분류 기반)
    unit: str


def _class_label(snapshot: CompiledOntology, code: str) -> str:
    cls = snapshot.classes.get(code)
    return (cls.label.get("ko") or code) if cls else code


def _prop_label(snapshot: CompiledOntology, key: str) -> str:
    prop = snapshot.properties.get(key)
    return (prop.label.get("ko") or key) if prop else key


def rule_labels(snapshot: CompiledOntology, spec: Spec) -> RuleLabels:
    left = f"{_class_label(snapshot, spec.applies_to)} {_prop_label(snapshot, spec.subject.prop)}"
    right = _prop_label(snapshot, spec.against.key)
    if spec.against.cls is not None:
        right = f"{_class_label(snapshot, spec.against.cls)} {right}"
    unit = snapshot.properties[spec.subject.prop].canonical_unit if spec.subject.prop in snapshot.properties else None
    return RuleLabels(left, right, unit or "")


def number(value: float) -> str:
    """지수 표기 없이 뒤의 0을 지운 십진 문자열(18.0 -> "18", 0.5 -> "0.5")."""
    return format(Decimal(str(value)).normalize(), "f")


def _with_unit(value: float | None, unit: str) -> str:
    return f"{number(value)} {unit}".strip() if value is not None else ""


def reason_text(reason: FitReason, spec: Spec | None, labels: RuleLabels | None, class_label: str = "") -> str:
    """이유 한 건의 문장. spec·labels는 규칙에 딸린 이유에서만 있고, 규칙이 없는 이유(no_rule)는 None이다."""
    unit = labels.unit if labels else ""
    if spec is None or labels is None:
        return REASON_TEXTS[reason.code].format(class_label=class_label, label="", unit=unit)
    name = labels.left if reason.side != "right" else labels.right
    basis = f"{labels.right} {_with_unit(reason.right, unit)}"
    if spec.margin.add > 0:
        basis += f" + 여유 {_with_unit(spec.margin.add, unit)}"
    short = _with_unit(-reason.gap if reason.gap is not None else None, unit)
    fields = {"left": labels.left, "value": _with_unit(reason.left, unit), "required": _with_unit(reason.required, unit),
              "short": short, "gap": _with_unit(reason.gap, unit), "basis": basis, "label": name, "unit": unit,
              "class_label": class_label}
    template = SHORTFALL_TEXTS[spec.op] if reason.code == "shortfall" else REASON_TEXTS[reason.code]
    return template.format(**fields)
