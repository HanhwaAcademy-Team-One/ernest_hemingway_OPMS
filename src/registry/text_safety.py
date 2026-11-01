"""보이지 않는 문자·출력할 수 없는 문자 판정(CR-003 U3c에서 옮김, CR-004 D19).

표준 라이브러리만 import한다. contracts.py(계약 검증기)가 이 모듈을 import하므로 registry의 다른 모듈을 끌어오면 안 된다.
proposals/draft.py는 HIDDEN_CHARS·is_hidden을 여기서 다시 내보낸다(정의는 이 파일 한 곳이다).

금지 정의가 둘이다(통합하지 않는다. 제안 검사 동작을 바꾸지 않는 것이 먼저다, CR-004 D19)
- unsafe_chars(이 모듈): str.isprintable()이 거짓인 문자(Cc·Cf·Zl·Zp·공백 밖의 Zs·Cn·Co·Cs) + HIDDEN_CHARS.
  계약 Reviewer·Comment 검증기와 draft.escape_text(keep_printable=True)가 이 기준이다(escape_text가 '안전'으로 두는 문자와
  정확히 반대). 그래서 U+00A0·U+3000(공백 밖의 Zs)과 Python 3.12 유니코드 표에 없는 새 문자(Cn, 새 이모지 등)도 걸린다
- proposals/check.py rejected_char(제안 검사 text_rejected): 범주 Cc·Cf·Zl·Zp + HIDDEN_CHARS. Zs·Cn·Co·Cs는 거르지 않는다
"""

from __future__ import annotations

# 범주가 Cc·Cf·Zl·Zp가 아닌데 보이지 않는 문자(Default_Ignorable_Code_Point 성격, CR-003 U3c R2). 명시 목록은 여기 한 곳이다
HIDDEN_CHARS: tuple[tuple[int, int], ...] = (
    (0x034F, 0x034F),    # 결합 문자소 연결자(CGJ)
    (0x115F, 0x1160),    # 한글 초성·중성 채움 문자
    (0x17B4, 0x17B5),    # 크메르 내재 모음
    (0x180B, 0x180F),    # 몽골 자유 이형 선택자·모음 구분자
    (0x2065, 0x2065),    # 미할당(무시 가능)
    (0x2800, 0x2800),    # 점자 공백
    (0x3164, 0x3164),    # 한글 채움 문자
    (0xFE00, 0xFE0F),    # 이형 선택자
    (0xFFA0, 0xFFA0),    # 반각 한글 채움 문자
    (0xFFF0, 0xFFF8),    # 미할당(무시 가능)
    (0xE0000, 0xE0FFF),  # 태그 문자·이형 선택자 보충·미할당(무시 가능)
)


def is_hidden(ch: str) -> bool:
    """HIDDEN_CHARS에 드는 문자인가."""
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in HIDDEN_CHARS)


def is_unsafe(ch: str) -> bool:
    """출력할 수 없거나(str.isprintable 거짓) HIDDEN_CHARS에 드는 문자인가."""
    return not ch.isprintable() or is_hidden(ch)


def char_label(ch: str) -> str:
    """문자의 표기("U+202E"). 원문 문자를 메시지에 싣지 않으려고 쓴다."""
    return f"U+{ord(ch):04X}"


def unsafe_chars(text: str, *, allow: frozenset[str] = frozenset()) -> list[str]:
    """allow 밖에서 str.isprintable()이 거짓이거나 is_hidden인 문자의 표기("U+202E" 형식) 목록. 처음 나온 순, 중복 없음.

    escape_text(keep_printable=True)가 '안전'으로 두는 문자와 정확히 반대다(테스트로 고정)."""
    seen: dict[str, None] = {}
    for ch in text:
        if ch not in allow and is_unsafe(ch):
            seen.setdefault(char_label(ch), None)
    return list(seen)
