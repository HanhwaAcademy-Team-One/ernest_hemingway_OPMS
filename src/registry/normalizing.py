"""값 정규화 순수 함수(CR-005 PS4). 추출(normalize 노드)과 검색(part_search)이 같은 규칙을 쓴다.

자료형별 규칙은 nodes/normalize.py 머리말과 같다. 결과는 Result이고, 이슈는 (code, message, data) 튜플로만 남긴다
(이슈 객체로 바꾸는 make_issue는 노드에 있다). 이 모듈은 langgraph·registry.nodes·registry.context·
registry.state·registry.issues를 import하지 않는다(import 경계 테스트). 설정·스냅샷은 타입 힌트로만 참조한다
(registry.config가 이 모듈의 상수로 정밀도를 검사하므로 실행 시 import하면 순환이 된다).

큰 수(BUG-003, PS21): 저장 형이 float(Neo4j float64)라 정수부가 MAX_INTEGER_DIGITS(15)자리를 넘는 값은 정확히 담기지
않아 부품 치수로 뜻이 없다. 읽은 숫자나 단위를 바꾼 값이 그 상한을 넘으면 숫자로 읽지 않고 원문을 그대로 둔다.
그러면 validate가 기존 format("숫자가 아닙니다")으로 알린다. 새 이슈 코드는 없다.

긴 숫자 값: 정규식 역추적을 막으려고 normalize.max_value_length를 넘는 값은 숫자 정규식에 넣지 않는다. 잘라서 읽으면
단위·숫자가 잘린 다른 값이 되므로(원칙 4) 숫자로 읽지 않고 원문을 그대로 둔다. 검색은 이 길이에서 value_too_long으로 거절한다.

숫자 뒤에 남은 글자: 단위를 따로 받은 값('1/2' + 'inch', '1,000' + 'mm')에서 숫자 뒤 글자를 버리고 첫 숫자만 읽으면
분수·천 단위 쉼표·범위가 다른 값이 된다(1/2 inch가 25.4 mm). 남은 글자가 받은 단위와 같은 단위가 아니면 숫자로 읽지 않고
원문을 그대로 둔다. 단위가 값에 붙어 온 경우('1/2 inch')는 전부터 unit_unconvertible로 막혔다. 새 이슈 코드는 없다.
"""

from __future__ import annotations

import math
import re
import sys
import unicodedata
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import TYPE_CHECKING, Any

from registry.ontology.terms import normalize_term

if TYPE_CHECKING:
    from registry.config import NormalizeSettings
    from registry.ontology.compiled import CompiledOntology

# "30", "30.0", "30 mm", "L=30mm", "길이: 0.98 inch" — 앞의 이름표(= 또는 :)는 버리고 숫자와 단위만 읽는다
NUMBER_WITH_UNIT = re.compile(r"(?:[^\W\d_][\w ]*?\s*[=:]\s*)?([-+]?\d+(?:\.\d+)?)\s*([^\d\s].*?)?")

# 정수부 자릿수 상한. float가 손실 없이 담는 십진 자릿수(플랫폼 상수)라 튜닝 대상이 아니다(settings에 두지 않는다)
MAX_INTEGER_DIGITS = sys.float_info.dig
# 소수 자리 상한. float의 유효 자릿수를 넘는 소수 자리는 담기지 않는다. config가 normalize.decimal_places를 이 값으로 검사한다
MAX_DECIMAL_PLACES = sys.float_info.dig
# 반올림 문맥. 스레드별로 바뀔 수 있는 decimal.getcontext()에 기대지 않는다. 반올림 올림수로 정수부가 한 자리 늘 수
# 있어(999…9.996 → 1000…0.00) 한 자리를 더 둔다
ROUND_CONTEXT = Context(prec=MAX_INTEGER_DIGITS + MAX_DECIMAL_PLACES + 1, rounding=ROUND_HALF_UP)
TOO_LARGE_NOTE = f"정수부가 {MAX_INTEGER_DIGITS}자리를 넘어 숫자로 읽지 않았습니다"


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


def is_too_large(value: float) -> bool:
    """정수부가 MAX_INTEGER_DIGITS자리를 넘거나 유한하지 않다. 문자열이 아니라 수로 판정한다(앞 0, 지수 표기에 흔들리지 않음)."""
    return not math.isfinite(value) or abs(value) >= 10**MAX_INTEGER_DIGITS


def fits_round_context(places: int) -> bool:
    """상한 아래 값을 places 자리로 반올림해도 ROUND_CONTEXT 정밀도 안에 든다(올림수 한 자리 포함). config가 시작할 때 검사한다."""
    return MAX_INTEGER_DIGITS + 1 + places <= ROUND_CONTEXT.prec


def round_value(value: float, places: int) -> float:
    """places 자리로 반올림(ROUND_HALF_UP). is_too_large가 아닌 값만 받는다(정밀도는 ROUND_CONTEXT가 보장)."""
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-places), context=ROUND_CONTEXT))


def _too_long(text: str, limit: int) -> Result:
    result = Result(text)  # 원문 그대로. validate가 format으로 알린다
    result.notes.append(f"{limit}자를 넘어 숫자로 읽지 않았습니다")
    return result


def _too_large(text: str) -> Result:
    result = Result(text)  # 원문 그대로. validate가 format으로 알린다
    result.notes.append(TOO_LARGE_NOTE)
    return result


def _same_unit(rest: str, raw_unit: str, snapshot: CompiledOntology) -> bool:
    """숫자 뒤에 남은 글자(rest)가 따로 받은 단위(raw_unit)와 같은 단위인가. 구두점뿐인 글자('30.', '30"')는 남은 것이 없다고 본다.
    표기가 같거나('30mm' + 'mm', '30 (mm)' + 'mm') 단위 표에서 같은 배율의 단위('1 in' + 'inch')면 같다."""
    left, right = normalize_term(rest), normalize_term(raw_unit)
    if not left or left == right:
        return True
    a, b = snapshot.units.get(left), snapshot.units.get(right)
    return a is not None and b is not None and (a.canonical_unit, a.factor) == (b.canonical_unit, b.factor)


def _leftover(text: str, rest: str, raw_unit: str) -> Result:
    result = Result(text)  # 원문 그대로. validate가 format으로 알린다
    result.notes.append(f"숫자 뒤의 '{rest}'이(가) 단위 '{raw_unit}'과(와) 달라 숫자로 읽지 않았습니다")
    return result


def normalize_decimal(text: str, raw_unit: str | None, spec: dict[str, Any], snapshot: CompiledOntology,
                      cfg: NormalizeSettings) -> Result:
    """단위를 따로 받았으면(raw_unit) 값에는 숫자만, 또는 숫자와 같은 단위만 있어야 한다. 숫자 뒤에 다른 글자가 남으면
    ('1/2', '1,000', '30~35', '3 cm' + 'mm') 첫 숫자만 읽지 않고 원문을 그대로 둔다(원칙 4). validate가 format으로 알린다."""
    if len(text) > cfg.max_value_length:
        return _too_long(text, cfg.max_value_length)
    match = NUMBER_WITH_UNIT.fullmatch(text)
    if match is None:
        return Result(text)  # 숫자가 아니면 원문 그대로. validate가 format으로 알린다
    rest = match.group(2)
    if raw_unit and rest and not _same_unit(rest, raw_unit, snapshot):
        return _leftover(text, rest, raw_unit)
    number, unit = float(match.group(1)), raw_unit or rest
    if is_too_large(number):
        return _too_large(text)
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
    if is_too_large(converted):
        return _too_large(text)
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


def _mm(value: float, unit: str | None) -> str:
    return f"{value:g}{unit or ''}"


def apply_lookup(result: Result, *, prop_key: str, raw: str | None, key_value: Any, blank_by_human: bool,
                 snapshot: CompiledOntology) -> Result:
    """값 표(KAN-104)로 정규화 결과를 보탠다. 표가 없거나 key 값이 표에 없으면 result 그대로.

    - 원문에 값이 없으면(raw None) default 열의 값이 하나일 때 그 값을 관례로 채운다(note만, 이슈 없음).
      사람이 일부러 비운 값(blank_by_human)은 채우지 않는다(원칙 5).
    - 원문이 열 이름(예: '세목')이면 그 열의 값으로 고른다. 하나면 값(default 열이 아니면 inferred), 여럿이면
      값을 비우고 ambiguous(후보는 data.candidates). 숫자가 온 경우는 그대로 두고 validate가 표와 대조한다.
    """
    spec = snapshot.properties.get(prop_key)
    row = snapshot.lookup_row(prop_key, key_value)
    if spec is None or spec.lookup is None or row is None:
        return result
    label, unit, lookup = spec.label.get("ko") or prop_key, spec.canonical_unit, spec.lookup
    if raw is None:
        values = row.get(lookup.default or "") or []
        if result.value is not None or blank_by_human or len(values) != 1:
            return result
        filled = Result(values[0], unit)
        filled.notes.append(f"{label} 생략: {key_value}의 {_column(snapshot, lookup.default)} {_mm(values[0], unit)}(관례)")
        return filled
    column = snapshot.lookup_column(prop_key, raw) if isinstance(result.value, str) else None
    if column is None or column not in row:
        return result
    values = row[column]
    name = _column(snapshot, column)
    if len(values) > 1:
        out = Result(None)
        shown = ", ".join(_mm(v, unit) for v in values)
        out.issues.append(("ambiguous", f"{label} '{raw}'은(는) {key_value}의 {name} {shown} 중 하나입니다",
                           {"candidates": list(values), "column": column, "key": lookup.key, "key_value": key_value}))
        return out
    out = Result(values[0], unit)
    out.notes.append(f"'{raw}'을(를) {key_value}의 {name} {_mm(values[0], unit)}로 읽음")
    if column != lookup.default:
        out.issues.append(("inferred", f"{label} '{raw}'을(를) {key_value}의 {name} {_mm(values[0], unit)}로 추정했습니다",
                           {"from": raw, "to": values[0], "column": column}))
    return out


def apply_omitted_default(result: Result, *, prop_key: str, raw: str | None, blank_by_human: bool,
                          snapshot: CompiledOntology) -> Result:
    """생략 관례값(KAN-126, 예: 나사 방향 생략 = 오른나사). 원문에 값이 없으면(raw None) 그 개념을 관례로 채운다(note만, 이슈 없음).
    사람이 일부러 비운 값(blank_by_human)은 채우지 않는다(원칙 5). 관례값이 없는 속성은 result 그대로."""
    spec = snapshot.properties.get(prop_key)
    code = spec.omitted_default if spec else None
    if spec is None or code is None or raw is not None or result.value is not None or blank_by_human:
        return result
    filled = Result(code)
    filled.notes.append(f"{spec.label.get('ko') or prop_key} 생략: {_column(snapshot, code)}(관례)")
    return filled


def _column(snapshot: CompiledOntology, code: str | None) -> str:
    concept = snapshot.concepts.get(code or "")
    return concept.pref_label if concept else str(code)
