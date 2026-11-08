"""CSV 파서(CR-012 3.2.1절·7.1절). 구분자·칸 수·키-값·머리글(품명 칸)·block_id(시작 줄)·줄 범위·상한."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.parsing.base import ParseError, ParserRegistry, build_parsers
from registry.parsing.csv import CsvParser, csv_spans
from registry.state import Block

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "parsing"


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


def write(tmp_path: Path, content: str | bytes, name: str = "t.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def shape(blocks: list[Block]) -> list[tuple[str, str, str]]:
    return [(b["block_id"], b["kind"], b["text"]) for b in blocks]


QUOTE = "품명,규격,수량\n육각볼트,M10,100\n너트,M8,50\n"
QUOTE_BLOCKS = [("r2", "table_row", "품명=육각볼트 | 규격=M10 | 수량=100"), ("r3", "table_row", "품명=너트 | 규격=M8 | 수량=50")]


# ---------------------------------------------------------------- 기본


def test_csv_is_registered_and_blocks_have_no_sheet(parsers: ParserRegistry, tmp_path: Path) -> None:
    assert ".csv" in parsers.extensions
    blocks = parsers.parse(write(tmp_path, QUOTE))
    assert shape(blocks) == QUOTE_BLOCKS
    assert all(b["page"] is None and b["sheet"] is None and b["cell"] is None for b in blocks)


@pytest.mark.parametrize("encode", [
    lambda t: t.encode("utf-8"), lambda t: t.encode("utf-8-sig"), lambda t: t.encode("cp949"),
], ids=["utf-8", "utf-8-sig", "cp949"])
def test_encodings_give_the_same_blocks(parsers: ParserRegistry, tmp_path: Path, encode) -> None:
    assert shape(parsers.parse(write(tmp_path, encode(QUOTE)))) == QUOTE_BLOCKS


def test_undecodable_bytes_are_a_parse_error(parsers: ParserRegistry, tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="인코딩"):
        parsers.parse(write(tmp_path, b"\xff\xfe\xfa\xff"))


@pytest.mark.parametrize("delimiter", [";", "\t", "|"])
def test_other_delimiters_give_the_same_blocks(parsers: ParserRegistry, tmp_path: Path, delimiter: str) -> None:
    assert shape(parsers.parse(write(tmp_path, QUOTE.replace(",", delimiter)))) == QUOTE_BLOCKS


def test_empty_cells_are_left_out_and_excel_padding_changes_nothing(parsers: ParserRegistry, tmp_path: Path) -> None:
    clean = "품명,규격,비고\n볼트,M8,\n너트,,긴 비고\n"
    padded = "품명,규격,비고,,\n볼트,M8,,,\n너트,,긴 비고,,\n"  # 엑셀 '다른 이름으로 저장 → CSV'는 모든 행 뒤에 빈 칸을 채운다
    expected = [("r2", "table_row", "품명=볼트 | 규격=M8"), ("r3", "table_row", "품명=너트 | 비고=긴 비고")]
    assert shape(parsers.parse(write(tmp_path, clean))) == expected
    assert shape(parsers.parse(write(tmp_path, padded, "p.csv"))) == expected


def test_a_blank_header_cell_gets_a_positional_name(parsers: ParserRegistry, tmp_path: Path) -> None:
    blocks = parsers.parse(write(tmp_path, "품명,,수량\n볼트,M8,3\n"))
    assert shape(blocks) == [("r2", "table_row", "품명=볼트 | 열2=M8 | 수량=3")]


def test_repeated_header_rows_are_not_blocks_and_row_width_mismatch_is_counted(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    path = write(tmp_path, "품명,규격,수량\n볼트,M8,3\n품명,규격,수량\n너트,M10\n와셔,M6,7,여분\n")
    layout = parsers.layout(path)
    assert shape(layout.blocks) == [("r2", "table_row", "품명=볼트 | 규격=M8 | 수량=3"),
                                    ("r4", "table_row", "품명=너트 | 규격=M10"),
                                    ("r5", "table_row", "품명=와셔 | 규격=M6 | 수량=7 | 열4=여분")]
    (table,) = layout.tables
    assert table.column_mismatch == 2 and layout.extra_signals["header_repeats"] == 1
    assert (layout.extra_signals["delimiter"], layout.extra_signals["encoding"]) == (",", "utf-8-sig")


def test_same_file_twice_gives_the_same_ids(parsers: ParserRegistry, tmp_path: Path) -> None:
    path = write(tmp_path, QUOTE)
    assert shape(parsers.parse(path)) == shape(parsers.parse(path))


# ---------------------------------------------------------------- 구분자


def test_a_key_value_line_before_a_four_column_table_does_not_make_tab_win(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    """파일에 없는 구분자(모든 행이 1칸)가 '가장 일정한 것'으로 이기지 않는다."""
    text = "협력사,한빛정밀\n품명,규격,수량,단가\n볼트,M8,3,10\n너트,M10,4,20\n"
    layout = parsers.layout(write(tmp_path, text))
    assert layout.extra_signals["delimiter"] == ","
    assert [b["kind"] for b in layout.blocks] == ["kv", "table_row", "table_row"]
    assert layout.blocks[0]["text"] == "협력사: 한빛정밀"


def test_a_file_without_delimiters_is_one_text_block_per_record(parsers: ParserRegistry, tmp_path: Path) -> None:
    blocks = parsers.parse(write(tmp_path, "육각볼트 M10 사양서\n\n재질은 SUS304 이며\n표면처리는 없음\n"))
    assert shape(blocks) == [("r1", "text", "육각볼트 M10 사양서"), ("r3", "text", "재질은 SUS304 이며"),
                             ("r4", "text", "표면처리는 없음")]


# ---------------------------------------------------------------- 머리글


def test_key_value_lines_before_the_real_header_are_kv(parsers: ParserRegistry, tmp_path: Path) -> None:
    text = "협력사,한빛정밀\n견적일,2026-11-05\n담당,김대리\n품명,규격,수량\n볼트,M8,3\n"
    blocks = parsers.parse(write(tmp_path, text))
    assert shape(blocks) == [("r1", "kv", "협력사: 한빛정밀"), ("r2", "kv", "견적일: 2026-11-05"), ("r3", "kv", "담당: 김대리"),
                             ("r5", "table_row", "품명=볼트 | 규격=M8 | 수량=3")]


def test_meta_line_with_the_header_width_is_not_the_header(parsers: ParserRegistry) -> None:
    """견적번호 줄이 머리글과 칸 수가 같아도 품명 칸이 있는 줄이 머리글이다. 엑셀이 저장한 CSV(빈 칸 채움)도 같다."""
    layout = parsers.layout(FIXTURES / "quote_meta_header.csv")
    assert shape(layout.blocks) == [
        ("r1", "kv", "협력사: 한빛정밀"),
        ("r2", "text", "견적번호 | Q-1105 | 견적일 | 2026-11-05"),
        ("r4", "table_row", "품명=육각볼트 | 규격=M10x50 | 수량=100 | 단가=120"),
        ("r5", "table_row", "품명=육각플랜지볼트 | 규격=M8x30 | 수량=200 | 단가=95"),
        ("r6", "table_row", "품명=스프링와셔 | 규격=M10 | 수량=500 | 단가=12"),
        ("r7", "table_row", "규격=비고 전 품목 SUS304"),
    ]
    (table,) = layout.tables
    assert table.header == ["품명", "규격", "수량", "단가"] and table.item_col == 0
    assert table.block_ids == ["r4", "r5", "r6", "r7"]
    assert table.item_cells == ["육각볼트", "육각플랜지볼트", "스프링와셔", ""]  # 품명 칸이 빈 행은 분할 때 공통 블록이 된다
    assert table.first_cells == table.item_cells


def test_without_an_item_column_the_header_is_the_first_record_of_the_table_width(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    text = "협력사,한빛정밀\n규격,재질,수량\n볼트,SUS304,3\n너트,SUS316,4\n"
    layout = parsers.layout(write(tmp_path, text))
    assert shape(layout.blocks) == [("r1", "kv", "협력사: 한빛정밀"), ("r3", "table_row", "규격=볼트 | 재질=SUS304 | 수량=3"),
                                    ("r4", "table_row", "규격=너트 | 재질=SUS316 | 수량=4")]
    assert layout.tables[0].item_col is None and layout.tables[0].item_cells == []


def test_item_name_words_come_from_settings_not_from_code(settings: Settings, tmp_path: Path) -> None:
    path = write(tmp_path, "협력사,한빛정밀\n자재코드,규격,수량\nA-1,M8,3\n")
    assert CsvParser(settings.upload, ["자재코드"]).layout(path).tables[0].item_col == 0
    assert CsvParser(settings.upload, ["자재코드"]).layout(path).blocks[0]["kind"] == "kv"
    assert CsvParser(settings.upload, []).layout(path).tables[0].item_col is None


def test_a_one_cell_title_line_with_an_item_word_is_not_the_header(parsers: ParserRegistry, tmp_path: Path) -> None:
    text = "품목 견적서\n품명,규격,수량\n볼트,M8,3\n"
    assert shape(parsers.parse(write(tmp_path, text))) == [("r1", "text", "품목 견적서"),
                                                          ("r3", "table_row", "품명=볼트 | 규격=M8 | 수량=3")]


# ---------------------------------------------------------------- 키-값


def test_two_value_columns_are_key_value_like_a_two_column_excel_sheet(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    rows = [["Item", "Specification"], ["Name", "Hex bolt"], ["Length", "L=30mm"], ["Note", None]]
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    book.save(tmp_path / "kv.xlsx")
    csv_blocks = parsers.parse(write(tmp_path, "Item,Specification\nName,Hex bolt\nLength,L=30mm\nNote,\n"))
    xlsx_blocks = parsers.parse(tmp_path / "kv.xlsx")
    assert [(b["kind"], b["text"]) for b in csv_blocks] == [(b["kind"], b["text"]) for b in xlsx_blocks]
    assert [b["kind"] for b in csv_blocks] == ["kv", "kv", "kv", "text"] and csv_blocks[3]["text"] == "Note"
    assert parsers.layout(tmp_path / "t.csv").tables == []


# ---------------------------------------------------------------- 줄 범위


QUOTED = '품명,규격,비고\n"육각볼트",M10,"첫 줄\n둘째 줄"\n\n너트,M8,x\n'


def test_block_id_is_the_start_line_and_quoted_newlines_do_not_shift_later_ids(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    blocks = parsers.parse(write(tmp_path, QUOTED))
    assert shape(blocks) == [("r2", "table_row", "품명=육각볼트 | 규격=M10 | 비고=첫 줄\n둘째 줄"),
                             ("r5", "table_row", "품명=너트 | 규격=M8 | 비고=x")]


def test_csv_spans_give_start_and_end_lines_and_project_to_the_parser_blocks(
        settings: Settings, parsers: ParserRegistry, tmp_path: Path) -> None:
    spans = csv_spans(QUOTED, settings.split.item_name_headers)
    assert [(s[2], s[3]) for s in spans] == [(2, 3), (5, 5)]
    blocks = parsers.parse(write(tmp_path, QUOTED))
    assert [(k, t) for k, t, _, _ in spans] == [(b["kind"], b["text"]) for b in blocks]
    assert [f"r{s[2]}" for s in spans] == [b["block_id"] for b in blocks]


def test_csv_spans_project_to_the_parser_blocks_on_the_fixture(settings: Settings, parsers: ParserRegistry) -> None:
    path = FIXTURES / "quote_meta_header.csv"
    spans = csv_spans(path.read_text(encoding="utf-8"), settings.split.item_name_headers)
    blocks = parsers.parse(path)
    assert [(f"r{s[2]}", s[0], s[1]) for s in spans] == [(b["block_id"], b["kind"], b["text"]) for b in blocks]


# ---------------------------------------------------------------- 상한


def test_nul_byte_is_a_parse_error(parsers: ParserRegistry, tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="NUL"):
        parsers.parse(write(tmp_path, b"a,b\n1,2\x00\n"))


def test_a_field_over_the_csv_field_size_limit_is_a_parse_error(parsers: ParserRegistry, tmp_path: Path) -> None:
    huge = "x" * 200_000
    with pytest.raises(ParseError, match="CSV를 읽지 못했습니다"):
        parsers.parse(write(tmp_path, f"품명,비고\n볼트,{huge}\n"))


def test_blocks_over_max_blocks_are_a_parse_error(settings: Settings, tmp_path: Path) -> None:
    small = build_parsers(settings.upload.model_copy(update={"max_blocks": 3}), settings.split)
    path = write(tmp_path, "품명,규격,수량\n" + "".join(f"볼트{i},M{i},{i}\n" for i in range(4)))
    with pytest.raises(ParseError, match="블록 4개가 상한 3개"):
        small.parse(path)
    assert len(small.parse(write(tmp_path, "품명,규격,수량\n볼트,M8,1\n너트,M6,2\n", "ok.csv"))) == 2


def test_records_over_the_row_limit_stop_the_read(settings: Settings, tmp_path: Path) -> None:
    """블록 상한 검사는 읽은 뒤라서, 레코드 수 자체는 시트당 행 상한(max_rows_per_sheet)으로 읽는 중에 막는다."""
    limited = CsvParser(settings.upload.model_copy(update={"max_rows_per_sheet": 5}), settings.split.item_name_headers)
    with pytest.raises(ParseError, match="상한 5개"):
        limited.parse(write(tmp_path, "a,b,c\n" * 6))
    assert len(limited.parse(write(tmp_path, "품명,규격,수량\n볼트,M8,1\n너트,M6,2\n", "ok.csv"))) == 2


def test_empty_file_is_a_parse_error(parsers: ParserRegistry, tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="읽을 내용이 없습니다"):
        parsers.parse(write(tmp_path, "\n,,\n  \n"))


def test_the_file_size_limit_applies_before_reading(settings: Settings, tmp_path: Path) -> None:
    small = build_parsers(settings.upload.model_copy(update={"max_bytes": 10}), settings.split)
    with pytest.raises(ParseError, match="상한"):
        small.parse(write(tmp_path, QUOTE))
