"""LLM 제안 출력의 후처리(CR-003 3절 #runtime '서비스' 4, E4·E32·E35). LLM 출력 → 정규형 제안(ProposalDraft).

코드가 하는 일
- 인용 대조: block_id가 프롬프트에 실제로 넣은 블록이고, 인용이 그 블록 원문의 부분 문자열(evidence.in_block)이며,
  공백을 뺀 길이가 min_quote_chars 이상이어야 한다. 아니면 그 요소를 버린다. 버린 요소에 기대는 요소(하위 클래스, 버린 속성을
  쓰는 클래스·제약, 버린 상위 개념의 하위 개념)도 버린다. 버린 목록은 제안 검사가 no_evidence 경고로 낸다
- 문자열 정규화: NFKC, 앞뒤 공백 제거. 표기는 라벨·코드와 같은 표기와 중복을 뺀다(normalize_term 기준)
- 핵심 속성은 {prop, blocking, weight, tolerance, tolerance_type}이고 weight·tolerance·tolerance_type은 None(= KeyPropertySpec
  기본값)이다. 바꾸는 것은 관리자의 --edited뿐이다(E4)
- 제약의 required: 그 클래스의 blocking 핵심 속성과 구분 속성은 true, 그 밖은 false. LLM 값은 suggested_required로만 둔다(E32)
- 정렬: 클래스는 부모 먼저(제안 안의 깊이) 그다음 코드순, 속성은 키순, 개념은 체계·상위 먼저·코드순, 제약은 (클래스, 속성)순.
  같은 출력이면 같은 정규형이다. 길이·문자 검사는 하지 않는다(제안 검사 text_rejected가 한다)
LLM이 낸 숫자로 분기하지 않는다(스키마에 숫자가 없다).
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from registry.config import OntologyProposalSettings
from registry.evidence import in_block, squash
from registry.llm.schemas import OntologyProposalOutput, Quote
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of
from registry.ontology.terms import normalize_term
from registry.state import Block

QuoteProblem = Literal["not_in_prompt", "too_short", "mismatch"]
QUOTE_PROBLEMS: dict[QuoteProblem, str] = {
    "not_in_prompt": "인용한 블록이 프롬프트에 넣은 블록이 아니다",
    "too_short": "인용이 너무 짧다",
    "mismatch": "인용이 원문 블록에 없다",
}


# ---------------------------------------------------------------- 정규형(ProposalDraft). 운영 DB ontology_proposal.draft


class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProposalQuote(_Draft):
    block_id: str
    quote: str


class ProposedKeyProperty(_Draft):
    prop: str
    blocking: bool
    weight: float | None = None  # None = KeyPropertySpec 기본값(1.0). 관리자가 --edited로만 정한다
    tolerance: float | None = None
    tolerance_type: Literal["absolute", "relative"] | None = None


class ProposedClass(_Draft):
    code: str
    parent: str
    label_ko: str
    label_en: str | None
    definition: str
    terms: list[str]
    key_properties: list[ProposedKeyProperty]  # 새 계열 루트만. 빈 목록이면 상위 계열을 물려받는다
    distinguishing: list[str]
    quote: ProposalQuote


class ProposedProperty(_Draft):
    key: str
    label_ko: str
    label_en: str | None
    datatype: Literal["string", "decimal", "concept"]
    canonical_unit: str | None
    scheme: str | None
    quote: ProposalQuote


class ProposedConstraint(_Draft):
    class_code: str
    prop: str
    required: bool  # 코드가 정한 값(E32)
    suggested_required: bool  # LLM이 낸 값(표시만)
    reused: bool  # 기존 속성을 다시 쓰는가


class ProposedConcept(_Draft):
    scheme: str
    code: str
    pref_label: str
    broader: str | None
    quote: ProposalQuote


class ProposalDraft(_Draft):
    """정규형 제안. 필드는 계약의 OntologyProposalView(제안 부분)와 같은 이름·모양이다."""

    target_class: str | None
    reason: str
    classes: list[ProposedClass]
    properties: list[ProposedProperty]
    constraints: list[ProposedConstraint]
    concepts: list[ProposedConcept]


@dataclass(frozen=True)
class DroppedItem:
    """근거가 없어 뺀 요소. target은 "Class:HexNut" 형식."""

    target: str
    message: str


@dataclass(frozen=True)
class DraftBuild:
    draft: ProposalDraft
    dropped: tuple[DroppedItem, ...]


# ---------------------------------------------------------------- 정규화


def clean(text: str) -> str:
    """NFKC + 앞뒤 공백 제거."""
    return unicodedata.normalize("NFKC", text).strip()


def clean_opt(text: str | None) -> str | None:
    """빈 문자열은 None."""
    return (clean(text) or None) if text is not None else None


def quote_problem(quote: Quote, prompt_blocks: Mapping[str, Block], min_chars: int) -> QuoteProblem | None:
    if quote.block_id not in prompt_blocks:
        return "not_in_prompt"
    if len(squash(quote.quote)) < min_chars:
        return "too_short"
    if not in_block(prompt_blocks, quote.block_id, quote.quote):
        return "mismatch"
    return None


def _quote(quote: Quote) -> ProposalQuote:
    return ProposalQuote(block_id=quote.block_id, quote=clean(quote.quote))


def _unique(items: Iterable[str], key: Callable[[str], str] = lambda s: s) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        k = key(item)
        if item and k and k not in seen:
            seen.add(k)
            out.append(item)
    return out


def _terms(raw: list[str], own: list[str | None]) -> list[str]:
    """라벨·코드와 같은 표기, 서로 중복인 표기, 빈 표기를 뺀다. 텍스트순."""
    taken = {normalize_term(t) for t in own if t}
    kept = [t for t in _unique([clean(t) for t in raw], normalize_term) if normalize_term(t) not in taken]
    return sorted(kept)


# ---------------------------------------------------------------- 요소별 변환


def _classes(out: OntologyProposalOutput) -> list[ProposedClass]:
    built: list[ProposedClass] = []
    seen: set[str] = set()
    for c in out.classes:
        code = clean(c.code)
        if code in seen:
            continue
        seen.add(code)
        label_ko, label_en = clean(c.label_ko), clean_opt(c.label_en)
        keys: list[ProposedKeyProperty] = []
        for kp in c.key_properties:
            prop = clean(kp.prop)
            if prop and prop not in {k.prop for k in keys}:
                keys.append(ProposedKeyProperty(prop=prop, blocking=kp.blocking))
        built.append(ProposedClass(
            code=code, parent=clean(c.parent), label_ko=label_ko, label_en=label_en, definition=clean(c.definition),
            terms=_terms(c.terms, [code, label_ko, label_en]), key_properties=keys,
            distinguishing=sorted(_unique(clean(d) for d in c.distinguishing)), quote=_quote(c.quote)))
    return built


def _properties(out: OntologyProposalOutput) -> list[ProposedProperty]:
    built: dict[str, ProposedProperty] = {}
    for p in out.properties:
        key = clean(p.key)
        if key not in built:
            built[key] = ProposedProperty(key=key, label_ko=clean(p.label_ko), label_en=clean_opt(p.label_en),
                                          datatype=p.datatype, canonical_unit=clean_opt(p.canonical_unit),
                                          scheme=clean_opt(p.scheme), quote=_quote(p.quote))
    return list(built.values())


def _concepts(out: OntologyProposalOutput) -> list[ProposedConcept]:
    built: dict[str, ProposedConcept] = {}
    for c in out.concepts:
        code = clean(c.code)
        if code not in built:
            built[code] = ProposedConcept(scheme=clean(c.scheme), code=code, pref_label=clean(c.pref_label),
                                          broader=clean_opt(c.broader), quote=_quote(c.quote))
    return list(built.values())


def forced_required(cls: ProposedClass) -> set[str]:
    """required를 true로 강제하는 속성: 이 클래스의 blocking 핵심 속성과 구분 속성(E32, 점검 R-4·R-5)."""
    return {kp.prop for kp in cls.key_properties if kp.blocking} | set(cls.distinguishing)


def _constraints(out: OntologyProposalOutput, classes: list[ProposedClass],
                 current: CompiledOntology) -> list[ProposedConstraint]:
    forced = {c.code: forced_required(c) for c in classes}
    built: dict[tuple[str, str], ProposedConstraint] = {}
    for c in out.constraints:
        class_code, prop = clean(c.class_code), clean(c.prop)
        if (class_code, prop) not in built:
            built[(class_code, prop)] = ProposedConstraint(
                class_code=class_code, prop=prop, required=prop in forced.get(class_code, set()),
                suggested_required=c.required, reused=prop in current.properties)
    return list(built.values())


# ---------------------------------------------------------------- 근거 없는 요소 빼기


def _drop_unsupported(out: OntologyProposalOutput, classes: list[ProposedClass], concepts: list[ProposedConcept],
                      prompt_blocks: Mapping[str, Block],
                      min_chars: int) -> tuple[set[str], set[str], set[str], list[DroppedItem]]:
    """(뺀 클래스, 뺀 속성, 뺀 개념, 뺀 목록). 인용은 정규화 전 원문(LLM 출력)으로 대조한다."""
    raw_quotes = {**{f"Class:{clean(c.code)}": c.quote for c in reversed(out.classes)},
                  **{f"Property:{clean(p.key)}": p.quote for p in reversed(out.properties)},
                  **{f"Concept:{clean(c.code)}": c.quote for c in reversed(out.concepts)}}
    dropped: list[DroppedItem] = []
    bad: set[str] = set()
    for target in sorted(raw_quotes):
        problem = quote_problem(raw_quotes[target], prompt_blocks, min_chars)
        if problem is not None:
            bad.add(target)
            dropped.append(DroppedItem(target, f"{QUOTE_PROBLEMS[problem]}(block_id {raw_quotes[target].block_id!r})"))
    changed = True
    while changed:  # 기대는 요소를 따라 뺀다(고정점까지)
        changed = False
        for c in classes:
            target = f"Class:{c.code}"
            if target in bad:
                continue
            props = [*(k.prop for k in c.key_properties), *c.distinguishing]
            needs = [f"Class:{c.parent}", *(f"Property:{p}" for p in props)]
            missing = [n for n in needs if n in bad]
            if missing:
                bad.add(target)
                changed = True
                dropped.append(DroppedItem(target, f"근거 없이 빠진 {', '.join(missing)}에 기댄다"))
        for k in concepts:
            target = f"Concept:{k.code}"
            if target not in bad and k.broader and f"Concept:{k.broader}" in bad:
                bad.add(target)
                changed = True
                dropped.append(DroppedItem(target, f"근거 없이 빠진 Concept:{k.broader}에 기댄다"))
    codes = {prefix: {t.split(":", 1)[1] for t in bad if t.startswith(prefix + ":")}
             for prefix in ("Class", "Property", "Concept")}
    return codes["Class"], codes["Property"], codes["Concept"], dropped


# ---------------------------------------------------------------- 정렬


def _depth(code: str, parents: Mapping[str, str | None]) -> int:
    depth, seen, current = 0, {code}, parents.get(code)
    while current is not None and current in parents and current not in seen:
        seen.add(current)
        depth += 1
        current = parents.get(current)
    return depth


def sort_classes(classes: list[ProposedClass]) -> list[ProposedClass]:
    """부모 먼저(제안 안의 깊이), 그다음 코드순."""
    parents: dict[str, str | None] = {c.code: c.parent for c in classes}
    return sorted(classes, key=lambda c: (_depth(c.code, parents), c.code))


def sort_concepts(concepts: list[ProposedConcept]) -> list[ProposedConcept]:
    parents: dict[str, str | None] = {c.code: c.broader for c in concepts}
    return sorted(concepts, key=lambda c: (c.scheme, _depth(c.code, parents), c.code))


# ---------------------------------------------------------------- 진입점


def build_draft(out: OntologyProposalOutput, *, prompt_blocks: Mapping[str, Block], current: CompiledOntology,
                cfg: OntologyProposalSettings) -> DraftBuild:
    """prompt_blocks는 프롬프트에 실제로 넣은 블록(block_id → 블록), current는 제안의 기준 스냅샷(base_version)."""
    classes, properties, concepts = _classes(out), _properties(out), _concepts(out)
    bad_classes, bad_props, bad_concepts, dropped = _drop_unsupported(out, classes, concepts, prompt_blocks,
                                                                      cfg.min_quote_chars)
    classes = [c for c in classes if c.code not in bad_classes]
    constraints = [c for c in _constraints(out, classes, current)
                   if c.class_code not in bad_classes and c.prop not in bad_props]
    draft = ProposalDraft(
        target_class=clean_opt(out.target_class), reason=clean(out.reason), classes=sort_classes(classes),
        properties=sorted((p for p in properties if p.key not in bad_props), key=lambda p: p.key),
        constraints=sorted(constraints, key=lambda c: (c.class_code, c.prop)),
        concepts=sort_concepts([c for c in concepts if c.code not in bad_concepts]))
    return DraftBuild(draft=draft, dropped=tuple(dropped))


def new_leaves(draft: ProposalDraft) -> set[str]:
    """제안의 새 리프: 제안의 클래스 중 다른 제안 클래스의 부모가 아닌 것(기존 클래스는 새 클래스를 부모로 갖지 않는다)."""
    parents = {c.parent for c in draft.classes}
    return {c.code for c in draft.classes if c.code not in parents}


def draft_codes(draft: ProposalDraft) -> CodeHistory:
    """제안이 적은 코드 전부(기존 코드를 다시 적은 것 포함). 체계는 새 속성·개념이 쓰는 것."""
    schemes = {c.scheme for c in draft.concepts} | {p.scheme for p in draft.properties if p.scheme}
    return CodeHistory(frozenset(c.code for c in draft.classes), frozenset(p.key for p in draft.properties),
                       frozenset(c.code for c in draft.concepts), frozenset(schemes))


def new_codes(draft: ProposalDraft, current: CompiledOntology) -> tuple[str, ...]:
    """기준 스냅샷에 없는 제안 코드. ["Class:HexNut", "Property:nutHeight", …] 정렬 튜플(ProposalRecord.new_codes)."""
    return tuple(sorted((draft_codes(draft) - codes_of(current)).targets()))


def cap_llm_output(out: OntologyProposalOutput, max_bytes: int) -> dict[str, Any]:
    """LLM 출력 원본(감사용). UTF-8 JSON이 max_bytes를 넘으면 {"truncated": true, "bytes": n}만 둔다."""
    data = out.model_dump(mode="json")
    size = len(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    return {"truncated": True, "bytes": size} if size > max_bytes else data
