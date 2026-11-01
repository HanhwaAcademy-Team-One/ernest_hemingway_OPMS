"""값 정규화 순수 함수(CR-005 PS4). 추출(normalize 노드)과 검색(part_search)이 같은 규칙을 쓴다.

자료형별 규칙은 nodes/normalize.py 머리말과 같다. 결과는 Result이고, 이슈는 (code, message, data) 튜플로만 남긴다
(이슈 객체로 바꾸는 make_issue는 노드에 있다). 이 모듈은 langgraph·registry.nodes·registry.context·
registry.state·registry.issues를 import하지 않는다(import 경계 테스트). 설정·스냅샷은 타입 힌트로만 참조한다.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from registry.config import NormalizeSettings
    from registry.ontology.compiled import CompiledOntology

# "30", "30.0", "30 mm", "L=30mm", "길이: 0.98 inch" — 앞의 이름표(= 또는 :)는 버리고 숫자와 단위만 읽는다
NUMBER_WITH_UNIT = re.compile(r"(?:[^\W\d_][\w ]*?\s*[=:]\s*)?([-+]?\d+(?:\.\d+)?)\s*([^\d\s].*?)?")


class Result:
    """한 속성의 정규화 결과. 노드 함수가 PropValue와 이슈로 바꾼다."""

    def __init__(self, value: str | float | None, unit: str | None = None) -> None:
        self.value, self.unit = value, unit
        self.candidates: list[str] | None = None
        self.notes: list[str] = []
        self.null_token = False  # 원문 값이 null 표기였다(raw_value를 비운다)
        self.issues: list[tuple[str, str, dict[str, Any] | None]] = []  # (code, message, data)


def clean_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def is_null_token(text: str, cfg: NormalizeSettings) -> bool:
    return text.casefold() in {t.casefold() for t in cfg.null_tokens}


def round_value(value: float, places: int) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def normalize_decimal(text: str, raw_unit: str | None, spec: dict[str, Any], snapshot: CompiledOntology,
                      cfg: NormalizeSettings) -> Result:
    match = NUMBER_WITH_UNIT.fullmatch(text[: cfg.max_value_length])
    if match is None:
        return Result(text)  # 숫자가 아니면 원문 그대로. validate가 format으로 알린다
    number, unit = float(match.group(1)), raw_unit or match.group(2)
    canonical, label = spec["canonical_unit"], spec["label"]
    if canonical is None:
        return Result(round_value(number, cfg.decimal_places), unit)
    if unit is None:
        result = Result(round_value(number, cfg.decimal_places), canonical)
        result.notes.append(f"단위 없음, 기준 단위({canonical})로 간주")
        if not spec["assume_unit"]:
            result.issues.append(("unit_assumed", f"{label} {match.group(1)}에 단위가 없어 {canonical}로 간주했습니다",
                                  {"canonical_unit": canonical}))
        return result
    converted = snapshot.convert_unit(number, unit, canonical)
    if converted is None:
        result = Result(None)
        result.issues.append(("unit_unconvertible", f"{label}의 단위 '{unit}'을(를) {canonical}로 바꿀 수 없습니다",
                              {"unit": unit, "canonical_unit": canonical}))
        return result
    return Result(round_value(converted, cfg.decimal_places), canonical)


def normalize_concept(text: str, spec: dict[str, Any], snapshot: CompiledOntology) -> Result:
    found = snapshot.resolve_term(spec["prop_key"], text)
    if found["code"] is not None:
        return Result(found["code"])
    result = Result(None)
    if found["ambiguous"]:
        result.candidates = list(found["candidates"])
        result.issues.append(("ambiguous", f"{spec['label']} '{text}'은(는) {'·'.join(found['candidates'])} 중 하나입니다",
                              {"candidates": list(found["candidates"])}))
    return result


def normalize_string(text: str, spec: dict[str, Any], snapshot: CompiledOntology) -> Result:
    pattern = spec["pattern"]
    if pattern is None or re.match(pattern, text):
        return Result(text)
    applied = snapshot.apply_value_patterns(spec["prop_key"], text)
    if applied is None:
        return Result(text)  # 형식이 맞지 않으면 원문 그대로. validate가 format으로 알린다
    result = Result(applied["value"])
    if applied["inferred"]:
        result.notes.append(f"'{text}'을(를) {applied['value']}(으)로 추정")
        result.issues.append(("inferred", f"{spec['label']} '{text}'을(를) {applied['value']}(으)로 추정했습니다",
                              {"from": text, "to": applied["value"]}))
    return result
