"""LLM 제안 출력의 후처리(CR-003 3절 #runtime '서비스' 4, E4·E32·E35, U3c). LLM 출력 → 정규형 제안(ProposalDraft).

코드가 하는 일
- 크기 상한(U3c R1): 목록(클래스·속성·개념·제약·핵심 속성·구분 속성·표기)은 상한을 넘으면 앞의 상한 개만 두고 limit 오류로,
  문장(라벨·정의·표기·pref_label·reason·인용)은 상한 글자에서 잘라 text_rejected 오류로 보고한다. 정규형 전체의 UTF-8 JSON이
  max_llm_output_bytes를 넘으면 빈 제안으로 바꾸고 limit 오류로 보고한다
- 코드 필드 형식(U3c F2): 클래스 code·parent·distinguishing·key_properties.prop, 속성 key·scheme·canonical_unit, 개념
  code·scheme·broader, 제약 class_code·prop, target_class는 출력 가능한 ASCII 1~MAX_CODE_LENGTH자여야 한다. 아니면 그 요소를
  빼고 text_rejected 오류로 보고한다(target_class는 null로 둔다). 뺀 요소에 기대는 요소도 뺀다
- 인용 대조: block_id가 프롬프트에 실제로 넣은 블록이고, 인용이 그 블록 원문의 부분 문자열(evidence.in_block)이며,
  공백·서식 문자(Cf)를 뺀 길이가 min_quote_chars 이상이어야 한다. 아니면 그 요소를 버린다. 버린 요소에 기대는 요소(하위 클래스,
  버린 속성을 쓰는 클래스·제약, 버린 상위 개념의 하위 개념)도 버린다. 버린 목록은 제안 검사가 no_evidence 경고로 낸다
- 문자열 정규화: NFKC, 앞뒤 공백 제거. 인용은 대조를 통과한 뒤 Cf 문자(제로폭·soft hyphen 등)를 지우고 줄바꿈·탭이 낀
  공백 연속을 한 칸 공백으로 바꾼 값으로 둔다(U3c R4, 제안 검사가 Cc·Zl·Zp를 거부하므로 저장값에 남기지 않는다).
  표기는 라벨·코드와 같은 표기와 중복을 뺀다(normalize_term 기준)
- 핵심 속성은 {prop, blocking, weight, tolerance, tolerance_type}이고 weight·tolerance·tolerance_type은 None(= KeyPropertySpec
  기본값)이다. 바꾸는 것은 관리자의 --edited뿐이다(E4)
- 제약의 required: 그 클래스의 blocking 핵심 속성과 구분 속성은 true, 그 밖은 false. LLM 값은 suggested_required로만 둔다(E32)
- 제약의 고정 값(fixed_concept → ProposedConstraint.fixed, CR-NEXT H16~H18): 코드 형식을 검사하고(위반이면 제약을 뺀다), 제안이 더한
  개념이 근거 없이 빠지면 그 개념에 기댄 제약도 뺀다. 개념이 있는지·그 체계인지·조상과 모순인지는 가상 적용 compile이 본다
- 정렬: 클래스는 부모 먼저(제안 안의 깊이) 그다음 코드순, 속성은 키순, 개념은 체계·상위 먼저·코드순, 제약은 (클래스, 속성)순.
  같은 출력이면 같은 정규형이다. 문자 범주·URL·마크업 검사는 하지 않는다(제안 검사 text_rejected가 한다)
LLM이 낸 숫자로 분기하지 않는다(스키마에 숫자가 없다). 보고(DroppedItem)의 target·message에 넣는 LLM 문자열은 늘
escape_text를 거친다.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict

from registry.config import OntologyProposalSettings
from registry.evidence import in_block, squash
from registry.llm.schemas import ClassProposal, ConceptProposal, OntologyProposalOutput, PropertyProposal, Quote
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of
from registry.ontology.terms import normalize_term
from registry.state import Block
from registry.text_safety import HIDDEN_CHARS as HIDDEN_CHARS  # 다시 내보냄(정의는 text_safety)
from registry.text_safety import is_hidden as is_hidden

T = TypeVar("T")
QuoteProblem = Literal["not_in_prompt", "too_short", "mismatch"]
QUOTE_PROBLEMS: dict[QuoteProblem, str] = {
    "not_in_prompt": "인용한 블록이 프롬프트에 넣은 블록이 아니다",
    "too_short": "인용이 너무 짧다",
    "mismatch": "인용이 원문 블록에 없다",
}
DropCode = Literal["no_evidence", "text_rejected", "limit"]  # 제안 검사 코드. no_evidence는 경고, 나머지는 오류


# ---------------------------------------------------------------- 신뢰할 수 없는 문자열(원칙 16, U3c)

MAX_CODE_LENGTH = 64  # 코드 필드 형식(출력 가능한 ASCII 1~64자). 운영하며 조정하는 임계값이 아니라 형식 규칙이다
ESCAPE_CHARS = 32  # 보고·메시지에 넣는 LLM 문자열 조각의 기본 길이
# 보이지 않는 문자 표(HIDDEN_CHARS)와 is_hidden은 registry/text_safety.py로 옮겼고 여기서 다시 내보낸다(CR-004 D19)
# 표기(문장)를 가리키는 target 접두어(lint의 "Term:육각볼트"). 나머지 접두어 뒤는 코드라 ASCII로 이스케이프한다
TEXT_TARGET_KINDS = frozenset({"Term"})
# 인용 저장값에서 한 칸 공백으로 바꾸는 줄바꿈·탭(str.split이 나누는 공백 중 제안 검사가 거부하는 Cc·Zl·Zp). 정보 구분 문자
# U+001C~001F는 str.split이 나누지만 배치 문자가 아니라 넣지 않는다(검사가 막는다)
QUOTE_BREAKS = "\t\n\v\f\r\x85\u2028\u2029"
QUOTE_BREAK_RUN = re.compile(f"[ {QUOTE_BREAKS}]*[{QUOTE_BREAKS}][ {QUOTE_BREAKS}]*")


def escape_text(text: str, limit: int | None = ESCAPE_CHARS, *, keep_printable: bool = False) -> str:
    """LLM·문서에서 온 문자열을 보고·검사 메시지·target·CLI 출력에 넣는 유일한 함수.

    1. 앞 limit자(None이면 전부)만 남기고, 잘랐으면 끝에 "..."를 붙인다(자른 뒤 이스케이프하므로 길이는 원문 기준이다)
    2. 백슬래시, 출력할 수 없는 문자(str.isprintable 거짓: Cc·Cf·Zl·Zp·공백 밖의 Zs·Cn·Co·Cs), HIDDEN_CHARS, ASCII가 아닌
       문자는 ascii()와 같은 표기(\\\\, \\xNN, \\uNNNN, \\UNNNNNNNN)로 바꾼다
    3. 단 keep_printable이면 출력 가능하고 HIDDEN_CHARS가 아닌 문자(한글 등)와 백슬래시는 그대로 둔다. 코드가 만든 한국어
       문장인 compile·lint·diff 메시지(값을 이미 repr로 적은 것이 있어 백슬래시를 겹치지 않는다)와 표기 target에만 쓴다
    결과에는 제어·서식·줄 구분·보이지 않는 문자가 없다. keep_printable이 아니면 출력 가능한 ASCII뿐이다.
    """
    cut = text if limit is None else text[:limit]

    def safe(ch: str) -> bool:
        if keep_printable:
            return ch.isprintable() and not is_hidden(ch)
        return ch != "\\" and ch.isascii() and ch.isprintable()

    body = "".join(ch if safe(ch) else ascii(ch)[1:-1] for ch in cut)
    return f"{body}..." if len(cut) < len(text) else body


def target_text(kind: str, code: str) -> str:
    """보고·검사의 target("Class:HexNut"). 코드 부분은 escape_text(MAX_CODE_LENGTH자, 표기 접두어만 keep_printable)."""
    return f"{kind}:{escape_text(code, MAX_CODE_LENGTH, keep_printable=kind in TEXT_TARGET_KINDS)}"


def escape_target(target: str) -> str:
    """이미 "접두어:코드"로 만든 target(lint·diff·CodeHistory)을 target_text 규칙으로 이스케이프한다."""
    kind, sep, code = target.partition(":")
    return target_text(kind, code) if sep else escape_text(target, MAX_CODE_LENGTH)


def code_problem(value: str) -> str | None:
    """코드 필드 형식 위반 사유. 맞으면 None."""
    if not value:
        return "비어 있다"
    if len(value) > MAX_CODE_LENGTH:
        return f"길이 {len(value)}자가 상한 {MAX_CODE_LENGTH}자를 넘는다"
    if not (value.isascii() and value.isprintable()):
        return "출력 가능한 ASCII가 아니다"
    return None


def json_bytes(data: Any) -> int:
    """UTF-8 JSON 바이트 수(저장 상한 판정용)."""
    return len(json.dumps(data, ensure_ascii=False).encode("utf-8"))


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
    fixed: str | None = None  # 이 클래스가 그 속성을 고정하는 개념 코드(CR-NEXT H16). 기본값이라 옛 제안 행을 그대로 읽는다

    def declared(self) -> dict[str, Any]:
        """constraints.yaml 항목(= CompiledClass.declared 값) 모양. fixed가 없으면 {"required": …}뿐이라 옛 제안과 같다."""
        return {"required": self.required, **({"fixed": self.fixed} if self.fixed is not None else {})}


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
    """후처리가 뺐거나 자른 것. target은 "Class:HexNut" 형식(제안 전체면 None)이고 target·message는 escape_text를 거쳤다.
    code가 no_evidence면 제안 검사의 경고, text_rejected·limit이면 오류다."""

    target: str | None
    message: str
    code: DropCode = "no_evidence"


@dataclass(frozen=True)
class DraftBuild:
    draft: ProposalDraft
    dropped: tuple[DroppedItem, ...]


Key = tuple[str, str]  # ("Class", "HexNut"). 정규화한 코드 그대로(이스케이프 전)


# ---------------------------------------------------------------- 정규화


def clean(text: str) -> str:
    """NFKC + 앞뒤 공백 제거."""
    return unicodedata.normalize("NFKC", text).strip()


def clean_opt(text: str | None) -> str | None:
    """빈 문자열은 None."""
    return (clean(text) or None) if text is not None else None


def strip_format(text: str) -> str:
    """Cf 문자(제로폭·soft hyphen·태그 등)를 지운다(인용 저장용, U3c R4)."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def flatten_breaks(text: str) -> str:
    """줄바꿈·탭(QUOTE_BREAKS)이 낀 공백 연속을 한 칸 공백으로(인용 저장용). 엑셀 셀 안 줄바꿈처럼 원문에 있는 것이고
    대조(in_block)는 공백을 무시하므로 뜻이 같다. 그 밖의 거부 문자(NUL 등)는 그대로 두어 제안 검사가 막는다."""
    return QUOTE_BREAK_RUN.sub(" ", text)


def quote_problem(quote: Quote, prompt_blocks: Mapping[str, Block], min_chars: int) -> QuoteProblem | None:
    if quote.block_id not in prompt_blocks:
        return "not_in_prompt"
    if len(squash(strip_format(quote.quote))) < min_chars:
        return "too_short"
    if not in_block(prompt_blocks, quote.block_id, quote.quote):
        return "mismatch"
    return None


def _unique(items: Iterable[str], key: Callable[[str], str] = lambda s: s) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        k = key(item)
        if item and k and k not in seen:
            seen.add(k)
            out.append(item)
    return out


class _Builder:
    """요소 변환 중의 보고(뺀 것·자른 것), 남긴 요소의 원래 인용, 코드 형식 위반으로 뺀 요소를 모은다."""

    def __init__(self, cfg: OntologyProposalSettings, current: CompiledOntology) -> None:
        self.cfg = cfg
        self.prop_cap = len(current.properties) + cfg.max_new_properties  # 한 클래스가 쓸 수 있는 속성 수의 상한
        self.report: list[DroppedItem] = []
        self.raw_quotes: dict[Key, Quote] = {}
        self.rejected: set[Key] = set()

    def head(self, items: Sequence[T], limit: int, what: str, target: str | None) -> list[T]:
        """앞의 limit개. 넘으면 전체 개수를 limit 오류로 보고한다."""
        if len(items) > limit:
            self.report.append(DroppedItem(target, f"{what}이(가) {len(items)}개라 상한 {limit}개를 넘어 앞 {limit}개만 남겼다",
                                           "limit"))
        return list(items[:limit])

    def text(self, value: str, limit: int, target: str | None, field: str) -> str:
        """정규화한 문장. 상한을 넘으면 자르고 text_rejected 오류로 보고한다."""
        text = clean(value)
        if len(text) <= limit:
            return text
        self.report.append(DroppedItem(target, f"{field}: 길이 {len(text)}자가 상한 {limit}자를 넘어 앞 {limit}자만 남겼다",
                                       "text_rejected"))
        return text[:limit]

    def text_opt(self, value: str | None, limit: int, target: str, field: str) -> str | None:
        return (self.text(value, limit, target, field) or None) if value is not None else None

    def codes_ok(self, key: Key, fields: Iterable[tuple[str, str | None]]) -> bool:
        """코드 필드(정규화한 값, None은 비운 선택 필드)가 모두 형식에 맞는가. 아니면 위반마다 보고하고 요소를 뺀다."""
        target = target_text(*key)
        ok = True
        for field, value in fields:
            problem = code_problem(value) if value is not None else None
            if problem is not None:
                ok = False
                self.report.append(DroppedItem(target, f"{field}: 코드가 {problem}({escape_text(value or '')})",
                                               "text_rejected"))
        if not ok:
            self.rejected.add(key)
        return ok

    def quote(self, quote: Quote, key: Key) -> ProposalQuote:
        """인용은 정규화 전 원문으로 나중에 대조한다. 저장값은 Cf를 지우고 줄바꿈을 한 칸 공백으로 바꿔 상한에서 자른 것이다."""
        self.raw_quotes[key] = quote
        text = self.text(flatten_breaks(strip_format(clean(quote.quote))).strip(), self.cfg.max_quote_chars,
                         target_text(*key), "quote")
        return ProposalQuote(block_id=quote.block_id, quote=text)

    def terms(self, raw: list[str], own: list[str | None], target: str) -> list[str]:
        """라벨·코드와 같은 표기, 서로 중복인 표기, 빈 표기를 빼고 앞의 상한 개를 둔다. 텍스트순."""
        taken = {normalize_term(t) for t in own if t}
        kept = [t for t in _unique([clean(t) for t in raw], normalize_term) if normalize_term(t) not in taken]
        kept = self.head(kept, self.cfg.max_terms_per_target, "표기", target)
        return sorted(self.text(t, self.cfg.max_label_length, target, "terms") for t in kept)


# ---------------------------------------------------------------- 요소별 변환


def _class(b: _Builder, c: ClassProposal) -> ProposedClass | None:
    code, parent = clean(c.code), clean(c.parent)
    key: Key = ("Class", code)
    target = target_text(*key)
    blocking: dict[str, bool] = {}
    for kp in c.key_properties:
        blocking.setdefault(clean(kp.prop), kp.blocking)  # 같은 속성이 여러 번이면 처음 것
    keys = b.head(_unique(blocking), b.prop_cap, "핵심 속성", target)
    distinguishing = b.head(_unique(clean(d) for d in c.distinguishing), b.prop_cap, "구분 속성", target)
    fields = [("code", code), ("parent", parent), *(("key_properties.prop", p) for p in keys),
              *(("distinguishing", d) for d in distinguishing)]
    if not b.codes_ok(key, fields):
        return None
    label = b.cfg.max_label_length
    label_ko = b.text(c.label_ko, label, target, "label_ko")
    label_en = b.text_opt(c.label_en, label, target, "label_en")
    return ProposedClass(
        code=code, parent=parent, label_ko=label_ko, label_en=label_en,
        definition=b.text(c.definition, b.cfg.max_definition_length, target, "definition"),
        terms=b.terms(c.terms, [code, label_ko, label_en], target),
        key_properties=[ProposedKeyProperty(prop=p, blocking=blocking[p]) for p in keys],
        distinguishing=sorted(distinguishing), quote=b.quote(c.quote, key))


def _property(b: _Builder, p: PropertyProposal) -> ProposedProperty | None:
    key = clean(p.key)
    k: Key = ("Property", key)
    unit, scheme = clean_opt(p.canonical_unit), clean_opt(p.scheme)
    if not b.codes_ok(k, [("key", key), ("canonical_unit", unit), ("scheme", scheme)]):
        return None
    target, label = target_text(*k), b.cfg.max_label_length
    return ProposedProperty(key=key, label_ko=b.text(p.label_ko, label, target, "label_ko"),
                            label_en=b.text_opt(p.label_en, label, target, "label_en"), datatype=p.datatype,
                            canonical_unit=unit, scheme=scheme, quote=b.quote(p.quote, k))


def _concept(b: _Builder, c: ConceptProposal) -> ProposedConcept | None:
    code = clean(c.code)
    k: Key = ("Concept", code)
    scheme, broader = clean(c.scheme), clean_opt(c.broader)
    if not b.codes_ok(k, [("code", code), ("scheme", scheme), ("broader", broader)]):
        return None
    return ProposedConcept(scheme=scheme, code=code,
                           pref_label=b.text(c.pref_label, b.cfg.max_label_length, target_text(*k), "pref_label"),
                           broader=broader, quote=b.quote(c.quote, k))


def _keyed(b: _Builder, items: Sequence[T], limit: int, what: str, code_of: Callable[[T], str],
           build: Callable[[_Builder, T], Any]) -> list[Any]:
    """앞의 limit개 중 코드가 처음 나온 것만 변환한다(형식 위반으로 뺀 것도 그 코드의 처음으로 친다)."""
    built: dict[str, Any] = {}
    for item in b.head(items, limit, what, None):
        code = clean(code_of(item))
        if code not in built:
            built[code] = build(b, item)
    return [v for v in built.values() if v is not None]


def forced_required(cls: ProposedClass) -> set[str]:
    """required를 true로 강제하는 속성: 이 클래스의 blocking 핵심 속성과 구분 속성(E32, 점검 R-4·R-5)."""
    return {kp.prop for kp in cls.key_properties if kp.blocking} | set(cls.distinguishing)


def _constraints(b: _Builder, out: OntologyProposalOutput, classes: list[ProposedClass],
                 current: CompiledOntology) -> list[ProposedConstraint]:
    forced = {c.code: forced_required(c) for c in classes}
    built: dict[tuple[str, str], ProposedConstraint | None] = {}
    for c in b.head(out.constraints, b.cfg.max_new_classes * b.prop_cap, "제안한 제약", None):
        class_code, prop, fixed = clean(c.class_code), clean(c.prop), clean_opt(c.fixed_concept)
        if (class_code, prop) in built:
            continue
        fields = [("class_code", class_code), ("prop", prop), ("fixed_concept", fixed)]
        built[(class_code, prop)] = ProposedConstraint(
            class_code=class_code, prop=prop, required=prop in forced.get(class_code, set()),
            suggested_required=c.is_required, reused=prop in current.properties, fixed=fixed,
        ) if b.codes_ok(("Constraint", f"{class_code}.{prop}"), fields) else None
    return [c for c in built.values() if c is not None]


# ---------------------------------------------------------------- 근거 없는 요소 빼기


def _drop_unsupported(b: _Builder, classes: list[ProposedClass], concepts: list[ProposedConcept],
                      constraints: list[ProposedConstraint], prompt_blocks: Mapping[str, Block]) -> set[Key]:
    """뺀 요소의 키(코드 형식 위반으로 뺀 것 포함). 인용은 정규화 전 원문(LLM 출력)으로 대조한다."""
    bad: dict[Key, bool] = dict.fromkeys(b.rejected, False)  # 값: 근거가 없어 뺐는가
    for key in sorted(b.raw_quotes):
        quote = b.raw_quotes[key]
        problem = quote_problem(quote, prompt_blocks, b.cfg.min_quote_chars)
        if problem is not None:
            bad[key] = True
            b.report.append(DroppedItem(target_text(*key),
                                        f"{QUOTE_PROBLEMS[problem]}(block_id {escape_text(quote.block_id)})"))

    def depend(key: Key, needs: list[Key]) -> bool:
        missing = [n for n in needs if n in bad]
        if not missing:
            return False
        bad[key] = all(bad[n] for n in missing)
        prefix = "근거 없이 빠진" if bad[key] else "빠진"
        b.report.append(DroppedItem(target_text(*key), f"{prefix} {', '.join(target_text(*n) for n in missing)}에 기댄다"))
        return True

    changed = True
    while changed:  # 기대는 요소를 따라 뺀다(고정점까지)
        changed = False
        for c in classes:
            key: Key = ("Class", c.code)
            if key not in bad:
                props = [*(k.prop for k in c.key_properties), *c.distinguishing]
                changed |= depend(key, [("Class", c.parent), *(("Property", p) for p in props)])
        for k in concepts:
            key = ("Concept", k.code)
            if key not in bad and k.broader:
                changed |= depend(key, [("Concept", k.broader)])
        for r in constraints:  # 고정 값(CR-NEXT H18): 빠진 개념에 기대는 제약도 뺀다. 기존 개념은 bad에 없어 영향이 없다
            key = ("Constraint", f"{r.class_code}.{r.prop}")
            if r.fixed and key not in bad:
                changed |= depend(key, [("Concept", r.fixed)])
    return set(bad)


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


def _target_class(b: _Builder, value: str | None) -> str | None:
    code = clean_opt(value)
    problem = code_problem(code) if code is not None else None
    if problem is None:
        return code
    b.report.append(DroppedItem(None, f"target_class: 코드가 {problem}({escape_text(code or '')})", "text_rejected"))
    return None


def _capped(draft: ProposalDraft, b: _Builder) -> ProposalDraft:
    """정규형 전체가 max_llm_output_bytes를 넘으면 빈 제안으로 바꾼다(limit 오류)."""
    size, limit = json_bytes(draft.model_dump(mode="json")), b.cfg.max_llm_output_bytes
    if size <= limit:
        return draft
    b.report.append(DroppedItem(None, f"정규형 제안이 {size}바이트라 상한 {limit}바이트를 넘어 비웠다", "limit"))
    return ProposalDraft(target_class=None, reason="", classes=[], properties=[], constraints=[], concepts=[])


def build_draft(out: OntologyProposalOutput, *, prompt_blocks: Mapping[str, Block], current: CompiledOntology,
                cfg: OntologyProposalSettings) -> DraftBuild:
    """prompt_blocks는 프롬프트에 실제로 넣은 블록(block_id → 블록), current는 제안의 기준 스냅샷(base_version)."""
    b = _Builder(cfg, current)
    target_class, reason = _target_class(b, out.target_class), b.text(out.reason, cfg.max_reason_length, None, "reason")
    classes: list[ProposedClass] = _keyed(b, out.classes, cfg.max_new_classes, "제안한 클래스", lambda c: c.code, _class)
    properties: list[ProposedProperty] = _keyed(b, out.properties, cfg.max_new_properties, "제안한 속성",
                                                lambda p: p.key, _property)
    concepts: list[ProposedConcept] = _keyed(b, out.concepts, cfg.max_new_concepts, "제안한 개념", lambda c: c.code,
                                             _concept)
    constraints = _constraints(b, out, classes, current)
    bad = _drop_unsupported(b, classes, concepts, constraints, prompt_blocks)
    classes = [c for c in classes if ("Class", c.code) not in bad]
    constraints = [c for c in constraints if ("Class", c.class_code) not in bad and ("Property", c.prop) not in bad
                   and ("Constraint", f"{c.class_code}.{c.prop}") not in bad]
    draft = ProposalDraft(
        target_class=target_class, reason=reason, classes=sort_classes(classes),
        properties=sorted((p for p in properties if ("Property", p.key) not in bad), key=lambda p: p.key),
        constraints=sorted(constraints, key=lambda c: (c.class_code, c.prop)),
        concepts=sort_concepts([c for c in concepts if ("Concept", c.code) not in bad]))
    return DraftBuild(draft=_capped(draft, b), dropped=tuple(b.report))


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
    size = json_bytes(data)
    return {"truncated": True, "bytes": size} if size > max_bytes else data
