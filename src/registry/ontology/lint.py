"""컴파일 lint(CR-003 E15~E17, 점검 R-2·R-4·R-5, G4·G5). compile_source가 펼친 뒤에 부르고, 제안 검사(U3b)가 엄격 모드로 다시 부른다.

오류(L)는 CompileError에 합쳐 컴파일을 막고, 경고(W)는 CompiledOntology.warnings에 남긴다(해시 밖).
- L1 리프에 family_root가 없다(dedupe가 후보 조회를 건너뛰고 등록 잠금 키가 "family:None"이 된다)
- L2 명명 규칙(naming.py)
- L3 같은 종류 안에서 대소문자만 다른 코드
- L4 정규화한 클래스 표기(코드·라벨·terms)가 서로 다른 두 클래스를 가리킨다
- L5 엄격 모드(new_classes)에서 W4 조건에 걸리는 새 리프
- L6 계열 루트(key_properties를 둔 클래스)의 blocking 속성 1개 이상·핵심 속성 2개 이상·blocking 속성은 루트에서 required
- W1 어느 리프의 유효 속성도 아닌 속성(fit_check의 문맥값으로만 쓰는 속성은 뺀다), 어느 속성도 쓰지 않는 체계(개념형 속성의 scheme, 값 표의 열 체계, class_trait 규칙의 체계)
- W2 정의가 빈 클래스
- W3 선택 가능한 하위가 하나도 없는 선택 불가 개념
- W4 같은 부모의 리프끼리 own_distinguishing 집합이 같다(빈 집합 둘 이상 포함). 단, 쌍 단위로 양쪽이 모두 고정한
  속성(constraints fixed) 중 값이 다른 것이 있으면 구분된 것이다(CR-NEXT H7). 한쪽만 고정한 속성은 구분으로 보지 않는다
- W5 정규화한 속성 표기가 서로 다른 두 속성을 가리킨다

판정은 펼친 스냅샷(built)으로 하고, 원본(src)은 '원본에 key_properties를 적었는가'처럼 펼치면 사라지는 사실만 본다.
target은 diff.Change.target과 같은 형식("Class:HexBolt", "Property:length", "Term:<정규화 표기>")이다.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import codes_of
from registry.ontology.naming import NameKind, name_problem
from registry.ontology.rules.base import rule_context_props, rule_schemes
from registry.ontology.spec import SourceFiles

ERROR_CODES = frozenset({"L1", "L2", "L3", "L4", "L5", "L6"})
WARNING_CODES = frozenset({"W1", "W2", "W3", "W4", "W5"})
MIN_KEY_PROPERTIES = 2  # 점검 R-4: 계열 루트의 핵심 속성 최소 개수
MIN_BLOCKING = 1  # 점검 R-4: 계열 루트의 blocking 속성 최소 개수
_TARGET_PREFIX: dict[NameKind, str] = {"class": "Class", "property": "Property", "concept": "Concept",
                                        "scheme": "Scheme", "rule": "Rule"}


@dataclass(frozen=True, order=True)
class LintFinding:
    code: str  # ERROR_CODES 또는 WARNING_CODES
    target: str
    message: str

    def text(self) -> str:
        return f"[{self.code}] {self.target}: {self.message}"


@dataclass(frozen=True)
class LintResult:
    errors: tuple[LintFinding, ...] = ()
    warnings: tuple[LintFinding, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors

    def error_texts(self) -> list[str]:
        return [f.text() for f in self.errors]

    def warning_texts(self) -> list[str]:
        return [f.text() for f in self.warnings]


def lint(src: SourceFiles, built: CompiledOntology, *, new_classes: frozenset[str] = frozenset()) -> LintResult:
    """src는 원본, built는 그 원본을 펼친 스냅샷(해시 전이어도 된다). new_classes를 주면 엄격 모드(새 리프의 W4 → L5)."""
    checks: tuple[Callable[[SourceFiles, CompiledOntology], Iterable[LintFinding]], ...] = (
        _family_roots, _names, _case_clashes, _class_terms, _family_keys, _unused, _definitions, _dead_concepts,
        _property_terms,
    )
    findings = [f for check in checks for f in check(src, built)]
    findings += _siblings(built, new_classes)
    return LintResult(errors=tuple(sorted(f for f in findings if f.code in ERROR_CODES)),
                      warnings=tuple(sorted(f for f in findings if f.code in WARNING_CODES)))


def _codes(built: CompiledOntology) -> dict[NameKind, Iterable[str]]:
    codes = codes_of(built)
    return {"class": codes.classes, "property": codes.properties, "concept": codes.concepts, "scheme": codes.schemes,
            "rule": built.rules}


# ---------------------------------------------------------------- 오류


def _family_roots(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    for code, cls in built.classes.items():
        if cls.leaf and cls.family_root is None:
            yield LintFinding("L1", f"Class:{code}", "리프인데 family_root가 없다(자신이나 조상에 key_properties를 둔다)")


def _names(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    for kind, codes in _codes(built).items():
        for code in codes:
            problem = name_problem(kind, code)
            if problem is not None:
                yield LintFinding("L2", f"{_TARGET_PREFIX[kind]}:{code}", problem)


def _case_clashes(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    for kind, codes in _codes(built).items():
        groups: dict[str, set[str]] = defaultdict(set)
        for code in codes:
            groups[code.casefold()].add(code)
        for group in groups.values():
            for code in sorted(group) if len(group) > 1 else ():
                others = ", ".join(sorted(group - {code}))
                yield LintFinding("L3", f"{_TARGET_PREFIX[kind]}:{code}", f"대소문자만 다른 코드 {others}이(가) 있다")


def _clashes(terms_by_code: dict[str, list[str]]) -> dict[str, list[str]]:
    """정규화 표기 → 그 표기를 가진 코드(둘 이상인 것만)."""
    owners: dict[str, set[str]] = defaultdict(set)
    for code, terms in terms_by_code.items():
        for term in terms:
            owners[term].add(code)
    return {term: sorted(codes) for term, codes in owners.items() if len(codes) > 1}


def _class_terms(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    for term, codes in _clashes({code: cls.terms for code, cls in built.classes.items()}).items():
        yield LintFinding("L4", f"Term:{term}", f"클래스 표기가 서로 다른 클래스 {', '.join(codes)}을(를) 함께 가리킨다")


def _family_keys(src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    for code, spec in src.classes.items():
        if spec.key_properties is None:
            continue
        cls, target = built.classes[code], f"Class:{code}"
        blocking = [kp.prop for kp in cls.key_properties if kp.blocking]
        if len(blocking) < MIN_BLOCKING:
            yield LintFinding("L6", target, f"계열 루트의 key_properties에 blocking 속성이 {MIN_BLOCKING}개 이상 있어야 한다")
        if len(cls.key_properties) < MIN_KEY_PROPERTIES:
            yield LintFinding("L6", target, f"계열 루트의 핵심 속성이 {MIN_KEY_PROPERTIES}개 이상이어야 한다"
                                            f"(지금 {len(cls.key_properties)}개)")
        for prop in blocking:
            eff = cls.properties.get(prop)
            if eff is None or not eff.required:
                yield LintFinding("L6", target, f"blocking 속성 {prop}은(는) 이 계열 루트에서 required: true여야 한다")


def _fixed_apart(a: dict[str, str], b: dict[str, str]) -> bool:
    """양쪽이 모두 고정한 속성 중 값이 다른 것이 있다(CR-NEXT H7). 한쪽만 고정한 속성은 구분으로 보지 않는다."""
    return any(a[p] != b[p] for p in a.keys() & b.keys())


def _twin_reason(parent: str, marks: frozenset[str], twins: list[str], fixed: dict[str, dict[str, str]], code: str) -> str:
    """구분되지 않는 쌍의 문장. 고정 값이 하나도 없으면 고정 값 도입 전 문장과 같고, 있을 때만 고정 값 설명을 덧붙인다."""
    others = ", ".join(twins)
    head = (f"같은 부모 {parent}의 리프 {others}와(과) 함께 구분 속성(distinguishing_properties)이 없다" if not marks
            else f"같은 부모 {parent}의 리프 {others}와(과) 구분 속성 집합 {sorted(marks)}이(가) 같다")
    if not fixed[code] and not any(fixed[t] for t in twins):
        return head
    same = sorted({f"{p}={v}" for t in twins for p, v in fixed[code].items() if fixed[t].get(p) == v})
    return head + (f"(고정 값 {', '.join(same)}도 같아 구분되지 않는다)" if same
                   else "(양쪽이 함께 고정한 속성이 없어 고정 값으로도 구분되지 않는다)")


def _siblings(built: CompiledOntology, new_classes: frozenset[str]) -> Iterable[LintFinding]:
    """같은 부모의 리프를 own_distinguishing 집합으로 묶고, 묶음 안에서 구분되지 않는 쌍(고정 값이 서로 다른 속성이
    없는 쌍)이 있는 리프를 W4(새 리프는 L5)로 낸다. 고정 값이 없으면 둘 이상인 묶음의 모든 리프가 대상이다."""
    groups: dict[tuple[str, frozenset[str]], list[str]] = defaultdict(list)
    for code, cls in built.classes.items():
        if cls.leaf and cls.parent is not None:
            groups[(cls.parent, frozenset(cls.own_distinguishing))].append(code)
    fixed = {code: built.fixed_values(code) for members in groups.values() for code in members}
    for (parent, marks), members in sorted(groups.items(), key=lambda item: (item[0][0], sorted(item[0][1]))):
        for code in sorted(members):
            twins = sorted(o for o in members if o != code and not _fixed_apart(fixed[code], fixed[o]))
            if twins:
                yield LintFinding("L5" if code in new_classes else "W4", f"Class:{code}",
                                  _twin_reason(parent, marks, twins, fixed, code))


# ---------------------------------------------------------------- 경고


def _unused(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    used = {p for cls in built.classes.values() if cls.leaf for p in cls.properties}
    context_only = rule_context_props(built)  # 호출할 때 값을 받는 속성(fit_check의 context)은 분류에 붙이지 않는 것이 정상이다
    for key in sorted(set(built.properties) - used - context_only):
        yield LintFinding("W1", f"Property:{key}", "어느 리프의 유효 속성도 아니다")
    referenced = {p.scheme for p in built.properties.values() if p.scheme}
    referenced |= {p.lookup.scheme for p in built.properties.values() if p.lookup}  # 값 표의 열 체계(KAN-104)
    referenced |= rule_schemes(built)  # 분류의 기능·체결 방식을 선언하는 규칙(class_trait)이 쓰는 체계
    for scheme in sorted(codes_of(built).schemes - referenced):
        yield LintFinding("W1", f"Scheme:{scheme}", "어느 속성도 이 체계를 쓰지 않는다")


def _definitions(src: SourceFiles, _built: CompiledOntology) -> Iterable[LintFinding]:
    for code, spec in src.classes.items():
        if not spec.definition.strip():
            yield LintFinding("W2", f"Class:{code}", "정의(definition)가 비어 있다")


def _dead_concepts(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    children: dict[str, list[str]] = defaultdict(list)
    for code, concept in built.concepts.items():
        if concept.broader:
            children[concept.broader].append(code)

    def has_selectable_below(code: str, seen: set[str]) -> bool:
        seen.add(code)
        return any(built.concepts[c].selectable or (c not in seen and has_selectable_below(c, seen))
                   for c in children.get(code, []))

    for code, concept in built.concepts.items():
        if not concept.selectable and not has_selectable_below(code, set()):
            yield LintFinding("W3", f"Concept:{code}", "선택할 수 없는 개념인데 선택 가능한 하위 개념이 없다")


def _property_terms(_src: SourceFiles, built: CompiledOntology) -> Iterable[LintFinding]:
    for term, keys in _clashes({key: prop.terms for key, prop in built.properties.items()}).items():
        yield LintFinding("W5", f"Term:{term}", f"속성 표기가 서로 다른 속성 {', '.join(keys)}을(를) 함께 가리킨다")
