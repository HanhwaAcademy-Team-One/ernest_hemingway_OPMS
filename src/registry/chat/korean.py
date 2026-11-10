"""한국어 조사 고르기(챗봇 문장 전용). 이름·번호처럼 값이 바뀌는 말 뒤에 붙는 조사를 받침으로 정한다.

- 마지막 글자가 한글이면 받침 유무로, 숫자면 읽는 소리(영·일·삼·육·칠·팔은 받침 있음)로 정한다.
- 그 밖의 글자(영문 등)는 받침을 알 수 없어 "을(를)"처럼 둘을 함께 적는다(틀린 조사를 단정하지 않는다).
"""

from __future__ import annotations

HANGUL_FIRST, HANGUL_LAST = 0xAC00, 0xD7A3  # 완성형 한글 음절 범위
JONGSEONG_SLOTS = 28  # 받침 칸 수(받침 없음 포함). 음절 코드를 이 수로 나눈 나머지가 0이면 받침이 없다
DIGITS_WITH_BATCHIM = frozenset("013678")  # 영·일·삼·육·칠·팔로 읽는 숫자(받침으로 끝난다)
DIGITS_WITHOUT_BATCHIM = frozenset("2459")  # 이·사·오·구


def has_batchim(word: str) -> bool | None:
    """마지막 글자에 받침이 있으면 True, 없으면 False, 알 수 없으면 None."""
    if not word:
        return None
    last = word[-1]
    if HANGUL_FIRST <= ord(last) <= HANGUL_LAST:
        return (ord(last) - HANGUL_FIRST) % JONGSEONG_SLOTS != 0
    if last in DIGITS_WITH_BATCHIM:
        return True
    if last in DIGITS_WITHOUT_BATCHIM:
        return False
    return None


def particle(word: str, with_batchim: str, without_batchim: str, unknown: str | None = None) -> str:
    """word 뒤에 붙는 조사. 받침을 알 수 없으면 unknown(없으면 "받침 있음(받침 없음)" 꼴)."""
    batchim = has_batchim(word)
    if batchim is None:
        return unknown if unknown is not None else f"{with_batchim}({without_batchim})"
    return with_batchim if batchim else without_batchim


def with_copula(word: str) -> str:
    """"이름이에요"·"철수예요"처럼 word 뒤에 서술격 '이에요/예요'를 붙인 말."""
    return word + particle(word, "이에요", "예요", "(이)에요")


def with_object(word: str) -> str:
    """"화면을"·"부품 상세를"처럼 word 뒤에 목적격 '을/를'을 붙인 말."""
    return word + particle(word, "을", "를")


def with_topic(word: str) -> str:
    """"철수는"·"검토 건은"처럼 word 뒤에 주제 '은/는'을 붙인 말."""
    return word + particle(word, "은", "는")
