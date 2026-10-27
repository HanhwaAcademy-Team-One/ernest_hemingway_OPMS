"""02·03 LLM 출력의 의미 검증 (설계안 9.4, 11.4, 12.6).

Structured Outputs는 형식만 보장하므로 ID·근거·누락 여부는 코드로 다시 확인한다.

[처음 보는 사람을 위한 설명]
LLM은 그럴듯하지만 틀린 답(환각)을 낼 수 있다. Structured Outputs를 쓰면 "JSON 모양"은 지켜지지만
"내용이 맞는지"는 보장되지 않는다. 그래서 LLM 답을 받은 뒤 코드가 다음을 확인한다.
- 고른 클래스·속성 ID가 우리가 준 목록 안에 있는가 (없는 ID를 지어내지 않았나)
- 근거로 댄 블록이 실제로 있고, 근거 문구가 그 블록 원문에 정말 있는가
- 값이 근거 문구 안에 있는가 (원문에 없는 값을 추측·변환하지 않았나)
- 원문에 속성명이 보이는데 값을 놓치지 않았나

문제마다 ValidationIssue를 만들고, retryable=True인 것만 03을 다시 호출해 고칠 수 있다고 본다.
검사는 모두 문자열 비교라서 LLM 호출 없이 빠르고 결과가 항상 같다.
"""

from __future__ import annotations

import re
import unicodedata

from .schemas import (
    ClassMappingResult,
    Evidence,
    ParsedDocument,
    PropertyExtractionResult,
    ValidationIssue,
)


# 비교용 정규화: NFKC(전각·반각, 호환 문자 통일) → 연속 공백을 하나로 → 소문자화.
# 예: "２４　Ｖ" → "24 v"
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip().casefold()


def _loose(s: str) -> str:
    """공백·표 구분자 차이를 무시한 비교용 문자열."""
    return re.sub(r"[\s|:：]+", "", unicodedata.normalize("NFKC", s)).casefold()


# needle(찾을 문구)이 haystack(원문)에 들어 있는지. 엄격한 비교가 실패하면 느슨한 비교를 한 번 더 한다.
# LLM이 표의 " | "를 ": "로 바꿔 인용하는 정도의 차이는 같은 문구로 인정하기 위해서다.
def text_contains(haystack: str, needle: str) -> bool:
    return _norm(needle) in _norm(haystack) or _loose(needle) in _loose(haystack)


# 근거 하나가 실제 파싱 결과와 맞는지 확인한다: 블록 존재 → 페이지 일치 → 문구 포함.
def check_evidence(
    ev: Evidence | None, doc: ParsedDocument, property_id: str | None = None
) -> list[ValidationIssue]:
    if ev is None:
        return []
    block = doc.block_map().get(ev.block_id)
    if block is None:
        return [
            ValidationIssue(
                code="EVIDENCE_BLOCK_NOT_FOUND",
                message=f"근거 블록 {ev.block_id}가 파싱 결과에 없음",
                property_id=property_id,
                retryable=True,
            )
        ]
    issues = []
    if block.page != ev.page:
        issues.append(
            ValidationIssue(
                code="EVIDENCE_PAGE_MISMATCH",
                message=f"{ev.block_id}는 {block.page}페이지인데 {ev.page}페이지로 반환됨",
                property_id=property_id,
                retryable=True,
            )
        )
    if not text_contains(block.text, ev.text):
        issues.append(
            ValidationIssue(
                code="EVIDENCE_TEXT_MISMATCH",
                message=f"근거 문구가 {ev.block_id} 원문에 없음: {ev.text!r}",
                property_id=property_id,
                retryable=True,
            )
        )
    return issues


# 02 결과 검증. 여기서 나온 문제는 재시도하지 않고 07 담당자 검토로 보낸다(retryable=False 기본값).
def validate_class_mapping(
    result: ClassMappingResult, candidates: list[dict], doc: ParsedDocument
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    candidate_ids = {c["id"] for c in candidates}
    if result.class_id is None:
        issues.append(ValidationIssue(code="CLASS_UNDECIDED", message="적합한 클래스를 판단하지 못함"))
    elif result.class_id not in candidate_ids:
        issues.append(
            ValidationIssue(
                code="CLASS_NOT_IN_CANDIDATES",
                message=f"후보에 없는 클래스 반환: {result.class_id}",
            )
        )
    if result.class_id is not None and result.evidence is None:
        issues.append(ValidationIssue(code="EVIDENCE_MISSING", message="클래스 선택 근거가 없음"))
    issues += check_evidence(result.evidence, doc)
    return issues


# 원문에 속성명(또는 동의어)이 등장하는지. 영문은 단어 경계를 확인해서
# "rpm"을 찾을 때 "rpmx" 같은 다른 단어의 일부에 걸리지 않게 한다.
# (?<!...)·(?!...)는 정규식의 "앞/뒤에 이 글자가 없어야 함" 조건이다.
def _mentions(doc_text_norm: str, term: str) -> bool:
    term_n = _norm(term)
    if len(term_n) < 2:
        return False
    if term_n.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(term_n)}(?![a-z0-9])", doc_text_norm) is not None
    return term_n in doc_text_norm


# 03 결과 검증. 순서: 클래스 ID 유지 → 요청 속성 누락·추가·중복 → 속성별 값과 근거.
def validate_extraction(
    result: PropertyExtractionResult,
    properties: list[dict],
    doc: ParsedDocument,
    class_id: str,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    prop_defs = {p["id"]: p for p in properties}

    if result.class_id != class_id:
        issues.append(
            ValidationIssue(
                code="CLASS_ID_CHANGED",
                message=f"요청 클래스 {class_id}와 다른 {result.class_id} 반환",
            )
        )

    # 속성 ID별 반환 횟수. dict.keys()끼리 빼기(-)는 집합 차이: "요청했는데 안 온 것", "안 했는데 온 것".
    seen: dict[str, int] = {}
    for a in result.attributes:
        seen[a.property_id] = seen.get(a.property_id, 0) + 1
    for pid in prop_defs.keys() - seen.keys():
        issues.append(
            ValidationIssue(
                code="PROPERTY_NOT_RETURNED",
                message="요청한 속성이 결과에 없음",
                property_id=pid,
                retryable=True,
            )
        )
    for pid in seen.keys() - prop_defs.keys():
        issues.append(
            ValidationIssue(
                code="UNKNOWN_PROPERTY",
                message="요청하지 않은 속성 ID가 추가됨",
                property_id=pid,
            )
        )
    for pid, n in seen.items():
        if n > 1:
            issues.append(
                ValidationIssue(
                    code="DUPLICATE_PROPERTY",
                    message=f"같은 속성이 {n}번 반환됨",
                    property_id=pid,
                    retryable=True,
                )
            )

    doc_text = _norm("\n".join(b.text for b in doc.blocks))
    for a in result.attributes:
        p = prop_defs.get(a.property_id)
        if p is None:
            continue
        # 값이 null인 경우: 정말 원문에 없는지, 있는데 놓쳤는지를 구분한다.
        # 속성명이 원문에 보이면 놓쳤을 가능성(재시도 대상), 안 보이고 필수 속성이면 원문 자체의 누락이다.
        if a.raw_value is None:
            if a.evidence is not None:
                issues.append(
                    ValidationIssue(
                        code="EVIDENCE_WITHOUT_VALUE",
                        message="값은 null인데 근거가 반환됨",
                        property_id=a.property_id,
                    )
                )
            terms = [p["label"], *p.get("synonyms", [])]
            if any(_mentions(doc_text, t) for t in terms):
                issues.append(
                    ValidationIssue(
                        code="VALUE_POSSIBLY_MISSED",
                        message="원문에 속성명이 보이지만 값이 추출되지 않음",
                        property_id=a.property_id,
                        retryable=True,
                    )
                )
            elif p.get("required"):
                issues.append(
                    ValidationIssue(
                        code="REQUIRED_VALUE_MISSING",
                        message="필수 속성값이 원문에서 확인되지 않음",
                        property_id=a.property_id,
                    )
                )
            continue

        if a.evidence is None:
            issues.append(
                ValidationIssue(
                    code="EVIDENCE_MISSING",
                    message="값은 있는데 근거가 없음",
                    property_id=a.property_id,
                    retryable=True,
                )
            )
            continue
        # 값이 있는 경우: 근거가 맞는지 확인하고, 근거가 맞으면 값이 근거 문구 안에 있는지까지 본다.
        # 예: 원문 "0.6 kW"인데 값을 "600 W"로 돌려주면 변환한 것이므로 VALUE_NOT_IN_EVIDENCE.
        ev_issues = check_evidence(a.evidence, doc, a.property_id)
        issues += ev_issues
        if not ev_issues and not text_contains(a.evidence.text, a.raw_value):
            issues.append(
                ValidationIssue(
                    code="VALUE_NOT_IN_EVIDENCE",
                    message=f"값 {a.raw_value!r}가 근거 문구에 없음 (추정·변환 의심)",
                    property_id=a.property_id,
                    retryable=True,
                )
            )
        # 단위가 따로 반환됐으면(raw_unit), 근거 문구가 아닌 블록 전체에서 찾는다.
        # 단위는 표 머리글처럼 값과 떨어진 곳에 있을 수 있어서다.
        block = doc.block_map().get(a.evidence.block_id)
        if a.raw_unit and block and not text_contains(block.text, a.raw_unit):
            issues.append(
                ValidationIssue(
                    code="UNIT_NOT_IN_SOURCE",
                    message=f"단위 {a.raw_unit!r}가 근거 블록에 없음",
                    property_id=a.property_id,
                    retryable=True,
                )
            )
    return issues
