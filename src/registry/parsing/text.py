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
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from registry.parsing.base import BlockKind, DocLayout, HeadingLayout, ParseError, TableLayout
from registry.parsing.header import item_column
from registry.state import Block

ENCODINGS = ("utf-8-sig", "cp949")  # 국내 협력사 문서는 cp949인 경우가 있다
MAX_KEY_LENGTH = 40  # 콜론이 든 긴 문장을 kv로 보지 않게 하는 키 길이 상한
# 키(1~MAX_KEY_LENGTH자)는 공백이 아닌 글자로 끝나고(한 글자 키는 예외) 키 뒤 공백은 소유 수량자로 한 번에 먹는다. 키와 공백,
# 공백과 공백이 같은 글자를 나눠 가질 수 없어 역추적이 줄 길이의 제곱이 되지 않는다(원칙 16). 맞는 줄과 key 그룹은 예전 꼴
# ^(?P<key>[^:=|]{1,40}?)\s*(?::\s+|\s+=\s+)(?P<value>\S.*)$ 와 같다.
KV_LINE = re.compile(rf"^(?P<key>[^:=|](?:[^:=|]{{0,{MAX_KEY_LENGTH - 2}}}[^:=|\s])?)"
                     r"(?:\s*+:|\s++=)\s++(?P<value>\S.*)$")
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
    """행의 칸마다 "머리글=값"(빈 값은 뺀다). 머리글이 없거나 빈 칸이면 "열N". 행의 칸만 돌고 머리글은 인덱스로 찾는다
    (머리글이 수십만 칸이어도 행마다 머리글 전체를 돌지 않는다, 원칙 16)."""
    return " | ".join(f"{(header[i] if i < len(header) else '') or f'열{i + 1}'}={v}" for i, v in enumerate(cells) if v)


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
    def __init__(self, item_name_headers: Sequence[str] = ()) -> None:
        """item_name_headers: layout이 표의 품명 칸을 찾는 단어(settings.split.item_name_headers). parse는 쓰지 않는다."""
        self.item_name_headers = tuple(item_name_headers)

    def parse(self, path: Path) -> list[Block]:
        return [Block(block_id=f"b{i}", kind=kind, text=text, page=None, sheet=None, cell=None)
                for i, (kind, text) in enumerate(split_blocks(read_text(path)), start=1)]

    def layout(self, path: Path) -> DocLayout:
        return split_layout(read_text(path), self.item_name_headers)


# ---------------------------------------------------------------- 원문 보기(CR-006 H18, A-25 전용. 파이프라인은 부르지 않는다)
# 위의 ENCODINGS·read_text·split_blocks·TextParser는 바꾸지 않는다. 아래는 같은 규칙으로 줄 범위를 함께 내는 별도 함수다.
# 둘이 어긋나면 A-25가 줄 범위를 비운다(투영 비교). 고칠 것은 split_spans이고 split_blocks가 아니다.

TextSpan = tuple[BlockKind, str, int, int]  # (kind, text, line_start, line_end). 줄은 1부터, 포함


def decode_text(data: bytes) -> tuple[str, str]:
    """(텍스트, 쓴 인코딩). read_text와 같은 ENCODINGS 순서로 처음 성공한 것. 모두 실패하면 ParseError.
    A-25 전용이다(read_text는 이것을 부르지 않는다)."""
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ParseError(f"텍스트 인코딩을 읽지 못했습니다({', '.join(ENCODINGS)}가 아님)")


def normalized_lines(text: str) -> list[str]:
    """CRLF·CR을 LF로 맞춘 뒤 나눈 줄(split_blocks와 같은 정규화). 목록의 0번이 1번 줄이다."""
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _paragraphs(normalized: str) -> list[tuple[str, int]]:
    """split_blocks와 같은 PARAGRAPH_BREAK로 나눈 (문단, 문단 첫 줄 번호)."""
    out: list[tuple[str, int]] = []
    start, line = 0, 1
    for match in PARAGRAPH_BREAK.finditer(normalized):
        out.append((normalized[start:match.start()], line))
        line += normalized.count("\n", start, match.end())  # 앞 문단부터 이어 센다(처음부터 세면 문단 수의 제곱)
        start = match.end()
    out.append((normalized[start:], line))
    return out


def split_spans(text: str) -> list[TextSpan]:
    """split_blocks와 같은 규칙으로 (kind, text, line_start, line_end)를 낸다. 빈 줄([ \t]만 있는 줄)이 문단 경계이고,
    문단 안의 다른 공백 줄(전각 공백·폼 피드 등)은 건너뛰기만 한다. kv·table_row는 그 줄, text 블록은 버퍼 첫 줄~끝 줄
    (사이에 건너뛴 공백 줄 포함). 표 머리글·구분선 줄은 블록을 내지 않는다."""
    out: list[TextSpan] = []
    for paragraph, first_line in _paragraphs(text.replace("\r\n", "\n").replace("\r", "\n")):
        buffer: list[tuple[str, int]] = []
        header: list[str] | None = None

        def flush() -> None:
            if buffer:
                out.append(("text", "\n".join(line for line, _ in buffer), buffer[0][1], buffer[-1][1]))
                buffer.clear()

        for offset, raw in enumerate(paragraph.split("\n")):
            line, number = raw.strip(), first_line + offset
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
                    out.append(("table_row", row, number, number))
                continue
            header = None
            if KV_LINE.match(line):
                flush()
                out.append(("kv", line, number, number))
            else:
                buffer.append((line, number))
        flush()
    return out


# ---------------------------------------------------------------- 문서 구조(CR-012 4.4절, 분할 계획 전용. 파이프라인은 부르지 않는다)
# 위의 split_blocks·split_spans는 바꾸지 않는다. split_layout은 같은 규칙으로 블록과 함께 표·제목 구조를 낸다.
# 둘이 어긋나면 투영 테스트가 잡는다([(b.kind, b.text) for b in layout.blocks] == split_blocks(text)). 고칠 것은 split_layout이다.

HEADING_LINE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>\S.*)$")  # 양쪽 공백을 뗀 줄. #의 개수가 수준이다


@dataclass
class _Table:
    """읽는 중인 마크다운 표. 데이터 행 블록이 하나도 없으면 layout에 담지 않는다."""

    header: list[str]
    item_col: int | None
    block_ids: list[str] = field(default_factory=list)
    first_cells: list[str] = field(default_factory=list)
    item_cells: list[str] = field(default_factory=list)
    column_mismatch: int = 0

    def add(self, block_id: str, cells: list[str]) -> None:
        self.block_ids.append(block_id)
        self.first_cells.append(cells[0])
        if self.item_col is not None:
            self.item_cells.append(cells[self.item_col] if self.item_col < len(cells) else "")
        self.column_mismatch += len(cells) != len(self.header)

    def layout(self) -> TableLayout:
        return TableLayout(header=self.header, block_ids=self.block_ids, first_cells=self.first_cells, item_col=self.item_col,
                           item_cells=self.item_cells, column_mismatch=self.column_mismatch)


class _LayoutReader:
    """split_blocks의 한 번 훑기를 그대로 따라가며 블록 id(b1, b2 …)와 구조를 모은다."""

    def __init__(self, words: Sequence[str]) -> None:
        self.words = words
        self.blocks: list[Block] = []
        self.tables: list[TableLayout] = []
        self.headings: list[HeadingLayout] = []
        self.hidden_headings = 0
        self.table: _Table | None = None

    def add(self, kind: BlockKind, text: str) -> str:
        block_id = f"b{len(self.blocks) + 1}"
        self.blocks.append(Block(block_id=block_id, kind=kind, text=text, page=None, sheet=None, cell=None))
        return block_id

    def add_text(self, lines: list[str]) -> None:
        """text 블록. 첫 줄이 제목 줄이면 제목, 그 밖의 제목 줄은 경계가 될 수 없는 숨은 제목이다."""
        block_id = self.add("text", "\n".join(lines))
        for index, line in enumerate(lines):
            match = HEADING_LINE.match(line)
            if match is None:
                continue
            if index == 0:
                self.headings.append(HeadingLayout(level=len(match["hashes"]), text=match["title"].strip(), block_id=block_id))
            else:
                self.hidden_headings += 1

    def add_kv(self, line: str) -> None:
        self.add("kv", line)
        self.hidden_headings += HEADING_LINE.match(line) is not None  # kv로 읽힌 제목('## 육각너트: M10')

    def start_table(self, header: list[str]) -> None:
        self.table = _Table(header=header, item_col=item_column(header, self.words))

    def add_row(self, cells: list[str], row: str) -> None:
        if self.table is not None:
            self.table.add(self.add("table_row", row), cells)

    def end_table(self) -> None:
        if self.table is not None and self.table.block_ids:
            self.tables.append(self.table.layout())
        self.table = None


def split_layout(text: str, item_name_headers: Sequence[str] = ()) -> DocLayout:
    """split_blocks와 같은 규칙으로 블록(b1, b2 …)과 표·제목 구조를 낸다. 표는 첫 `|` 줄이 머리글이고 비표 줄이 오거나 문단이
    끝나면 닫힌다. 품명 칸은 item_name_headers에 맞는 왼쪽 첫 머리글 칸이다."""
    reader = _LayoutReader(tuple(item_name_headers))
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for paragraph in PARAGRAPH_BREAK.split(normalized):
        buffer: list[str] = []

        def flush() -> None:
            if buffer:
                reader.add_text(buffer)
                buffer.clear()

        for raw in paragraph.split("\n"):
            line = raw.strip()
            if not line:
                continue
            if line.startswith("|"):
                flush()
                if TABLE_SEPARATOR.match(line):
                    continue
                cells = table_cells(line)
                if reader.table is None:
                    reader.start_table(cells)
                    continue
                row = table_row_text(reader.table.header, cells)
                if row:
                    reader.add_row(cells, row)
                continue
            reader.end_table()  # 표가 끝났다
            if KV_LINE.match(line):
                flush()
                reader.add_kv(line)
            else:
                buffer.append(line)
        flush()
        reader.end_table()
    return DocLayout(blocks=reader.blocks, tables=reader.tables, headings=reader.headings,
                     hidden_headings=reader.hidden_headings)
