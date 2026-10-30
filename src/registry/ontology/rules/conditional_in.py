"""conditional_in: when 속성 값이 목록 안이면 then 속성 값도 목록 안이어야 한다. 예: M8이면 피치 1.25 또는 1.0.

when이나 then 속성 값이 null이면 평가하지 않는다(값의 유무는 constraints의 required가 판단한다).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from registry.issues import make_issue
from registry.ontology.spec import RuleBase
from registry.state import Issue

TYPE = "conditional_in"


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    prop: str
    values: list[str | float] = Field(alias="in", min_length=1)


class Spec(RuleBase):
    type: Literal["conditional_in"]
    when: Condition
    then: Condition


def props(spec: Spec) -> list[str]:
    return [spec.when.prop, spec.then.prop]


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """values는 정규형 값(속성 키 -> 값). 이슈의 prop_key는 결과 쪽 속성(then.prop)이다."""
    when, then = values.get(spec.when.prop), values.get(spec.then.prop)
    if when is None or then is None or when not in spec.when.values or then in spec.then.values:
        return []
    return [make_issue("validate", "cross_rule", spec.then.prop, spec.message, level=spec.severity,
                       data={"rule": spec.id, "when": {spec.when.prop: when}, "allowed": list(spec.then.values)})]
