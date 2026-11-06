"""CSV 파서(.csv, 표준 라이브러리 csv만, CR-012 3.2.1절).

- 읽기: 바이트를 text.ENCODINGS 순서로 디코딩한다. NUL 바이트와 csv.Error(칸 크기 상한 field_size_limit 초과 포함)는 ParseError.
  줄 끝을 바꾸지 않고 읽어 따옴표 안 줄바꿈을 지킨다
- 칸 수는 끝의 빈 칸을 뗀 길이다(엑셀이 저장한 CSV는 모든 행 뒤에 빈 칸을 채운다). 값이 하나도 없는 레코드는 빈 레코드다
- 구분자는 고정 후보(, 탭 ; |)마다 처음 20개 레코드를 읽어 정한다: 값 있는 칸이 2개 이상인 레코드 수 → 그 레코드들의 칸 수
  최빈값 비율 → 목록 순서. 모두 0이면 한 칸 파일이라 레코드마다 text다(csv.Sniffer는 짧은 파일에서 흔들려 쓰지 않는다).
  후보로 읽다 csv.Error가 나면 그 후보의 점수만 0이다(고른 구분자로 읽을 때만 ParseError)
- 값 있는 열이 정확히 2개면 키-값 파일이다(엑셀 규칙 그대로): 레코드마다 두 값이 다 있으면 kv "키: 값", 하나면 text
- 그 밖에는 표다. 머리글 = 품명 단어(settings.split.item_name_headers)에 맞는 칸(칸 전체 일치, header.py)이 있고 칸 수가 표의 칸 수 W
  (값이 2개 이상인 레코드의 칸 수 최빈값, 같으면 큰 값) 이상인 첫 레코드(앞쪽 HEADER_SEARCH_ROWS개만 본다), 없으면 값이 2개 이상이고
  칸 수가 W 이상인 첫 레코드. 머리글 앞 레코드는 메타 줄(값이 정확히 2개면 kv, 아니면 text),
  뒤 레코드는 table_row(text는 md 표와 같은 "머리글=값 | …", 빈 칸은 뺀다). 머리글을 되풀이한 레코드는 블록이 아니다
- block_id는 r{레코드의 시작 줄 번호}(1부터). 따옴표 안에 줄바꿈이 있으면 레코드 하나가 여러 줄이다. 같은 파일이면 같은 id가 나온다
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from registry.config import UploadSettings
from registry.parsing.base import BlockKind, DocLayout, ParseError, TableLayout
from registry.parsing.header import PAIR_VALUES, first_item_header, item_column, preamble_block
from registry.parsing.text import decode_text, table_row_text
from registry.state import Block

DELIMITERS = (",", "\t", ";", "|")  # 고정 후보. 같은 점수면 이 순서
SNIFF_RECORDS = 20  # 구분자를 고를 때 읽는 레코드 수(빈 레코드는 세지 않는다)

CsvSpan = tuple[BlockKind, str, int, int]  # (kind, text, line_start, line_end). 줄은 1부터, 포함


@dataclass(frozen=True)
class Record:
    cells: list[str]  # 앞뒤 공백을 뗀 칸. 끝의 빈 칸은 뗐다
    line_start: int
    line_end: int

    @property
    def values(self) -> list[str]:
        return [cell for cell in self.cells if cell]


@dataclass(frozen=True)
class CsvDoc:
    spans: list[CsvSpan]
    block_ids: list[str]  # spans와 같은 순서의 r{시작 줄}
    table: TableLayout | None
    delimiter: str
    header_repeats: int  # 머리글을 되풀이해 블록을 만들지 않은 레코드 수


def iter_records(text: str, delimiter: str) -> Iterator[Record]:
    """빈 레코드를 뺀 레코드. 시작 줄은 앞 레코드를 읽은 뒤의 line_num + 1이고(빈 줄도 한 줄), 끝 줄은 읽은 뒤의 line_num이다."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    previous = 0
    for row in reader:
        cells = [cell.strip() for cell in row]
        while cells and not cells[-1]:
            cells.pop()
        if cells:
            yield Record(cells, previous + 1, reader.line_num)
        previous = reader.line_num


def _score(text: str, delimiter: str) -> tuple[int, float]:
    """(값 있는 칸이 2개 이상인 레코드 수, 그 레코드들에서 칸 수 최빈값의 비율). 이 구분자로 읽다 csv.Error가 나면 (0, 0.0)이다:
    고르지 않을 후보로 읽다 닫히지 않은 따옴표를 만나도 파일 전체를 실패시키지 않는다(고른 구분자로 읽을 때만 오류다)."""
    try:
        multi = [r for r in islice(iter_records(text, delimiter), SNIFF_RECORDS) if len(r.values) >= PAIR_VALUES]
    except csv.Error:
        return 0, 0.0
    if not multi:
        return 0, 0.0
    return len(multi), Counter(len(r.cells) for r in multi).most_common(1)[0][1] / len(multi)


def pick_delimiter(text: str) -> str:
    """점수가 가장 높은 구분자(같으면 DELIMITERS 순서). 모두 0이면 한 칸 파일이라 첫 후보다."""
    return max(DELIMITERS, key=lambda d: _score(text, d))


def read_records(text: str, delimiter: str, max_rows: int | None) -> list[Record]:
    records = list(islice(iter_records(text, delimiter), None if max_rows is None else max_rows + 1))
    if max_rows is not None and len(records) > max_rows:
        raise ParseError(f"행 {len(records)}개 이상이 상한 {max_rows}개를 넘습니다")
    return records


def _plain_spans(records: list[Record], value_columns: int) -> list[tuple[Record, BlockKind, str]]:
    """표가 아닌 파일. 값 있는 열이 2개면 키-값(두 값이 다 있으면 kv, 하나면 text), 그 밖에는 한 칸 파일이다."""
    out: list[tuple[Record, BlockKind, str]] = []
    for r in records:
        if value_columns == PAIR_VALUES and len(r.values) == PAIR_VALUES:
            out.append((r, "kv", f"{r.values[0]}: {r.values[1]}"))
        else:
            out.append((r, "text", " | ".join(r.values)))
    return out


def _table_width(records: list[Record]) -> int:
    """W = 값이 2개 이상인 레코드의 칸 수 최빈값(같으면 큰 값)."""
    widths = Counter(len(r.cells) for r in records if len(r.values) >= PAIR_VALUES)
    return max(widths, key=lambda w: (widths[w], w))


def _header_index(records: list[Record], width: int, words: Sequence[str]) -> int:
    """칸 수가 W 이상이고 품명 단어에 맞는 칸이 있는 첫 레코드, 없으면 값이 2개 이상이고 칸 수가 W 이상인 첫 레코드.
    (끝 빈 칸을 뗀 칸 수라 머리글보다 짧은 데이터 행이 폴백 머리글이 되지 않는다. W는 값이 2개 이상인 레코드의 최빈값이므로 폴백은 항상 있다.)"""
    found = first_item_header([r.cells for r in records], words, width)
    if found is not None:
        return found
    return next(i for i, r in enumerate(records) if len(r.cells) >= width and len(r.values) >= PAIR_VALUES)


def _table_doc(records: list[Record], words: Sequence[str]) -> tuple[list[tuple[Record, BlockKind, str]], TableLayout | None, int]:
    width = _table_width(records)
    head = _header_index(records, width, words)
    header = records[head].cells
    entries = [(r, *preamble_block(r.values)) for r in records[:head]]
    rows = [r for r in records[head + 1:] if r.cells != header]
    repeats = len(records) - head - 1 - len(rows)
    entries += [(r, "table_row", table_row_text(header, r.cells)) for r in rows]
    if not rows:
        return entries, None, repeats
    item = item_column(header, words)
    table = TableLayout(
        header=header, block_ids=[block_id(r) for r in rows], first_cells=[r.cells[0] for r in rows], item_col=item,
        item_cells=[] if item is None else [r.cells[item] if item < len(r.cells) else "" for r in rows],
        column_mismatch=sum(len(r.cells) != len(header) for r in rows))
    return entries, table, repeats


def block_id(record: Record) -> str:
    return f"r{record.line_start}"


def read_csv(text: str, words: Sequence[str] = (), max_rows: int | None = None) -> CsvDoc:
    """텍스트를 3.2.1절 규칙으로 읽는다. max_rows는 값이 있는 레코드 수 상한(None이면 없음, 신뢰할 수 없는 입력은 settings 값을 준다)."""
    if "\x00" in text:
        raise ParseError("CSV에 NUL 바이트가 있습니다")
    try:
        delimiter = pick_delimiter(text)
        records = read_records(text, delimiter, max_rows)
    except csv.Error as exc:
        raise ParseError(f"CSV를 읽지 못했습니다({exc})") from exc
    columns = {i for r in records for i, cell in enumerate(r.cells) if cell}
    table: TableLayout | None = None
    repeats = 0
    if len(columns) != PAIR_VALUES and any(len(r.values) >= PAIR_VALUES for r in records):
        entries, table, repeats = _table_doc(records, words)
    else:
        entries = _plain_spans(records, len(columns))
    return CsvDoc(spans=[(kind, body, r.line_start, r.line_end) for r, kind, body in entries],
                  block_ids=[block_id(r) for r, _, _ in entries], table=table, delimiter=delimiter, header_repeats=repeats)


def csv_spans(text: str, item_name_headers: Sequence[str] = (), max_rows: int | None = None) -> list[CsvSpan]:
    """A-25 전용. CsvParser와 같은 읽기(read_csv)로 (kind, text, line_start, line_end)를 낸다. 블록 id는 r{line_start}다.
    머리글을 찾는 품명 단어(settings.split.item_name_headers)가 파서와 같아야 같은 블록이 나온다."""
    return read_csv(text, item_name_headers, max_rows).spans


class CsvParser:
    def __init__(self, upload: UploadSettings, item_name_headers: Sequence[str] = ()) -> None:
        """upload.max_rows_per_sheet: 값이 있는 레코드 수 상한(파일 하나가 시트 하나). item_name_headers: 머리글을 찾는 품명 단어."""
        self.upload = upload
        self.item_name_headers = tuple(item_name_headers)

    def parse(self, path: Path) -> list[Block]:
        return self.layout(path).blocks

    def layout(self, path: Path) -> DocLayout:
        text, encoding = decode_text(path.read_bytes())
        doc = read_csv(text, self.item_name_headers, self.upload.max_rows_per_sheet)
        blocks = [Block(block_id=bid, kind=kind, text=body, page=None, sheet=None, cell=None)
                  for bid, (kind, body, _, _) in zip(doc.block_ids, doc.spans, strict=True)]
        signals = {"encoding": encoding, "delimiter": doc.delimiter, "header_repeats": doc.header_repeats}
        return DocLayout(blocks=blocks, tables=[doc.table] if doc.table else [], headings=[], hidden_headings=0, extra_signals=signals)
