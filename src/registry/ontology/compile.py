"""원본 → CompiledOntology(PRD 10.2절). sync와 테스트가 같은 함수를 쓴다.

1단계는 참조·형식 검사(오류를 모두 모아 한 번에 낸다), 2단계는 상속 펼치기와 펼친 뒤에야 알 수 있는 검사다.
3단계는 펼친 스냅샷의 lint(lint.py, CR-003 E15)다. lint 오류는 2단계 오류와 함께 CompileError로, 경고는 warnings로 낸다.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from registry.issues import ISSUE_CODES
from registry.ontology.compiled import (
    CompiledClass, CompiledConcept, CompiledLookup, CompiledOntology, CompiledProperty, CompiledRelation,
    CompiledRelationPair, CompiledRule, CompiledUnit, EffectiveProperty,
    KeyProperty, TermEntry, TermTarget, content_hash,
)
from registry.ontology.rules.base import class_props, is_declarative, plugins, referenced_props, snapshot_errors, spec_model
from registry.ontology.spec import ClassSpec, RuleBase, SourceFiles, read_source
from registry.ontology.terms import normalize_term

if TYPE_CHECKING:
    from registry.ontology.lint import LintResult

COMPILER_VERSION = "1"  # 컴파일 결과 형식이 바뀌면 올린다(OntologyVersion.compiler_version)
# :Part 노드에 쓰는 메타 필드. 속성 키로 쓸 수 없다(10.2절)
RESERVED_KEYS = frozenset({
    "part_no", "created_at", "updated_at", "created_by_review", "record_origin", "blocking_key", "review_id", "rev",
})
BLOCKING_DATATYPES = frozenset({"string", "concept"})


class CompileError(ValueError):
    """errors는 컴파일 오류(compile_errors) 뒤에 lint 오류 문장을 이어 붙인 전체다. lint는 3단계까지 갔을 때의 결과다."""

    def __init__(self, errors: list[str], *, lint: LintResult | None = None) -> None:
        self.compile_errors = list(errors)
        self.lint = lint
        self.errors = [*errors, *(lint.error_texts() if lint else [])]
        super().__init__("온톨로지 컴파일 오류:\n- " + "\n- ".join(self.errors))


def compile_ontology(src_dir: str | Path, *, issue_levels: Collection[str] | None = None,
                     new_classes: frozenset[str] = frozenset()) -> CompiledOntology:
    """issue_levels는 settings.issue_levels의 코드(겹침 검사용). 주지 않으면 settings.yaml에서 읽는다."""
    if issue_levels is None:
        from registry.config import get_settings

        issue_levels = get_settings().issue_levels
    return compile_source(read_source(Path(src_dir)), issue_levels=issue_levels, new_classes=new_classes)


def compile_source(src: SourceFiles, *, issue_levels: Collection[str],
                   new_classes: frozenset[str] = frozenset()) -> CompiledOntology:
    """new_classes를 주면 lint를 엄격 모드로 돌린다(제안 검사의 새 클래스, CR-003 E17)."""
    from registry.ontology.lint import lint  # naming.py가 이 모듈의 RESERVED_KEYS를 읽으므로 여기서 import한다(순환 방지)

    errors: list[str] = []
    rules = _check_references(src, set(issue_levels), errors)
    if errors:
        raise CompileError(errors)
    warnings = _term_warnings(src)
    draft = CompiledOntology(version=src.meta.version, hash="", warnings=warnings, **_flatten(src, rules, errors))
    errors += snapshot_errors(draft)  # 펼친 뒤에야 알 수 있는 규칙 검사(개념 체계·분류의 기능 등)
    result = lint(src, draft, new_classes=new_classes)
    if errors or result.errors:
        raise CompileError(errors, lint=result)
    return draft.model_copy(update={"hash": content_hash(draft.content()),
                                    "warnings": [*warnings, *result.warning_texts()]})


# ---------------------------------------------------------------- 1단계: 참조·형식 검사


def _regex_ok(pattern: str, where: str, errors: list[str]) -> None:
    try:
        re.compile(pattern)
    except re.error as exc:
        errors.append(f"{where}: 잘못된 정규식 {pattern!r} ({exc})")


def _check_references(src: SourceFiles, settings_codes: set[str], errors: list[str]) -> list[RuleBase]:
    props = src.properties
    schemes = {c.scheme for c in src.concepts}
    canonical_units = {u.canonical_unit for u in src.units}

    for code, level in src.meta.severity_defaults.items():
        if code not in ISSUE_CODES:
            errors.append(f"ontology.yaml severity_defaults: 이슈 코드표에 없는 코드 {code}")
        if code in settings_codes:
            errors.append(f"이슈 코드 {code}의 등급이 severity_defaults와 settings.issue_levels 양쪽에 있다")

    for key, prop in props.items():
        where = f"properties.{key}"
        if key in RESERVED_KEYS:
            errors.append(f"{where}: 예약 키라 속성으로 쓸 수 없다")
        if prop.datatype == "concept" and prop.scheme not in schemes:
            errors.append(f"{where}: 개념 체계 {prop.scheme!r}이(가) concepts.csv에 없다")
        if prop.datatype != "concept" and prop.scheme is not None:
            errors.append(f"{where}: scheme은 concept 자료형만 쓴다")
        if prop.canonical_unit is not None:
            if prop.datatype != "decimal":
                errors.append(f"{where}: canonical_unit은 decimal 자료형만 쓴다")
            if prop.canonical_unit not in canonical_units:
                errors.append(f"{where}: canonical_unit {prop.canonical_unit!r}이(가) units.csv에 없다")
        if prop.assume_unit and prop.canonical_unit is None:
            errors.append(f"{where}: assume_unit에는 canonical_unit이 필요하다")
        if prop.pattern is not None:
            _regex_ok(prop.pattern, f"{where}.pattern", errors)
        for i, vp in enumerate(prop.value_patterns):
            _regex_ok(vp.match, f"{where}.value_patterns[{i}]", errors)
        if prop.lookup is not None:
            _check_lookup(src, key, errors)
        if prop.omitted_default is not None:
            _check_omitted_default(src, key, errors)

    _check_classes(src, errors)
    _check_constraints(src, errors)
    _check_concepts(src, errors)
    _check_relations(src, errors)
    for row in src.terms:
        known = {"class": src.classes, "concept": {c.code for c in src.concepts}, "property": props}[row.target_type]
        if row.target_code not in known:
            errors.append(f"terms.csv: {row.target_type} {row.target_code!r}이(가) 없다({row.text!r})")
    seen_units: dict[str, str] = {}
    for unit in src.units:
        norm = normalize_term(unit.unit)
        if norm in seen_units:
            errors.append(f"units.csv: 단위 {unit.unit!r}이(가) {seen_units[norm]!r}와 같은 표기다")
        seen_units[norm] = unit.unit
    return _check_rules(src, errors)


def _check_omitted_default(src: SourceFiles, owner: str, errors: list[str]) -> None:
    """생략 관례값(KAN-126): concept 속성만, 값은 그 체계의 선택 가능한 개념이다."""
    where = f"properties.{owner}.omitted_default"
    prop = src.properties[owner]
    concept = next((c for c in src.concepts if c.code == prop.omitted_default), None)
    if prop.datatype != "concept":
        errors.append(f"{where}: 생략 관례값은 concept 속성만 쓴다")
    elif concept is None or concept.scheme != prop.scheme or not concept.selectable:
        errors.append(f"{where}: {prop.omitted_default!r}은(는) 체계 {prop.scheme}의 선택 가능한 개념이 아니다")


def _check_lookup(src: SourceFiles, owner: str, errors: list[str]) -> None:
    """값 표(KAN-104): 자기 자료형은 decimal, key는 string·concept 속성(concept면 줄 이름은 개념 코드), 열은 scheme의 개념,
    값은 양수이고 줄 안에서 두 열에 겹치지 않는다."""
    where = f"properties.{owner}.lookup"
    lookup = src.properties[owner].lookup
    assert lookup is not None
    if src.properties[owner].datatype != "decimal":
        errors.append(f"{where}: 값 표는 decimal 속성만 쓴다")
    key_spec = src.properties.get(lookup.key)
    if key_spec is None or lookup.key == owner:
        errors.append(f"{where}.key: 속성 {lookup.key!r}을(를) 쓸 수 없다(없거나 자기 자신)")
    elif key_spec.datatype not in BLOCKING_DATATYPES:
        errors.append(f"{where}.key: {lookup.key}은(는) string·concept 속성이어야 한다({key_spec.datatype})")
    columns = {c.code for c in src.concepts if c.scheme == lookup.scheme}
    if not columns:
        errors.append(f"{where}.scheme: 개념 체계 {lookup.scheme!r}이(가) concepts.csv에 없다")
    if lookup.default is not None and lookup.default not in columns:
        errors.append(f"{where}.default: {lookup.default!r}은(는) 체계 {lookup.scheme}의 개념이 아니다")
    if not lookup.table:
        errors.append(f"{where}.table: 비어 있다")
    for key_value, row in lookup.table.items():
        _check_lookup_row(src, lookup, f"{where}.table.{key_value}", key_value, row, columns, errors)


def _check_lookup_row(src: SourceFiles, lookup: Any, where: str, key_value: str, row: dict[str, list[float]],
                      columns: set[str], errors: list[str]) -> None:
    # string key의 형식(pattern)은 보지 않는다(conditional_in의 값 목록과 같다). 형식에 맞지 않는 줄은 쓰이지 않을 뿐이다
    key_spec = src.properties.get(lookup.key)
    if key_spec is not None and key_spec.datatype == "concept" and key_value not in {c.code for c in src.concepts}:
        errors.append(f"{where}: {key_value!r}이(가) 개념 코드가 아니다")
    seen: set[float] = set()
    for column, values in row.items():
        if column not in columns:
            errors.append(f"{where}: 열 {column!r}은(는) 체계 {lookup.scheme}의 개념이 아니다")
        if not values or any(v <= 0 for v in values):
            errors.append(f"{where}.{column}: 값은 양수 하나 이상이다")
        if seen & set(values):
            errors.append(f"{where}.{column}: 같은 값이 두 열에 있다({sorted(seen & set(values))})")
        seen |= set(values)


def _check_classes(src: SourceFiles, errors: list[str]) -> None:
    props = src.properties
    for code, cls in src.classes.items():
        where = f"classes.{code}"
        if cls.parent is not None and cls.parent not in src.classes:
            errors.append(f"{where}: 상위 클래스 {cls.parent!r}이(가) 없다")
        for kp in cls.key_properties or []:
            spec = props.get(kp.prop)
            if spec is None:
                errors.append(f"{where}.key_properties: 속성 {kp.prop!r}이(가) 없다")
                continue
            if kp.blocking and spec.datatype not in BLOCKING_DATATYPES:
                errors.append(f"{where}.key_properties.{kp.prop}: 블로킹 속성은 string·concept만 된다({spec.datatype})")
            if (kp.tolerance is None) != (kp.tolerance_type is None):
                errors.append(f"{where}.key_properties.{kp.prop}: tolerance와 tolerance_type은 함께 적는다")
            if kp.tolerance is not None and spec.datatype != "decimal":
                errors.append(f"{where}.key_properties.{kp.prop}: tolerance는 decimal 속성만 된다")
        for prop in cls.distinguishing_properties:
            if prop not in props:
                errors.append(f"{where}.distinguishing_properties: 속성 {prop!r}이(가) 없다")
    for code in src.classes:
        seen: list[str] = []
        current: str | None = code
        while current is not None and current in src.classes:
            if current in seen:
                errors.append(f"classes: SUBCLASS_OF 순환 {' -> '.join([*seen, current])}")
                break
            seen.append(current)
            current = src.classes[current].parent


def _check_constraints(src: SourceFiles, errors: list[str]) -> None:
    for cls_code, by_prop in src.constraints.items():
        if cls_code not in src.classes:
            errors.append(f"constraints.{cls_code}: 클래스가 없다")
        for prop, c in by_prop.items():
            where = f"constraints.{cls_code}.{prop}"
            spec = src.properties.get(prop)
            if spec is None:
                errors.append(f"{where}: 속성이 없다")
                continue
            if (c.min is not None or c.max is not None) and spec.datatype != "decimal":
                errors.append(f"{where}: min·max는 decimal 속성만 된다({spec.datatype})")
            for code in c.severity or {}:
                if code not in src.meta.severity_defaults:
                    errors.append(f"{where}.severity: {code}은(는) severity_defaults에 없는 코드다")
            if c.fixed is not None:
                _check_fixed(src, where, spec, c.fixed, errors)


def _check_fixed(src: SourceFiles, where: str, spec: Any, fixed: str, errors: list[str]) -> None:
    """고정 값(CR-NEXT H2): concept 속성만, 값은 그 속성 체계의 선택 가능한 개념이다."""
    if spec.datatype != "concept":
        errors.append(f"{where}: fixed는 concept 속성만 된다({spec.datatype})")
        return
    concept = next((c for c in src.concepts if c.code == fixed), None)
    if concept is None:
        errors.append(f"{where}: fixed {fixed!r}은(는) 개념 코드가 아니다")
    elif concept.scheme != spec.scheme or not concept.selectable:
        errors.append(f"{where}: fixed {fixed!r}은(는) 체계 {spec.scheme}의 선택 가능한 개념이 아니다")


def _check_concepts(src: SourceFiles, errors: list[str]) -> None:
    by_code: dict[str, Any] = {}
    none_per_scheme: dict[str, list[str]] = defaultdict(list)
    for concept in src.concepts:
        if concept.code in by_code:
            errors.append(f"concepts.csv: 개념 코드 {concept.code}이(가) 두 번 있다")
        by_code[concept.code] = concept
        if concept.is_none:
            none_per_scheme[concept.scheme].append(concept.code)
    for concept in src.concepts:
        broader = by_code.get(concept.broader) if concept.broader else None
        if concept.broader and broader is None:
            errors.append(f"concepts.csv: {concept.code}의 상위 개념 {concept.broader!r}이(가) 없다")
        elif broader is not None and broader.scheme != concept.scheme:
            errors.append(f"concepts.csv: {concept.code}의 상위 개념 {concept.broader}이(가) 다른 체계다")
    for code in by_code:
        # BROADER 순환은 펼친 스냅샷의 하위 개념 탐색(compiled._selectable_under)을 끝없이 돌게 한다
        seen: list[str] = []
        current: str | None = code
        while current is not None and current in by_code:
            if current in seen:
                errors.append(f"concepts.csv: BROADER 순환 {' -> '.join([*seen, current])}")
                break
            seen.append(current)
            current = by_code[current].broader
    for scheme, codes in none_per_scheme.items():
        if len(codes) > 1:
            errors.append(f"concepts.csv: 체계 {scheme}에 is_none 개념이 둘 이상이다({', '.join(codes)})")


def _check_relations(src: SourceFiles, errors: list[str]) -> None:
    """관계(KAN-126) 1단계: 이름, 클래스·속성 참조, 조건 중복. 하위 클래스에 속성이 있는지·규칙 겹침은 펼친 뒤(2단계) 본다."""
    from registry.ontology.naming import NAME_RULES  # naming.py가 이 모듈을 읽으므로 여기서 import한다(순환 방지)

    for code, rel in src.relations.items():
        where = f"relations.{code}"
        if not re.fullmatch(NAME_RULES["property"], code):  # 관계 코드는 속성처럼 camelCase(matesWith)
            errors.append(f"{where}: 관계 이름은 camelCase다({NAME_RULES['property']})")
        for i, pair in enumerate(rel.pairs):
            at = f"{where}.pairs[{i}]"
            for cls in (pair.from_class, pair.to_class):
                if cls not in src.classes:
                    errors.append(f"{at}: 클래스 {cls!r}이(가) 없다")
            for prop in [*pair.match, *pair.prefer]:
                if prop not in src.properties:
                    errors.append(f"{at}: 속성 {prop!r}이(가) 없다")
            both = [*pair.match, *pair.prefer]
            if len(set(both)) != len(both):
                errors.append(f"{at}: match·prefer에 같은 속성이 두 번 있다")


def _check_rules(src: SourceFiles, errors: list[str]) -> list[RuleBase]:
    concepts = {c.code: c for c in src.concepts}
    rules: list[RuleBase] = []
    ids: set[str] = set()
    for i, raw in enumerate(src.rules):
        model = spec_model(str(raw.get("type")))
        if model is None:
            errors.append(f"rules[{i}]: 규칙 유형 {raw.get('type')!r}의 플러그인이 없다({', '.join(sorted(plugins()))})")
            continue
        try:
            rule = model.model_validate(raw)
        except ValidationError as exc:
            errors.append(f"rules[{i}] {raw.get('id')}: {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}")
            continue
        if rule.id in ids:
            errors.append(f"rules: id {rule.id}이(가) 두 번 있다")
        ids.add(rule.id)
        if rule.applies_to not in src.classes:
            errors.append(f"rules.{rule.id}: applies_to {rule.applies_to!r} 클래스가 없다")
        for code in class_props(rule):  # 두 분류 이상을 잇는 규칙(mates_with·substitutes)의 다른 분류
            if code != rule.applies_to and code not in src.classes:
                errors.append(f"rules.{rule.id}: 클래스 {code!r}이(가) 없다")
        for prop in referenced_props(rule):
            if prop not in src.properties:
                errors.append(f"rules.{rule.id}: 속성 {prop!r}이(가) 없다")
        check = getattr(plugins()[rule.type], "check", None)  # 속성 자료형을 아는 플러그인 검사
        if check is not None:
            errors.extend(f"rules.{rule.id}: {text}" for text in check(rule, src.properties))
        _check_rule_values(rule, src, concepts, errors)
        rules.append(rule)
    return rules


def _check_rule_values(rule: RuleBase, src: SourceFiles, concepts: dict[str, Any], errors: list[str]) -> None:
    """규칙의 값 목록이 속성 자료형과 맞는가(값을 가진 조건만. 플러그인이 conditions()를 두지 않으면 건너뛴다)."""
    for condition in (getattr(rule, name) for name in ("when", "then") if hasattr(rule, name)):
        spec = src.properties.get(condition.prop)
        if spec is None:
            continue
        for value in condition.values:
            if spec.datatype == "decimal" and isinstance(value, str):
                errors.append(f"rules.{rule.id}: {condition.prop}은(는) decimal인데 값 {value!r}이(가) 숫자가 아니다")
            if spec.datatype == "concept" and (value not in concepts or concepts[value].scheme != spec.scheme):
                errors.append(f"rules.{rule.id}: {condition.prop}의 값 {value!r}이(가) 체계 {spec.scheme}의 개념이 아니다")


def _term_warnings(src: SourceFiles) -> list[str]:
    """같은 표기가 한 체계 안의 선택 가능한 개념 둘 이상을 가리키면 경고(컴파일은 계속한다)."""
    concepts = {c.code: c for c in src.concepts}
    hits: dict[tuple[str, str], set[str]] = defaultdict(set)
    for code, texts in _concept_texts(src).items():
        concept = concepts[code]
        if concept.selectable:
            for text in texts:
                hits[(concept.scheme, normalize_term(text))].add(code)
    return [f"표기 {norm!r}이(가) 체계 {scheme}의 선택 가능한 개념 {', '.join(sorted(codes))}을(를) 함께 가리킨다"
            for (scheme, norm), codes in sorted(hits.items()) if len(codes) > 1]


# ---------------------------------------------------------------- 2단계: 펼치기


def _texts(rows: Iterable[Any], target_type: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        if row.target_type == target_type:
            out[row.target_code].append(row.text)
    return out


def _concept_texts(src: SourceFiles) -> dict[str, list[str]]:
    extra = _texts(src.terms, "concept")
    return {c.code: [c.code, c.pref_label, *extra.get(c.code, [])] for c in src.concepts}


def _norm_set(texts: Iterable[str | None]) -> list[str]:
    return sorted({n for n in (normalize_term(t) for t in texts if t) if n})


def _path(classes: dict[str, ClassSpec], code: str) -> list[str]:
    path: list[str] = []
    current: str | None = code
    while current is not None:
        path.insert(0, current)
        current = classes[current].parent
    return path


def _effective(src: SourceFiles, path: list[str]) -> dict[str, EffectiveProperty]:
    merged: dict[str, dict[str, Any]] = {}
    for cls_code in path:
        for prop, c in src.constraints.get(cls_code, {}).items():
            base = merged.setdefault(prop, {"required": False, "min": None, "max": None, "severity": {}, "fixed": None})
            for field in ("required", "min", "max", "fixed"):
                if getattr(c, field) is not None:
                    base[field] = getattr(c, field)
            base["severity"] = {**base["severity"], **(c.severity or {})}
    # 등급표는 코드순으로 둔다. 원본 파일 순서를 따르면 source_of로 되살린 원본(코드순)과 문구가 달라진다(해시는 같다)
    return {prop: EffectiveProperty(**{**v, "severity": dict(sorted({**src.meta.severity_defaults,
                                                                     **v["severity"]}.items()))})
            for prop, v in sorted(merged.items())}


def _flatten(src: SourceFiles, rules: list[RuleBase], errors: list[str]) -> dict[str, Any]:
    classes = src.classes
    children: dict[str, list[str]] = defaultdict(list)
    for code, cls in classes.items():
        if cls.parent:
            children[cls.parent].append(code)
    class_texts = _texts(src.terms, "class")
    rules_by_class: dict[str, list[str]] = defaultdict(list)
    for rule in rules:
        if not is_declarative(rule.type):  # 관계·특성을 선언하는 규칙은 등록 검증이 돌리지 않는다
            rules_by_class[rule.applies_to].append(rule.id)

    built: dict[str, dict[str, Any]] = {}
    for code, cls in classes.items():
        path = _path(classes, code)
        family_root = next((c for c in reversed(path) if classes[c].key_properties is not None), None)
        built[code] = {
            "label": cls.label.model_dump(), "definition": cls.definition, "parent": cls.parent,
            "leaf": not children.get(code), "path": path, "family_root": family_root,
            "properties": _effective(src, path),
            "declared": {p: c.model_dump(exclude_none=True) for p, c in sorted(src.constraints.get(code, {}).items())},
            "key_properties": [KeyProperty(**kp.model_dump()) for kp in classes[family_root].key_properties or []]
            if family_root else [],
            "distinguishing": sorted({p for c in path for p in classes[c].distinguishing_properties}),
            "own_distinguishing": sorted(cls.distinguishing_properties),
            "rules": sorted(r for c in path for r in rules_by_class.get(c, [])),
            "terms": _norm_set([code, cls.label.ko, cls.label.en, *class_texts.get(code, [])]),
        }

    for code, data in built.items():
        _check_flattened(code, data, built, rules, errors)
        for prop in data["properties"]:
            lookup = src.properties[prop].lookup if prop in src.properties else None
            if lookup is not None and lookup.key not in data["properties"]:
                errors.append(f"classes.{code}.{prop}: 값 표의 key {lookup.key}이(가) 이 클래스의 속성이 아니다")
        siblings = [s for s in children.get(data["parent"] or "", []) if s != code and built[s]["leaf"]]
        markers = {p for s in siblings for p in built[s]["distinguishing"]} - set(data["properties"])
        data["sibling_markers"] = sorted(markers) if data["leaf"] else []

    prop_texts = _texts(src.terms, "property")
    concept_texts = _concept_texts(src)
    return {
        "severity_defaults": dict(sorted(src.meta.severity_defaults.items())),
        "classes": {code: CompiledClass(**data) for code, data in sorted(built.items())},
        "properties": {
            key: CompiledProperty(
                label=p.label.model_dump(), datatype=p.datatype, canonical_unit=p.canonical_unit,
                assume_unit=p.assume_unit, scheme=p.scheme, pattern=p.pattern,
                value_patterns=[vp.model_dump() for vp in p.value_patterns],
                terms=_norm_set([key, p.label.ko, p.label.en, *prop_texts.get(key, [])]),
                lookup=_compiled_lookup(p.lookup), omitted_default=p.omitted_default, definition=p.definition,
            ) for key, p in sorted(src.properties.items())
        },
        "concepts": {
            c.code: CompiledConcept(scheme=c.scheme, pref_label=c.pref_label, broader=c.broader, selectable=c.selectable,
                                    is_none=c.is_none, terms=_norm_set(concept_texts[c.code]))
            for c in sorted(src.concepts, key=lambda c: c.code)
        },
        "units": {normalize_term(u.unit): CompiledUnit(**u.model_dump()) for u in sorted(src.units, key=lambda u: u.unit)},
        "terms": _term_index(src, class_texts, prop_texts, concept_texts),
        "rules": {
            r.id: CompiledRule(type=r.type, applies_to=r.applies_to, severity=r.severity, message=r.message,
                               spec=r.model_dump(mode="json", by_alias=True,
                                                 exclude={"id", "type", "applies_to", "severity", "message"}))
            for r in sorted(rules, key=lambda r: r.id)
        },
        "relations": _relations(src, built, errors),
    }


def _relations(src: SourceFiles, built: dict[str, dict[str, Any]], errors: list[str]) -> dict[str, CompiledRelation]:
    """관계(KAN-126) 2단계: 양쪽 모든 리프에 조건 속성이 있는가, 한 쌍에 맞는 규칙이 둘 이상인가. 그다음 스냅샷으로 옮긴다."""
    def leaves(code: str) -> list[str]:
        return sorted(c for c, d in built.items() if d["leaf"] and code in d["path"])

    out: dict[str, CompiledRelation] = {}
    for code, rel in sorted(src.relations.items()):
        for i, pair in enumerate(rel.pairs):
            for side in (pair.from_class, pair.to_class):
                for leaf in leaves(side):
                    for prop in [*pair.match, *pair.prefer]:
                        if prop not in built[leaf]["properties"]:
                            errors.append(f"relations.{code}.pairs[{i}]: {prop}은(는) {leaf}의 속성이 아니다")
        _check_relation_overlap(code, rel, built, errors)
        out[code] = CompiledRelation(
            label=rel.label.model_dump(), definition=rel.definition, symmetric=rel.symmetric,
            terms=_norm_set([code, rel.label.ko, rel.label.en, *rel.terms]),
            pairs=[CompiledRelationPair(from_class=p.from_class, to_class=p.to_class, match=list(p.match),
                                        prefer=list(p.prefer)) for p in rel.pairs])
    return out


def _check_relation_overlap(code: str, rel: Any, built: dict[str, dict[str, Any]], errors: list[str]) -> None:
    """같은 관계에서 두 규칙이 같은 클래스 쌍에 함께 맞으면 어느 조건을 쓸지 정할 수 없다(대칭이면 뒤집은 방향도 본다).
    트리에서 두 클래스가 공통 하위를 가지는 것은 한쪽이 다른 쪽의 조상(자신 포함)일 때뿐이다."""
    def same_line(x: str, y: str) -> bool:
        return x in built[y]["path"] or y in built[x]["path"]

    def overlap(a: tuple[str, str], b: tuple[str, str]) -> bool:
        return same_line(a[0], b[0]) and same_line(a[1], b[1])

    sides = [(p.from_class, p.to_class) for p in rel.pairs]
    for i, a in enumerate(sides):
        for j, b in enumerate(sides[i + 1:], start=i + 1):
            flipped = [(b[1], b[0])] if rel.symmetric else []
            if any(overlap(a, x) for x in [b, *flipped]):
                errors.append(f"relations.{code}: pairs[{i}]와 pairs[{j}]가 같은 클래스 쌍에 함께 맞는다(겹치는 규칙)")


def _compiled_lookup(lookup: Any) -> CompiledLookup | None:
    """값 표를 정렬해 옮긴다(key 값·열은 키 정렬 JSON이 맡고, 값 목록은 여기서 내림차순)."""
    if lookup is None:
        return None
    table = {k: {col: sorted(set(vals), reverse=True) for col, vals in row.items()} for k, row in lookup.table.items()}
    return CompiledLookup(key=lookup.key, scheme=lookup.scheme, default=lookup.default, table=table)


def _check_flattened(code: str, data: dict[str, Any], built: dict[str, dict[str, Any]], rules: list[RuleBase],
                     errors: list[str]) -> None:
    for prop, eff in data["properties"].items():
        if eff.min is not None and eff.max is not None and eff.min > eff.max:
            errors.append(f"classes.{code}.{prop}: 펼친 제약의 min({eff.min})이 max({eff.max})보다 크다")
    _check_fixed_override(code, data, built, errors)
    root = data["family_root"]
    if root == code:
        for kp in data["key_properties"]:
            if kp.prop not in data["properties"]:
                errors.append(f"classes.{code}.key_properties: {kp.prop}에 제약이 없다(constraints에 적는다)")
    if data["leaf"]:
        for prop in data["distinguishing"]:
            if prop not in data["properties"]:
                errors.append(f"classes.{code}: 구분 속성 {prop}에 제약이 없다(constraints에 적는다)")
    for rule in rules:
        if code in class_props(rule):
            for prop in class_props(rule)[code]:
                if prop not in data["properties"]:
                    errors.append(f"rules.{rule.id}: {prop}은(는) {code}의 속성이 아니다")


def _check_fixed_override(code: str, data: dict[str, Any], built: dict[str, dict[str, Any]], errors: list[str]) -> None:
    """조상이 고정한 값을 후손이 다른 값으로 덮어쓰면 오류(CR-NEXT H3). 같은 값을 다시 적는 것은 허용한다.
    부모의 유효 고정 값과 비교하므로 조상이 여럿 건너뛴 경우도 잡는다. 지울 수는 없다(None = 상속)."""
    parent = built.get(data["parent"] or "")
    if parent is None:
        return
    for prop, eff in data["properties"].items():
        inherited = parent["properties"].get(prop)
        if inherited is None or inherited.fixed is None or eff.fixed == inherited.fixed:
            continue
        owner = next((c for c in reversed(data["path"][:-1])
                      if built[c]["declared"].get(prop, {}).get("fixed") is not None), data["parent"])
        errors.append(f"classes.{code}.{prop}: 조상 {owner}이(가) 고정한 {inherited.fixed}와 다른 {eff.fixed}(으)로 덮어쓸 수 없다")


def _term_index(src: SourceFiles, class_texts: dict[str, list[str]], prop_texts: dict[str, list[str]],
                concept_texts: dict[str, list[str]]) -> dict[str, TermEntry]:
    raw: dict[str, tuple[set[str], set[tuple[str, str]]]] = defaultdict(lambda: (set(), set()))

    def add(kind: str, code: str, texts: Iterable[str | None]) -> None:
        for text in texts:
            norm = normalize_term(text) if text else ""
            if norm:
                raw[norm][0].add(text)  # type: ignore[arg-type]
                raw[norm][1].add((kind, code))

    for code, cls in src.classes.items():
        add("class", code, [code, cls.label.ko, cls.label.en, *class_texts.get(code, [])])
    for key, prop in src.properties.items():
        add("property", key, [key, prop.label.ko, prop.label.en, *prop_texts.get(key, [])])
    for code, texts in concept_texts.items():
        add("concept", code, texts)
    return {norm: TermEntry(text=min(texts), targets=[TermTarget(type=k, code=c) for k, c in sorted(targets)])  # type: ignore[arg-type]
            for norm, (texts, targets) in sorted(raw.items())}
