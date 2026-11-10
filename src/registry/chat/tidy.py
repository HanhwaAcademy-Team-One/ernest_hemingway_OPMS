"""LLM 답 문장 정리(PRD-chatbot 6절 4단계). 순수 함수 하나다.

답 문장에서 허용하는 서식은 줄바꿈과 `• ` 글머리 기호뿐이다. 프롬프트가 마크다운을 금지하지만 모델이 어길 수 있어,
코드가 한 번 정리한 뒤 값 대조(verify.py)와 길이 검사를 한다(정리해도 값은 바뀌지 않는다. 서식 기호만 걷어 낸다).
"""

from __future__ import annotations

import re

BULLET = "• "  # 글머리 기호(뒤에 공백 하나)
BOLD = re.compile(r"\*\*")
BACKTICK = re.compile(r"`")
HEADING = re.compile(r"^[ \t]*#+[ \t]*")
TABLE_RULE = re.compile(r"^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*$")  # 표 구분 줄(|---|---|)
TABLE_PIPE = re.compile(r"[ \t]*\|[ \t]*")
LEADING_MARKER = re.compile(r"^[ \t]*(?:[-*][ \t]+|•[ \t]*)(?=\S)")  # 줄 앞 '- '·'* '·'•'
BLANK_RUN = re.compile(r"\n{3,}")


def tidy_line(line: str) -> str | None:
    """한 줄의 서식 기호를 걷어 낸다. 표 구분 줄은 버린다(None)."""
    if TABLE_RULE.match(line):
        return None
    line = HEADING.sub("", BACKTICK.sub("", BOLD.sub("", line)))
    line = TABLE_PIPE.sub(" ", line) if "|" in line else line
    line = LEADING_MARKER.sub(BULLET, line)
    return line.strip()


def tidy_answer(text: str) -> str:
    """LLM 문장을 코드가 한 번 정리한다.

    - `\\r\\n`·`\\r`은 `\\n`으로, 줄 끝 공백은 지운다.
    - `**`·`` ` ``·줄 앞 `#`·표 구분 `|`(표 구분 줄 포함)는 없앤다.
    - 줄 앞 `- `·`* `는 `• `로 바꾼다. 3개 이상 연속 줄바꿈은 2개로, 앞뒤 공백은 지운다.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    tidied = (tidy_line(line) for line in lines)
    return BLANK_RUN.sub("\n\n", "\n".join(line for line in tidied if line is not None)).strip()
