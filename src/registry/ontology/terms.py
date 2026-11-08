"""표기 정규화와 표기 일치(PRD 7절 '표기 일치', 10.3절). 컴파일러와 런타임이 같은 함수를 쓴다."""

from __future__ import annotations

import unicodedata

MIN_TERM_LENGTH = 2  # property_seen이 무시하는 짧은 표기의 기준(PRD 10.5절 '정규화 후 2자 미만'). settings 검사도 같은 값을 쓴다

# U+2212(마이너스 기호)는 Pd가 아니고 NFKC 뒤에도 남지만 품번에서는 하이픈으로 쓰인다
_PART_NO_DROP = frozenset(" \t\r\n-./\u2212")


def _dropped(ch: str) -> bool:
    """공백·하이픈·구두점은 표기 비교에서 뺀다."""
    return ch.isspace() or unicodedata.category(ch).startswith(("P", "Z"))


def normalize_term(text: str) -> str:
    """NFKC, 소문자, 공백·하이픈·구두점 제거. "BOLT, HEX" -> "bolthex", "Stainless 304" -> "stainless304"."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).lower() if not _dropped(ch))


def _part_no_dropped(ch: str) -> bool:
    """공백·하이픈(유니코드 대시 Pd 포함)·점·슬래시."""
    return ch in _PART_NO_DROP or ch.isspace() or unicodedata.category(ch) == "Pd"


def normalize_part_no(text: str) -> str:
    """협력사 품번 비교 키. NFKC, 대문자, 공백·하이픈·점·슬래시 제거. "hb 0830" == "HB–0830" == "HB-0830"."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).upper() if not _part_no_dropped(ch))


def supplier_part_no_or_none(text: str | None) -> str | None:
    """비교 키가 비지 않는 협력사 품번이면 그 표기, 아니면 None.

    '-'·'/'처럼 구분 기호뿐인 칸은 '협력사 품번 없음'이다(원칙 4). 빈 키를 실제 키로 쓰면 무관한 품목끼리 묶인다.
    """
    return text if text and normalize_part_no(text) else None


def _char_kind(ch: str) -> str:
    if ch.isdigit():
        return "digit"
    if "가" <= ch <= "힣" or "ㄱ" <= ch <= "ㆎ":
        return "hangul"
    if ch.isalpha():
        return "letter"
    return "other"


def _is_boundary(text: str, left: int, right: int) -> bool:
    """text[left]와 text[right] 사이가 토큰 경계인가. 끝, 공백·구두점, 문자 종류가 바뀌는 곳."""
    if left < 0 or right >= len(text):
        return True
    a, b = text[left], text[right]
    return _dropped(a) or _dropped(b) or _char_kind(a) != _char_kind(b)


def term_in_text(term: str, text: str) -> bool:
    """정규화한 표기가 정규화한 원문에 있고, 일치 구간의 시작·끝이 원문의 토큰 경계인가.

    "BOLT HEX"는 "BOLT, HEX M8"에 맞고 "ANCHORBOLTHEXAGON"에는 맞지 않는다.
    """
    needle = normalize_term(term)
    if not needle:
        return False
    source = unicodedata.normalize("NFKC", text)
    chars: list[str] = []
    origin: list[int] = []  # 정규화 문자 -> source 위치
    for i, ch in enumerate(source):
        if _dropped(ch):
            continue
        for low in ch.lower():
            chars.append(low)
            origin.append(i)
    haystack = "".join(chars)
    start = haystack.find(needle)
    while start != -1:
        first, last = origin[start], origin[start + len(needle) - 1]
        if _is_boundary(source, first - 1, first) and _is_boundary(source, last, last + 1):
            return True
        start = haystack.find(needle, start + 1)
    return False
