"""LLM 구조화 출력 스키마(PRD 부록 A). map_class·extract와 온톨로지 제안 서비스(CR-003)가 with_structured_output으로 받는다.

OpenAI strict JSON Schema 모드는 모든 필드가 필수여야 하므로 기본값을 두지 않고, 없을 수 있는 값은 X | None으로 둔다.
숫자 범위(confidence 0~1)는 스키마가 아니라 코드가 검증한다. 필드 순서는 생성 순서다(근거가 결론보다 앞).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Quote(BaseModel):
    block_id: str
    quote: str  # 원문 그대로


class DistinguishingEvidence(BaseModel):
    prop_key: str
    quote: Quote


class ClassMappingOutput(BaseModel):  # 필드 순서 = 생성 순서. 근거가 결론보다 앞
    evidence: list[Quote]
    value_evidence: list[Quote]  # 이 부품의 사양·속성 값이 적힌 원문 인용(KAN-119). 없으면 빈 목록
    reason: str
    states_part_values: bool  # 문서가 부품 하나의 사양·속성 값을 적고 있는가(KAN-119). 클래스를 몰라도 값이 있으면 참
    class_code: str | None
    distinguishing_found: list[DistinguishingEvidence]  # 없으면 빈 목록
    competing: list[str]  # 없으면 빈 목록


class ExtractedProp(BaseModel):
    prop_key: str
    presence: Literal["stated", "stated_none", "not_found"]
    value: str | None
    unit: str | None
    raw_text: str | None
    block_id: str | None
    confidence: float  # 0~1. 범위 밖이면 코드가 잘라 낸다(strict 모드는 범위 제약을 강제하지 않는다)
    ambiguous: bool
    note: str | None


class DocFieldOut(BaseModel):
    value: str
    raw_text: str
    block_id: str


class ExtractionOutput(BaseModel):
    props: list[ExtractedProp]
    supplier_part_no: DocFieldOut | None  # 문서에 없으면 null
    # 견적(협력사·단가). 모두 문서에 없으면 null이고 기본값이 null이라 옛 응답(gold)에 키가 없어도 읽힌다.
    # 통화·단가·수량·금액은 원문 표기 그대로 옮기고, 통화가 문서에 없으면 null이다(추측 금지)
    supplier: DocFieldOut | None = None
    unit_price: DocFieldOut | None = None
    currency: DocFieldOut | None = None
    quantity: DocFieldOut | None = None
    amount: DocFieldOut | None = None


# ---------------------------------------------------------------- 온톨로지 제안(CR-003 E3·E4, 3절 'LLM')
# 추가만 표현할 수 있다. 지우기·바꾸기를 나타낼 필드가 없다(기존 코드를 다시 적으면 제안 검사가 not_additive로 막는다).
# 자기평가 숫자(confidence 등)와 범위·가중치(min·max·weight·tolerance)는 없다. 핵심 속성의 나머지 필드는 코드가 채운다


class ProposedKey(BaseModel):
    prop: str
    blocking: bool


class ClassProposal(BaseModel):
    quote: Quote
    code: str
    parent: str
    label_ko: str
    label_en: str | None
    definition: str
    terms: list[str]
    key_properties: list[ProposedKey]  # 새 계열 루트만, 아니면 빈 목록
    distinguishing: list[str]


class PropertyProposal(BaseModel):
    quote: Quote
    key: str
    label_ko: str
    label_en: str | None
    datatype: Literal["string", "decimal", "concept"]
    canonical_unit: str | None
    scheme: str | None


class ConstraintProposal(BaseModel):
    class_code: str
    prop: str
    # 표시용 제안값(suggested_required)으로만 쓴다. 실제 required는 코드가 정한다(E32).
    # 칸 이름을 required로 두면 JSON Schema의 필수 목록 키워드와 겹쳐 그 앞에서 출력이 흔들렸다(이름 깨짐·응답 없음, KAN-103)
    is_required: bool


class ConceptProposal(BaseModel):
    quote: Quote
    scheme: str
    code: str
    pref_label: str
    broader: str | None


class OntologyProposalOutput(BaseModel):  # 필드 순서 = 생성 순서. 근거가 결론보다 앞
    evidence: list[Quote]
    reason: str
    target_class: str | None  # 이 문서가 속할 새 리프. null이면 제안 없음
    classes: list[ClassProposal]
    properties: list[PropertyProposal]
    constraints: list[ConstraintProposal]
    concepts: list[ConceptProposal]
