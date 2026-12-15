"""문서 구조 layout(CR-012 3.3절·4.4절·7.1절): 투영, 숨은 제목, 표 머리글 찾기(csv·엑셀·md), 레지스트리 상한."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.parsing.base import DocLayout, ParseError, ParserRegistry, build_parsers
from registry.parsing.excel import ExcelParser
from registry.parsing.text import split_blocks, split_layout
from registry.state import Block

DATA = PROJECT_ROOT / "data"
DOCS = sorted(p for d in ("specs", "samples") for p in (DATA / d).iterdir() if p.suffix in {".md", ".txt", ".xlsx"} and p.name != "README.md")


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


def xlsx(path: Path, rows: list[list[Any]], title: str = "Sheet1") -> Path:
    book = openpyxl.Workbook()
    book.active.title = title
    for row in rows:
        book.active.append(row)
    book.save(path)
    return path


def shape(blocks: list[Block]) -> list[tuple[str, str, str]]:
    return [(b["block_id"], b["kind"], b["text"]) for b in blocks]


# ---------------------------------------------------------------- 투영


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_layout_blocks_are_the_parse_blocks(parsers: ParserRegistry, path: Path) -> None:
    assert parsers.layout(path).blocks == parsers.parse(path)


def test_the_corpus_has_every_format_that_is_projected() -> None:
    assert {p.suffix for p in DOCS} == {".md", ".txt", ".xlsx"} and len(DOCS) == 13 + 7 + 28  # data/specs 13건 + 견적서 7건(quote_01~07, 협력사·단가)(spec_10·spec_11(KAN-115)·spec_12~14(KAN-121) 포함, csv는 확장자 필터 밖) + samples 28건(26~28은 KAN-121)


TEXTS = [
    "# 제목\n\n설명 첫 줄\n설명 둘째 줄\n품명: 육각볼트\n길이 = 30\n\n| 품명 | 규격 | 비고 |\n| --- | :---: | --- |\n| 볼트 | M8 |  |\n\n끝",
    "| a | b |\n| 1 | 2 |\n문장이 표를 끊는다\n| c | d |\n| 3 | 4 |\n\n| e | f |\n| 5 | 6 |",
    "문장\r\n## 육각볼트\r\n재질: SUS304\r\n\r\n```\r\n# 주석\r\n```\r\n",
    "|---|---|\n| 품명 | 규격 |\n| 볼트 | M8 |\n|  |  |\n| 너트 | M6 |",
    "",
    "\n\n  \n",
]


@pytest.mark.parametrize("text", TEXTS)
def test_split_layout_projects_to_split_blocks(text: str) -> None:
    assert [(b["kind"], b["text"]) for b in split_layout(text).blocks] == split_blocks(text)


def test_split_layout_block_ids_follow_the_text_parser() -> None:
    layout = split_layout("가\n\n나: 다\n\n| a | b |\n| 1 | 2 |")
    assert [b["block_id"] for b in layout.blocks] == ["b1", "b2", "b3"]
    assert all(b["page"] is None and b["sheet"] is None and b["cell"] is None for b in layout.blocks)


# ---------------------------------------------------------------- 제목


def test_headings_are_text_blocks_that_start_with_a_heading_line() -> None:
    layout = split_layout("# 문서 제목\n\n## 육각볼트 M10\n치수는 아래와 같다\n\n###  세부 \n본문\n\n####### 일곱 개는 제목이 아니다\n\n#해시태그")
    assert [(h.level, h.text, h.block_id) for h in layout.headings] == [(1, "문서 제목", "b1"), (2, "육각볼트 M10", "b2"),
                                                                        (3, "세부", "b3")]
    assert layout.hidden_headings == 0


def test_headings_in_the_middle_of_a_block_or_read_as_kv_are_hidden() -> None:
    sentence_then_heading = "재질 SUS304 사용\n## 육각플랜지볼트\n\n"  # 앞 문장과 한 text 블록
    kv_heading = "## 육각너트: M10\n\n"  # KV_LINE에 맞아 kv 블록
    code_comment = "```\n# 주석\n```\n"
    for text in (sentence_then_heading, kv_heading, code_comment):
        layout = split_layout(text)
        assert layout.hidden_headings == 1 and layout.headings == [], text
    assert split_layout("## 육각볼트\n\n문장\n## 숨은 제목").hidden_headings == 1
    assert [h.text for h in split_layout("## 육각볼트\n\n문장\n## 숨은 제목").headings] == ["육각볼트"]


# ---------------------------------------------------------------- md 표


def test_markdown_tables_are_closed_by_a_non_table_line_and_empty_ones_are_left_out(settings: Settings) -> None:
    text = ("| 품명 | 규격 | 수량 |\n| --- | --- | --- |\n| 볼트 | M8 | 3 |\n|  | 비고 | |\n| 너트 | M6 |\n"
            "문장이 표를 끊는다\n| 머리글만 | 있는 표 |\n\n| 규격 | 재질 |\n| M8 | SUS |")
    layout = split_layout(text, settings.split.item_name_headers)
    first, second = layout.tables
    assert first.header == ["품명", "규격", "수량"] and first.item_col == 0
    assert first.block_ids == ["b1", "b2", "b3"]
    assert first.first_cells == ["볼트", "", "너트"] and first.item_cells == ["볼트", "", "너트"]
    assert first.column_mismatch == 1  # 칸이 2개뿐인 '너트' 행
    assert second.header == ["규격", "재질"] and second.item_col is None and second.item_cells == []
    assert len(layout.tables) == 2


def test_markdown_item_name_words_come_from_the_argument() -> None:
    text = "| 코드 | 규격 |\n| A | M8 |\n| B | M6 |"
    assert split_layout(text, ["코드"]).tables[0].item_col == 0
    assert split_layout(text).tables[0].item_col is None


# ---------------------------------------------------------------- 엑셀 머리글 찾기(v1.3)


def test_excel_header_is_the_first_row_with_an_item_word_and_rows_above_are_meta_lines(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    path = xlsx(tmp_path / "quote.xlsx", [
        ["협력사", "한빛정밀", None, None],
        ["견적번호", "Q-1105", "견적일", "2026-11-05"],
        ["품명", "규격", "수량", "단가"],
        ["육각볼트", "M10x50", 100, 120],
        [None, "비고 전 품목 SUS304", None, None],
    ])
    layout = parsers.layout(path)
    assert shape(layout.blocks) == [
        ("Sheet1!A1", "kv", "협력사: 한빛정밀"),
        ("Sheet1!A2", "text", "견적번호 | Q-1105 | 견적일 | 2026-11-05"),
        ("Sheet1!A4", "table_row", "품명=육각볼트 | 규격=M10x50 | 수량=100 | 단가=120"),
        ("Sheet1!A5", "table_row", "규격=비고 전 품목 SUS304"),
    ]  # 블록 id는 그 행의 첫 열 셀이다
    (table,) = layout.tables
    assert (table.header, table.item_col, table.block_ids) == (["품명", "규격", "수량", "단가"], 0, ["Sheet1!A4", "Sheet1!A5"])
    assert table.item_cells == ["육각볼트", ""] and table.first_cells == ["육각볼트", ""] and table.column_mismatch == 0
    assert layout.headings == [] and layout.hidden_headings == 0 and layout.blocks == parsers.parse(path)


def test_excel_without_an_item_word_uses_the_first_valued_row_as_the_header(
        parsers: ParserRegistry, tmp_path: Path) -> None:
    path = xlsx(tmp_path / "plain.xlsx", [["규격", "재질", "수량"], ["M8", "SUS304", 3], ["M10", "SUS316", 4]])
    layout = parsers.layout(path)
    assert shape(layout.blocks) == [("Sheet1!A2", "table_row", "규격=M8 | 재질=SUS304 | 수량=3"),
                                    ("Sheet1!A3", "table_row", "규격=M10 | 재질=SUS316 | 수량=4")]
    assert layout.tables[0].item_col is None and layout.tables[0].item_cells == []


def test_excel_first_row_header_table_is_the_same_with_or_without_item_words(tmp_path: Path, settings: Settings) -> None:
    """구조 불변식: 첫 행이 머리글인 표는 머리글 단어 목록과 상관없이 '머리글=값' 행 블록이다(변경 전 규칙과 같다)."""
    path = xlsx(tmp_path / "t.xlsx", [["품명", "규격", "재질"], ["볼트", "M8", "SUS"], ["너트", "M6", "SCM"]])
    with_words = ExcelParser(settings.upload, settings.split.item_name_headers).parse(path)
    without = ExcelParser(settings.upload).parse(path)
    assert with_words == without
    assert [(b["block_id"], b["text"]) for b in with_words] == [("Sheet1!A2", "품명=볼트 | 규격=M8 | 재질=SUS"),
                                                                ("Sheet1!A3", "품명=너트 | 규격=M6 | 재질=SCM")]


def test_excel_item_words_come_from_the_constructor(tmp_path: Path, settings: Settings) -> None:
    path = xlsx(tmp_path / "t.xlsx", [["제목", "x", "y"], ["자재코드", "규격", "수량"], ["A-1", "M8", 3]])
    custom = ExcelParser(settings.upload, ["자재코드"]).layout(path)
    assert shape(custom.blocks) == [("Sheet1!A1", "text", "제목 | x | y"), ("Sheet1!A3", "table_row", "자재코드=A-1 | 규격=M8 | 수량=3")]
    assert custom.tables[0].item_col == 0
    assert ExcelParser(settings.upload).layout(path).tables[0].item_col is None


def test_excel_header_without_data_rows_has_no_table(tmp_path: Path, settings: Settings) -> None:
    layout = ExcelParser(settings.upload, settings.split.item_name_headers).layout(
        xlsx(tmp_path / "t.xlsx", [["협력사", "한빛정밀", "x"], ["품명", "규격", "수량"]]))
    assert shape(layout.blocks) == [("Sheet1!A1", "text", "협력사 | 한빛정밀 | x")] and layout.tables == []


def test_excel_each_table_sheet_has_its_own_table_and_kv_sheets_have_none(tmp_path: Path, settings: Settings) -> None:
    path = tmp_path / "two.xlsx"
    book = openpyxl.Workbook()
    kv = book.active
    kv.title = "info"
    for row in (["협력사", "한빛정밀"], ["담당", "김대리"]):
        kv.append(row)
    for title in ("A", "B"):
        sheet = book.create_sheet(title)
        for row in (["품명", "규격", "수량"], [f"볼트{title}", "M8", 3]):
            sheet.append(row)
    book.save(path)
    layout = ExcelParser(settings.upload, settings.split.item_name_headers).layout(path)
    assert [t.block_ids for t in layout.tables] == [["A!A2"], ["B!A2"]]
    assert [b["block_id"] for b in layout.blocks] == ["info!A1", "info!A2", "A!A2", "B!A2"]


@pytest.mark.parametrize("path", [p for p in DOCS if p.suffix == ".xlsx"], ids=lambda p: p.name)
def test_every_shipped_xlsx_is_a_two_column_key_value_sheet_so_its_blocks_do_not_depend_on_the_header_rule(
        parsers: ParserRegistry, path: Path) -> None:
    """data/specs·data/samples의 xlsx는 모두 두 열 시트다. 이 CR이 바꾼 표 머리글 규칙을 타지 않으므로 parse 결과가 변경 전과
    같다(변경 전 파서와 8건 모두 같음을 구현 때 일회성으로 확인했다)."""
    layout = parsers.layout(path)
    assert layout.tables == []
    for block in layout.blocks:
        assert block["kind"] in {"kv", "text"} and block["block_id"] == f"{block['sheet']}!{block['cell']}"
        assert block["cell"].startswith("A")


# ---------------------------------------------------------------- 레지스트리


def test_registry_layout_uses_the_parse_limits(settings: Settings, tmp_path: Path) -> None:
    small = build_parsers(settings.upload.model_copy(update={"max_bytes": 10}), settings.split)
    with pytest.raises(ParseError, match="상한"):
        small.layout(DATA / "specs" / "spec_01_hexbolt_clean.md")
    few = build_parsers(settings.upload.model_copy(update={"max_blocks": 2}), settings.split)
    with pytest.raises(ParseError, match="블록 .*상한 2개"):
        few.layout(DATA / "specs" / "spec_01_hexbolt_clean.md")
    full = build_parsers(settings.upload, settings.split)
    with pytest.raises(ParseError, match="지원하지 않는"):
        full.layout(tmp_path / "x.docx")
    with pytest.raises(ParseError, match="파일이 없습니다"):
        full.layout(tmp_path / "missing.md")
    empty = tmp_path / "empty.md"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ParseError, match="읽을 내용이 없습니다"):
        full.layout(empty)


def test_a_parser_without_layout_is_reported_as_a_parse_error(settings: Settings, tmp_path: Path) -> None:
    class OnlyParse:
        def parse(self, path: Path) -> list[Block]:
            return [Block(block_id="b1", kind="text", text="x", page=None, sheet=None, cell=None)]

    registry = ParserRegistry(settings.upload, {".foo": OnlyParse()})
    path = tmp_path / "a.foo"
    path.write_text("x", encoding="utf-8")
    assert registry.parse(path)[0]["text"] == "x"
    with pytest.raises(ParseError, match="문서 구조"):
        registry.layout(path)


def test_registry_layout_returns_the_doc_layout_type(parsers: ParserRegistry) -> None:
    assert isinstance(parsers.layout(DATA / "specs" / "spec_01_hexbolt_clean.md"), DocLayout)


# ---------------------------------------------------------------- PDF 제목(글씨 크기)

def _sized_pdf(path: Path, lines: list[tuple[int, int, str]]) -> Path:
    """(아래에서 잰 y, 글씨 크기, ASCII 글) 줄로 1쪽 PDF를 만든다. 외부 생성기 없이 글씨 크기만 다르게 한다."""
    content = b"".join(f"BT /F1 {size} Tf 30 {y} Td ({text}) Tj ET\n".encode() for y, size, text in lines)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n")
    data.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    data.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)
    return path


def test_pdf_headings_are_lines_larger_than_the_body_text(parsers: ParserRegistry, tmp_path: Path) -> None:
    """본문(가장 많은 글자의 크기)보다 큰 줄이 제목이고, 클수록 얕은 수준이다. 제목 바로 아래 줄은 다음 블록이 된다."""
    path = _sized_pdf(tmp_path / "spec.pdf", [
        (360, 20, "Spec sheet"),
        (320, 11, "Supplier notes for this quotation"),
        (270, 15, "Hex bolt"), (254, 11, "Length: 45 mm"),
        (200, 15, "Flange bolt"), (184, 11, "Length: 30 mm"),
    ])
    layout = parsers.layout(path)
    assert [(h.level, h.text) for h in layout.headings] == [(1, "Spec sheet"), (2, "Hex bolt"), (2, "Flange bolt")]
    assert layout.hidden_headings == 0
    by_id = {b["block_id"]: (b["kind"], b["text"]) for b in layout.blocks}
    assert [by_id[h.block_id] for h in layout.headings] == [("text", "Spec sheet"), ("text", "Hex bolt"), ("text", "Flange bolt")]
    assert ("kv", "Length: 45 mm") in by_id.values()


def test_pdf_large_line_inside_a_paragraph_is_a_hidden_heading(parsers: ParserRegistry, tmp_path: Path) -> None:
    """문단 첫 줄이 아닌 자리의 큰 줄은 경계가 될 수 없는 숨은 제목이다(텍스트 파서와 같다)."""
    path = _sized_pdf(tmp_path / "spec.pdf", [
        (360, 11, "Body text before the large line"), (346, 15, "Large line"), (330, 11, "More body text after it"),
    ])
    layout = parsers.layout(path)
    assert layout.headings == [] and layout.hidden_headings == 1


def test_pdf_with_one_font_size_has_no_headings(parsers: ParserRegistry, tmp_path: Path) -> None:
    path = _sized_pdf(tmp_path / "spec.pdf", [(360, 11, "Title in body size"), (320, 11, "Length: 45 mm")])
    layout = parsers.layout(path)
    assert layout.headings == [] and layout.hidden_headings == 0
