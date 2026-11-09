"""텍스트 레이어가 있는 PDF 파서(pdfplumber).

선으로 그려진 표는 셀 구조를 보존해 2열이면 kv, 다열이면 table_row로 내고, 표 안 글자는 본문에서 빼 중복하지 않는다.
나머지 글자는 줄 간격으로 문단을 묶은 뒤 텍스트 파서와 같은 규칙으로 나눈다. OCR과 이미지 표는 이번 범위가 아니다.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFException
from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException

from registry.parsing.base import BlockKind, DocLayout, ParseError, TableLayout
from registry.parsing.header import item_column
from registry.parsing.text import split_blocks, table_row_text
from registry.state import Block

PDF_READ_ERRORS = (PDFException, MalformedPDFException, PdfminerException, OSError, ValueError)


@dataclass(frozen=True)
class PageItem:
    top: float
    parts: list[tuple[BlockKind, str]]
    header: list[str] | None = None
    rows: list[list[str]] | None = None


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
        return PageItem(top, [part for part in parts if part[1]])
    if len(padded) == 1:
        text = " | ".join(cell for cell in padded[0] if cell)
        return PageItem(top, [("text", text)] if text else [])
    header = padded[0]
    data = padded[1:]
    parts = [("table_row", text) for row in data if (text := table_row_text(header, row))]
    return PageItem(top, parts, header, data)


def _paragraphs(lines: list[dict[str, Any]]) -> list[tuple[float, str]]:
    """pdfplumber 줄을 큰 수직 간격에서 끊어 (첫 줄 위치, 문단)으로 만든다."""
    out: list[tuple[float, str]] = []
    paragraph: list[dict[str, Any]] = []

    def flush() -> None:
        text = "\n".join(cleaned for line in paragraph if (cleaned := _clean(line.get("text"))))
        if text:
            out.append((float(paragraph[0]["top"]), text))
        paragraph.clear()

    for line in lines:
        if paragraph:
            previous = paragraph[-1]
            height = max(float(previous["bottom"]) - float(previous["top"]), 1.0)
            if float(line["top"]) - float(previous["bottom"]) > 0.6 * height:
                flush()
        paragraph.append(line)
    flush()
    return out


class PdfParser:
    def __init__(self, item_name_headers: Sequence[str] = ()) -> None:
        self.item_name_headers = tuple(item_name_headers)

    def parse(self, path: Path) -> list[Block]:
        return self.layout(path).blocks

    def layout(self, path: Path) -> DocLayout:
        blocks: list[Block] = []
        layouts: list[TableLayout] = []
        try:
            with pdfplumber.open(path, unicode_norm="NFC") as pdf:
                for page_no, page in enumerate(pdf.pages, start=1):
                    items: list[PageItem] = []
                    tables = page.find_tables()
                    boxes = [tuple(float(v) for v in table.bbox) for table in tables]
                    for table in tables:
                        rows = [[_clean(cell) for cell in row] for row in table.extract()]
                        rows = [row for row in rows if any(row)]
                        item = _table_item(float(table.bbox[1]), rows)
                        if item is not None and item.parts:
                            items.append(item)

                    outside = page.filter(
                        lambda obj: obj.get("object_type") != "char" or not _inside_table(obj, boxes)
                    )
                    lines = outside.extract_text_lines(return_chars=False) or []
                    items.extend(PageItem(top, split_blocks(text)) for top, text in _paragraphs(lines))

                    page_index = 0
                    for item in sorted(items, key=lambda value: value.top):
                        item_ids: list[str] = []
                        for kind, text in item.parts:
                            page_index += 1
                            block_id = f"p{page_no}-b{page_index}"
                            item_ids.append(block_id)
                            blocks.append(Block(block_id=block_id, kind=kind, text=text, page=page_no,
                                                sheet=None, cell=None))
                        if item.header is not None and item.rows is not None and item_ids:
                            column = item_column(item.header, self.item_name_headers)
                            layouts.append(TableLayout(
                                header=item.header, block_ids=item_ids,
                                first_cells=[row[0] if row else "" for row in item.rows], item_col=column,
                                item_cells=[] if column is None else [
                                    row[column] if column < len(row) else "" for row in item.rows
                                ],
                                column_mismatch=sum(len(row) != len(item.header) for row in item.rows),
                            ))
        except PDF_READ_ERRORS as exc:
            raise ParseError(f"PDF 파일을 읽지 못했습니다({type(exc).__name__})") from exc
        return DocLayout(blocks=blocks, tables=layouts, headings=[], hidden_headings=0,
                         extra_signals={"pages": max((block["page"] or 0 for block in blocks), default=0)})
