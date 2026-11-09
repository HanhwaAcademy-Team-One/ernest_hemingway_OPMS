"""표 머리글 판정 공용 함수(CR-012 3.2.1·4.4절). csv·엑셀·텍스트(md·txt) 파서가 같은 규칙을 쓴다.

품명 칸 단어(settings.split.item_name_headers)는 온톨로지 어휘가 아니라 문서 양식의 단어다. 단어 목록은 파서가 만들어질 때
받고, 여기에는 단어를 쓰지 않는다(원칙 1). 표기 정규화는 온톨로지와 같은 normalize_term이다.

머리글 칸 판정은 '칸 전체'로 한다: 정규화한 칸 전체가 품명 단어와 같거나, 단어 뒤에 괄호 보충이 붙은 꼴('품명(규격)',
'Item Name (EN)')이다. 문장 속에 단어가 들어 있는 칸('Item Supply Co', 'Item replaced')은 머리글 칸이 아니다 — 메타 줄·데이터 칸이
머리글로 잡히면 진짜 머리글 줄이 데이터 행이 된다. 머리글 줄 후보는 표의 칸 수 이상을 가진 줄이고, 앞쪽 HEADER_SEARCH_ROWS개
줄만 본다(입력 크기에 비례해 돌지 않게 한다, 원칙 16).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from itertools import islice

from registry.ontology.terms import normalize_term
from registry.parsing.base import BlockKind

PAIR_VALUES = 2  # 값 두 개: 키-값 한 쌍(머리글 위 줄·두 열 파일), 그리고 한 칸짜리 줄('품목 견적서')과 표 줄을 가르는 최소 값 수
HEADER_SEARCH_ROWS = 50  # 머리글 줄을 찾는 앞쪽 줄(레코드·행)의 수. 머리글 위의 메타 줄은 이보다 적다
MAX_HEADER_CELL_CHARS = 100  # 이보다 긴 칸은 머리글 칸이 아니다(정규화하지 않는다)
_BRACKETS = {")": "(", "）": "（", "]": "[", "］": "［"}  # 닫는 괄호 -> 여는 괄호. 보충 설명을 감싼다


def _without_supplement(cell: str) -> str:
    """끝의 괄호 보충을 뗀 칸('품명 (규격)' -> '품명'). 괄호만 있는 칸은 그대로 둔다."""
    text = cell.strip()
    if text and text[-1] in _BRACKETS:
        start = text.rfind(_BRACKETS[text[-1]])
        if start > 0:
            return text[:start]
    return text


class ItemMatcher:
    """칸이 품명 단어에 맞는지 판정한다. 단어는 한 번만 정규화하고, 같은 칸 값은 한 번만 판정한다."""

    def __init__(self, words: Sequence[str]) -> None:
        self._keys = frozenset(key for key in map(normalize_term, words) if key)
        self._seen: dict[str, bool] = {}

    def __call__(self, cell: str) -> bool:
        if not self._keys or not cell or len(cell) > MAX_HEADER_CELL_CHARS:
            return False
        known = self._seen.get(cell)
        if known is None:
            known = self._seen[cell] = normalize_term(_without_supplement(cell)) in self._keys
        return known


def item_column(header: Sequence[str], words: Sequence[str]) -> int | None:
    """품명 단어에 맞는 왼쪽 첫 머리글 칸의 위치. 없으면 None."""
    matches = ItemMatcher(words)
    return next((index for index, cell in enumerate(header) if matches(cell)), None)


def first_item_header(rows: Iterable[Sequence[str]], words: Sequence[str], min_width: int = 0) -> int | None:
    """품명 단어에 맞는 칸이 있는 첫 줄의 순번(rows 안에서). 앞쪽 HEADER_SEARCH_ROWS개 줄만 보고, 값이 PAIR_VALUES개 미만이거나
    줄 길이(len(row))가 min_width 미만인 줄은 건너뛴다. 없으면 None이고, 부르는 쪽이 값 있는 줄로 물러난다."""
    matches = ItemMatcher(words)
    for index, row in enumerate(islice(rows, HEADER_SEARCH_ROWS)):
        if len(row) >= min_width and sum(1 for cell in row if cell) >= PAIR_VALUES and any(matches(cell) for cell in row):
            return index
    return None


def preamble_block(values: Sequence[str]) -> tuple[BlockKind, str]:
    """머리글 위 줄(메타 줄)의 블록. 값이 정확히 2개면 kv("첫 값: 둘째 값"), 아니면 text(값을 " | "로 잇는다)."""
    if len(values) == PAIR_VALUES:
        return "kv", f"{values[0]}: {values[1]}"
    return "text", " | ".join(values)
