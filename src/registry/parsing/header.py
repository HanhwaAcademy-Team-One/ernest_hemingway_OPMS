"""표 머리글 판정 공용 함수(CR-012 3.2.1·4.4절). csv·엑셀·텍스트(md·txt) 파서가 같은 규칙을 쓴다.

품명 칸 단어(settings.split.item_name_headers)는 온톨로지 어휘가 아니라 문서 양식의 단어다. 단어 목록은 파서가 만들어질 때
받고, 여기에는 단어를 쓰지 않는다(원칙 1). 표기 일치는 온톨로지와 같은 term_in_text다.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from registry.ontology.terms import term_in_text
from registry.parsing.base import BlockKind

KV_PAIR = 2  # 머리글 위 줄이 키-값으로 읽히는 값의 개수
MIN_HEADER_VALUES = 2  # 머리글 줄에 있어야 하는 값의 수(한 칸짜리 제목 줄 '품목 견적서'는 머리글이 아니다)


def item_column(header: Sequence[str], words: Sequence[str]) -> int | None:
    """품명 단어에 맞는 왼쪽 첫 머리글 칸의 위치. 없으면 None."""
    if not words:
        return None
    for index, cell in enumerate(header):
        if cell and any(term_in_text(word, cell) for word in words):
            return index
    return None


def first_item_header(rows: Iterable[Sequence[str]], words: Sequence[str]) -> int | None:
    """품명 단어가 든 칸이 있는 첫 줄의 순번(rows 안에서). 값이 하나뿐인 줄은 건너뛴다. 없으면 None이고, 부르는 쪽이
    '값 있는 첫 줄'(csv는 표의 칸 수인 첫 줄)로 물러난다."""
    for index, row in enumerate(rows):
        if sum(1 for cell in row if cell) >= MIN_HEADER_VALUES and item_column(row, words) is not None:
            return index
    return None


def preamble_block(values: Sequence[str]) -> tuple[BlockKind, str]:
    """머리글 위 줄(메타 줄)의 블록. 값이 정확히 2개면 kv("첫 값: 둘째 값"), 아니면 text(값을 " | "로 잇는다)."""
    if len(values) == KV_PAIR:
        return "kv", f"{values[0]}: {values[1]}"
    return "text", " | ".join(values)
