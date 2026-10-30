"""텍스트 파서(.md·.txt).

- 빈 줄로 문단을 나눈다. 문단 안에서
  - "키: 값"·"키 = 값" 줄은 그 줄 그대로 kind=kv
  - 마크다운 표는 첫 행을 머리글로 쓰고 구분선(|---|)과 함께 블록으로 내지 않는다.
    데이터 행마다 kind=table_row, text는 "머리글1=값1 | 머리글2=값2"(빈 칸은 뺀다)
  - 나머지 연속된 줄은 하나의 kind=text 블록(줄바꿈으로 잇는다. 마크다운 제목 줄도 그대로)
- block_id는 문서 순서대로 b1, b2 …. 같은 파일이면 같은 id가 나온다
gold(data/gold/*.json의 parse.must_contain)가 이 분할을 기대값으로 고정한다.
"""

from __future__ import annotations

import re
from itertools import zip_longest
from pathlib import Path

from registry.parsing.base import BlockKind, ParseError
from registry.state import Block

ENCODINGS = ("utf-8-sig", "cp949")  # 국내 협력사 문서는 cp949인 경우가 있다
MAX_KEY_LENGTH = 40  # 콜론이 든 긴 문장을 kv로 보지 않게 하는 키 길이 상한
KV_LINE = re.compile(rf"^(?P<key>[^:=|]{{1,{MAX_KEY_LENGTH}}}?)\s*(?::\s+|\s+=\s+)(?P<value>\S.*)$")
TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(f"텍스트 인코딩을 읽지 못했습니다({', '.join(ENCODINGS)}가 아님)")


def table_cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") else inner
    return [cell.strip() for cell in inner.split("|")]


def table_row_text(header: list[str], cells: list[str]) -> str:
    pairs = [(h or f"열{i + 1}", v) for i, (h, v) in enumerate(zip_longest(header, cells, fillvalue=""))]
    return " | ".join(f"{h}={v}" for h, v in pairs if v)


def split_blocks(text: str) -> list[tuple[BlockKind, str]]:
    """(kind, text) 목록."""
    out: list[tuple[BlockKind, str]] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for paragraph in PARAGRAPH_BREAK.split(normalized):
        buffer: list[str] = []
        header: list[str] | None = None

        def flush() -> None:
            if buffer:
                out.append(("text", "\n".join(buffer)))
                buffer.clear()

        for raw in paragraph.split("\n"):
            line = raw.strip()
            if not line:
                continue
            if line.startswith("|"):
                flush()
                if TABLE_SEPARATOR.match(line):
                    continue
                if header is None:
                    header = table_cells(line)
                    continue
                row = table_row_text(header, table_cells(line))
                if row:
                    out.append(("table_row", row))
                continue
            header = None  # 표가 끝났다
            if KV_LINE.match(line):
                flush()
                out.append(("kv", line))
            else:
                buffer.append(line)
        flush()
    return out


class TextParser:
    def parse(self, path: Path) -> list[Block]:
        return [Block(block_id=f"b{i}", kind=kind, text=text, page=None, sheet=None, cell=None)
                for i, (kind, text) in enumerate(split_blocks(read_text(path)), start=1)]
