"""온톨로지 제안 검사(CR-003 E31·E35·E18, 3절 #storage '제안 검사'). 정규형 제안 + 현재 원본·스냅샷·이력 → ProposalCheck.

검사는 세 묶음뿐이다. 규칙은 lint·diff 한 곳에 있고, 여기서 같은 규칙을 다시 구현하지 않는다.
① 가상 적용 전에만 볼 수 있는 것: limit, text_rejected, no_evidence(draft.py가 뺀 요소, 경고), retired_code,
   target_not_new, empty
② 가상 적용 원본의 compile + lint(엄격 모드) 결과를 그대로 코드로: compile, lint:L1 … lint:L6(오류), lint:W1 … lint:W5(경고,
   현재 원본에 없던 것만), tolerance_missing(decimal 핵심 속성에 허용 오차가 없다, 경고)
③ '추가만' 판정: diff_compiled(현재, 가상 적용)의 Change 중 added와 Class:*.sibling_markers 변경만 허용하고 나머지는
   not_additive다. 이미 있는 코드를 다시 적은 것도 not_additive다(값이 같으면 diff에 나오지 않으므로 코드로 따로 본다)
오류가 하나라도 있으면 상태는 invalid, 없으면 draft다. impacts에는 형제 sibling_markers 변화와, 참고 문서(gold 등)를 주면
그 문서의 표기 일치 후보가 바뀌는지를 적는다.

현재 원본(SourceFiles)은 apply(U5)처럼 ontology/를 읽어 넘기거나, 제안 서비스처럼 기준 스냅샷에서 되살린다(source_of).
source_of의 결과를 다시 컴파일하면 같은 해시가 나온다(테스트로 고정).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from registry.config import OntologyProposalSettings, Settings
from registry.ontology.compile import CompileError, compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of, diff_compiled, retired_codes
from registry.ontology.lint import LintFinding, lint
from registry.ontology.spec import (
    ClassSpec, ConceptRow, ConstraintSpec, KeyPropertySpec, Label, OntologyMeta, PropertySpec, SourceFiles, TermRow,
    UnitRow, ValuePattern,
)
from registry.proposals.draft import DroppedItem, ProposalDraft, ProposedClass, draft_codes, new_leaves
from registry.state import Block

# 검사 코드(① → ② → ③). lint 코드는 "lint:" + lint.ERROR_CODES·WARNING_CODES
PRE_CODES = ("limit", "text_rejected", "no_evidence", "retired_code", "target_not_new", "empty")
COMPILE_CODES = ("compile", "tolerance_missing")
ADDITIVE_CODES = ("not_additive",)
REJECTED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})  # 제어·서식(제로폭 등)·줄·문단 구분 문자(E35)
URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://|\bwww\.|\bjavascript:")
MARKUP = frozenset("<>")
SIBLING_MARKERS = re.compile(r"^Class:[^.]+\.sibling_markers$")
HANGUL = re.compile(r"[ㄱ-ㆎ가-힣]")


class ProposalCheckItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    target: str | None  # "Class:HexNut" 등. 제안 전체에 대한 것이면 None
    message: str


class ProposalCheck(BaseModel):
    """운영 DB ontology_proposal.check_result. 필드는 계약의 ProposalCheckView와 같다."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    errors: list[ProposalCheckItem]
    warnings: list[ProposalCheckItem]
    impacts: list[str]

    @property
    def status(self) -> Literal["draft", "invalid"]:
        return "invalid" if self.errors else "draft"


def _item(code: str, target: str | None, message: str) -> ProposalCheckItem:
    return ProposalCheckItem(code=code, target=target, message=message)


def _sorted(items: Iterable[ProposalCheckItem]) -> list[ProposalCheckItem]:
    return sorted(set(items), key=lambda i: (i.code, i.target or "", i.message))


# ---------------------------------------------------------------- 원본 되살리기와 가상 적용


def _own_texts(compiled: CompiledOntology, kind: str, code: str) -> set[str]:
    """표기 행 없이도 그 대상의 표기가 되는 원문(코드·라벨·대표 라벨)."""
    if kind == "class":
        label = compiled.classes[code].label
        return {code, *(t for t in label.values() if t)}
    if kind == "property":
        label = compiled.properties[code].label
        return {code, *(t for t in label.values() if t)}
    return {code, compiled.concepts[code].pref_label}


def _lang(text: str) -> str:
    """표기 행의 lang. 한글이 있으면 ko, 아니면 en(4.4절 terms.csv와 같은 규칙)."""
    return "ko" if HANGUL.search(text) else "en"


def _term_rows(compiled: CompiledOntology) -> list[TermRow]:
    """정규화 표기마다 대표 원문(TermEntry.text)을 가리키는 대상의 표기 행으로 둔다. 대표 원문은 원래 원문들의 최솟값이라
    다시 컴파일해도 대표 원문·대상별 표기 집합이 같다."""
    rows: list[TermRow] = []
    for _norm, entry in sorted(compiled.terms.items()):
        for target in entry.targets:
            if entry.text not in _own_texts(compiled, target.type, target.code):
                rows.append(TermRow(target_type=target.type, target_code=target.code, text=entry.text,
                                    lang=_lang(entry.text)))
    return rows


def source_of(compiled: CompiledOntology) -> SourceFiles:
    """스냅샷에서 원본을 되살린다(주석·순서·표기 원문 일부는 없다). 다시 컴파일하면 같은 해시다."""
    classes = {code: ClassSpec(parent=c.parent, label=Label(**c.label), definition=c.definition,
                               key_properties=[KeyPropertySpec(**kp.model_dump()) for kp in c.key_properties]
                               if c.family_root == code else None,
                               distinguishing_properties=list(c.own_distinguishing))
               for code, c in compiled.classes.items()}
    properties = {key: PropertySpec(label=Label(**p.label), datatype=p.datatype, canonical_unit=p.canonical_unit,
                                    assume_unit=p.assume_unit, scheme=p.scheme, pattern=p.pattern,
                                    value_patterns=[ValuePattern(**vp) for vp in p.value_patterns])
                  for key, p in compiled.properties.items()}
    constraints = {code: {prop: ConstraintSpec(**d) for prop, d in c.declared.items()}
                   for code, c in compiled.classes.items() if c.declared}
    rules = [{"id": rid, "type": r.type, "applies_to": r.applies_to, "severity": r.severity, "message": r.message,
              **r.spec} for rid, r in compiled.rules.items()]
    concepts = [ConceptRow(scheme=c.scheme, code=code, pref_label=c.pref_label, broader=c.broader,
                           selectable=c.selectable, is_none=c.is_none) for code, c in compiled.concepts.items()]
    units = [UnitRow(dimension=u.dimension, unit=u.unit, canonical_unit=u.canonical_unit, factor=u.factor)
             for u in compiled.units.values()]
    return SourceFiles(meta=OntologyMeta(version=compiled.version, severity_defaults=dict(compiled.severity_defaults)),
                       classes=classes, properties=properties, constraints=constraints, rules=rules,
                       concepts=concepts, terms=_term_rows(compiled), units=units)


def _class_spec(c: ProposedClass) -> ClassSpec:
    keys = [KeyPropertySpec(**kp.model_dump(exclude_none=True)) for kp in c.key_properties]
    return ClassSpec(parent=c.parent, label=Label(ko=c.label_ko, en=c.label_en), definition=c.definition,
                     key_properties=keys or None, distinguishing_properties=list(c.distinguishing))


def apply_draft(src: SourceFiles, draft: ProposalDraft) -> SourceFiles:
    """가상 적용. 같은 코드는 덮어쓴다(그러면 diff가 변경으로 잡는다). 표기는 새 클래스의 라벨 밖 표기만 더한다."""
    constraints = {code: dict(by_prop) for code, by_prop in src.constraints.items()}
    for c in draft.constraints:
        constraints.setdefault(c.class_code, {})[c.prop] = ConstraintSpec(required=c.required)
    concept_codes = {k.code for k in draft.concepts}
    return src.model_copy(update={
        "classes": {**src.classes, **{c.code: _class_spec(c) for c in draft.classes}},
        "properties": {**src.properties, **{p.key: PropertySpec(label=Label(ko=p.label_ko, en=p.label_en),
                                                                datatype=p.datatype, canonical_unit=p.canonical_unit,
                                                                scheme=p.scheme) for p in draft.properties}},
        "constraints": constraints,
        "concepts": [*(r for r in src.concepts if r.code not in concept_codes),
                     *(ConceptRow(scheme=k.scheme, code=k.code, pref_label=k.pref_label, broader=k.broader,
                                  selectable=True, is_none=False) for k in draft.concepts)],
        "terms": [*src.terms, *(TermRow(target_type="class", target_code=c.code, text=t, lang=_lang(t))
                                for c in draft.classes for t in c.terms)],
    })


# ---------------------------------------------------------------- ① 적용 전


def _limits(draft: ProposalDraft, cfg: OntologyProposalSettings, omitted_blocks: int
            ) -> tuple[list[ProposalCheckItem], list[ProposalCheckItem]]:
    errors: list[ProposalCheckItem] = []
    for name, count, limit in (("클래스", len(draft.classes), cfg.max_new_classes),
                               ("속성", len(draft.properties), cfg.max_new_properties),
                               ("개념", len(draft.concepts), cfg.max_new_concepts)):
        if count > limit:
            errors.append(_item("limit", None, f"제안한 {name}이(가) {count}개라 상한 {limit}개를 넘는다"))
    for c in draft.classes:
        if len(c.terms) > cfg.max_terms_per_target:
            errors.append(_item("limit", f"Class:{c.code}",
                                f"표기가 {len(c.terms)}개라 상한 {cfg.max_terms_per_target}개를 넘는다"))
    warnings = [_item("limit", "Document", f"블록 {omitted_blocks}개가 상한(max_blocks·max_chars)을 넘어 프롬프트에서 빠졌다")
                ] if omitted_blocks else []
    return errors, warnings


def text_problem(text: str, max_length: int) -> str | None:
    """text_rejected 사유. 맞으면 None(E35)."""
    if len(text) > max_length:
        return f"길이 {len(text)}자가 상한 {max_length}자를 넘는다"
    bad = sorted({f"U+{ord(ch):04X}" for ch in text if unicodedata.category(ch) in REJECTED_CATEGORIES})
    if bad:
        return f"허용하지 않는 제어·서식·구분 문자({', '.join(bad)})가 있다"
    if URL.search(text):
        return "URL이 있다"
    if MARKUP & set(text):
        return "마크업 문자(<, >)가 있다"
    return None


def _text_fields(draft: ProposalDraft, cfg: OntologyProposalSettings) -> Iterable[tuple[str | None, str, str, int]]:
    """(대상, 필드 이름, 값, 상한)."""
    label, definition, quote = cfg.max_label_length, cfg.max_definition_length, cfg.max_quote_chars
    yield None, "reason", draft.reason, cfg.max_reason_length
    for c in draft.classes:
        target = f"Class:{c.code}"
        yield target, "label_ko", c.label_ko, label
        if c.label_en is not None:
            yield target, "label_en", c.label_en, label
        yield target, "definition", c.definition, definition
        for i, term in enumerate(c.terms):
            yield target, f"terms[{i}]", term, label
        yield target, "quote", c.quote.quote, quote
    for p in draft.properties:
        target = f"Property:{p.key}"
        yield target, "label_ko", p.label_ko, label
        if p.label_en is not None:
            yield target, "label_en", p.label_en, label
        yield target, "quote", p.quote.quote, quote
    for k in draft.concepts:
        target = f"Concept:{k.code}"
        yield target, "pref_label", k.pref_label, label
        yield target, "quote", k.quote.quote, quote


def _texts(draft: ProposalDraft, cfg: OntologyProposalSettings) -> list[ProposalCheckItem]:
    out = []
    for target, field, value, limit in _text_fields(draft, cfg):
        if not value and field in ("label_ko", "pref_label"):
            out.append(_item("text_rejected", target, f"{field}이(가) 비어 있다"))
            continue
        problem = text_problem(value, limit)
        if problem is not None:
            out.append(_item("text_rejected", target, f"{field}: {problem}"))
    return out


def _retired(draft: ProposalDraft, current: CompiledOntology, history: CodeHistory) -> list[ProposalCheckItem]:
    return [_item("retired_code", target, "한 번 반영됐다가 지워진 코드라 다시 쓸 수 없다")
            for target in (draft_codes(draft) & retired_codes(history, current)).targets()]


def _target(draft: ProposalDraft, current: CompiledOntology) -> list[ProposalCheckItem]:
    new_classes = [c.code for c in draft.classes if c.code not in current.classes]
    if draft.target_class is None:
        return [_item("empty", None, "target_class가 null이다(제안 없음)")]
    if not new_classes:
        return [_item("empty", None, "새 클래스가 없다")]
    if draft.target_class not in new_leaves(draft) - set(current.classes):
        return [_item("target_not_new", f"Class:{draft.target_class}", "target_class가 이 제안의 새 리프가 아니다")]
    return []


# ---------------------------------------------------------------- ② 가상 적용의 compile + lint


def _finding(f: LintFinding) -> ProposalCheckItem:
    return _item(f"lint:{f.code}", f.target, f.message)


def _compile(src: SourceFiles, current: CompiledOntology, draft: ProposalDraft, issue_levels: Iterable[str]
             ) -> tuple[CompiledOntology | None, list[ProposalCheckItem], list[ProposalCheckItem]]:
    """(가상 적용 스냅샷 또는 None, 오류, 경고). 경고는 현재 원본에 없던 것만."""
    new_classes = frozenset(c.code for c in draft.classes if c.code not in current.classes)
    before = lint(src, current)
    try:
        virtual_src = apply_draft(src, draft)
    except ValidationError as exc:
        return None, [_item("compile", None, f"{'.'.join(map(str, e['loc']))}: {e['msg']}") for e in exc.errors()], []
    try:
        virtual = compile_source(virtual_src, issue_levels=frozenset(issue_levels), new_classes=new_classes)
    except CompileError as exc:
        errors = [_item("compile", None, message) for message in exc.compile_errors]
        errors += [_finding(f) for f in exc.lint.errors] if exc.lint else []
        warnings = [_finding(f) for f in exc.lint.warnings if f not in before.warnings] if exc.lint else []
        return None, errors, warnings
    after = lint(virtual_src, virtual, new_classes=new_classes)
    lint_texts = set(after.warning_texts())
    warnings = [_finding(f) for f in after.warnings if f not in before.warnings]
    warnings += [_item("compile", None, w) for w in virtual.warnings
                 if w not in current.warnings and w not in lint_texts]
    return virtual, [], warnings


def _tolerance(draft: ProposalDraft, current: CompiledOntology) -> list[ProposalCheckItem]:
    datatypes = {k: p.datatype for k, p in current.properties.items()}
    datatypes |= {p.key: p.datatype for p in draft.properties}
    return [_item("tolerance_missing", f"Class:{c.code}",
                  f"decimal 핵심 속성 {kp.prop}에 허용 오차(tolerance)가 없다. 관리자가 --edited로 정한다")
            for c in draft.classes for kp in c.key_properties
            if datatypes.get(kp.prop) == "decimal" and kp.tolerance is None]


# ---------------------------------------------------------------- ③ 추가만


def _additive(draft: ProposalDraft, current: CompiledOntology, virtual: CompiledOntology | None
              ) -> tuple[list[ProposalCheckItem], list[str]]:
    """(not_additive 오류, sibling_markers 영향)."""
    errors = [_item("not_additive", target, "이미 있는 코드를 다시 적었다(기존 요소는 바꾸지 않는다)")
              for target in (draft_codes(draft) & codes_of(current)).targets() if not target.startswith("Scheme:")]
    impacts: list[str] = []
    if virtual is None:
        return errors, impacts
    for change in diff_compiled(current, virtual).changes:
        if change.kind == "added":
            continue
        if change.kind == "changed" and SIBLING_MARKERS.match(change.target):
            impacts.append(f"{change.target}: {change.before} → {change.after}(형제 리프 추가로 구분 근거가 바뀐다)")
            continue
        errors.append(_item("not_additive", change.target.split(".", 1)[0], change.describe()))
    return errors, impacts


def _rank_impacts(current: CompiledOntology, virtual: CompiledOntology | None,
                  reference_docs: Mapping[str, Sequence[Block]], limit: int) -> list[str]:
    """참고 문서마다 표기가 원문에 맞는 후보(map_class.rank_candidates)가 현재·가상 적용에서 달라지는지."""
    if virtual is None:
        return []
    from registry.nodes.map_class import rank_candidates

    out = []
    for doc, blocks in sorted(reference_docs.items()):
        before, after = ([c["class_code"] for c in rank_candidates(snapshot, list(blocks), limit)
                          if c["rank_score"] > 0] for snapshot in (current, virtual))
        if before != after:
            out.append(f"참고 문서 {doc}: 표기가 맞는 후보가 {before} → {after}로 바뀐다")
    return out


# ---------------------------------------------------------------- 진입점


def check_proposal(draft: ProposalDraft, *, src: SourceFiles, current: CompiledOntology, history: CodeHistory,
                   settings: Settings, dropped: Sequence[DroppedItem] = (), omitted_blocks: int = 0,
                   reference_docs: Mapping[str, Sequence[Block]] | None = None) -> ProposalCheck:
    """src는 current의 원본(source_of(current) 또는 ontology/를 읽은 것), history는 OntologyHistory.codes_ever()."""
    cfg = settings.ontology_proposal
    limit_errors, limit_warnings = _limits(draft, cfg, omitted_blocks)
    pre_errors = [*limit_errors, *_texts(draft, cfg), *_retired(draft, current, history), *_target(draft, current)]
    pre_warnings = [*limit_warnings, *(_item("no_evidence", d.target, d.message) for d in dropped)]
    virtual, compile_errors, compile_warnings = _compile(src, current, draft, settings.issue_levels)
    additive_errors, impacts = _additive(draft, current, virtual)
    impacts += _rank_impacts(current, virtual, reference_docs or {}, settings.mapping.max_candidates)
    return ProposalCheck(errors=[*_sorted(pre_errors), *_sorted(compile_errors), *_sorted(additive_errors)],
                         warnings=[*_sorted(pre_warnings), *_sorted([*compile_warnings, *_tolerance(draft, current)])],
                         impacts=impacts)
