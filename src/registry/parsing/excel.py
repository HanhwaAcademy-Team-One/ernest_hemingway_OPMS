"""엑셀 파서(.xlsx, openpyxl).

- 시트마다 값이 있는 열이 두 개뿐이면 키-값 표로 보고 행마다 kind=kv, text "키: 값"(머리글 행도 한 행으로 낸다)
- 그 밖에는 머리글을 찾는다: 품명 단어(settings.split.item_name_headers)에 맞는 칸(칸 전체 일치, header.py)이 있고 값 있는 칸 수가
  표의 칸 수 W(값이 2개 이상인 행의 값 있는 칸 수 최빈값) 이상인 첫 행(앞쪽 HEADER_SEARCH_ROWS개만 본다), 없으면 값이 있는 첫 행(CR-012).
  머리글 아래 행마다 kind=table_row, text "머리글=값 | …"(빈 칸은 뺀다). 머리글 위 행(메타 줄)은 값이 정확히 2개면 kv, 아니면 text
- block_id는 "시트명!A3"처럼 표의 첫 열에 있는 그 행의 셀. sheet·cell을 채운다. 병합 셀은 왼쪽 위 값으로 채운다
- 상한: ZIP 항목 수(settings.upload.max_zip_entries, 여는 앞의 EOCD 선검사 parsing/zipdir.py, CR-006), 압축 해제 크기 합
  (settings.upload.max_bytes를 함께 쓴다), 시트 수, 시트당 값이 있는 행 수, 파일 전체 병합 칸 수(max_merged_cells, KAN-79)
- 격자를 만들지 않는다(원칙 16): 셀은 파일에 있는 것만 보고(최대 행 × 최대 열의 빈 셀을 만들지 않는다), openpyxl이 열면서
  병합 범위의 모든 칸을 만들기 때문에 병합 범위가 덮는 행 수(시트당 행 상한)와 칸 수 합계(파일 상한)는 열기 전에 시트 XML에서
  읽어 막는다
openpyxl은 defusedxml이 설치돼 있으면 XML 공격(엔티티 확장 등) 방어에 자동으로 쓴다. 파서를 만들 때 이를 확인한다.
"""

from __future__ import annotations

import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date, datetime, time
from pathlib import Path
from typing import IO, Any

import openpyxl
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.xml.functions import iterparse

from registry.config import UploadSettings
from registry.parsing.base import BlockKind, DocLayout, ParseError, TableLayout
from registry.parsing.header import HEADER_SEARCH_ROWS, PAIR_VALUES, first_item_header, item_column, preamble_block
from registry.parsing.zipdir import (
    ZipDirectoryInvalid, ZipEntriesExceeded, check_entries, check_member_count, check_start_dir, zip_directory,
)
from registry.state import Block

Grid = dict[tuple[int, int], str]  # (행, 열) -> 셀 텍스트(빈 칸 없음)
NOT_ZIP = "확장자는 xlsx인데 엑셀(ZIP) 파일이 아닙니다"
# zipfile.ZipFile(path)를 열 때 손상된 압축이 내는 예외(후속 R3). ParseError(NOT_ZIP)로 바꾼다. except Exception은 쓰지 않는다
ZIP_OPEN_ERRORS = (zipfile.BadZipFile, ValueError, OSError, NotImplementedError, EOFError)
ZIP_READ_ERRORS = (*ZIP_OPEN_ERRORS, zlib.error)  # 항목을 풀며 읽을 때(손상된 deflate는 zlib.error)
# XML이 아닌 항목(그림 등)이나 defusedxml이 거부한 항목. 시트라면 openpyxl이 열 때 같은 이유로 실패한다
XML_SCAN_ERRORS = (SyntaxError, ValueError)
MERGE_CELL = "mergeCell"  # 시트 XML의 병합 범위 요소(이름공간 접두어와 상관없이 본다)
BAD_MERGE = "엑셀 파일을 읽지 못했습니다(병합 범위가 틀렸습니다)"


def require_defusedxml() -> None:
    import openpyxl.xml

    if not openpyxl.xml.DEFUSEDXML:
        raise RuntimeError("defusedxml이 설치돼 있지 않아 엑셀 XML 공격을 막을 수 없습니다(uv sync로 설치)")


def cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    return str(value).strip()


def sheet_grid(ws: Worksheet) -> Grid:
    grid: Grid = {}
    # iter_rows()는 최대 행 × 최대 열의 빈 셀을 모두 만든다. 파일에 있는 셀(_cells, openpyxl 3.1.5 고정)만 본다
    for cell in ws._cells.values():
        text = cell_text(cell.value)
        if text:
            grid[(cell.row, cell.column)] = text
    for merged in ws.merged_cells.ranges:
        text = cell_text(ws.cell(merged.min_row, merged.min_col).value)
        if text:
            for r in range(merged.min_row, merged.max_row + 1):
                for c in range(merged.min_col, merged.max_col + 1):
                    grid[(r, c)] = text
    return grid


def merge_refs(source: IO[bytes]) -> list[str]:
    """XML 항목 하나에 든 병합 범위 글자(ref). XML이 아니면 그때까지 읽은 것만."""
    refs: list[str] = []
    try:
        for _, elem in iterparse(source):
            if elem.tag.rpartition("}")[2] == MERGE_CELL:
                refs.append(elem.get("ref") or "")
            elem.clear()
    except XML_SCAN_ERRORS:
        pass
    return refs


def merged_span(ref: str) -> tuple[int, int, int]:
    """병합 범위의 (첫 행, 끝 행, 덮는 칸 수 = 행 수 × 열 수). openpyxl이 열 수 없는 범위(열·행 전체, 거꾸로 된 범위 등)는
    ParseError."""
    try:
        min_col, min_row, max_col, max_row = range_boundaries(ref)
    except (ValueError, TypeError) as exc:
        raise ParseError(BAD_MERGE) from exc
    bounds = (min_col, min_row, max_col, max_row)
    if None in bounds or not (1 <= min_row <= max_row and 1 <= min_col <= max_col):
        raise ParseError(BAD_MERGE)
    return min_row, max_row, (max_row - min_row + 1) * (max_col - min_col + 1)


def covered_rows(spans: list[tuple[int, int]]) -> int:
    """행 구간들의 합집합 크기(구간을 펼치지 않는다)."""
    total, end = 0, 0
    for low, high in sorted(spans):
        if high > end:
            total += high - max(low, end + 1) + 1
            end = high
    return total


def _entries_message(exc: ZipEntriesExceeded, max_entries: int) -> str:
    if exc.reason == "entries":
        return f"ZIP 항목 {exc.actual}개가 상한 {exc.maximum}개를 넘습니다"
    return f"ZIP 중앙 디렉터리 {exc.actual:,}바이트가 상한 {exc.maximum:,}바이트(항목 {max_entries}개분)를 넘습니다"


SheetParts = tuple[list[Block], TableLayout | None]  # 시트 하나의 블록과, 표 시트면 그 표의 구조


class ExcelParser:
    def __init__(self, upload: UploadSettings, item_name_headers: Sequence[str] = ()) -> None:
        """item_name_headers: 표 시트의 머리글을 찾는 품명 칸 단어(settings.split.item_name_headers). 생략하면 없는 것으로 본다."""
        require_defusedxml()
        self.upload = upload
        self.item_name_headers = tuple(item_name_headers)

    def parse(self, path: Path) -> list[Block]:
        return [b for blocks, _ in self._sheets(path) for b in blocks]

    def layout(self, path: Path) -> DocLayout:
        """parse와 같은 블록에 표 시트마다 표 하나를 더한다(제목이 없다)."""
        parts = self._sheets(path)
        tables = [table for _, table in parts if table is not None]
        return DocLayout(blocks=[b for blocks, _ in parts for b in blocks], tables=tables, headings=[], hidden_headings=0)

    def _sheets(self, path: Path) -> list[SheetParts]:
        self._check_archive(path)
        self._check_merged_ranges(path)
        try:
            book = openpyxl.load_workbook(path, data_only=True, keep_links=False)
        except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
            raise ParseError(f"엑셀 파일을 읽지 못했습니다({type(exc).__name__})") from exc
        try:
            if len(book.sheetnames) > self.upload.max_sheets:
                raise ParseError(f"시트 {len(book.sheetnames)}개가 상한 {self.upload.max_sheets}개를 넘습니다")
            return [self._sheet_parts(ws) for ws in book.worksheets]
        finally:
            book.close()

    def _check_archive(self, path: Path) -> None:
        """ZIP 판정 → EOCD 선검사(CR-006 H46: 항목 수·중앙 디렉터리 바이트, ZipFile을 열기 전) → 열기(손상이면 NOT_ZIP, R3)
        → zipfile의 중앙 디렉터리 시작이 선검사와 같은지(R2) → 연 뒤 실제 항목 수 → 압축 해제 크기 합."""
        if not zipfile.is_zipfile(path):
            raise ParseError(NOT_ZIP)
        try:
            directory = zip_directory(path)
            check_entries(directory, max_entries=self.upload.max_zip_entries,
                          max_name_chars=self.upload.batch.max_path_chars)
        except ZipDirectoryInvalid as exc:
            raise ParseError(NOT_ZIP) from exc
        except ZipEntriesExceeded as exc:
            raise ParseError(_entries_message(exc, self.upload.max_zip_entries)) from exc
        try:
            with zipfile.ZipFile(path) as archive:
                infos, start_dir = archive.infolist(), archive.start_dir
            check_start_dir(start_dir, directory)
        except (*ZIP_OPEN_ERRORS, ZipDirectoryInvalid) as exc:
            raise ParseError(NOT_ZIP) from exc
        try:
            check_member_count(len(infos), self.upload.max_zip_entries)
        except ZipEntriesExceeded as exc:
            raise ParseError(_entries_message(exc, self.upload.max_zip_entries)) from exc
        unpacked = sum(info.file_size for info in infos)
        if unpacked > self.upload.max_bytes:
            raise ParseError(f"압축을 푼 크기 {unpacked:,}바이트가 상한 {self.upload.max_bytes:,}바이트를 넘습니다")

    def _check_merged_ranges(self, path: Path) -> None:
        """열기 전에 항목마다 병합 범위가 덮는 행 수를 시트당 행 상한과, 모든 항목의 병합 범위가 덮는 칸 수 합계를 파일 상한
        (max_merged_cells, KAN-79)과 비교한다. openpyxl은 열면서 병합 범위의 모든 칸을 만들어 상한 검사(_sheet_blocks)에 닿기
        전에 시간·메모리를 다 쓴다. 행 상한 안의 넓은 범위(A1:XFD500)나 시트를 나눈 범위는 칸 합계가 막는다(시트 수는 연 뒤에
        검사하므로 시트당이 아니라 파일 전체로 센다). 겹치는 범위도 openpyxl이 범위마다 칸을 만들므로 범위마다 더한다.
        시트 경로는 workbook 관계가 정하므로 모든 항목을 본다(압축 해제 크기 합은 _check_archive가 이미 막았다).
        값이 없는 병합 범위도 openpyxl이 칸을 만들므로 함께 센다."""
        per_member: list[list[str]] = []
        try:
            with zipfile.ZipFile(path) as archive:
                for info in archive.infolist():
                    with archive.open(info) as stream:
                        per_member.append(merge_refs(stream))
        except ZIP_READ_ERRORS as exc:  # load_workbook이 같은 항목을 풀다 실패할 때와 같은 문구
            raise ParseError(f"엑셀 파일을 읽지 못했습니다({type(exc).__name__})") from exc
        limit, cell_limit, cells = self.upload.max_rows_per_sheet, self.upload.max_merged_cells, 0
        for refs in per_member:
            spans = [merged_span(ref) for ref in refs]
            rows = covered_rows([(low, high) for low, high, _ in spans])
            if rows > limit:
                raise ParseError(f"병합 셀 범위가 덮는 행 {rows}개가 시트당 행 상한 {limit}개를 넘습니다")
            cells += sum(count for _, _, count in spans)
        if cells > cell_limit:
            raise ParseError(f"병합 셀 범위가 덮는 칸 {cells:,}개가 파일 상한 {cell_limit:,}개를 넘습니다")

    def _sheet_parts(self, ws: Worksheet) -> SheetParts:
        grid = sheet_grid(ws)
        rows = sorted({r for r, _ in grid})
        if len(rows) > self.upload.max_rows_per_sheet:
            raise ParseError(f"시트 '{ws.title}'의 행 {len(rows)}개가 상한 {self.upload.max_rows_per_sheet}개를 넘습니다")
        if not rows:
            return [], None
        cols = sorted({c for _, c in grid})
        first = get_column_letter(cols[0])

        def block(r: int, kind: BlockKind, text: str) -> Block:
            cell = f"{first}{r}"
            return Block(block_id=f"{ws.title}!{cell}", kind=kind, text=text, page=None, sheet=ws.title, cell=cell)

        if len(cols) == 2:
            key_col, value_col = cols
            out = []
            for r in rows:
                key, value = grid.get((r, key_col), ""), grid.get((r, value_col), "")
                out.append(block(r, "kv", f"{key}: {value}") if key and value else block(r, "text", key or value))
            return out, None
        return self._table_parts(grid, rows, cols, block)

    @staticmethod
    def _table_width(grid: Grid) -> int:
        """W = 값이 2개 이상인 행의 값 있는 칸 수 최빈값(같으면 큰 값). 그런 행이 없으면 0."""
        per_row = Counter(r for r, _ in grid)
        widths = Counter(count for count in per_row.values() if count >= PAIR_VALUES)
        return max(widths, key=lambda w: (widths[w], w)) if widths else 0

    def _table_parts(self, grid: Grid, rows: list[int], cols: list[int],
                     block: Callable[[int, BlockKind, str], Block]) -> SheetParts:
        """표 시트. 머리글 = 값 있는 칸 수가 표의 칸 수 W 이상이고 품명 단어에 맞는 칸이 있는 첫 행(없으면 값 있는 첫 행).
        W는 값이 2개 이상인 행의 값 있는 칸 수 최빈값(같으면 큰 값)이다. 머리글 위 행은 메타 줄(kv·text)이다."""
        values = [[grid[(r, c)] for c in cols if (r, c) in grid] for r in rows[:HEADER_SEARCH_ROWS]]
        found = first_item_header(values, self.item_name_headers, self._table_width(grid))
        head = 0 if found is None else found
        header = [grid.get((rows[head], c), "") for c in cols]
        out = [block(r, *preamble_block([grid[(r, c)] for c in cols if (r, c) in grid])) for r in rows[:head]]
        names = {c: grid.get((rows[head], c)) or get_column_letter(c) for c in cols}
        data_rows = rows[head + 1:]
        for r in data_rows:
            out.append(block(r, "table_row", " | ".join(f"{names[c]}={grid[(r, c)]}" for c in cols if (r, c) in grid)))
        if not data_rows:
            return out, None
        item = item_column(header, self.item_name_headers)
        table = TableLayout(
            header=header, block_ids=[b["block_id"] for b in out[head:]], first_cells=[grid.get((r, cols[0]), "") for r in data_rows],
            item_col=item, item_cells=[] if item is None else [grid.get((r, cols[item]), "") for r in data_rows],
            column_mismatch=0)  # 격자라 칸 수가 맞지 않는 행이 없다(빈 칸은 빈 칸일 뿐)
        return out, table
