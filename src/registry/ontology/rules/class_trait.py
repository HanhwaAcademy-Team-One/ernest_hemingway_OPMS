"""class_trait: 분류가 가진 특성을 개념으로 선언한다. 예: 평와셔는 '하중 분산', 풀림방지와셔는 '풀림 방지', 나비볼트는 '공구 불필요'.

부품마다 값이 다른 속성(properties.yaml)과 달리 분류 전체가 가진 사실이다. 품목은 이 값을 따로 적지 않는다.
- trait: 개념 체계 이름(concepts.csv의 scheme). values는 그 체계의 개념 코드다
- 하위 분류는 조상의 선언을 물려받고, 같은 체계를 다시 선언하면 가장 가까운 선언이 이긴다(constraints의 덮어쓰기와 같다)
- 한 분류에 같은 체계를 두 번 선언하면 오류다
- 등록 검증(evaluate)에는 걸리지 않는다. substitutes 규칙이 대체 가능한지 판정할 때 근거로 쓴다
체계 이름 `function`은 분류가 하는 일(하중 분산·풀림 방지)이다. substitutes의 absorbs가 이것을 본다.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from registry.ontology.spec import RuleBase
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

TYPE = "class_trait"
DECLARATIVE = True  # 품목 하나를 검증하는 규칙이 아니다(컴파일러가 클래스의 rules에 넣지 않는다)
FUNCTION = "function"  # 분류가 하는 일의 체계 이름. substitutes의 absorbs가 쓴다


class Spec(RuleBase):
    type: Literal["class_trait"]
    trait: str
    values: list[str] = Field(min_length=1)


def props(spec: Spec) -> list[str]:
    return []


def schemes(spec: Spec) -> list[str]:
    return [spec.trait]


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """등록 검증에서는 하지 않는다. 특성은 분류의 사실이라 품목 값을 검사할 것이 없다."""
    return []


def check_snapshot(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    """체계가 있고, 값이 그 체계의 개념이고, 같은 분류·체계의 선언이 둘이 아니다."""
    schemes_ = {c.scheme for c in snapshot.concepts.values()}
    if spec.trait not in schemes_:
        return [f"개념 체계 {spec.trait!r}이(가) concepts.csv에 없다"]
    errors = [f"{value!r}은(는) 체계 {spec.trait}의 개념이 아니다" for value in spec.values
              if value not in snapshot.concepts or snapshot.concepts[value].scheme != spec.trait]
    if len(set(spec.values)) != len(spec.values):
        errors.append("values에 같은 개념이 두 번 있다")
    twins = sorted(rid for rid, rule in snapshot.rules.items()
                   if rule.type == TYPE and rule.applies_to == spec.applies_to and rule.spec.get("trait") == spec.trait)
    if len(twins) > 1:
        errors.append(f"{spec.applies_to}의 {spec.trait} 선언이 둘 이상이다({', '.join(twins)})")
    return errors


def traits_of(snapshot: CompiledOntology, class_code: str) -> dict[str, tuple[str, ...]]:
    """분류의 특성(체계 -> 개념 코드). 조상에서 내려오며 같은 체계는 더 가까운 선언이 덮어쓴다. 없는 분류면 빈 dict."""
    cls = snapshot.classes.get(class_code)
    if cls is None:
        return {}
    declared = {(r.applies_to, r.spec["trait"]): tuple(r.spec["values"])
                for r in snapshot.rules.values() if r.type == TYPE}
    out: dict[str, tuple[str, ...]] = {}
    for code in cls.path:  # 루트부터 자신까지
        for (owner, trait), values in declared.items():
            if owner == code:
                out[trait] = values
    return out


def functions_of(snapshot: CompiledOntology, class_code: str) -> frozenset[str]:
    """분류가 하는 일(체계 function)."""
    return frozenset(traits_of(snapshot, class_code).get(FUNCTION, ()))
