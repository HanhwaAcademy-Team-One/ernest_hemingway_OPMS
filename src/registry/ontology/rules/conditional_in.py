"""conditional_in: when 속성 값이 목록 안이면 then 속성 값도 목록 안이어야 한다. 예: M8이면 피치 1.25 또는 1.0.

evaluate(spec, props)는 Step 2b에서 더한다. when이나 then 속성 값이 null이면 평가하지 않는다.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from registry.ontology.spec import RuleBase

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
