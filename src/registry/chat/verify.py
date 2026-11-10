"""답 문장의 값 대조(PRD-chatbot 6절 4단계). LLM이 쓴 문장에 facts·tables에 없는 숫자·품번이 섞였는지 잡는 순수 함수.

규칙
- 답에서 숫자가 한 글자라도 든 토큰(품번 B-10234·P-00000000001, ULID, 정수·소수, 날짜)을 뽑는다.
  토큰은 영숫자 덩어리를 - . / : _ 로 이은 것이다. 한국어 조사·단위(에서·건)는 토큰에 들지 않는다(B-10234에서 → B-10234).
- 전각 숫자는 NFKC로 반각으로, 천 단위 쉼표(1,234)는 지우고, '2026년 11월 10일'은 2026-11-10으로 바꾸고, 대소문자는 접어 비교한다(돌려주는 위반 토큰은 답의 모양 그대로). 줄 머리의 목록 번호(1. 2))는 값이 아니라 뺀다.
- 토큰이 allowed(facts·tables의 값과 라벨, 질문)의 어느 문자열에든 부분 문자열로 들어 있으면 통과다.
  단, 다른 값의 한 조각은 통과시키지 않는다. 앞이 영숫자('SUS304'의 304, 'M8x30'의 30)나 '숫자.'면 안 되고, 숫자로 끝나는 토큰은
  뒤가 숫자나 '.숫자'면 안 된다("5"는 "3.5"의 조각, "12"는 "1234"의 조각이라 통과하지 못한다).
  막는 쪽이 안전하다: 막히면 코드 문장이 대신 나가 값은 그대로 전달된다.
- 숫자만인 토큰은 값이 같으면(3.50 = 3.5, 30.0 = 30) 통과다. 숫자 뒤에 단위 글자가 붙은 토큰(30mm)은 통째로 없으면 숫자 부분을 본다.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-./:_][A-Za-z0-9]+)*")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
LIST_MARKER = re.compile(r"^[ \t]*\d+[.)][ \t]+", re.M)
KOREAN_DATE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
NUMBER_WITH_UNIT = re.compile(r"(\d+(?:\.\d+)?)[A-Za-z%]+")


def clean(text: str) -> str:
    """NFKC(전각 → 반각) → 천 단위 쉼표 제거 → '2026년 11월 10일'을 2026-11-10으로. 대소문자는 그대로다(위반 토큰을 원래 모양으로 돌려주려고)."""
    text = THOUSANDS.sub("", ascii_digits(unicodedata.normalize("NFKC", text)))
    return KOREAN_DATE.sub(lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}", text)


def ascii_digits(text: str) -> str:
    """다른 문자 체계의 십진 숫자(아랍-인도 숫자 등)도 0-9로 바꾼다(NFKC가 못 바꾸는 숫자로 대조를 피하지 못하게)."""
    return "".join(str(d) if (d := unicodedata.decimal(ch, None)) is not None else ch for ch in text)


def answer_tokens(answer: str) -> list[str]:
    """답에서 숫자가 든 토큰을 나온 순서로, 중복 없이 뽑는다(전각·쉼표만 정리한 형태)."""
    text = LIST_MARKER.sub("", clean(answer))
    seen: dict[str, None] = {}
    for token in TOKEN.findall(text):
        if any(ch.isdigit() for ch in token):
            seen.setdefault(token)
    return list(seen)


def _boundary_pattern(token: str) -> re.Pattern[str]:
    """token이 다른 값의 한 조각이 아닌 자리에서만 맞는 정규식(token은 소문자).
    앞은 영숫자나 '숫자.'가 아니어야 하고, 숫자로 끝나는 token은 뒤가 숫자나 '.숫자'가 아니어야 한다."""
    after = r"(?![0-9])(?![.,][0-9])" if token[-1].isdigit() else ""
    return re.compile(r"(?<![0-9a-z])(?<![0-9][.,])" + re.escape(token) + after)


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _numbers_in(texts: list[str]) -> set[Decimal]:
    """allowed에서 숫자만인 토큰의 값(날짜·품번 속의 숫자 조각은 세지 않는다)."""
    tokens = (t for text in texts for t in TOKEN.findall(text) if NUMBER.fullmatch(t))
    return {d for t in tokens if (d := _decimal(t)) is not None}


def _found(token: str, texts: list[str], numbers: set[Decimal]) -> bool:
    """token(소문자)이 texts(소문자) 중 하나에 한 조각이 아닌 형태로 들어 있는가."""
    pattern = _boundary_pattern(token)
    if any(pattern.search(text) for text in texts):
        return True
    if NUMBER.fullmatch(token):
        value = _decimal(token)
        return value is not None and value in numbers
    unit = NUMBER_WITH_UNIT.fullmatch(token)
    return unit is not None and _found(unit.group(1), texts, numbers)


def verify_answer(answer: str, allowed: Iterable[str]) -> list[str]:
    """allowed에 없는 숫자 포함 토큰(위반)을 나온 순서로 돌려준다. 빈 목록이면 통과."""
    texts = [clean(item).casefold() for item in allowed]
    numbers = _numbers_in(texts)
    return [token for token in answer_tokens(answer) if not _found(token.casefold(), texts, numbers)]
