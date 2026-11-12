"""composed_of: 분류가 어떤 분류를 몇 개, 어떤 합산 균형으로 포함하는가(분류 수준의 필요 부품 틀).

예: 로봇 팔은 관절 모듈을 갖고 관절 수의 합이 자유도와 같다. 관절 모듈은 하우징 1개와 체결 부품 1개 이상을 갖는다.
특정 제품 한 대의 실제 구성(개체 BOM)이 아니라 'BOM이 이 틀에 맞는가'를 볼 기준이다. 그래서
- 등록 검증(evaluate)에는 걸리지 않는다(항상 이슈 없음). 컴파일러도 이 규칙을 클래스의 rules(검증 대상)에 넣지 않는다(DECLARATIVE).
- 구성 판정은 check_composition이 한다(빠짐·초과·균형 위반). 코드가 값으로 정하고 LLM을 부르지 않는다.

명세(spec):
- applies_to: 포함하는 쪽(상위) 분류. 하위 분류는 선언을 물려받고, 가까운 선언이 이긴다(class_trait와 같다)
- parts: 항목 목록. 항목 하나는 class(포함되는 분류, 하위 분류도 받는다)와 qty({min, max}, max를 생략하면 상한 없음),
  balance({sum: 자식 분류의 decimal 속성, equals: 부모 분류의 decimal 속성}) 중 하나 이상을 가진다

컴파일 검사: 분류·속성이 있다, 속성이 decimal이다, min ≤ max, 같은 분류가 두 번 나오지 않는다, 한 분류에 선언이 하나다,
포함 관계에 순환이 없다. 순환은 분류 계층을 함께 본다: 상위 분류(applies_to의 조상 포함 하위 전체)는 선언을 물려받고
parts의 분류는 하위 분류까지 받으므로, 그 사이로 되돌아오는 길이 있으면 순환이다(조립품이 하위 조립품을 포함하는 선언도 걸린다).
제작 단위(assembly_level) 같은 특성의 순서는 강제하지 않는다. 포함 관계가 비순환이면 순서는 정해진다.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from registry.ontology.rules.base import values_equal
from registry.ontology.spec import PropertySpec, RuleBase
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

TYPE = "composed_of"
DECLARATIVE = True  # 품목 하나를 검증하는 규칙이 아니다(컴파일러가 클래스의 rules에 넣지 않는다)

FindingCode = Literal["missing", "excess", "balance_mismatch"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class Qty(_Model):
    """필요 수량 범위. max를 생략하면 상한이 없다."""

    min: int = Field(ge=0)
    max: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Qty:
        if self.max is not None and self.min > self.max:
            raise ValueError(f"qty의 min({self.min})이 max({self.max})보다 크다")
        return self


class Balance(_Model):
    """합산 균형: 이 분류 자식들의 sum 속성 값의 합 = 부모의 equals 속성 값(예: 관절 수의 합 = 자유도)."""

    sum: str
    equals: str


class Part(_Model):
    class_code: str = Field(alias="class")
    qty: Qty | None = None
    balance: Balance | None = None

    @model_validator(mode="after")
    def _something_declared(self) -> Part:
        if self.qty is None and self.balance is None:
            raise ValueError(f"항목 {self.class_code}에 qty나 balance가 없다")
        return self


class Spec(RuleBase):
    type: Literal["composed_of"]
    parts: list[Part] = Field(min_length=1)

    @model_validator(mode="after")
    def _distinct_classes(self) -> Spec:
        codes = [p.class_code for p in self.parts]
        twice = sorted({c for c in codes if codes.count(c) > 1})
        if twice:
            raise ValueError(f"parts에 같은 분류가 두 번 있다({', '.join(twice)})")
        return self


def props(spec: Spec) -> list[str]:
    """참조하는 속성 키(컴파일러가 속성이 있는지 본다). 순서는 항목 순서, 중복 없음."""
    keys = [k for p in spec.parts if p.balance for k in (p.balance.sum, p.balance.equals)]
    return list(dict.fromkeys(keys))


def class_props(spec: Spec) -> dict[str, list[str]]:
    """부모는 equals 속성을, 항목의 분류는 sum 속성을 가져야 한다(컴파일러가 분류의 유효 속성에 있는지 본다).
    balance가 없는 항목의 분류도 키로 둔다(분류가 있는지 확인한다)."""
    out: dict[str, list[str]] = {spec.applies_to: []}
    for part in spec.parts:
        out.setdefault(part.class_code, [])
        if part.balance is not None:
            out.setdefault(spec.applies_to, []).append(part.balance.equals)
            out[part.class_code].append(part.balance.sum)
    return {code: list(dict.fromkeys(keys)) for code, keys in out.items()}


def other_classes(spec: Spec) -> list[str]:
    """applies_to 말고 이 규칙이 잇는 분류(항목의 분류)."""
    return [p.class_code for p in spec.parts if p.class_code != spec.applies_to]


def check(spec: Spec, properties: Mapping[str, PropertySpec]) -> list[str]:
    """균형에 쓰는 속성은 decimal이어야 한다(합산·견줌). 속성이 없으면 컴파일러가 따로 알린다."""
    errors: list[str] = []
    for part in spec.parts:
        if part.balance is None:
            continue
        for role, key in (("sum", part.balance.sum), ("equals", part.balance.equals)):
            prop = properties.get(key)
            if prop is not None and prop.datatype != "decimal":
                errors.append(f"parts[{part.class_code}].balance.{role} {key}은(는) decimal이어야 한다({prop.datatype})")
    return errors


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """등록 검증에서는 하지 않는다. 구성은 품목 하나가 아니라 부모와 자식을 함께 보고 판단한다(check_composition)."""
    return []


# ---------------------------------------------------------------- 스냅샷에서 선언 찾기(분류 계층을 따라간다)


def _specs(snapshot: CompiledOntology) -> list[Spec]:
    return [Spec.model_validate({"id": rid, "type": r.type, "applies_to": r.applies_to, "severity": r.severity,
                                 "message": r.message, **r.spec})
            for rid, r in sorted(snapshot.rules.items()) if r.type == TYPE]


def subtree(snapshot: CompiledOntology, class_code: str) -> list[str]:
    """분류 자신과 모든 하위 분류(코드순). 없는 분류면 빈 목록."""
    if class_code not in snapshot.classes:
        return []
    return sorted(c for c, cls in snapshot.classes.items() if class_code in cls.path)


def effective_compositions(snapshot: CompiledOntology) -> dict[str, Spec]:
    """분류 -> 그 분류에 적용되는 선언(조상에서 내려오며 가장 가까운 선언이 이긴다). 선언이 없는 분류는 키가 없다.
    같은 분류의 선언이 둘이면 컴파일 오류이므로 여기서는 id순 첫 선언을 쓴다."""
    by_owner: dict[str, Spec] = {}
    for spec in _specs(snapshot):
        by_owner.setdefault(spec.applies_to, spec)
    out: dict[str, Spec] = {}
    for code, cls in snapshot.classes.items():
        nearest = next((by_owner[c] for c in reversed(cls.path) if c in by_owner), None)  # 자신부터 루트까지
        if nearest is not None:
            out[code] = nearest
    return out


def composition_of(snapshot: CompiledOntology, class_code: str) -> Spec | None:
    """분류에 적용되는 구성 선언. 조상에서 내려오며 가장 가까운 선언이 이긴다. 없으면 None."""
    return effective_compositions(snapshot).get(class_code)


def containment_edges(snapshot: CompiledOntology) -> dict[str, list[str]]:
    """분류 -> 그 분류가 포함할 수 있는 분류(선언한 분류와 그 하위 분류). 선언을 물려받는 하위 분류도 키로 둔다."""
    return {code: sorted({sub for part in spec.parts for sub in subtree(snapshot, part.class_code)})
            for code, spec in effective_compositions(snapshot).items()}


def find_cycle_through(snapshot: CompiledOntology, rule_id: str) -> list[str] | None:
    """이 규칙의 선언을 쓰는 분류 중 포함 관계로 자기 자신에게 되돌아오는 것이 있으면 그 순환 경로(시작 분류 반복). 없으면 None."""
    edges = containment_edges(snapshot)
    effective = effective_compositions(snapshot)
    for start in sorted(code for code, spec in effective.items() if spec.id == rule_id):
        parent: dict[str, str] = {first: start for first in edges[start]}
        queue: deque[str] = deque(edges[start])
        while queue:
            node = queue.popleft()
            if node == start:
                chain, current = [start], parent[start]
                while current != start:
                    chain.append(current)
                    current = parent[current]
                return [start, *reversed(chain)]
            for nxt in edges.get(node, []):
                if nxt not in parent:
                    parent[nxt] = node
                    queue.append(nxt)
    return None


def check_snapshot(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    """한 분류에 선언이 하나이고, 포함 관계가 순환하지 않는다."""
    errors: list[str] = []
    twins = sorted(r.id for r in _specs(snapshot) if r.applies_to == spec.applies_to)
    if len(twins) > 1:
        errors.append(f"{spec.applies_to}의 composed_of 선언이 둘 이상이다({', '.join(twins)})")
    cycle = find_cycle_through(snapshot, spec.id)
    if cycle is not None:
        errors.append(f"포함 관계에 순환이 있다({' -> '.join(cycle)})")
    return errors


# ---------------------------------------------------------------- 구성 판정


@dataclass(frozen=True)
class Finding:
    code: FindingCode  # missing: 필요 수량 미달, excess: 상한 초과, balance_mismatch: 합이 부모 값과 다르다
    part_class: str  # 선언 항목의 분류
    expected: str  # 사람이 읽을 기대("1개 이상", "자유도 6"처럼 코드가 만든 문장. 값은 선언과 입력에서만 온다)
    actual: str
    message: str


@dataclass(frozen=True)
class Composition:
    rule_id: str | None  # 적용된 선언. 없으면 None(판정할 틀이 없다)
    findings: tuple[Finding, ...] = ()
    unknown: tuple[str, ...] = ()  # 값이 없어 균형을 판정하지 못한 항목의 분류(맞는다고도 어긋난다고도 하지 않는다)
    undeclared: tuple[str, ...] = ()  # 어느 항목에도 맞지 않는 자식의 분류(틀은 허용 목록이 아니라 위반이 아니다)

    @property
    def ok(self) -> bool:
        return not self.findings


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _owner_part(snapshot: CompiledOntology, class_code: str, spec: Spec) -> Part | None:
    """자식 분류가 속하는 항목. 항목의 분류가 자식의 조상(자신 포함)이면 맞고, 둘 이상이면 가장 깊은(구체적인) 항목 하나."""
    cls = snapshot.classes.get(class_code)
    if cls is None:
        return None
    hits = [p for p in spec.parts if p.class_code in cls.path]
    return max(hits, key=lambda p: cls.path.index(p.class_code), default=None)


def check_composition(snapshot: CompiledOntology, parent_class: str, parent_values: Mapping[str, Any],
                      children: Sequence[tuple[str, Mapping[str, Any]]]) -> Composition:
    """부모 품목의 구성(자식 품목 목록)이 선언에 맞는가. children은 (분류 코드, 정규형 값) 하나가 품목 하나(수량 1)다.

    항목마다 수량(qty)이 min 미달이면 missing, max 초과면 excess, balance면 자식 sum 값의 합이 부모 equals 값과 다르면
    balance_mismatch다. 자식은 가장 구체적인 항목 하나에만 센다. 균형은 부모 값이나 자식 값 중 숫자가 아닌 것이 있으면
    unknown(위반이 아니다). 부모 분류에 적용되는 선언이 없으면 rule_id가 None이고 위반도 없다.
    """
    spec = composition_of(snapshot, parent_class)
    if spec is None:
        return Composition(rule_id=None)
    grouped: dict[str, list[Mapping[str, Any]]] = {p.class_code: [] for p in spec.parts}
    undeclared: list[str] = []
    for code, values in children:
        part = _owner_part(snapshot, code, spec)
        if part is None:
            undeclared.append(code)
        else:
            grouped[part.class_code].append(values)
    findings: list[Finding] = []
    unknown: list[str] = []
    for part in spec.parts:
        items = grouped[part.class_code]
        if part.qty is not None:
            findings += _qty_findings(part, len(items))
        if part.balance is not None:
            finding = _balance(part, items, parent_values)
            if finding is None:
                unknown.append(part.class_code)
            elif isinstance(finding, Finding):
                findings.append(finding)
    return Composition(rule_id=spec.id, findings=tuple(findings), unknown=tuple(unknown),
                       undeclared=tuple(sorted(set(undeclared))))


def _qty_findings(part: Part, count: int) -> list[Finding]:
    qty = part.qty
    assert qty is not None
    if count < qty.min:
        return [Finding("missing", part.class_code, f"{qty.min}개 이상", f"{count}개",
                        f"{part.class_code}이(가) {qty.min}개 이상 필요한데 {count}개다")]
    if qty.max is not None and count > qty.max:
        return [Finding("excess", part.class_code, f"{qty.max}개 이하", f"{count}개",
                        f"{part.class_code}이(가) {qty.max}개 이하여야 하는데 {count}개다")]
    return []


def _balance(part: Part, items: list[Mapping[str, Any]], parent_values: Mapping[str, Any]) -> Finding | bool | None:
    """Finding이면 어긋남, True면 맞음, None이면 값이 없어 모른다."""
    balance = part.balance
    assert balance is not None
    target = _number(parent_values.get(balance.equals))
    amounts = [_number(values.get(balance.sum)) for values in items]
    if target is None or any(a is None for a in amounts):
        return None
    total = sum(a for a in amounts if a is not None)
    if values_equal(total, target):
        return True
    return Finding("balance_mismatch", part.class_code, f"{balance.equals} {_fmt(target)}",
                   f"{part.class_code}의 {balance.sum} 합 {_fmt(total)}",
                   f"{part.class_code}의 {balance.sum} 합({_fmt(total)})이 {balance.equals}({_fmt(target)})와 다르다")


def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)
