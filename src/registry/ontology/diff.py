"""두 스냅샷의 차이와 필요한 버전 올림 수준, 제품 보호 검사(PRD 10.2·10.4절). Neo4j 없이 도는 순수 함수다.

올림 기준: patch = 라벨·표기·정의·메시지, minor = 제약·규칙·등급·클래스나 개념·속성 추가,
major = 제품 보호 검사 대상이 되는 변경(클래스·개념·속성 삭제, 리프→비리프, 자료형·기준 단위·체계 변경,
family_root·블로킹 속성 집합 변경). major 변경도 그것을 쓰는 :Part가 있으면 sync가 막는다(마이그레이션은 뼈대 이후).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from registry.ontology.compiled import CompiledOntology

BumpLevel = Literal["none", "patch", "minor", "major"]
RANK: dict[str, int] = {"none": 0, "patch": 1, "minor": 2, "major": 3}

_CLASS_PATCH = frozenset({"label", "definition", "terms"})
_PROPERTY_MAJOR = frozenset({"datatype", "canonical_unit", "scheme"})
_PROPERTY_PATCH = frozenset({"label", "terms"})
_CONCEPT_MAJOR = frozenset({"scheme"})
_CONCEPT_PATCH = frozenset({"pref_label", "terms"})
_RULE_PATCH = frozenset({"message"})


@dataclass(frozen=True)
class Change:
    level: BumpLevel
    kind: Literal["added", "removed", "changed"]
    target: str  # "Class:HexBolt", "Property:length.max" 등
    before: Any = None
    after: Any = None

    def describe(self) -> str:
        if self.kind == "changed":
            return f"[{self.level}] {self.target}: {self.before!r} → {self.after!r}"
        return f"[{self.level}] {self.kind} {self.target}"


@dataclass
class Diff:
    changes: list[Change] = field(default_factory=list)

    @property
    def level(self) -> BumpLevel:
        return max((c.level for c in self.changes), key=RANK.__getitem__, default="none")

    def add(self, level: BumpLevel, kind: Literal["added", "removed", "changed"], target: str,
            before: Any = None, after: Any = None) -> None:
        self.changes.append(Change(level, kind, target, before, after))


def _blocking(compiled: CompiledOntology, code: str) -> list[str]:
    return sorted(kp.prop for kp in compiled.classes[code].key_properties if kp.blocking)


def _diff_fields(diff: Diff, target: str, old: dict[str, Any], new: dict[str, Any], levels: dict[str, BumpLevel],
                 default: BumpLevel) -> None:
    for name in sorted(set(old) | set(new)):
        if old.get(name) != new.get(name):
            diff.add(levels.get(name, default), "changed", f"{target}.{name}", old.get(name), new.get(name))


def _diff_section(diff: Diff, kind: str, old: dict[str, Any], new: dict[str, Any], *, removed: BumpLevel,
                  levels: dict[str, BumpLevel], default: BumpLevel = "minor") -> None:
    for key in sorted(set(old) - set(new)):
        diff.add(removed, "removed", f"{kind}:{key}")
    for key in sorted(set(new) - set(old)):
        diff.add("minor", "added", f"{kind}:{key}")
    for key in sorted(set(old) & set(new)):
        _diff_fields(diff, f"{kind}:{key}", old[key].model_dump(mode="json"), new[key].model_dump(mode="json"),
                     levels, default)


def diff_compiled(old: CompiledOntology | None, new: CompiledOntology) -> Diff:
    diff = Diff()
    if old is None:
        diff.add("minor", "added", f"OntologyVersion:{new.version}")
        return diff
    class_levels: dict[str, BumpLevel] = {name: "patch" for name in _CLASS_PATCH}
    class_levels |= {"family_root": "major", "declared": "minor"}
    _diff_section(diff, "Class", old.classes, new.classes, removed="major", levels=class_levels)
    for code in sorted(set(old.classes) & set(new.classes)):
        before, after = old.classes[code], new.classes[code]
        if before.leaf and not after.leaf:
            diff.add("major", "changed", f"Class:{code}.leaf(리프→비리프)", True, False)
        if before.key_properties and after.key_properties and _blocking(old, code) != _blocking(new, code):
            diff.add("major", "changed", f"Class:{code}.blocking", _blocking(old, code), _blocking(new, code))
    _diff_section(diff, "Property", old.properties, new.properties, removed="major",
                  levels={**{n: "major" for n in _PROPERTY_MAJOR}, **{n: "patch" for n in _PROPERTY_PATCH}})
    _diff_section(diff, "Concept", old.concepts, new.concepts, removed="major",
                  levels={**{n: "major" for n in _CONCEPT_MAJOR}, **{n: "patch" for n in _CONCEPT_PATCH}})
    _diff_section(diff, "Unit", old.units, new.units, removed="minor", levels={})
    _diff_section(diff, "Rule", old.rules, new.rules, removed="minor", levels={n: "patch" for n in _RULE_PATCH})
    if old.severity_defaults != new.severity_defaults:
        diff.add("minor", "changed", "severity_defaults", old.severity_defaults, new.severity_defaults)
    return diff


def _version(text: str) -> tuple[int, int, int]:
    major, minor, patch = (int(x) for x in text.split("."))
    return major, minor, patch


def bump_of(old_version: str, new_version: str) -> BumpLevel | Literal["lower"]:
    """실제 올림 수준. 낮아졌으면 "lower"."""
    old, new = _version(old_version), _version(new_version)
    if new < old:
        return "lower"
    if new == old:
        return "none"
    if new[0] > old[0]:
        return "major"
    if new[1] > old[1]:
        return "minor"
    return "patch"


# ---------------------------------------------------------------- 제품 보호 검사(10.4절 3번)


@dataclass(frozen=True)
class PartUsage:
    """Neo4j의 :Part가 쓰는 것. 값은 그 품번 목록(오류 메시지의 개수·예시용)."""

    classes: dict[str, list[str]] = field(default_factory=dict)
    concepts: dict[str, list[str]] = field(default_factory=dict)
    properties: dict[str, list[str]] = field(default_factory=dict)


def _who(part_nos: list[str]) -> str:
    return f"품목 {len(part_nos)}건(예: {', '.join(sorted(part_nos)[:3])})"


def protection_violations(old: CompiledOntology | None, new: CompiledOntology, usage: PartUsage) -> list[str]:
    """기존 값의 뜻이나 조회 키가 바뀌는 변경. 하나라도 있으면 sync를 막는다."""
    out: list[str] = []
    for code, parts in sorted(usage.classes.items()):
        cls = new.classes.get(code)
        if cls is None:
            out.append(f"클래스 {code} 삭제: {_who(parts)}이 쓴다")
        elif not cls.leaf:
            out.append(f"클래스 {code}가 리프가 아니게 됨: {_who(parts)}이 쓴다")
        elif old is not None and code in old.classes:
            if old.classes[code].family_root != cls.family_root:
                out.append(f"클래스 {code}의 family_root 변경({old.classes[code].family_root}→{cls.family_root}): {_who(parts)}")
            elif _blocking(old, code) != _blocking(new, code):
                out.append(f"클래스 {code} 계열의 블로킹 속성 변경({_blocking(old, code)}→{_blocking(new, code)}): {_who(parts)}")
    for code, parts in sorted(usage.concepts.items()):
        concept = new.concepts.get(code)
        if concept is None:
            out.append(f"개념 {code} 삭제: {_who(parts)}이 쓴다")
        elif old is not None and code in old.concepts and old.concepts[code].scheme != concept.scheme:
            out.append(f"개념 {code}의 체계 변경({old.concepts[code].scheme}→{concept.scheme}): {_who(parts)}")
    for key, parts in sorted(usage.properties.items()):
        prop = new.properties.get(key)
        if prop is None:
            out.append(f"속성 {key} 삭제(이름 변경 포함): {_who(parts)}에 값이 있다")
        elif old is not None and key in old.properties:
            before = old.properties[key]
            for name in sorted(_PROPERTY_MAJOR):
                if getattr(before, name) != getattr(prop, name):
                    out.append(f"속성 {key}의 {name} 변경({getattr(before, name)}→{getattr(prop, name)}): {_who(parts)}에 값이 있다")
    return out


def constraint_impacts(old: CompiledOntology | None, new: CompiledOntology,
                       parts: list[tuple[str, str, dict[str, Any]]]) -> list[str]:
    """바뀐 필수·범위 제약 때문에 새로 규칙에 맞지 않게 되는 기존 품목 수. parts = [(part_no, class_code, values)]."""
    if old is None:
        return []
    out: list[str] = []
    for code in sorted(set(old.classes) & set(new.classes)):
        changed = [p for p, eff in new.classes[code].properties.items()
                   if old.classes[code].properties.get(p) != eff]
        for prop in changed:
            eff = new.classes[code].properties[prop]
            bad = [no for no, cls, values in parts if cls == code and _violates(values.get(prop), eff)]
            if bad:
                before = _rule_text(old.classes[code].properties.get(prop))
                out.append(f"{code}.{prop} ({before} → {_rule_text(eff)}): 기존 {_who(bad)}이 규칙에 맞지 않게 됨")
    return out


def _violates(value: Any, eff: Any) -> bool:
    if value is None:
        return bool(eff.required)
    if not isinstance(value, int | float):
        return False
    return (eff.min is not None and value < eff.min) or (eff.max is not None and value > eff.max)


def _rule_text(eff: Any) -> str:
    return "없음" if eff is None else f"required={eff.required}, min={eff.min}, max={eff.max}"
