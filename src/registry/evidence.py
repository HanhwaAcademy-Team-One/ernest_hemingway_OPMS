"""LLM이 낸 인용·raw_text가 원문 블록에 있는지 확인한다(PRD 부록 A.1 후처리 ②, A.4 안전장치 1).

비교는 NFKC로 정규화하고 공백을 모두 무시한 부분 문자열이다.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping

from registry.state import Block


def squash(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def in_block(blocks: Mapping[str, Block], block_id: str | None, text: str | None) -> bool:
    """text가 block_id 블록의 원문에 있는가. 블록이 없거나 인용이 비어 있으면 거짓."""
    if block_id is None or text is None or block_id not in blocks:
        return False
    needle = squash(text)
    return bool(needle) and needle in squash(blocks[block_id]["text"])
