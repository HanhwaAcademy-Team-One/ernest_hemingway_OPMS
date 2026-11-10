"""substitutes: 한 분류의 부품이 다른 분류의 부품을 대신할 수 있는가. 방향이 있다("A가 B를 대신한다"는 "B가 A를 대신한다"가 아니다).

applies_to가 대신하는 쪽(replacement), replaces가 대신 받는 쪽(original)이다. 하위 분류에도 적용된다.
- same: 값이 달라서는 안 되는 속성(호칭·피치·길이). 다르면 '불가', 한쪽이 모르면 '알 수 없음'
- confirm: 달라도 대체는 되지만 사람이 확인해야 하는 속성(재질·표면처리·강도 등급). 다르거나 대신하는 쪽에 값이 없으면 '조건부'
- absorbs: 대신하는 부품이 **함께 없앨 수 있는** 부품의 분류. 예: 플랜지볼트는 볼트 + 평와셔를 한 부품으로 대신한다.
  흡수하려면 그 부품의 기능(class_trait의 function)을 대신하는 쪽도 가져야 한다. 그래서 하중 분산을 하는 평와셔는 되고,
  풀림 방지를 하는 스프링·톱니와셔나 기능이 다른 특수 와셔는 안 된다. 이 일관성은 컴파일러가 확인한다(check_snapshot)
  - cover: 흡수하는 부품 크기를 덮는가. 예: 플랜지 지름(flangeDiameter)이 평와셔 외경(outerDiameter) 이상이어야 한다
- 두 분류가 가진 특성(class_trait)이 다르면(예: 공구 필요 → 공구 불필요) 대체는 되지만 '조건부'로 그 차이를 알린다
  (기능 체계 function은 absorbs가 보므로 차이로 세지 않는다)

판정(Substitution.verdict): ok(대체 가능) / conditional(조건부: 이유 목록) / unknown(값을 몰라 판단 불가) / no(불가: 이유 목록).
등록 검증(evaluate)에는 걸리지 않는다. 숫자는 값으로 견준다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from registry.ontology.rules.base import spec_of, values_equal
from registry.ontology.rules.class_trait import FUNCTION, functions_of, traits_of
from registry.ontology.spec import PropertySpec, RuleBase
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

TYPE = "substitutes"
DECLARATIVE = True  # 품목 하나를 검증하는 규칙이 아니다(컴파일러가 클래스의 rules에 넣지 않는다)
_TOLERANCE = 1e-9

Verdict = Literal["ok", "conditional", "unknown", "no"]
Item = tuple[str, Mapping[str, Any]]  # (분류 코드, 정규형 값)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class Cover(_Model):
    """대신하는 부품의 prop 값이 흡수되는 부품의 at_least 값 이상이어야 한다."""

    prop: str
    at_least: str


class Absorb(_Model):
    cls: str = Field(alias="class")
    cover: Cover | None = None


class Spec(RuleBase):
    type: Literal["substitutes"]
    replaces: str
    same: list[str] = Field(default_factory=list)
    confirm: list[str] = Field(default_factory=list)
    absorbs: list[Absorb] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> Spec:
        if self.replaces == self.applies_to:
            raise ValueError("replaces는 applies_to와 다른 분류여야 한다")
        if set(self.same) & set(self.confirm):
            raise ValueError("same과 confirm에 같은 속성이 있다")
        for name, keys in (("same", self.same), ("confirm", self.confirm)):
            if len(set(keys)) != len(keys):
                raise ValueError(f"{name}에 같은 속성이 두 번 있다")
        classes = [a.cls for a in self.absorbs]
        if len(set(classes)) != len(classes):
            raise ValueError("absorbs에 같은 분류가 두 번 있다")
        if {self.applies_to, self.replaces} & set(classes):
            raise ValueError("absorbs에 applies_to나 replaces 분류가 있다")
        return self


def _unique(items: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _cover_props(spec: Spec) -> list[tuple[str, Cover]]:
    return [(a.cls, a.cover) for a in spec.absorbs if a.cover is not None]


def props(spec: Spec) -> list[str]:
    return _unique([*spec.same, *spec.confirm, *(c.prop for _, c in _cover_props(spec)),
                    *(c.at_least for _, c in _cover_props(spec))])


def class_props(spec: Spec) -> dict[str, list[str]]:
    """대신하는 쪽·받는 쪽은 same·confirm 속성을, 대신하는 쪽은 cover.prop을, 흡수되는 쪽은 cover.at_least를 가져야 한다."""
    need: dict[str, list[str]] = {
        spec.applies_to: _unique([*spec.same, *spec.confirm, *(c.prop for _, c in _cover_props(spec))]),
        spec.replaces: _unique([*spec.same, *spec.confirm]),
    }
    for absorbed, cover in _cover_props(spec):
        need[absorbed] = [cover.at_least]
    for a in spec.absorbs:
        need.setdefault(a.cls, [])
    return need


def other_classes(spec: Spec) -> list[str]:
    return [spec.replaces, *(a.cls for a in spec.absorbs)]


def check(spec: Spec, properties: Mapping[str, PropertySpec]) -> list[str]:
    out: list[str] = []
    for _, cover in _cover_props(spec):
        for key in (cover.prop, cover.at_least):
            prop = properties.get(key)
            if prop is not None and prop.datatype != "decimal":
                out.append(f"cover의 {key}은(는) decimal이어야 한다({prop.datatype})")
    return out


def check_snapshot(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    """흡수되는 부품의 기능을 대신하는 쪽도 가져야 한다. 기능이 선언돼 있지 않으면 대신해도 되는지 알 수 없다."""
    out: list[str] = []
    mine = functions_of(snapshot, spec.applies_to)
    for absorb in spec.absorbs:
        needed = functions_of(snapshot, absorb.cls)
        if not needed:
            out.append(f"{absorb.cls}에 기능(class_trait, 체계 {FUNCTION})이 선언돼 있지 않아 대신해도 되는지 알 수 없다")
        elif needed - mine:
            out.append(f"{absorb.cls}의 기능({_labels(snapshot, needed - mine)})을 {spec.applies_to}가 하지 않는다"
                       "(대신할 수 없다. 대신하는 쪽에 그 기능을 선언하거나 absorbs에서 뺀다)")
    return out


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """등록 검증에서는 하지 않는다. 대체는 부품 둘 이상이 있어야 판단한다(judge_substitution)."""
    return []


# ---------------------------------------------------------------- 판정


@dataclass(frozen=True)
class Reason:
    kind: str  # 아래 _LEVEL의 키
    subject: str  # 속성 키, 분류 코드, 특성 체계
    detail: str = ""


@dataclass(frozen=True)
class Substitution:
    verdict: Verdict
    reasons: tuple[Reason, ...] = ()


_LEVEL: dict[str, Verdict] = {
    "not_applicable": "no", "same_differs": "no", "not_absorbable": "no", "cover_short": "no",
    "same_missing": "unknown", "cover_unknown": "unknown",
    "confirm_differs": "conditional", "confirm_missing": "conditional", "trait_changed": "conditional",
}
_RANK: dict[Verdict, int] = {"ok": 0, "conditional": 1, "unknown": 2, "no": 3}


def _labels(snapshot: CompiledOntology, codes: Sequence[str] | frozenset[str]) -> str:
    return ", ".join(snapshot.concepts[c].pref_label if c in snapshot.concepts else c for c in sorted(codes))


def _under(snapshot: CompiledOntology, class_code: str, ancestor: str) -> bool:
    cls = snapshot.classes.get(class_code)
    return cls is not None and ancestor in cls.path


def _spec(snapshot: CompiledOntology, rule_id: str) -> Spec:
    rule = snapshot.rules[rule_id]
    if rule.type != TYPE:
        raise ValueError(f"규칙 {rule_id}은(는) {TYPE}이(가) 아니다({rule.type})")
    spec = spec_of(rule_id, rule)
    assert isinstance(spec, Spec)
    return spec


def judge_substitution(snapshot: CompiledOntology, rule_id: str, replacement: Item, original: Item,
                       absorbed: Sequence[Item] = ()) -> Substitution:
    """replacement가 original을 대신할 수 있는가. absorbed는 replacement가 함께 대신해 없앨 부품들(없어도 된다).
    분류는 부품의 클래스 코드(리프)다. 규칙의 분류 쌍이 아니면 '불가'(not_applicable)다."""
    spec = _spec(snapshot, rule_id)
    (rc, rv), (oc, ov) = replacement, original
    if not (_under(snapshot, rc, spec.applies_to) and _under(snapshot, oc, spec.replaces)):
        return Substitution("no", (Reason("not_applicable", f"{rc} → {oc}", "이 규칙이 다루는 분류 쌍이 아니다"),))
    reasons: list[Reason] = []
    for prop in spec.same:
        a, b = rv.get(prop), ov.get(prop)
        if a is None or b is None:
            reasons.append(Reason("same_missing", prop))
        elif not values_equal(a, b):
            reasons.append(Reason("same_differs", prop, f"{b} → {a}"))
    for prop in spec.confirm:
        a, b = rv.get(prop), ov.get(prop)
        if b is not None and a is None:
            reasons.append(Reason("confirm_missing", prop, f"원품 {b}, 대신하는 쪽은 값 없음"))
        elif a is not None and b is not None and not values_equal(a, b):
            reasons.append(Reason("confirm_differs", prop, f"{b} → {a}"))
    mine, theirs = traits_of(snapshot, rc), traits_of(snapshot, oc)
    for trait in sorted((set(mine) | set(theirs)) - {FUNCTION}):
        if mine.get(trait, ()) != theirs.get(trait, ()):
            before, after = _labels(snapshot, theirs.get(trait, ())), _labels(snapshot, mine.get(trait, ()))
            reasons.append(Reason("trait_changed", trait, f"{before or '없음'} → {after or '없음'}"))
    for ac, av in absorbed:
        reasons += _absorb(snapshot, spec, rc, rv, ac, av)
    verdict = max((_LEVEL[r.kind] for r in reasons), key=_RANK.__getitem__, default="ok")
    return Substitution(verdict, tuple(reasons))


def _absorb(snapshot: CompiledOntology, spec: Spec, rc: str, rv: Mapping[str, Any], ac: str,
            av: Mapping[str, Any]) -> list[Reason]:
    entry = next((a for a in spec.absorbs if _under(snapshot, ac, a.cls)), None)
    lacking = functions_of(snapshot, ac) - functions_of(snapshot, rc)
    if entry is None or lacking:
        why = f"기능({_labels(snapshot, lacking)})을 {rc}가 하지 않는다" if lacking else "이 규칙이 흡수하는 분류가 아니다"
        return [Reason("not_absorbable", ac, why)]
    if entry.cover is None:
        return []
    have, need = rv.get(entry.cover.prop), av.get(entry.cover.at_least)
    if have is None or need is None:
        return [Reason("cover_unknown", entry.cover.prop, f"{entry.cover.prop} 또는 {entry.cover.at_least} 값을 모른다")]
    if have + _TOLERANCE < need:
        return [Reason("cover_short", entry.cover.prop, f"{entry.cover.prop} {have} < {entry.cover.at_least} {need}")]
    return []


# ---------------------------------------------------------------- 분류 계층을 따라 규칙 찾기


@dataclass(frozen=True)
class Option:
    rule_id: str
    replacement: str  # 대신하는 쪽 분류(규칙에 적힌 그대로)
    original: str  # 대신 받는 쪽 분류
    absorbs: tuple[str, ...]  # 함께 없앨 수 있는 부품의 분류


def _options(snapshot: CompiledOntology) -> list[Option]:
    return [Option(rid, s.applies_to, s.replaces, tuple(a.cls for a in s.absorbs))
            for rid, s in ((rid, spec_of(rid, r)) for rid, r in sorted(snapshot.rules.items()) if r.type == TYPE)
            if isinstance(s, Spec)]


def replacements_for(snapshot: CompiledOntology, original_class: str) -> list[Option]:
    """이 분류의 부품을 대신할 수 있는 분류들(규칙 id순)."""
    return [o for o in _options(snapshot) if _under(snapshot, original_class, o.original)]


def replaceable_by(snapshot: CompiledOntology, replacement_class: str) -> list[Option]:
    """이 분류의 부품이 대신할 수 있는 분류들(규칙 id순)."""
    return [o for o in _options(snapshot) if _under(snapshot, replacement_class, o.replacement)]
