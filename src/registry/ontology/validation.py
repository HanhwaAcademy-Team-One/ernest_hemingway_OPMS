"""CompiledOntology.validate의 본체(PRD 10.5절 검사표). 규칙 위반 등급은 스냅샷의 값을 그대로 쓴다.

값은 PropValue(dict, value·raw_value를 가짐) 또는 정규형 값 그대로(시드·재검증)를 받는다.
5절 개념값 불변식: 개념형 value는 선택 가능한 개념 코드 또는 None이고, value가 None인데 raw_value가 있으면 미해소다.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from registry.issues import make_issue
from registry.ontology.rules.base import plugins
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

# 표 값과 같은지 볼 때의 허용 오차. 정규화가 소수 자리로 반올림한 float끼리의 표현 오차만 흡수한다(튜닝 대상이 아니다)
_TABLE_TOLERANCE = 1e-9


def split_value(item: Any) -> tuple[Any, Any]:
    """(value, raw_value). PropValue면 두 값을, 정규형 값이면 (값, None)."""
    if isinstance(item, Mapping) and "value" in item:
        return item.get("value"), item.get("raw_value")
    return item, None


def plain_values(props: Mapping[str, Any]) -> dict[str, Any]:
    return {key: split_value(item)[0] for key, item in props.items()}


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _fmt(value: Any) -> str:
    return f"{value:g}" if _number(value) else str(value)


def _bounds(low: float | None, high: float | None, unit: str) -> str:
    """허용 범위 문구. 한쪽 한도만 있으면 '3mm 이상'·'300mm 이하'로 쓴다(KAN-102: 길이 위 한도 제거)."""
    if low is not None and high is not None:
        return f"{_fmt(low)}~{_fmt(high)}{unit}"
    if low is not None:
        return f"{_fmt(low)}{unit} 이상"
    return f"{_fmt(high)}{unit} 이하"


def validate(snapshot: CompiledOntology, class_code: str, props: Mapping[str, Any]) -> list[Issue]:
    cls = snapshot.classes.get(class_code)
    if cls is None:
        return []
    issues: list[Issue] = []
    for key, eff in cls.properties.items():
        spec = snapshot.properties[key]
        label = spec.label.get("ko") or key
        value, raw = split_value(props.get(key))

        def issue(code: str, message: str, data: dict[str, Any] | None = None) -> None:
            issues.append(make_issue("validate", code, key, message, level=eff.severity[code], data=data))

        if value is None:
            if raw is not None and spec.datatype == "concept":
                issue("unresolved_concept", f"{label} '{raw}'을(를) 등록할 수 있는 값으로 정하지 못했습니다. 값을 골라 주세요",
                      {"raw_value": raw})
            elif raw is None and eff.required:
                issue("missing_required", f"필수 속성 {label}의 값이 없습니다")
            continue
        if spec.datatype == "decimal":
            if not _number(value):
                issue("format", f"{label} '{value}'이(가) 숫자가 아닙니다")
            elif (eff.min is not None and value < eff.min) or (eff.max is not None and value > eff.max):
                unit = spec.canonical_unit or ""
                bounds = _bounds(eff.min, eff.max, unit)
                issue("out_of_range", f"{label} {_fmt(value)}{unit}이(가) 허용 범위({bounds}) 밖입니다",
                      {"min": eff.min, "max": eff.max})
            if _number(value) and (found := _off_table(snapshot, key, value, props)) is not None:
                issue("cross_rule", found[0], found[1])
        elif spec.datatype == "string":
            if spec.pattern is not None and not re.match(spec.pattern, str(value)):
                issue("format", f"{label} '{value}'이(가) 정해진 형식이 아닙니다", {"pattern": spec.pattern})
        elif eff.fixed is not None and value != eff.fixed:  # 클래스가 고정한 개념과 다르다(CR-NEXT H12, 새 코드 없이 not_in_allowed)
            issue("not_in_allowed", f"{label} '{value}'은(는) {cls.label.get('ko') or class_code}의 고정 값 '{eff.fixed}'와 다릅니다. "
                                    "클래스를 확인해 주세요", {"allowed": [eff.fixed], "fixed": eff.fixed})
        else:
            concept = snapshot.concepts.get(str(value))
            if concept is None or concept.scheme != spec.scheme or not concept.selectable:
                issue("not_in_allowed", f"{label} '{value}'은(는) 고를 수 있는 값이 아닙니다",
                      {"allowed": [a["code"] for a in snapshot.allowed(key)]})
    issues += _cross_rules(snapshot, cls.rules, plain_values(props))
    for key in sorted(set(props) - set(cls.properties)):
        issues.append(make_issue("validate", "unknown_property", key,
                                 f"{key}은(는) 이 클래스의 속성이 아니라 등록할 때 빠집니다"))
    return issues


def _off_table(snapshot: CompiledOntology, key: str, value: float, props: Mapping[str, Any]
               ) -> tuple[str, dict[str, Any]] | None:
    """값 표(KAN-104)의 그 key 값 줄에 없는 값이면 (문장, data). 표가 없거나 key 값이 표에 없으면 None(평가하지 않음)."""
    spec = snapshot.properties[key]
    if spec.lookup is None:
        return None
    key_value = split_value(props.get(spec.lookup.key))[0]
    row = snapshot.lookup_row(key, key_value)
    if row is None:
        return None
    allowed = sorted({v for values in row.values() for v in values}, reverse=True)
    if any(math.isclose(value, v, abs_tol=_TABLE_TOLERANCE) for v in allowed):
        return None
    label, unit = spec.label.get("ko") or key, spec.canonical_unit or ""
    shown = ", ".join(f"{_fmt(v)}{unit}" for v in allowed)
    return (f"{label} {_fmt(value)}{unit}은(는) {key_value}의 {label} 표({shown})에 없습니다",
            {"lookup": spec.lookup.key, "key_value": key_value, "allowed": allowed})


def _cross_rules(snapshot: CompiledOntology, rule_ids: list[str], values: dict[str, Any]) -> list[Issue]:
    out: list[Issue] = []
    for rule_id in rule_ids:
        rule = snapshot.rules[rule_id]
        module = plugins()[rule.type]
        spec = module.Spec.model_validate({"id": rule_id, "type": rule.type, "applies_to": rule.applies_to,
                                           "severity": rule.severity, "message": rule.message, **rule.spec})
        out += module.evaluate(spec, values)
    return out
