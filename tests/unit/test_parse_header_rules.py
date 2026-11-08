"""표 머리글 판정 규칙(header.py)의 결함 수정: 메타 줄·데이터 칸이 머리글로 잡히지 않는다, CSV 폴백 머리글, 입력 크기에 비례하지 않는 CPU,
구분자 후보의 csv.Error. csv·엑셀·md가 같은 판정을 쓴다."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from registry.config import Settings
from registry.ontology.terms import normalize_term
from registry.parsing import header as header_module
from registry.parsing.base import ParseError, ParserRegistry, build_parsers
from registry.parsing.csv import CsvParser, read_csv
from registry.parsing.header import HEADER_SEARCH_ROWS, ItemMatcher, first_item_header, item_column
from registry.parsing.text import split_layout, table_row_text
from registry.state import Block


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


@pytest.fixture
def words(settings: Settings) -> list[str]:
    return list(settings.split.item_name_headers)


def write(tmp_path: Path, content: str, name: str = "t.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(content.encode("utf-8"))
    return path


def xlsx(path: Path, rows: list[list[Any]]) -> Path:
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    book.save(path)
    return path


def shape(blocks: list[Block]) -> list[tuple[str, str, str]]:
    return [(b["block_id"], b["kind"], b["text"]) for b in blocks]


# ---------------------------------------------------------------- 1. 칸 전체 일치와 후보 줄의 칸 수


@pytest.mark.parametrize("cell,expected", [
    ("품명", True), ("  품 명 ", True), ("Item Name", True), ("ITEM_NAME", True), ("품명(규격)", True), ("품명 (규격)", True),
    ("Item Name (EN)", True), ("품명（규격）", True), ("Description [KR]", True),
    ("Item Supply Co", False), ("Item replaced", False), ("품목 견적서", False), ("품명을 적는다", False), ("", False), ("(품명)", True),
    ("x" * 5000, False),
])
def test_a_header_cell_is_the_whole_cell_or_the_word_with_a_bracket_supplement(words: list[str], cell: str, expected: bool) -> None:
    assert (item_column([cell], words) == 0) is expected


@pytest.mark.parametrize("cell", [
    "품명 및 규격", "품명/규격", "품명 규격", "품목 및 규격", "자재 품명", "자재명 및 규격", "부품명 및 규격",
    "Product Name", "Material Name", "Part Description", "Description of goods", "description  of Goods",
])
def test_common_korean_and_english_name_headers_are_name_columns(words: list[str], cell: str) -> None:
    assert item_column(["No", cell, "수량"], words) == 1


@pytest.mark.parametrize("cell", ["규격", "품번", "Part No.", "Material", "자재", "Goods"])
def test_dimension_number_and_material_cells_alone_are_not_name_columns(words: list[str], cell: str) -> None:
    """치수·번호·재질 칸은 부품 이름이 아닌 값이 많아 목록에 넣지 않았다(CR-012 Q6)."""
    assert item_column([cell, "수량"], words) is None


def test_the_name_header_words_have_no_duplicate_normalized_key(words: list[str]) -> None:
    keys = [normalize_term(w) for w in words]
    assert len(keys) == len(set(keys))


def test_the_markdown_table_uses_the_same_cell_rule(words: list[str]) -> None:
    layout = split_layout("| 품명(규격) | 수량 |\n| M8 | 3 |\n\n| 협력사 | Item Supply Co |\n| A | B |", words)
    first, second = layout.tables
    assert first.item_col == 0 and second.item_col is None


def test_a_meta_line_with_an_item_word_inside_a_cell_is_not_the_csv_header(parsers: ParserRegistry, tmp_path: Path) -> None:
    """재현: 메타 줄이 머리글이 돼 진짜 머리글 줄이 table_row가 되던 CSV."""
    path = write(tmp_path, "품목 견적서,Q-1105\n협력사,Item Supply Co\n품명,규격,수량\n볼트,M8,3\n너트,M10,4\n")
    layout = parsers.layout(path)
    assert shape(layout.blocks) == [("r1", "kv", "품목 견적서: Q-1105"), ("r2", "kv", "협력사: Item Supply Co"),
                                    ("r4", "table_row", "품명=볼트 | 규격=M8 | 수량=3"), ("r5", "table_row", "품명=너트 | 규격=M10 | 수량=4")]
    assert layout.tables[0].header == ["품명", "규격", "수량"] and layout.tables[0].item_col == 0


def test_a_meta_line_as_wide_as_the_table_is_not_the_header_when_no_cell_is_an_item_word(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    path = write(tmp_path, "품목 견적서,Q-1105,견적일\n품명,규격,수량\n볼트,M8,3\n")
    assert shape(parsers.parse(path)) == [("r1", "text", "품목 견적서 | Q-1105 | 견적일"), ("r3", "table_row", "품명=볼트 | 규격=M8 | 수량=3")]


def test_a_header_row_must_be_as_wide_as_the_table(words: list[str]) -> None:
    rows = [["협력사", "Item"], ["품명", "규격", "수량"]]
    assert first_item_header(rows, words) == 0  # 칸 수 조건이 없으면 한 줄짜리 '협력사,Item'도 머리글이다
    assert first_item_header(rows, words, min_width=3) == 1


def test_a_header_row_is_found_in_the_first_rows_only(words: list[str]) -> None:
    rows = [["a", "b"]] * HEADER_SEARCH_ROWS + [["품명", "규격"]]
    assert first_item_header(rows, words) is None
    assert first_item_header(rows[1:], words) == HEADER_SEARCH_ROWS - 1


def test_a_data_cell_with_an_item_word_is_not_the_excel_header(parsers: ParserRegistry, tmp_path: Path) -> None:
    """재현: 머리글에 품명 단어가 없는 시트에서 데이터 칸 'Item replaced'가 든 행이 머리글이 되던 xlsx."""
    path = xlsx(tmp_path / "t.xlsx", [["No", "Name", "Remark"], [1, "Bolt", "ok"], [2, "Item replaced", "check"], [3, "Nut", "ok"]])
    layout = parsers.layout(path)
    assert [b["text"] for b in layout.blocks] == ["No=1 | Name=Bolt | Remark=ok", "No=2 | Name=Item replaced | Remark=check",
                                                  "No=3 | Name=Nut | Remark=ok"]
    assert layout.tables[0].header == ["No", "Name", "Remark"] and layout.tables[0].item_col is None


def test_a_narrow_excel_meta_row_with_an_item_word_is_not_the_header(parsers: ParserRegistry, tmp_path: Path) -> None:
    path = xlsx(tmp_path / "t.xlsx", [["품목 견적서", "Q-1105"], ["품명", "규격", "수량"], ["볼트", "M8", 3], ["너트", "M10", 4]])
    layout = parsers.layout(path)
    assert shape(layout.blocks)[0] == ("Sheet!A1", "kv", "품목 견적서: Q-1105")
    assert layout.tables[0].header == ["품명", "규격", "수량"] and len(layout.tables[0].block_ids) == 2


# ---------------------------------------------------------------- 2. CSV 폴백 머리글


def test_the_csv_fallback_header_is_not_pushed_to_the_first_data_row_by_trailing_empty_cells(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    """재현: 품명 단어가 없고 데이터 행의 끝 칸이 비어 있어 머리글(4칸)이 W(3칸)와 달라 첫 데이터 행이 머리글이 되던 CSV."""
    path = write(tmp_path, "번호,규격,재질,비고\n1,M8,SUS,\n2,M10,SUS,\n3,M12,SUS,\n")
    layout = parsers.layout(path)
    assert layout.tables[0].header == ["번호", "규격", "재질", "비고"]
    assert [b["text"] for b in layout.blocks] == ["번호=1 | 규격=M8 | 재질=SUS", "번호=2 | 규격=M10 | 재질=SUS", "번호=3 | 규격=M12 | 재질=SUS"]


def test_the_csv_fallback_still_skips_a_narrow_meta_line(parsers: ParserRegistry, tmp_path: Path) -> None:
    path = write(tmp_path, "협력사,한빛정밀\n규격,재질,수량\n볼트,SUS304,3\n너트,SUS316,4\n")
    assert shape(parsers.parse(path))[0] == ("r1", "kv", "협력사: 한빛정밀")


# ---------------------------------------------------------------- 3. 입력 크기에 비례하지 않는 CPU


class NoIterList(list[str]):
    """머리글 전체를 돌면 실패하는 머리글(행마다 머리글을 도는 구현을 잡는다)."""

    def __iter__(self):  # type: ignore[no-untyped-def]
        raise AssertionError("머리글 전체를 돌았다")


def test_a_row_text_does_not_walk_the_whole_header() -> None:
    header = NoIterList(["품명", "", "수량"] + ["x"] * 500_000)
    assert table_row_text(header, ["볼트", "", "3", "y"]) == "품명=볼트 | 수량=3 | x=y"
    assert table_row_text(header, ["a", "b"]) == "품명=a | 열2=b"
    assert table_row_text(header, ["a", "", "", "", "e"]) == "품명=a | x=e"


def test_row_text_is_unchanged_for_short_headers_and_long_rows() -> None:
    assert table_row_text(["a", "", "c"], ["1", "2", "3", "4"]) == "a=1 | 열2=2 | c=3 | 열4=4"
    assert table_row_text(["a", "b", "c"], ["1"]) == "a=1"
    assert table_row_text([], ["1", "", "3"]) == "열1=1 | 열3=3"


def test_a_csv_with_a_huge_header_and_few_rows_is_read_in_linear_time(
        settings: Settings, words: list[str], tmp_path: Path) -> None:
    """재현: 50만 칸 머리글 + 데이터 499행(약 1MB)이 행마다 머리글 전체를 돌아 48초 걸렸다. 느슨한 상한만 둔다."""
    wide = 500_000
    lines = [",".join(["h"] * wide)] + [f"{i},b,c" for i in range(499)]
    path = write(tmp_path, "\n".join(lines))
    started = time.monotonic()
    layout = CsvParser(settings.upload, words).layout(path)
    assert time.monotonic() - started < 10
    assert len(layout.blocks) == 499 and layout.blocks[1]["text"] == "h=1 | h=b | h=c"


def count_normalizations(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    original = header_module.normalize_term

    def counting(text: str) -> str:
        calls.append(text)
        return original(text)

    monkeypatch.setattr(header_module, "normalize_term", counting)
    return calls


def test_the_header_search_normalizes_words_once_and_only_the_first_rows(
        monkeypatch: pytest.MonkeyPatch, words: list[str]) -> None:
    """재현: 단어가 없는 400행 x 2500칸 CSV에서 칸마다 단어 전체를 정규화해 40초 걸렸다. 정규화 횟수로 센다."""
    cols, rows = 2500, 400
    text = "\n".join(",".join(f"c{r}_{c}" for c in range(cols)) for r in range(rows))
    calls = count_normalizations(monkeypatch)
    doc = read_csv(text, words)
    assert len(doc.spans) == rows - 1 and doc.table is not None and doc.table.item_col is None
    # 머리글 줄 찾기(단어 + 앞쪽 줄의 칸)와 품명 칸 찾기(단어 + 머리글 칸). 칸 x 단어가 아니다
    assert len(calls) <= 2 * len(words) + (HEADER_SEARCH_ROWS + 1) * cols


def test_equal_cells_are_judged_once(monkeypatch: pytest.MonkeyPatch, words: list[str]) -> None:
    calls = count_normalizations(monkeypatch)
    matcher = ItemMatcher(words)
    assert not any(matcher("규격") for _ in range(10_000)) and matcher("품명")
    assert len(calls) == len(words) + 2


# ---------------------------------------------------------------- 4. 구분자 후보의 csv.Error


def test_a_candidate_delimiter_that_cannot_read_the_file_does_not_fail_the_whole_file(parsers: ParserRegistry, tmp_path: Path) -> None:
    """재현: 탭 구분 파일의 `볼트\\tM8,"x\\t1` 줄을 쉼표 후보로 읽다 닫히지 않은 따옴표로 csv.Error가 나 파일 전체가 실패했다."""
    rows = "\n".join(f"볼트{i}\tM8\t" + "메모" * 400 for i in range(250))  # 약 200KB: 쉼표 후보가 따옴표 안에서 칸 크기 상한을 넘는다
    path = write(tmp_path, '품명\t규격\t수량\n볼트\tM8,"x\t1\n' + rows + "\n")
    layout = parsers.layout(path)
    assert layout.extra_signals["delimiter"] == "\t"
    assert layout.blocks[0]["text"].startswith("품명=볼트 | 규격=M8,\"x")


def test_an_unclosed_quote_with_the_chosen_delimiter_is_still_a_parse_error(parsers: ParserRegistry, tmp_path: Path) -> None:
    path = write(tmp_path, '품명,규격\n볼트,"M8\n' + "너트,M6\n" * 40_000)
    with pytest.raises(ParseError):
        parsers.parse(path)
