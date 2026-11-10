"""mates_with: 두 분류의 품목이 서로 맞물리는 짝인가. 예: 볼트 ↔ 너트는 나사 규격과 피치가 같아야 한다.

다른 규칙 유형이 품목 하나의 값을 검사하는 것과 달리 이 유형은 품목 두 개를 견준다. 그래서
- 등록 검증(evaluate)에는 걸리지 않는다(항상 이슈 없음). 컴파일러도 이 규칙을 클래스의 rules(검증 대상)에 넣지 않는다(DECLARATIVE).
- 짝을 찾을 때 judge가 두 품목의 값을 견주고, partners·judge_pair가 분류 계층(하위 분류 포함)을 따라 규칙을 찾아 준다.
대칭이라 applies_to와 with의 순서는 뜻이 없다.

판정(Judgement.verdict):
- unrelated: 필수 일치 속성(blocking) 값이 서로 다르다. 짝 후보가 아니다(어긋남이 아니다. M3 볼트와 M8 너트는 그냥 무관하다)
- unknown:   blocking이나 match 속성 중 한쪽이라도 값이 없고, 값이 다른 속성은 없다. 맞는다고도 어긋난다고도 하지 않는다
- mismatch:  blocking은 같은데 match 속성 중 양쪽에 값이 있고 서로 다른 것이 있다(props에 전부). 예: M8 보통 나사 볼트와 가는 나사 너트
- fits:      blocking과 match 속성이 모두 양쪽에 있고 같다
숫자는 값으로 견준다(0.5와 0.50은 같다). 개념형은 코드 문자열이 같으면 같다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field, model_validator

from registry.ontology.rules.base import values_equal
from registry.ontology.spec import PropertySpec, RuleBase
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

TYPE = "mates_with"
DECLARATIVE = True  # 품목 하나를 검증하는 규칙이 아니다(컴파일러가 클래스의 rules에 넣지 않는다)

Verdict = Literal["fits", "mismatch", "unknown", "unrelated"]


class Spec(RuleBase):
    """applies_to와 with가 짝을 이루는 두 분류다(하위 분류에도 적용된다)."""

    type: Literal["mates_with"]
    with_class: str = Field(alias="with")
    blocking: str  # 값이 같아야 짝 후보가 된다(예: threadSize). 문자열·개념형만(실수 동등 비교를 피한다)
    match: list[str] = Field(default_factory=list)  # 후보 중 값까지 같아야 맞는 속성(예: pitch). 없어도 된다

    @model_validator(mode="after")
    def _consistent(self) -> Spec:
        if self.with_class == self.applies_to:
            raise ValueError("with는 applies_to와 다른 분류여야 한다")
        if self.blocking in self.match:
            raise ValueError("match에 blocking 속성이 또 있다(blocking은 항상 견준다)")
        if len(set(self.match)) != len(self.match):
            raise ValueError("match에 같은 속성이 두 번 있다")
        return self


def props(spec: Spec) -> list[str]:
    return [spec.blocking, *spec.match]


def class_props(spec: Spec) -> dict[str, list[str]]:
    """두 분류 모두 blocking·match 속성을 가져야 한다(컴파일러가 확인한다)."""
    return {spec.applies_to: props(spec), spec.with_class: props(spec)}


def other_classes(spec: Spec) -> list[str]:
    """applies_to 말고 이 규칙이 속성을 요구하는 분류(컴파일러가 존재·속성을 확인한다)."""
    return [spec.with_class]


def check(spec: Spec, properties: Mapping[str, PropertySpec]) -> list[str]:
    """컴파일러가 속성 자료형을 아는 자리에서 부르는 검사. 오류 문장 목록."""
    prop = properties.get(spec.blocking)
    if prop is not None and prop.datatype == "decimal":
        return [f"blocking {spec.blocking}은(는) decimal이다(string·concept만: 실수 동등 비교를 필수 조건으로 쓰지 않는다)"]
    return []


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """등록 검증에서는 하지 않는다. 짝은 두 품목이 있어야 판단한다(judge)."""
    return []


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    props: tuple[str, ...] = ()  # mismatch: 값이 다른 속성. unknown: 값을 모르는 속성. 그 밖에는 빈 튜플


def judge(spec: Spec, a: Mapping[str, Any], b: Mapping[str, Any]) -> Judgement:
    """두 품목의 정규형 값(속성 키 -> 값)을 견준다. a·b의 순서는 판정에 영향이 없다."""
    va, vb = a.get(spec.blocking), b.get(spec.blocking)
    if va is None or vb is None:
        return Judgement("unknown", (spec.blocking,))
    if not values_equal(va, vb):
        return Judgement("unrelated")
    differ = tuple(p for p in spec.match if a.get(p) is not None and b.get(p) is not None and not values_equal(a[p], b[p]))
    if differ:
        return Judgement("mismatch", differ)
    missing = tuple(p for p in spec.match if a.get(p) is None or b.get(p) is None)
    return Judgement("unknown", missing) if missing else Judgement("fits")


# ---------------------------------------------------------------- 스냅샷에서 규칙 찾기(분류 계층을 따라간다)


@dataclass(frozen=True)
class Partner:
    rule_id: str
    partner_class: str  # 짝이 되는 쪽의 분류(규칙에 적힌 그대로. 그 하위 분류의 품목도 짝이 된다)
    blocking: str
    match: tuple[str, ...]


def _specs(snapshot: CompiledOntology) -> list[tuple[str, Spec]]:
    return [(rid, Spec.model_validate({"id": rid, "type": r.type, "applies_to": r.applies_to, "severity": r.severity,
                                       "message": r.message, **r.spec}))
            for rid, r in sorted(snapshot.rules.items()) if r.type == TYPE]


def _under(snapshot: CompiledOntology, class_code: str, ancestor: str) -> bool:
    cls = snapshot.classes.get(class_code)
    return cls is not None and ancestor in cls.path


def partners(snapshot: CompiledOntology, class_code: str) -> list[Partner]:
    """이 분류(또는 그 상위 분류)가 규칙의 한쪽인 규칙마다, 반대쪽 분류. 규칙 id순."""
    out: list[Partner] = []
    for rule_id, spec in _specs(snapshot):
        for mine, other in ((spec.applies_to, spec.with_class), (spec.with_class, spec.applies_to)):
            if _under(snapshot, class_code, mine):
                out.append(Partner(rule_id, other, spec.blocking, tuple(spec.match)))
    return out


def judge_pair(snapshot: CompiledOntology, class_a: str, values_a: Mapping[str, Any], class_b: str,
               values_b: Mapping[str, Any]) -> dict[str, Judgement]:
    """두 품목에 적용되는 모든 짝 규칙의 판정(규칙 id -> 판정). 규칙이 없는 분류 쌍이면 빈 dict."""
    out: dict[str, Judgement] = {}
    for rule_id, spec in _specs(snapshot):
        forward = _under(snapshot, class_a, spec.applies_to) and _under(snapshot, class_b, spec.with_class)
        backward = _under(snapshot, class_a, spec.with_class) and _under(snapshot, class_b, spec.applies_to)
        if forward or backward:
            out[rule_id] = judge(spec, values_a, values_b)
    return out
