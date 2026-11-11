"""챗봇 답의 상세 양식 문법(KAN-130 S9). 코드가 서버 값으로 만드는 순수 함수 모음이다. 지침은 docs/changes/KAN-130-S9-form.md.

양식이 있는 스킬은 SkillResult.detail에 블록(섹션) 여러 개를 싣고, 서비스가 `headline + 빈 줄 + 블록들 + (링크가 있으면) 버튼 안내`로 답을 조립한다.
LLM은 부르지 않는다. 그래서 이 모듈의 함수는 값을 만들지 않고 이미 가져온 값(facts·표·PartView의 display·규칙 문구)을 줄로 놓기만 한다.

문법
- 섹션 = 블록 하나 = 제목 줄(`■ 제목`) + 항목 줄들. 블록 안에는 빈 줄이 없고, 블록 사이는 빈 줄 하나다.
- 항목 = 식별자 줄(품번 등) + 바로 아래 설명 줄(` · `로 이은 값들). 항목 사이에 빈 줄을 두지 않는다. 글머리 항목은 `• `.
- 줄임은 `외 N건` 줄. 상한을 넘는 블록은 fit_blocks가 뒤쪽 블록을 통째로 빼고 안내 한 줄을 붙인다.
- 모든 줄은 한 줄이다: 값에 줄바꿈·제어·숨김 문자가 있어도(사람이 쓴 글·문서에서 온 문장) one_line이 걸러 문법이 깨지지 않는다.
  줄 머리의 `■`·`•`는 값이라도 문법 기호로 읽히지 않게 지운다.
- 이모지는 쓰지 않는다. 협력사 품번 값은 싣지 않는다(원칙 16).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TypeVar

from registry import text_safety
from registry.chat.tidy import BULLET

SECTION_MARK = "■ "  # 섹션 제목 줄의 머리(웹이 이 머리로 제목 줄을 알아본다. web/src/lib/chatText.ts의 CHAT_HEADING_MARK와 같다)
SEPARATOR = " · "  # 설명 줄에서 값과 값을 잇는 말
BLOCK_BREAK = "\n\n"  # 블록 사이의 빈 줄 하나
CUT_NOTE = "… 나머지는 화면에서 확인해 주세요."  # 상한을 넘어 블록을 뺐을 때의 마지막 줄(코드 문장 상수)
ELLIPSIS = "…"
MARKERS = "■•"  # 줄 머리에서 지우는 문법 기호
T = TypeVar("T")


def one_line(text: str, max_chars: int | None = None) -> str:
    """한 줄로 만든다: 제어·숨김 문자는 공백으로, 연속 공백은 한 칸으로, 줄 머리의 문법 기호(■ •)는 지우고, max_chars자로 자른다(자르면 …).

    사람이 적은 글·문서에서 온 문장처럼 믿을 수 없는 글을 양식에 넣을 때 쓴다(원칙 16. outcome.quote와 같은 처리에 문법 기호 처리를 더했다).
    """
    cleaned = " ".join("".join(" " if text_safety.is_unsafe(ch) else ch for ch in text).split())
    cleaned = cleaned.lstrip(MARKERS + " ")
    if max_chars is not None and len(cleaned) > max_chars:
        return cleaned[:max_chars].rstrip() + ELLIPSIS
    return cleaned


def lines_of(lines: Iterable[str]) -> list[str]:
    """줄 목록을 문법에 맞게 정리한다. 여러 줄짜리 원소(item이 만든 두 줄)는 줄마다 한 줄로 만들고 빈 줄은 뺀다."""
    out: list[str] = []
    for block in lines:
        for line in block.split("\n"):
            if line.startswith(BULLET):
                text = one_line(line[len(BULLET):])
                if text:
                    out.append(f"{BULLET}{text}")
                continue
            text = one_line(line)
            if text:
                out.append(text)
    return out


def section(title: str, lines: Iterable[str]) -> str:
    """섹션(블록) 하나: `■ 제목` 줄 + 항목 줄들. 항목이 하나도 없으면 빈 문자열(그 섹션은 없는 것과 같다)."""
    body = lines_of(lines)
    heading = one_line(title)
    if not heading or not body:
        return ""
    return "\n".join([f"{SECTION_MARK}{heading}", *body])


def item(identifier: str, description: str | Sequence[str] | None = None) -> str:
    """항목 하나: 식별자 줄(품번 등) + 바로 아래 설명 줄. 설명이 목록이면 ` · `로 잇는다(빈 값은 뺀다). 설명이 없으면 식별자 줄만이다."""
    head = one_line(identifier)
    if description is None or isinstance(description, str):
        text = one_line(description or "")
    else:
        text = describe(description)
    return f"{head}\n{text}" if text else head


def describe(values: Iterable[str]) -> str:
    """설명 줄: 값들을 ` · `로 잇는다. 빈 값은 뺀다(모르는 값을 '-'로 채우지 않는다)."""
    return SEPARATOR.join(v for v in (one_line(value) for value in values) if v)


def bullets(lines: Iterable[str]) -> list[str]:
    """글머리 줄들(`• 글`). 빈 줄은 뺀다."""
    return [f"{BULLET}{text}" for text in (one_line(line) for line in lines) if text]


def more(count: int) -> str:
    """상한을 넘어 줄인 항목 수를 말하는 줄: `외 N건`. N은 코드가 센 값(전체 − 보인 수)이다."""
    return f"외 {count}건"


def more_at_least(count: int) -> str:
    """일부만 훑어 나머지 수를 다 알 수 없을 때의 줄임 줄: `외 N건 이상`(N은 지금까지 센 값)."""
    return f"{more(count)} 이상"


def shown_and_rest(items: Sequence[T], limit: int, total: int | None = None) -> tuple[list[T], int]:
    """항목 목록에서 보일 앞쪽 limit개와 줄여서 못 보인 수(`외 N건`의 N)를 낸다. total은 목록 밖까지 센 전체 수(없으면 len(items))다."""
    shown = list(items[:limit])
    return shown, max((len(items) if total is None else total) - len(shown), 0)


def count_title(title: str, count: int) -> str:
    """섹션 제목에 건수를 붙인다: `와셔 (3건)`. 건수는 서버가 센 값이다."""
    return f"{title} ({count}건)"


def labelled(label: str, value: str) -> str:
    """분류 라벨이 붙은 값: `내경 21 mm`. 단위는 값(display)에 이미 붙어 있다."""
    return f"{label} {value}"


def join_blocks(blocks: Iterable[str]) -> str:
    """블록들을 빈 줄 하나로 잇는다. 빈 블록은 뺀다."""
    return BLOCK_BREAK.join(b for b in blocks if b)


def fit_blocks(blocks: Sequence[str], max_chars: int) -> list[str]:
    """상한(max_chars, 블록 사이 빈 줄 포함)을 넘으면 뒤쪽 블록을 통째로 빼고 마지막에 CUT_NOTE 한 줄을 붙인다. 블록 중간에서 자르지 않는다.

    첫 블록은 상한을 넘어도 남긴다(아무것도 안 보이는 답은 없다. 블록 하나의 크기는 그 스킬이 항목 수 상한으로 묶는다).
    """
    kept: list[str] = []
    used = 0
    for block in (b for b in blocks if b):
        cost = len(block) + (len(BLOCK_BREAK) if kept else 0)
        if kept and used + cost > max_chars:
            return [*kept, CUT_NOTE]
        kept.append(block)
        used += cost
    return kept


def compose_form(headline: str, blocks: Sequence[str], closing: Sequence[str] = ()) -> str:
    """답 전체: 첫 줄 결론 + 빈 줄 + 블록들 + 빈 줄 + 맺는 줄(링크가 있을 때의 버튼 안내 등). 연속 줄바꿈은 셋 이상 만들지 않는다."""
    return BLOCK_BREAK.join(part for part in (headline, join_blocks(blocks), *closing) if part)


__all__ = ["BLOCK_BREAK", "CUT_NOTE", "SECTION_MARK", "SEPARATOR", "bullets", "compose_form", "count_title", "describe", "fit_blocks", "item",
           "join_blocks", "labelled", "lines_of", "more", "more_at_least", "one_line", "section", "shown_and_rest"]
