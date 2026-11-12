"""두 스냅샷의 차이와 필요한 버전 올림 수준, 제품 보호 검사(PRD 10.2·10.4절). Neo4j 없이 도는 순수 함수다.

올림 기준: patch = 라벨·표기·정의·메시지, minor = 제약·규칙·등급·클래스나 개념·속성 추가,
major = 제품 보호 검사 대상이 되는 변경(클래스·개념·속성 삭제, 리프→비리프, 자료형·기준 단위·체계 변경,
family_root·블로킹 속성 집합 변경, 고정 값의 값→다른 값·값→없음 변경). 고정 값이 없음→값으로 좁아지는 것은 minor다
(CR-NEXT H15). major 변경도 그것을 쓰는 :Part가 있으면 sync가 막는다(마이그레이션은 뼈대 이후).

코드 이력(CR-003 E18·E19): 한 번이라도 반영된 코드는 지워도 다시 쓰지 않는다. 정의는 codes_of·retired_codes·revived_codes
하나이고, sync(되살린 코드 경고)·OntologyHistory·제안 검사가 함께 쓴다.

구조 필드(CR-007 V8·V9): Change는 target 문자열과 함께 section·code·field를 갖는다. Diff.add가 세 값을 기본값 없는
키워드 인자로 받아 늘 채운다. expand_nested는 dict 값의 변경을 잎 경로로 나누는 표시 변환이고 판정(level)은 그대로다.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from registry.ontology.compile import RESERVED_KEYS
from registry.ontology.compiled import CompiledOntology

BumpLevel = Literal["none", "patch", "minor", "major"]
BumpActual = Literal["none", "patch", "minor", "major", "lower"]  # bump_of의 반환값(낮아졌으면 "lower")
ChangeKind = Literal["added", "removed", "changed"]
DiffSection = Literal["class", "property", "concept", "unit", "rule", "severity_defaults", "version"]
TERM_SECTION = "term"  # compare.term_changes만 쓴다(diff_compiled는 만들지 않는다, CR-007 V23)
LEAF_TO_BRANCH = "leaf_to_branch"  # 리프→비리프 특수 행의 field(일반 필드 행 "leaf"와 다른 행, V8)
BLOCKING_SET = "blocking_set"  # 블로킹 집합 변경 특수 행의 field(일반 필드 행 "key_properties"와 다른 행, V8)
FIXED_CHANGE = "fixed_change"  # 고정 값(fixed)이 값→다른 값·값→없음으로 바뀐 특수 행의 field(일반 필드 행 "properties"와 다른 행, CR-NEXT H15)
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
    kind: ChangeKind
    target: str  # "Class:HexBolt", "Property:length.max" 등. 그대로 둔다(제안 검사가 이 문자열을 본다)
    before: Any = None
    after: Any = None
    section: str | None = None  # DiffSection 또는 TERM_SECTION. Diff.add가 늘 채운다(V8)
    code: str | None = None  # 클래스·속성·개념 코드, 단위 키, 규칙 id, 표기 norm, 버전. severity_defaults는 None
    field: str | None = None  # "label", LEAF_TO_BRANCH, BLOCKING_SET, 펼친 뒤 "properties.length.max". 최상위 추가·삭제는 None
    before_present: bool = True  # 최상위 추가·삭제와 펼친 한쪽에만 있는 키는 False(V10: '그쪽에 없음'과 JSON null 구분)
    after_present: bool = True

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

    def add(self, level: BumpLevel, kind: ChangeKind, target: str, before: Any = None, after: Any = None, *,
            section: str, code: str | None, field: str | None,
            before_present: bool = True, after_present: bool = True) -> None:
        """section·code·field는 기본값 없는 키워드 인자다. 호출부가 빠뜨리면 TypeError(조용한 오분류를 막는다, V8)."""
        self.changes.append(Change(level, kind, target, before, after, section=section, code=code, field=field,
                                   before_present=before_present, after_present=after_present))


def _blocking(compiled: CompiledOntology, code: str) -> list[str]:
    return sorted(kp.prop for kp in compiled.classes[code].key_properties if kp.blocking)


def _fixed_changes(old: CompiledOntology, new: CompiledOntology, code: str) -> list[tuple[str, str, str | None]]:
    """두 스냅샷에 모두 있는 클래스의 유효 고정 값 중 값→다른 값·값→없음(속성 키순, (속성, 전, 후)). 없음→값(좁힘)은 뜻이
    넓어지지 않아 여기 넣지 않는다(일반 필드 행이 minor로 낸다, CR-NEXT H15)."""
    was, now = old.fixed_values(code), new.fixed_values(code)
    return [(prop, value, now.get(prop)) for prop, value in sorted(was.items()) if now.get(prop) != value]


def _diff_fields(diff: Diff, section: DiffSection, code: str, old: dict[str, Any], new: dict[str, Any], *,
                 target: str, levels: dict[str, BumpLevel], default: BumpLevel) -> None:
    for name in sorted(set(old) | set(new)):
        if old.get(name) != new.get(name):
            diff.add(levels.get(name, default), "changed", f"{target}.{name}", old.get(name), new.get(name),
                     section=section, code=code, field=name)


def _diff_section(diff: Diff, kind: str, section: DiffSection, old: dict[str, Any], new: dict[str, Any], *,
                  removed: BumpLevel, levels: dict[str, BumpLevel], default: BumpLevel = "minor") -> None:
    for key in sorted(set(old) - set(new)):
        diff.add(removed, "removed", f"{kind}:{key}", section=section, code=key, field=None,
                 before_present=False, after_present=False)
    for key in sorted(set(new) - set(old)):
        diff.add("minor", "added", f"{kind}:{key}", section=section, code=key, field=None,
                 before_present=False, after_present=False)
    for key in sorted(set(old) & set(new)):
        _diff_fields(diff, section, key, old[key].model_dump(mode="json"), new[key].model_dump(mode="json"),
                     target=f"{kind}:{key}", levels=levels, default=default)


def diff_compiled(old: CompiledOntology | None, new: CompiledOntology) -> Diff:
    diff = Diff()
    if old is None:
        diff.add("minor", "added", f"OntologyVersion:{new.version}", section="version", code=new.version, field=None,
                 before_present=False, after_present=False)
        return diff
    class_levels: dict[str, BumpLevel] = {name: "patch" for name in _CLASS_PATCH}
    class_levels |= {"family_root": "major", "declared": "minor"}
    _diff_section(diff, "Class", "class", old.classes, new.classes, removed="major", levels=class_levels)
    for code in sorted(set(old.classes) & set(new.classes)):
        before, after = old.classes[code], new.classes[code]
        if before.leaf and not after.leaf:
            diff.add("major", "changed", f"Class:{code}.leaf(리프→비리프)", True, False, section="class", code=code,
                     field=LEAF_TO_BRANCH)
        if before.key_properties and after.key_properties and _blocking(old, code) != _blocking(new, code):
            diff.add("major", "changed", f"Class:{code}.blocking", _blocking(old, code), _blocking(new, code),
                     section="class", code=code, field=BLOCKING_SET)
        for prop, was, now in _fixed_changes(old, new, code):
            diff.add("major", "changed", f"Class:{code}.{prop}.fixed(고정 값 변경)", was, now, section="class", code=code,
                     field=FIXED_CHANGE)
    _diff_section(diff, "Property", "property", old.properties, new.properties, removed="major",
                  levels={**{n: "major" for n in _PROPERTY_MAJOR}, **{n: "patch" for n in _PROPERTY_PATCH}})
    _diff_section(diff, "Concept", "concept", old.concepts, new.concepts, removed="major",
                  levels={**{n: "major" for n in _CONCEPT_MAJOR}, **{n: "patch" for n in _CONCEPT_PATCH}})
    _diff_section(diff, "Unit", "unit", old.units, new.units, removed="minor", levels={})
    _diff_section(diff, "Rule", "rule", old.rules, new.rules, removed="minor", levels={n: "patch" for n in _RULE_PATCH})
    if old.severity_defaults != new.severity_defaults:
        diff.add("minor", "changed", "severity_defaults", old.severity_defaults, new.severity_defaults,
                 section="severity_defaults", code=None, field=None)
    return diff


def expand_nested(changes: Iterable[Change]) -> list[Change]:
    """dict 값의 변경을 잎 경로로 나눈다(CR-007 V9). 표시 변환이고 판정(level)은 그대로다. 웹 API만 쓴다.

    kind="changed"이고 전후 값이 모두 dict면 키마다 나눈다(키순, 2단 이상도). 새 field는 부모 field가 있으면
    "{부모}.{키}", None이면(severity_defaults) 키만이다. target은 "{부모 target}.{키}". 한쪽에만 있는 키는 added·removed이고
    없는 쪽의 present가 False다. 같은 값은 버린다. 목록 값과 dict가 아닌 변경은 그대로 둔다. 수준·section·code는 물려받는다.
    """
    out: list[Change] = []
    for change in changes:
        out.extend(_expand(change))
    return out


def _expand(change: Change) -> list[Change]:
    if not (change.kind == "changed" and change.before_present and change.after_present
            and isinstance(change.before, dict) and isinstance(change.after, dict)):
        return [change]
    before, after = change.before, change.after
    leaves: list[Change] = []
    for key in sorted(set(before) | set(after), key=str):
        name = str(key) if change.field is None else f"{change.field}.{key}"
        common: dict[str, Any] = {"level": change.level, "target": f"{change.target}.{key}",
                                  "section": change.section, "code": change.code, "field": name}
        if key not in after:
            leaves.append(Change(kind="removed", before=before[key], after=None, after_present=False, **common))
        elif key not in before:
            leaves.append(Change(kind="added", before=None, after=after[key], before_present=False, **common))
        elif before[key] != after[key]:
            leaves.extend(_expand(Change(kind="changed", before=before[key], after=after[key], **common)))
    return leaves or [change]  # 나눌 잎이 없으면(같다고 비교되는 dict) 원래 변경을 숨기지 않는다


def version_key(text: str) -> tuple[int, int, int]:
    """버전 문자열의 semver 정렬 키(bump_of와 버전 열람이 함께 쓴다). 점으로 나눈 정수 셋이 아니면 ValueError."""
    parts = text.split(".")
    if len(parts) != 3:
        raise ValueError(f"semver가 아니다: {text!r}")
    major, minor, patch = (int(x) for x in parts)
    return major, minor, patch


def bump_of(old_version: str, new_version: str) -> BumpActual:
    """실제 올림 수준. 낮아졌으면 "lower"."""
    old, new = version_key(old_version), version_key(new_version)
    if new < old:
        return "lower"
    if new == old:
        return "none"
    if new[0] > old[0]:
        return "major"
    if new[1] > old[1]:
        return "minor"
    return "patch"


def bump_sufficient(required: BumpLevel, actual: BumpActual, *, same_hash: bool) -> bool:
    """실제 올림이 필요한 수준에 충분한가(CR-007 V12). loader.Report.problems의 버전 판정과 모든 조합에서 같다.

    해시가 같으면 sync는 아무것도 쓰지 않으므로 참이다. 아니면 낮아졌거나(lower) 그대로(none)면 거짓이고,
    그 밖에는 RANK[actual] ≥ RANK[required]다.
    """
    if same_hash:
        return True
    if actual in ("lower", "none"):
        return False
    return RANK[actual] >= RANK[required]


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
            out.extend(f"클래스 {code}의 고정 값 변경({prop}: {was}→{now}): {_who(parts)}"
                       for prop, was, now in _fixed_changes(old, new, code))
    for code, parts in sorted(usage.concepts.items()):
        concept = new.concepts.get(code)
        if concept is None:
            out.append(f"개념 {code} 삭제: {_who(parts)}이 쓴다")
        elif old is not None and code in old.concepts:
            if old.concepts[code].scheme != concept.scheme:
                out.append(f"개념 {code}의 체계 변경({old.concepts[code].scheme}→{concept.scheme}): {_who(parts)}")
            if old.concepts[code].selectable and not concept.selectable:
                out.append(f"개념 {code}이(가) 선택할 수 없게 됨(selectable true→false): {_who(parts)}이 쓴다")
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


def revalidation_impacts(old: CompiledOntology | None, new: CompiledOntology,
                         parts: list[tuple[str, str, dict[str, Any]]]) -> list[str]:
    """기존 품목을 새 스냅샷의 validate()로 다시 검사해, 옛 스냅샷에서는 없던 error 등급 위반을 보고한다(CR-003 K4, 점검 G8).

    parts = [(part_no, class_code, :Part 속성 전체)]. RESERVED_KEYS(메타 필드)는 빼고, 각 스냅샷의 명세에 있는 키만 넣는다
    (project). 필수·범위·pattern·허용 개념·규칙을 모두 본다. 보고 전용이라 sync를 막지 않는다(Report.impacts).
    새 스냅샷에 없는 클래스는 보호 검사(protection_violations)가 맡으므로 건너뛴다.
    """
    if old is None:
        return []
    bad: dict[tuple[str, str], list[str]] = defaultdict(list)
    for part_no, class_code, raw in parts:
        if class_code not in new.classes:
            continue
        values = {k: v for k, v in raw.items() if k not in RESERVED_KEYS}
        before = _error_keys(old, class_code, values) if class_code in old.classes else set()
        for key in sorted(_error_keys(new, class_code, values) - before):
            bad[(class_code, key)].append(part_no)
    return [f"{class_code}.{key}: 기존 {_who(nos)}이 규칙에 맞지 않게 됨" for (class_code, key), nos in sorted(bad.items())]


def _error_keys(snapshot: CompiledOntology, class_code: str, values: dict[str, Any]) -> set[str]:
    """error 등급 위반의 식별 문자열. 형식은 "속성(이슈 코드)"로 고정한다("length(out_of_range)",
    규칙 위반은 "length(cross_rule, 규칙 length_over_300)", 값 표 위반은 "pitch(cross_rule)"). 보고 문장은 그 앞에 "클래스."를 붙인다("HexBolt.length(out_of_range)")."""
    kept, _ = snapshot.project(class_code, values)
    out: set[str] = set()
    for issue in snapshot.validate(class_code, kept):
        if issue["level"] != "error":
            continue
        rule = (issue.get("data") or {}).get("rule")
        detail = issue["code"] if rule is None else f"{issue['code']}, 규칙 {rule}"
        out.add(f"{issue['prop_key']}({detail})")
    return out


# ---------------------------------------------------------------- 코드 이력(CR-003 E18·E19)


@dataclass(frozen=True)
class CodeHistory:
    """종류별 코드 집합. 한 스냅샷의 코드이거나, 여러 스냅샷의 합집합(OntologyHistory.codes_ever)이다."""

    classes: frozenset[str] = frozenset()
    properties: frozenset[str] = frozenset()
    concepts: frozenset[str] = frozenset()
    schemes: frozenset[str] = frozenset()

    def __or__(self, other: CodeHistory) -> CodeHistory:
        return CodeHistory(self.classes | other.classes, self.properties | other.properties,
                           self.concepts | other.concepts, self.schemes | other.schemes)

    def __sub__(self, other: CodeHistory) -> CodeHistory:
        return CodeHistory(self.classes - other.classes, self.properties - other.properties,
                           self.concepts - other.concepts, self.schemes - other.schemes)

    def __and__(self, other: CodeHistory) -> CodeHistory:
        return CodeHistory(self.classes & other.classes, self.properties & other.properties,
                           self.concepts & other.concepts, self.schemes & other.schemes)

    def __bool__(self) -> bool:
        return bool(self.classes or self.properties or self.concepts or self.schemes)

    def targets(self) -> list[str]:
        """["Class:HexBolt", "Property:length", "Concept:SUS304", "Scheme:material"] 형식(diff.Change.target과 같은 접두어)."""
        return [f"{prefix}:{code}" for prefix, codes in (("Class", self.classes), ("Property", self.properties),
                                                         ("Concept", self.concepts), ("Scheme", self.schemes))
                for code in sorted(codes)]


SHARED_PREFIX = "Scheme:"  # 겹침에서 빼는 targets() 접두(is_owned_code)


def is_owned_code(target: str) -> bool:
    """제안끼리, 제안과 스냅샷의 '겹침'을 따지는 코드인가(targets() 꼴). 체계는 필드 없이 개념·속성이 쓰면 생기는 이름이라
    이미 있는 체계를 다시 쓰거나 다른 제안이 같은 새 체계를 먼저 반영해도 덮어쓰는 것이 없다. 제안 검사 not_additive,
    mark-synced(superseded·충돌), introduced가 이 정의 하나를 쓴다."""
    return not target.startswith(SHARED_PREFIX)


def owned_codes(targets: Iterable[str]) -> frozenset[str]:
    """targets 중 겹침을 따지는 코드(is_owned_code)."""
    return frozenset(filter(is_owned_code, targets))


def codes_of(compiled: CompiledOntology) -> CodeHistory:
    """한 스냅샷의 클래스·속성·개념·체계 코드. 체계는 개념이 속한 것과 속성이 참조하는 것."""
    schemes = {c.scheme for c in compiled.concepts.values()} | {p.scheme for p in compiled.properties.values() if p.scheme}
    return CodeHistory(frozenset(compiled.classes), frozenset(compiled.properties), frozenset(compiled.concepts),
                       frozenset(schemes))


def history_of(snapshots: Iterable[CompiledOntology]) -> CodeHistory:
    """여러 스냅샷(모든 :OntologyVersion)의 코드 합집합."""
    out = CodeHistory()
    for snapshot in snapshots:
        out |= codes_of(snapshot)
    return out


def retired_codes(history: CodeHistory, current: CompiledOntology) -> CodeHistory:
    """한 번 반영됐다가 지금 스냅샷에는 없는 코드. 다시 쓰지 않는다(제안 검사 retired_code)."""
    return history - codes_of(current)


def revived_codes(history: CodeHistory, previous: CompiledOntology | None, new: CompiledOntology) -> CodeHistory:
    """지워졌던 코드(이력에 있고 previous에 없음) 중 new가 다시 쓰는 것. sync가 경고한다(막지 않는다)."""
    retired = history if previous is None else retired_codes(history, previous)
    return retired & codes_of(new)
