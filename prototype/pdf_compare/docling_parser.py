"""Docling으로 PDF를 읽어 PdfParser(pdfplumber)와 같은 DocLayout을 낸다.

공정한 비교를 위해 블록으로 바꾸는 규칙은 registry.parsing.pdf의 함수를 그대로 쓴다.
- 표: Docling 셀 격자를 행 목록으로 바꾼 뒤 _table_item(2열 kv, 다열 table_row)
- 글: Docling 항목(문단·제목·목록)마다 split_blocks
- 블록 번호: p{page}-b{n}, Docling이 판단한 읽는 순서
병합 셀은 pdfplumber처럼 첫 칸에만 글을 두고 나머지는 빈칸으로 둔다.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DocItem, DocItemLabel, TableItem

from registry.parsing.base import DocLayout, HeadingLayout, ParseError, TableLayout
from registry.parsing.header import item_column
from registry.parsing.pdf import PageItem, _clean, _table_item
from registry.parsing.text import split_blocks
from registry.state import Block


def build_converter(ocr_lang: Sequence[str] | None = None) -> DocumentConverter:
    """ocr_lang이 없으면 Docling 기본값(OcrAuto: RapidOCR torch, 중국어·영어 모델). 있으면 RapidOCR torch 백엔드에 그 언어를 준다."""
    options = PdfPipelineOptions()
    if ocr_lang:
        options.ocr_options = RapidOcrOptions(lang=list(ocr_lang), backend="torch")  # onnxruntime은 설치돼 있지 않다
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def _grid(table: TableItem) -> list[list[str]]:
    data = table.data
    rows = [[""] * data.num_cols for _ in range(data.num_rows)]
    for cell in data.table_cells:
        rows[cell.start_row_offset_idx][cell.start_col_offset_idx] = _clean(cell.text)
    return [row for row in rows if any(row)]


def _page(item: Any) -> int:
    prov = getattr(item, "prov", None) or []
    return int(prov[0].page_no) if prov else 0


def _heading_level(item: Any) -> int | None:
    if item.label == DocItemLabel.TITLE:
        return 1
    if item.label == DocItemLabel.SECTION_HEADER:
        return int(getattr(item, "level", 1)) + 1
    return None


class DoclingParser:
    def __init__(self, converter: DocumentConverter, item_name_headers: Sequence[str] = (), *,
                 headings: bool = False) -> None:
        """headings=True면 Docling이 알아본 제목(title=1단계, section_header=level+1)을 DocLayout.headings로 넘긴다.
        PdfParser(pdfplumber)는 제목을 알아보지 못해 늘 빈 목록이므로, False가 같은 조건의 비교다."""
        self.converter = converter
        self.item_name_headers = tuple(item_name_headers)
        self.headings = headings

    def parse(self, path: Path) -> list[Block]:
        return self.layout(path).blocks

    def layout(self, path: Path) -> DocLayout:
        result = self.converter.convert(str(path), raises_on_error=False)
        if result.document is None:
            raise ParseError(f"Docling이 PDF를 읽지 못했습니다({result.status})")
        doc = result.document
        blocks: list[Block] = []
        layouts: list[TableLayout] = []
        headings: list[HeadingLayout] = []
        counters: dict[int, int] = {}
        for item, _level in doc.iterate_items():
            if not isinstance(item, DocItem):
                continue
            page = _page(item)
            if isinstance(item, TableItem):
                entry = _table_item(0.0, _grid(item))
            else:
                raw = getattr(item, "text", "") or ""
                text = "\n".join(cleaned for line in raw.splitlines() if (cleaned := _clean(line)))
                entry = PageItem(0.0, split_blocks(text)) if text else None
            if entry is None or not entry.parts:
                continue
            ids: list[str] = []
            for kind, text in entry.parts:
                counters[page] = counters.get(page, 0) + 1
                block_id = f"p{page}-b{counters[page]}"
                ids.append(block_id)
                blocks.append(Block(block_id=block_id, kind=kind, text=text, page=page, sheet=None, cell=None))
            level = _heading_level(item)
            if self.headings and level is not None:
                headings.append(HeadingLayout(level=level, text=entry.parts[0][1].splitlines()[0], block_id=ids[0]))
            if entry.header is not None and entry.rows is not None:
                column = item_column(entry.header, self.item_name_headers)
                layouts.append(TableLayout(
                    header=entry.header, block_ids=ids,
                    first_cells=[row[0] if row else "" for row in entry.rows], item_col=column,
                    item_cells=[] if column is None else [row[column] if column < len(row) else "" for row in entry.rows],
                    column_mismatch=sum(len(row) != len(entry.header) for row in entry.rows),
                ))
        return DocLayout(blocks=blocks, tables=layouts, headings=headings, hidden_headings=0,
                         extra_signals={"pages": max((b["page"] or 0 for b in blocks), default=0)})
