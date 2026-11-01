"""엑셀 파서(.xlsx, openpyxl).

- 시트마다 값이 있는 열이 두 개뿐이면 키-값 표로 보고 행마다 kind=kv, text "키: 값"(머리글 행도 한 행으로 낸다)
- 그 밖에는 값이 있는 첫 행을 머리글로 보고 그 아래 행마다 kind=table_row, text "머리글=값 | …"(빈 칸은 뺀다)
- block_id는 "시트명!A3"처럼 표의 첫 열에 있는 그 행의 셀. sheet·cell을 채운다. 병합 셀은 왼쪽 위 값으로 채운다
- 상한: ZIP 항목 수(settings.upload.max_zip_entries, 여는 앞의 EOCD 선검사 parsing/zipdir.py, CR-006), 압축 해제 크기 합
  (settings.upload.max_bytes를 함께 쓴다), 시트 수, 시트당 값이 있는 행 수
openpyxl은 defusedxml이 설치돼 있으면 XML 공격(엔티티 확장 등) 방어에 자동으로 쓴다. 파서를 만들 때 이를 확인한다.
"""

from __future__ import annotations

import zipfile
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet

from registry.config import UploadSettings
from registry.parsing.base import BlockKind, ParseError
from registry.parsing.zipdir import (
    ZipDirectoryInvalid, ZipEntriesExceeded, check_entries, check_member_count, check_start_dir, zip_directory,
)
from registry.state import Block

Grid = dict[tuple[int, int], str]  # (행, 열) -> 셀 텍스트(빈 칸 없음)
NOT_ZIP = "확장자는 xlsx인데 엑셀(ZIP) 파일이 아닙니다"
# zipfile.ZipFile(path)를 열 때 손상된 압축이 내는 예외(후속 R3). ParseError(NOT_ZIP)로 바꾼다. except Exception은 쓰지 않는다
ZIP_OPEN_ERRORS = (zipfile.BadZipFile, ValueError, OSError, NotImplementedError, EOFError)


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
    for row in ws.iter_rows():
        for cell in row:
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


def _entries_message(exc: ZipEntriesExceeded, max_entries: int) -> str:
    if exc.reason == "entries":
        return f"ZIP 항목 {exc.actual}개가 상한 {exc.maximum}개를 넘습니다"
    return f"ZIP 중앙 디렉터리 {exc.actual:,}바이트가 상한 {exc.maximum:,}바이트(항목 {max_entries}개분)를 넘습니다"


class ExcelParser:
    def __init__(self, upload: UploadSettings) -> None:
        require_defusedxml()
        self.upload = upload

    def parse(self, path: Path) -> list[Block]:
        self._check_archive(path)
        try:
            book = openpyxl.load_workbook(path, data_only=True, keep_links=False)
        except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
            raise ParseError(f"엑셀 파일을 읽지 못했습니다({type(exc).__name__})") from exc
        try:
            if len(book.sheetnames) > self.upload.max_sheets:
                raise ParseError(f"시트 {len(book.sheetnames)}개가 상한 {self.upload.max_sheets}개를 넘습니다")
            return [b for ws in book.worksheets for b in self._sheet_blocks(ws)]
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

    def _sheet_blocks(self, ws: Worksheet) -> list[Block]:
        grid = sheet_grid(ws)
        rows = sorted({r for r, _ in grid})
        if len(rows) > self.upload.max_rows_per_sheet:
            raise ParseError(f"시트 '{ws.title}'의 행 {len(rows)}개가 상한 {self.upload.max_rows_per_sheet}개를 넘습니다")
        if not rows:
            return []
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
            return out
        header = {c: grid.get((rows[0], c)) or get_column_letter(c) for c in cols}
        out = []
        for r in rows[1:]:
            text = " | ".join(f"{header[c]}={grid[(r, c)]}" for c in cols if (r, c) in grid)
            out.append(block(r, "table_row", text))
        return out
