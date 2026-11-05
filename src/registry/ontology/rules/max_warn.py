"""max_warn: 속성 값이 기준(max)을 넘으면 규칙의 등급(보통 warning)으로 알린다. 예: 볼트 길이 300 mm 초과는 특수 규격.

허용 범위(constraints의 min·max, out_of_range)와 별개다. 범위는 등록을 막는 한도, 이 규칙은 확인을 요청하는 기준이다.
값이 null이거나 숫자가 아니면 평가하지 않는다(값의 유무는 required가, 형식은 format 이슈가 판단한다).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from registry.issues import make_issue
from registry.ontology.spec import RuleBase
from registry.state import Issue

TYPE = "max_warn"


class Spec(RuleBase):
    type: Literal["max_warn"]
    prop: str
    max: float


def props(spec: Spec) -> list[str]:
    return [spec.prop]


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """values는 정규형 값(속성 키 -> 값). 기준과 같은 값은 넘은 것이 아니다."""
    value = values.get(spec.prop)
    if not _number(value) or value <= spec.max:
        return []
    return [make_issue("validate", "cross_rule", spec.prop, spec.message, level=spec.severity,
                       data={"rule": spec.id, "max": spec.max})]
