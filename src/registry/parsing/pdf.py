"""텍스트 레이어가 있는 PDF 파서(pdfplumber).

선으로 그려진 표는 셀 구조를 보존해 2열이면 kv, 다열이면 table_row로 내고, 표 안 글자는 본문에서 빼 중복하지 않는다.
나머지 글자는 줄 간격으로 문단을 묶은 뒤 텍스트 파서와 같은 규칙으로 나눈다. OCR과 이미지 표는 이번 범위가 아니다.

제목: PDF에는 마크다운 `#`이 없으므로 글씨 크기로 찾는다. 문서 본문(표 밖)에서 가장 많이 쓰인 크기를 본문 크기로 보고,
그보다 HEADING_SIZE_RATIO배 이상 큰 줄을 제목 줄로 본다. 크기가 클수록 얕은 수준(1부터)이다.
텍스트 파서와 같이, 블록 첫 줄(들)이 제목 줄이면 제목이고 그 밖의 제목 줄은 경계가 될 수 없는 숨은 제목이다(분할 규칙 2).

쪽을 넘는 표: pdfplumber는 표를 쪽마다 따로 찾는다. 앞 쪽의 마지막 표와 다음 쪽의 첫 표 사이에 제목이 없고(머리말·꼬리말·
쪽 번호 같은 제목 아닌 문단은 넘는다) 칸 수가 같으면 한 표로 잇는다. 다음 쪽 첫 행이 앞 표 머리글과 같으면 반복 머리글이라
블록을 내지 않고, 다르면서 품명 머리글 칸이 있으면 새 표다. 잇지 않으면 다음 쪽 첫 품목이 머리글로 읽혀 사라지고,
나머지 품목이 부품 목록 표가 아닌 표로 남아 후보가 되지 못한다.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFException
from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException

from registry.parsing.base import BlockKind, DocLayout, HeadingLayout, ParseError, TableLayout
from registry.parsing.header import item_column
from registry.parsing.text import split_blocks, table_row_text
from registry.state import Block

PDF_READ_ERRORS = (PDFException, MalformedPDFException, PdfminerException, OSError, ValueError)
# 본문 글씨의 이 배 이상이면 제목 줄. 처음 정한 값이다(Chrome 기본 h1 2배·h2 1.5배는 잡고, 1.17배인 h3은 잡지 않는다)
HEADING_SIZE_RATIO = 1.2
SIZE_DIGITS = 1  # 글씨 크기(pt)를 비교하는 소수 자릿수. 같은 글꼴의 미세한 차이를 같은 크기로 본다
PARAGRAPH_GAP = 0.6  # 앞 줄 높이의 이 배보다 넓은 수직 간격에서 문단을 끊는다


@dataclass(frozen=True)
class PageItem:
    top: float
    parts: list[tuple[BlockKind, str]]
    header: list[str] | None = None
    rows: list[list[str]] | None = None
    heading_level: int | None = None  # 첫 블록이 제목이면 그 수준
    heading_text: str = ""
    hidden_headings: int = 0  # 제목이 될 수 없는 자리의 제목 줄 수
    cells: list[list[str]] | None = None  # 표면 칸 수를 맞춘 모든 행(머리글 포함). 문단이면 None
    continued: bool = False  # 앞 쪽 표에서 이어진 표(앞 표의 머리글로 읽었다)


@dataclass(frozen=True)
class Line:
    text: str
    size: float  # 줄에서 가장 많은 글자의 크기


@dataclass(frozen=True)
class Paragraph:
    top: float
    lines: list[Line]


@dataclass
class _Page:
    number: int
    tables: list[PageItem]
    paragraphs: list[Paragraph]


def _clean(value: object | None) -> str:
    if value is None:
        return ""
    normalized = unicodedata.normalize("NFC", str(value))
    # Chrome 등 일부 PDF 생성기는 단어 사이 공백을 U+0001 같은 제어문자로 내보낸다.
    # 의미 없는 제어문자는 공백으로 바꾸고, 셀 안 줄바꿈을 포함한 연속 공백은 하나로 접는다.
    printable = "".join(" " if unicodedata.category(char).startswith("C") else char for char in normalized)
    return " ".join(printable.split())


def _inside_table(obj: Mapping[str, Any], boxes: Sequence[tuple[float, float, float, float]]) -> bool:
    """글자 중심이 표 영역 안인지. 표 셀 글자를 본문에서 한 번 더 내지 않게 한다."""
    try:
        cx = (float(obj["x0"]) + float(obj["x1"])) / 2
        cy = (float(obj["top"]) + float(obj["bottom"])) / 2
    except (KeyError, TypeError, ValueError):
        return False
    return any(x0 <= cx <= x1 and top <= cy <= bottom for x0, top, x1, bottom in boxes)


def _table_item(top: float, rows: list[list[str]]) -> PageItem | None:
    width = max((len(row) for row in rows), default=0)
    if width == 0:
        return None
    padded = [row + [""] * (width - len(row)) for row in rows]
    if width == 2:
        parts: list[tuple[BlockKind, str]] = []
        for key, value in padded:
            parts.append(("kv", f"{key}: {value}") if key and value else ("text", key or value))
        return PageItem(top, [part for part in parts if part[1]], cells=padded)
    if len(padded) == 1:
        text = " | ".join(cell for cell in padded[0] if cell)
        return PageItem(top, [("text", text)] if text else [], cells=padded)
    header = padded[0]
    data = padded[1:]
    parts = [("table_row", text) for row in data if (text := table_row_text(header, row))]
    return PageItem(top, parts, header, data, cells=padded)


def _continues(previous: PageItem, current: PageItem, words: Sequence[str]) -> bool:
    """current(다음 쪽 첫 표)가 previous(앞 쪽 마지막 표)에서 이어지는가. 앞 표에 머리글이 있고 칸 수가 같아야 한다.
    첫 행이 앞 표 머리글과 같으면 반복 머리글이고, 다르면서 품명 머리글 칸이 있으면 새 표의 머리글이다."""
    if previous.header is None or not current.cells:
        return False
    first = current.cells[0]
    if len(first) != len(previous.header):
        return False
    return first == previous.header or item_column(first, words) is None


def _continuation(previous: PageItem, current: PageItem) -> PageItem:
    """앞 표의 머리글로 다시 읽은 이어진 표. 반복 머리글 행은 블록을 내지 않는다."""
    assert previous.header is not None and current.cells is not None
    rows = current.cells[1:] if current.cells[0] == previous.header else current.cells
    parts: list[tuple[BlockKind, str]] = [("table_row", text) for row in rows
                                          if (text := table_row_text(previous.header, row))]
    return PageItem(current.top, parts, previous.header, rows, cells=current.cells, continued=True)


def _edge_table(items: Sequence[PageItem], *, last: bool) -> int | None:
    """쪽의 첫(last=False)·마지막(last=True) 표 위치. 그 표와 쪽 끝 사이에 제목 문단이 있으면 None이다."""
    order = range(len(items) - 1, -1, -1) if last else range(len(items))
    for index in order:
        if items[index].cells is not None:
            return index
        if items[index].heading_level is not None:
            return None
    return None


def join_continued_tables(pages: list[list[PageItem]], words: Sequence[str]) -> None:
    """쪽을 넘어 이어지는 표를 앞 표의 머리글로 다시 읽는다(제자리 수정, 쪽 순서대로라 세 쪽 이상도 잇는다)."""
    for before, after in zip(pages, pages[1:]):
        previous, current = _edge_table(before, last=True), _edge_table(after, last=False)
        if previous is not None and current is not None and _continues(before[previous], after[current], words):
            after[current] = _continuation(before[previous], after[current])


def _line(raw: Mapping[str, Any]) -> Line | None:
    text = _clean(raw.get("text"))
    sizes = Counter(round(float(c["size"]), SIZE_DIGITS) for c in raw.get("chars") or [] if str(c.get("text", "")).strip())
    if not text or not sizes:
        return None
    return Line(text, sizes.most_common(1)[0][0])


def _paragraphs(lines: list[dict[str, Any]]) -> list[Paragraph]:
    """pdfplumber 줄(return_chars=True)을 큰 수직 간격에서 끊어 문단으로 만든다."""
    out: list[Paragraph] = []
    paragraph: list[dict[str, Any]] = []

    def flush() -> None:
        kept = [line for raw in paragraph if (line := _line(raw)) is not None]
        if kept:
            out.append(Paragraph(float(paragraph[0]["top"]), kept))
        paragraph.clear()

    for line in lines:
        if paragraph:
            previous = paragraph[-1]
            height = max(float(previous["bottom"]) - float(previous["top"]), 1.0)
            if float(line["top"]) - float(previous["bottom"]) > PARAGRAPH_GAP * height:
                flush()
        paragraph.append(line)
    flush()
    return out


def heading_levels(paragraphs: Sequence[Paragraph]) -> dict[float, int]:
    """제목 줄 크기 → 수준(큰 크기가 1). 본문 크기는 글자 수가 가장 많은 크기다."""
    weights: Counter[float] = Counter()
    for paragraph in paragraphs:
        for line in paragraph.lines:
            weights[line.size] += len(line.text)
    if not weights:
        return {}
    body = weights.most_common(1)[0][0]
    sizes = sorted({size for size in weights if size >= body * HEADING_SIZE_RATIO}, reverse=True)
    return {size: level for level, size in enumerate(sizes, start=1)}


def paragraph_item(paragraph: Paragraph, levels: Mapping[float, int]) -> PageItem:
    """문단을 텍스트 파서 규칙으로 나누고, 첫 블록 첫 줄(들)이 제목 줄이면 제목으로 표시한다."""
    texts = [line.text for line in paragraph.lines]
    parts = split_blocks("\n".join(texts))
    large = [line.size in levels for line in paragraph.lines]
    lead = next((i for i, flag in enumerate(large) if not flag), len(large))
    first_lines = parts[0][1].split("\n") if parts and parts[0][0] == "text" else []
    if lead and first_lines[:lead] == texts[:lead]:
        return PageItem(paragraph.top, parts, heading_level=levels[paragraph.lines[0].size],
                        heading_text=" ".join(texts[:lead]), hidden_headings=sum(large) - lead)
    return PageItem(paragraph.top, parts, hidden_headings=sum(large))


def _center(box: Sequence[float]) -> tuple[float, float]:
    return (float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2


def filled_rows(table: Any) -> list[list[str]]:
    """표의 칸 글. extract()는 병합 범위의 첫 칸에만 글을 두고 나머지를 None으로 낸다.
    세로로 병합된 칸(위 행에서 시작한 셀이 덮는 칸)은 그 셀의 글로 채운다. 행 블록(table_row)마다 값이 빠지지 않게 하려는 것이다.
    가로 병합은 채우지 않는다. 같은 행에 글이 이미 한 번 있으므로 잃는 정보가 없고, 채우면 같은 글이 한 행에 반복된다.
    (엑셀 파서 sheet_grid는 두 방향 모두 채운다. 여기서는 반복 잡음을 피하려고 세로만 맞췄다)"""
    rows = [[_clean(cell) for cell in row] for row in table.extract()]
    owners = [(i, box, rows[i][j]) for i, row in enumerate(table.rows) for j, box in enumerate(row.cells) if box is not None]
    columns: dict[int, float] = {}
    for row in table.rows:
        for j, box in enumerate(row.cells):
            if box is not None and j not in columns:
                columns[j] = _center(box)[0]
    for i, row in enumerate(table.rows):
        cy = _center(row.bbox)[1]
        for j, box in enumerate(row.cells):
            if box is None and j in columns:
                cx = columns[j]
                rows[i][j] = next((text for start, (x0, top, x1, bottom), text in owners
                                   if start < i and x0 <= cx <= x1 and top <= cy <= bottom), "")
    return rows


def _table_items(page: Any) -> tuple[list[PageItem], list[tuple[float, float, float, float]]]:
    tables = page.find_tables()
    items: list[PageItem] = []
    for table in tables:
        rows = filled_rows(table)
        item = _table_item(float(table.bbox[1]), [row for row in rows if any(row)])
        if item is not None and item.parts:
            items.append(item)
    return items, [tuple(float(v) for v in table.bbox) for table in tables]


def _add_blocks(blocks: list[Block], page_no: int, item: PageItem) -> list[str]:
    """item의 블록을 이어 붙이고 id를 돌려준다. 번호는 쪽마다 1부터다(쪽은 차례로 처리되므로 같은 쪽 블록은 끝에 모여 있다)."""
    start = sum(1 for _ in takewhile(lambda block: block["page"] == page_no, reversed(blocks)))
    ids = [f"p{page_no}-b{start + offset}" for offset in range(1, len(item.parts) + 1)]
    blocks.extend(Block(block_id=block_id, kind=kind, text=text, page=page_no, sheet=None, cell=None)
                  for block_id, (kind, text) in zip(ids, item.parts, strict=True))
    return ids


def _read_page(number: int, page: Any) -> _Page:
    tables, boxes = _table_items(page)
    outside = page.filter(lambda obj: obj.get("object_type") != "char" or not _inside_table(obj, boxes))
    return _Page(number, tables, _paragraphs(outside.extract_text_lines(return_chars=True) or []))


class PdfParser:
    def __init__(self, item_name_headers: Sequence[str] = ()) -> None:
        self.item_name_headers = tuple(item_name_headers)

    def parse(self, path: Path) -> list[Block]:
        return self.layout(path).blocks

    def layout(self, path: Path) -> DocLayout:
        try:
            with pdfplumber.open(path, unicode_norm="NFC") as pdf:
                pages = [_read_page(number, page) for number, page in enumerate(pdf.pages, start=1)]
        except PDF_READ_ERRORS as exc:
            raise ParseError(f"PDF 파일을 읽지 못했습니다({type(exc).__name__})") from exc
        return self._assemble(pages)

    def _assemble(self, pages: list[_Page]) -> DocLayout:
        """문서 전체의 글씨 크기로 제목 수준을 정한 뒤, 쪽마다 위에서 아래로 블록 번호(p{쪽}-b{n})를 붙인다."""
        levels = heading_levels([paragraph for page in pages for paragraph in page.paragraphs])
        ordered = [sorted(page.tables + [paragraph_item(paragraph, levels) for paragraph in page.paragraphs],
                          key=lambda value: value.top) for page in pages]
        join_continued_tables(ordered, self.item_name_headers)
        blocks: list[Block] = []
        table_items: list[tuple[PageItem, list[str]]] = []
        headings: list[HeadingLayout] = []
        hidden = 0
        for page, items in zip(pages, ordered, strict=True):
            for item in items:
                ids = _add_blocks(blocks, page.number, item)
                hidden += item.hidden_headings
                if item.heading_level is not None and ids:
                    headings.append(HeadingLayout(level=item.heading_level, text=item.heading_text, block_id=ids[0]))
                if item.header is None or item.rows is None or not ids:
                    continue
                if item.continued and table_items:  # 이어진 표는 앞 표(문서 순서로 바로 앞 표)에 행을 더한다
                    before, before_ids = table_items[-1]
                    table_items[-1] = (PageItem(before.top, [], before.header, (before.rows or []) + item.rows), before_ids + ids)
                else:
                    table_items.append((item, ids))
        tables = [self._table_layout(item, ids) for item, ids in table_items]
        return DocLayout(blocks=blocks, tables=tables, headings=headings, hidden_headings=hidden,
                         extra_signals={"pages": max((block["page"] or 0 for block in blocks), default=0)})

    def _table_layout(self, item: PageItem, ids: list[str]) -> TableLayout:
        assert item.header is not None and item.rows is not None
        column = item_column(item.header, self.item_name_headers)
        return TableLayout(
            header=item.header, block_ids=ids, first_cells=[row[0] if row else "" for row in item.rows], item_col=column,
            item_cells=[] if column is None else [row[column] if column < len(row) else "" for row in item.rows],
            column_mismatch=sum(len(row) != len(item.header) for row in item.rows),
        )
