"""01 parse와 파서(PRD Step 4). 상한·형식 오류는 ParseError이고, 그래프로 돌리면 status=failed와 이유가 남는다."""

from __future__ import annotations

import dataclasses
import time
import zipfile
from pathlib import Path

import openpyxl
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from registry import service
from registry.config import PROJECT_ROOT, Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.nodes.parse import parse
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import OntologyVersionNotFound
from registry.parsing.base import ParseError, ParserRegistry, build_parsers
from registry.parsing.excel import ExcelParser
from registry.parsing.text import decode_text, normalized_lines, split_blocks, split_spans
from registry.retry import is_transient
from registry.state import Block
from tests.ontology_util import BASE

SPECS = sorted(p for p in (PROJECT_ROOT / "data" / "specs").iterdir() if p.suffix in {".md", ".txt", ".xlsx"})


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


def _xlsx(path: Path, sheets: dict[str, list[list[object]]]) -> Path:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        ws = book.create_sheet(title)
        for row in rows:
            ws.append(row)
    book.save(path)
    return path


def _write_pdf(path: Path, content: bytes) -> Path:
    """content 스트림 하나(Helvetica)로 1쪽 PDF를 쓴다."""
    return _write_pdf_pages(path, [content])


def _write_pdf_pages(path: Path, contents: list[bytes]) -> Path:
    """쪽마다 content 스트림 하나(Helvetica)로 PDF를 쓴다. 객체: 1 카탈로그, 2 쪽 목록, 3 글꼴, 그다음 쪽·스트림 짝."""
    pages = len(contents)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(pages)).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(pages).encode() + b" >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, content in enumerate(contents):
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 3 0 R >> >> "
                       b"/Contents " + str(5 + 2 * i).encode() + b" 0 R >>")
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream")
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n")
    data.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:]))
    data.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)
    return path


def _pdf(path: Path) -> Path:
    """외부 생성기 없이 텍스트와 선 표가 있는 1쪽 PDF를 만든다."""
    content = (b"BT /F1 12 Tf 30 270 Td (Part specification) Tj ET\n"
               b"30 220 m 270 220 l 270 160 l 30 160 l h S\n"
               b"30 190 m 270 190 l S 120 220 m 120 160 l S 200 220 m 200 160 l S\n"
               b"BT /F1 10 Tf 35 200 Td (Item) Tj ET\n"
               b"BT /F1 10 Tf 125 200 Td (Value) Tj ET\n"
               b"BT /F1 10 Tf 205 200 Td (Note) Tj ET\n"
               b"BT /F1 10 Tf 35 170 Td (Length) Tj ET\n"
               b"BT /F1 10 Tf 125 170 Td (30 mm) Tj ET\n"
               b"BT /F1 10 Tf 205 170 Td (nominal) Tj ET\n")
    return _write_pdf(path, content)


# ------------------------------------------------------------------ 사양서 8건

def test_every_spec_yields_blocks(parsers: ParserRegistry) -> None:
    # 8건 + spec_10_mixed_sections.md(CR-012) + spec_11_spring_pin.md(KAN-115) + spec_12~14(KAN-121). spec_09는 csv라 위 확장자 목록 밖이다
    assert len(SPECS) == 13 + 7  # 견적서 7건(quote_01~07, 협력사·단가)을 더했다
    for spec in SPECS:
        blocks = parsers.parse(spec)
        assert blocks, spec.name
        assert len({b["block_id"] for b in blocks}) == len(blocks), spec.name


def test_spec02_length_block_has_sheet_and_cell(parsers: ParserRegistry) -> None:
    blocks = parsers.parse(PROJECT_ROOT / "data" / "specs" / "spec_02_hexbolt_variant.xlsx")
    block = next(b for b in blocks if "L=30mm" in b["text"])
    assert (block["block_id"], block["kind"], block["sheet"], block["cell"]) == ("Sheet1!A4", "kv", "Sheet1", "A4")
    assert block["text"] == "Length: L=30mm"


def test_spec05_has_supplier_part_no_block(parsers: ParserRegistry) -> None:
    blocks = parsers.parse(PROJECT_ROOT / "data" / "specs" / "spec_05_supplier_known.xlsx")
    assert any("HB-0830" in b["text"] for b in blocks)


def test_same_file_gives_same_block_ids(parsers: ParserRegistry) -> None:
    for spec in SPECS:
        assert [b["block_id"] for b in parsers.parse(spec)] == [b["block_id"] for b in parsers.parse(spec)]


def test_pdf_text_and_ruled_table_have_page_blocks(tmp_path: Path, parsers: ParserRegistry) -> None:
    path = _pdf(tmp_path / "spec.pdf")
    blocks = parsers.parse(path)
    assert [(b["block_id"], b["kind"], b["page"], b["text"]) for b in blocks] == [
        ("p1-b1", "text", 1, "Part specification"),
        ("p1-b2", "table_row", 1, "Item=Length | Value=30 mm | Note=nominal"),
    ]
    layout = parsers.layout(path)
    assert len(layout.tables) == 1 and layout.tables[0].block_ids == ["p1-b2"]


def _merged_table_pdf(path: Path) -> Path:
    """선 표: 세로 병합(Material이 Bolt·Flange 두 행을 덮음)과 가로 병합(Washer 행의 Size·Material이 한 칸)."""
    content = (b"30 220 m 270 220 l 270 100 l 30 100 l h S\n"
               b"30 190 m 270 190 l S 30 160 m 200 160 l S 30 130 m 270 130 l S\n"
               b"120 220 m 120 100 l S 200 220 m 200 130 l S\n"
               b"BT /F1 10 Tf 35 200 Td (Item) Tj ET BT /F1 10 Tf 125 200 Td (Size) Tj ET BT /F1 10 Tf 205 200 Td (Material) Tj ET\n"
               b"BT /F1 10 Tf 35 170 Td (Bolt) Tj ET BT /F1 10 Tf 125 170 Td (M12) Tj ET BT /F1 10 Tf 205 155 Td (SUS304) Tj ET\n"
               b"BT /F1 10 Tf 35 140 Td (Flange) Tj ET BT /F1 10 Tf 125 140 Td (M10) Tj ET\n"
               b"BT /F1 10 Tf 35 110 Td (Washer) Tj ET BT /F1 10 Tf 125 110 Td (Spans two columns) Tj ET\n")
    return _write_pdf(path, content)


def test_pdf_vertically_merged_cells_are_filled_and_horizontal_ones_are_not_repeated(
        tmp_path: Path, parsers: ParserRegistry) -> None:
    blocks = parsers.parse(_merged_table_pdf(tmp_path / "merged.pdf"))
    assert [b["text"] for b in blocks if b["kind"] == "table_row"] == [
        "Item=Bolt | Size=M12 | Material=SUS304",
        "Item=Flange | Size=M10 | Material=SUS304",
        "Item=Washer | Size=Spans two columns",
    ]


# ------------------------------------------------------------------ 쪽을 넘는 PDF 표

PDF_HEADER = ["Item", "Size", "Material"]


def _text(x: int, y: int, text: str, size: int = 10) -> bytes:
    return f"BT /F1 {size} Tf {x} {y} Td ({text}) Tj ET\n".encode()


def _ruled_table(rows: list[list[str]], top: int, widths: tuple[int, ...] = (90, 80, 70)) -> bytes:
    """top(위 끝 y)에서 아래로 행 높이 20인 선 표. 칸은 왼쪽 30부터 widths 너비다."""
    left, height = 30, 20
    xs = [left]
    for width in widths:
        xs.append(xs[-1] + width)
    bottom = top - height * len(rows)
    ops = [f"{xs[0]} {top} m {xs[-1]} {top} l {xs[-1]} {bottom} l {xs[0]} {bottom} l h S\n".encode()]
    ops += [f"{xs[0]} {top - height * i} m {xs[-1]} {top - height * i} l S\n".encode() for i in range(1, len(rows))]
    ops += [f"{x} {top} m {x} {bottom} l S\n".encode() for x in xs[1:-1]]
    for i, row in enumerate(rows):
        ops += [_text(x + 5, top - height * i - 15, cell) for x, cell in zip(xs, row, strict=False) if cell]
    return b"".join(ops)


def _intro() -> bytes:
    """본문 글씨 크기를 정하는 문단(10pt, 두 줄이 블록 p1-b1 하나). 제목 판정(본문의 1.2배)의 기준이 된다."""
    return _text(30, 280, "Quotation for fasteners from the supplier") + _text(30, 266, "Prices exclude delivery and tax")


def _two_page_pdf(path: Path, second: bytes) -> Path:
    first = _intro() + _ruled_table([PDF_HEADER, ["Bolt", "M8", "SUS304"], ["Nut", "M8", "SUS304"]], top=240)
    return _write_pdf_pages(path, [first, second])


def _table_rows(blocks: list[Block]) -> list[tuple[str, str]]:
    return [(b["block_id"], b["text"]) for b in blocks if b["kind"] == "table_row"]


def test_pdf_table_continued_on_the_next_page_without_a_header_keeps_every_row(
        tmp_path: Path, parsers: ParserRegistry) -> None:
    """둘째 쪽에 머리글 없이 이어진 행이 앞 표의 머리글로 읽힌다. 쪽 위 머리말(8pt, 제목 아님)은 넘는다."""
    second = _text(30, 285, "Confidential", size=8) + _ruled_table([["Washer", "M8", "SUS304"], ["Pin", "M6", "SUS304"]], top=270)
    layout = parsers.layout(_two_page_pdf(tmp_path / "continued.pdf", second))
    assert _table_rows(layout.blocks) == [
        ("p1-b2", "Item=Bolt | Size=M8 | Material=SUS304"), ("p1-b3", "Item=Nut | Size=M8 | Material=SUS304"),
        ("p2-b2", "Item=Washer | Size=M8 | Material=SUS304"), ("p2-b3", "Item=Pin | Size=M6 | Material=SUS304")]
    assert [(t.header, t.block_ids, t.item_cells) for t in layout.tables] == [
        (PDF_HEADER, ["p1-b2", "p1-b3", "p2-b2", "p2-b3"], ["Bolt", "Nut", "Washer", "Pin"])]


def test_pdf_header_repeated_on_the_next_page_is_not_a_row(tmp_path: Path, parsers: ParserRegistry) -> None:
    second = _ruled_table([PDF_HEADER, ["Washer", "M8", "SUS304"]], top=270)
    layout = parsers.layout(_two_page_pdf(tmp_path / "repeated.pdf", second))
    assert [text for _, text in _table_rows(layout.blocks)] == [
        "Item=Bolt | Size=M8 | Material=SUS304", "Item=Nut | Size=M8 | Material=SUS304",
        "Item=Washer | Size=M8 | Material=SUS304"]
    assert len(layout.tables) == 1 and len(layout.tables[0].block_ids) == 3


def test_pdf_single_row_spilled_to_the_next_page_is_joined(tmp_path: Path, parsers: ParserRegistry) -> None:
    """다음 쪽에 한 행만 넘어가도(그 쪽만 보면 머리글 없는 1행 표) 앞 표의 행이 된다."""
    layout = parsers.layout(_two_page_pdf(tmp_path / "spilled.pdf", _ruled_table([["Washer", "M8", "SUS304"]], top=270)))
    assert _table_rows(layout.blocks)[-1] == ("p2-b1", "Item=Washer | Size=M8 | Material=SUS304")
    assert len(layout.tables) == 1 and layout.tables[0].block_ids[-1] == "p2-b1"


@pytest.mark.parametrize(("second", "why"), [
    (_ruled_table([["Item", "Qty", "Price"], ["Bolt", "200", "310"]], top=270), "품명 머리글이 있는 다른 머리글"),
    (_text(30, 280, "Nut list", size=18) + _ruled_table([["Washer", "M8", "SUS304"], ["Pin", "M6", "SUS304"]], top=260),
     "사이에 제목"),
    (_ruled_table([["Washer", "M8"], ["Pin", "M6"]], top=270, widths=(90, 80)), "칸 수가 다름"),
])
def test_pdf_tables_on_the_next_page_that_do_not_continue_stay_separate(
        tmp_path: Path, parsers: ParserRegistry, second: bytes, why: str) -> None:
    layout = parsers.layout(_two_page_pdf(tmp_path / "separate.pdf", second))
    assert layout.tables[0].block_ids == ["p1-b2", "p1-b3"], why
    assert not any(b["page"] == 2 and b["text"].startswith("Item=Washer") for b in layout.blocks), why


# ------------------------------------------------------------------ 텍스트 분할 규칙

def test_text_split_rules() -> None:
    text = ("# 제목\n\n설명 첫 줄\n설명 둘째 줄\n품명: 육각볼트\n길이 = 30\n\n"
            "| 품명 | 규격 | 비고 |\n| --- | :---: | --- |\n| 볼트 | M8 |  |\n\n"
            "http://example.com 처럼 콜론 뒤에 공백이 없으면 kv가 아니다\nL=30mm")
    assert split_blocks(text) == [
        ("text", "# 제목"),
        ("text", "설명 첫 줄\n설명 둘째 줄"),
        ("kv", "품명: 육각볼트"),
        ("kv", "길이 = 30"),
        ("table_row", "품명=볼트 | 규격=M8"),
        ("text", "http://example.com 처럼 콜론 뒤에 공백이 없으면 kv가 아니다\nL=30mm"),
    ]


def test_cp949_text_is_read(tmp_path: Path, parsers: ParserRegistry) -> None:
    path = tmp_path / "bom.txt"
    path.write_bytes("품명: 육각볼트".encode("cp949"))
    assert parsers.parse(path)[0]["text"] == "품명: 육각볼트"


# ------------------------------------------------------------------ 엑셀 규칙

def test_wide_table_uses_first_row_as_header_and_fills_merged_cells(tmp_path: Path, parsers: ParserRegistry) -> None:
    path = tmp_path / "wide.xlsx"
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "BOM"
    for row in (["품명", "규격", "재질"], ["육각볼트", "M8×30", "SUS304"], [None, "M10×40", "SCM435"]):
        ws.append(row)
    ws.merge_cells("A2:A3")
    book.save(path)
    blocks = parsers.parse(path)
    assert [(b["block_id"], b["kind"], b["text"]) for b in blocks] == [
        ("BOM!A2", "table_row", "품명=육각볼트 | 규격=M8×30 | 재질=SUS304"),
        ("BOM!A3", "table_row", "품명=육각볼트 | 규격=M10×40 | 재질=SCM435"),
    ]


def test_numbers_keep_their_written_form(tmp_path: Path, parsers: ParserRegistry) -> None:
    blocks = parsers.parse(_xlsx(tmp_path / "n.xlsx", {"S": [["Length", 30], ["Pitch", 1.25]]}))
    assert [b["text"] for b in blocks] == ["Length: 30", "Pitch: 1.25"]


def test_defusedxml_is_required(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    import openpyxl.xml

    monkeypatch.setattr(openpyxl.xml, "DEFUSEDXML", False)
    with pytest.raises(RuntimeError, match="defusedxml"):
        ExcelParser(settings.upload)


# ------------------------------------------------------------------ 재시도하지 않는 오류

def _too_many_blocks(tmp_path: Path, settings: Settings) -> Path:
    path = tmp_path / "many.txt"
    path.write_text("\n\n".join(f"문단 {i}" for i in range(settings.upload.max_blocks + 1)), encoding="utf-8")
    return path


def _too_many_sheets(tmp_path: Path, settings: Settings) -> Path:
    sheets = {f"S{i}": [["키", "값"]] for i in range(settings.upload.max_sheets + 1)}
    return _xlsx(tmp_path / "sheets.xlsx", sheets)


def _too_many_rows(tmp_path: Path, settings: Settings) -> Path:
    rows: list[list[object]] = [[f"키{i}", i] for i in range(settings.upload.max_rows_per_sheet + 1)]
    return _xlsx(tmp_path / "rows.xlsx", {"S": rows})


def _text_renamed_xlsx(tmp_path: Path, settings: Settings) -> Path:
    path = tmp_path / "fake.xlsx"
    path.write_text("Item: Hex bolt", encoding="utf-8")
    return path


def _zip_bomb(tmp_path: Path, settings: Settings) -> Path:
    """파일은 작지만 압축을 풀면 상한을 넘는 xlsx."""
    path = _xlsx(tmp_path / "bomb.xlsx", {"S": [["Item", "Hex bolt"]]})
    with zipfile.ZipFile(path, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/media/padding.bin", b"\0" * (settings.upload.max_bytes + 1))
    assert path.stat().st_size < settings.upload.max_bytes
    return path


def _unsupported(tmp_path: Path, settings: Settings) -> Path:
    path = tmp_path / "spec.docx"
    path.write_bytes(b"PK")
    return path


def _broken_pdf(tmp_path: Path, settings: Settings) -> Path:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7\nnot a pdf")
    return path


def _empty(tmp_path: Path, settings: Settings) -> Path:
    path = tmp_path / "empty.md"
    path.write_text("\n\n  \n", encoding="utf-8")
    return path


FAILURES = {
    "블록 301개짜리 txt": (_too_many_blocks, "블록"),
    "시트 6개짜리 xlsx": (_too_many_sheets, "시트"),
    "시트당 행 상한 초과": (_too_many_rows, "행"),
    "확장자만 xlsx인 텍스트": (_text_renamed_xlsx, "ZIP"),
    "압축 폭탄 xlsx": (_zip_bomb, "압축을 푼 크기"),
    "지원하지 않는 확장자": (_unsupported, "지원하지 않는 파일 형식"),
    "손상된 pdf": (_broken_pdf, "PDF 파일을 읽지 못했습니다"),
    "빈 문서": (_empty, "읽을 내용"),
}


@pytest.mark.parametrize("case", list(FAILURES))
def test_limits_and_bad_files_raise_parse_error(case: str, tmp_path: Path, settings: Settings,
                                                parsers: ParserRegistry) -> None:
    make, reason = FAILURES[case]
    with pytest.raises(ParseError, match=reason):
        parsers.parse(make(tmp_path, settings))


def test_file_size_limit(tmp_path: Path, settings: Settings) -> None:
    small = build_parsers(settings.upload.model_copy(update={"max_bytes": 10}), settings.split)
    path = tmp_path / "big.txt"
    path.write_text("품명: 육각볼트입니다", encoding="utf-8")
    with pytest.raises(ParseError, match="파일 크기"):
        small.parse(path)


@pytest.mark.parametrize("case", ["블록 301개짜리 txt", "시트 6개짜리 xlsx", "확장자만 xlsx인 텍스트", "압축 폭탄 xlsx"])
def test_graph_records_failed_with_reason(case: str, tmp_path: Path, settings: Settings, ctx: RegistryContext) -> None:
    make, reason = FAILURES[case]
    path = make(tmp_path, settings)
    graph = build_graph().compile(checkpointer=InMemorySaver())
    review_id = "01JTESTPARSEFAILED00000000"
    with pytest.raises(ParseError):
        service.start_run(graph, ctx, path, review_id=review_id)
    task = require(ctx.ops, "ops").get_review_task(review_id)
    assert task is not None and task["status"] == "failed"
    assert task["failed_reason"].startswith("ParseError:") and reason in task["failed_reason"]
    # CR-012: 계획 단계(분할 확인 판단)가 그래프 앞에서 문서를 읽으므로 읽기 실패는 그래프가 시작되기 전에 난다.
    # 체크포인트가 없으면 retry_run이 문서 입력으로 처음부터(계획 단계부터) 다시 돈다
    assert graph.get_state({"configurable": {"thread_id": review_id}}).next == ()


# ------------------------------------------------------------------ 노드

def test_parse_node_pins_current_version(ctx: RegistryContext) -> None:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    result = service.start_run(graph, ctx, PROJECT_ROOT / "data" / "specs" / "spec_04_flange_inch.md")
    assert result.state["ontology_version"] == require(ctx.ontology, "ontology").current_version()
    assert result.state["blocks"][2]["text"] == "품명: 육각플랜지볼트"


# ------------------------------------------------------------------ 여러 부품 문서의 후보(CR-012 M5·M6)

class PinnedSource:
    """current_version과 load가 다른 버전을 말하는 OntologySource. 입력 버전이 현재 버전을 이기는지, 존재 확인을 하는지 본다."""

    def __init__(self, known: set[str], current: str) -> None:
        self.known, self.current = known, current

    def current_version(self) -> str:
        return self.current

    def load(self, version: str) -> CompiledOntology:
        if version not in self.known:
            raise OntologyVersionNotFound(version)
        return BASE.model_copy(update={"version": version})


@pytest.fixture
def five_blocks(tmp_path: Path) -> Path:
    path = tmp_path / "five.md"
    path.write_text("\n\n".join(f"문단 {n}" for n in range(1, 6)), encoding="utf-8")
    return path


def _run_parse(ctx: RegistryContext, path: Path, **state: object) -> dict[str, object]:
    return parse({"source_path": str(path), **state}, Runtime(context=ctx))  # type: ignore[arg-type]


def test_parse_keeps_all_blocks_without_candidate(ctx: RegistryContext, five_blocks: Path) -> None:
    every = require(ctx.parsers, "parsers").parse(five_blocks)
    assert len(every) == 5
    for extra in ({}, {"candidate_block_ids": [], "common_block_ids": ["b1"]}, {"candidate_block_ids": None}):
        assert _run_parse(ctx, five_blocks, **extra)["blocks"] == every, extra


def test_parse_keeps_own_and_common_blocks_in_source_order(ctx: RegistryContext, five_blocks: Path) -> None:
    every = require(ctx.parsers, "parsers").parse(five_blocks)
    ids = [b["block_id"] for b in every]
    # 입력 순서가 뒤섞여 있어도 원문 순서를 지킨다
    result = _run_parse(ctx, five_blocks, candidate_block_ids=[ids[3], ids[2]], common_block_ids=[ids[0]])
    assert [b["block_id"] for b in result["blocks"]] == [ids[0], ids[2], ids[3]]  # type: ignore[union-attr]
    assert result["blocks"] == [every[0], every[2], every[3]]
    assert set(result) == {"blocks", "ontology_version"}


def test_parse_candidate_without_common_blocks(ctx: RegistryContext, five_blocks: Path) -> None:
    ids = [b["block_id"] for b in require(ctx.parsers, "parsers").parse(five_blocks)]
    result = _run_parse(ctx, five_blocks, candidate_block_ids=ids[1:3])
    assert [b["block_id"] for b in result["blocks"]] == ids[1:3]  # type: ignore[union-attr]


@pytest.mark.parametrize("extra", [{"candidate_block_ids": ["b2", "b99"]}, {"candidate_block_ids": ["b2"], "common_block_ids": ["b99"]}])
def test_parse_unknown_block_id_is_a_non_retried_parse_error(ctx: RegistryContext, five_blocks: Path,
                                                             extra: dict[str, list[str]]) -> None:
    with pytest.raises(ParseError, match="문서 분할 기록과 원본이 맞지 않습니다"):
        _run_parse(ctx, five_blocks, **extra)
    assert is_transient(ParseError("x")) is False  # 재시도 없이 바로 failed


def test_parse_pins_input_version_when_given(ctx: RegistryContext, five_blocks: Path) -> None:
    pinned = dataclasses.replace(ctx, ontology=PinnedSource({"v-old", "v-now"}, current="v-now"))
    assert _run_parse(pinned, five_blocks, ontology_version="v-old")["ontology_version"] == "v-old"
    assert _run_parse(pinned, five_blocks)["ontology_version"] == "v-now"  # 입력이 없으면 지금처럼 현재 버전
    assert _run_parse(pinned, five_blocks, ontology_version=None)["ontology_version"] == "v-now"


def test_parse_input_version_must_exist(ctx: RegistryContext, five_blocks: Path) -> None:
    pinned = dataclasses.replace(ctx, ontology=PinnedSource({"v-now"}, current="v-now"))
    with pytest.raises(OntologyVersionNotFound):
        _run_parse(pinned, five_blocks, ontology_version="v-gone")


# ------------------------------------------------------------------ xlsx EOCD 선검사(CR-006 H46)


def _with_members(path: Path, count: int) -> Path:
    with zipfile.ZipFile(path, "a") as archive:
        for i in range(count):
            archive.writestr(f"xl/media/p{i}.bin", b"")
    return path


def test_xlsx_with_too_many_zip_entries_is_refused_before_opening(tmp_path: Path, settings: Settings,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    path = _xlsx(tmp_path / "many.xlsx", {"S": [["Item", "Hex bolt"]]})
    with zipfile.ZipFile(path) as archive:
        have = len(archive.infolist())
    _with_members(path, settings.upload.max_zip_entries - have + 1)
    opened: list[object] = []
    real = zipfile.ZipFile

    def watch(*args: object, **kwargs: object) -> zipfile.ZipFile:
        opened.append(args[0])
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(zipfile, "ZipFile", watch)
    with pytest.raises(ParseError, match=f"ZIP 항목 {settings.upload.max_zip_entries + 1}개가 상한"):
        ExcelParser(settings.upload).parse(path)
    assert opened == []  # ZipFile을 열기 전에 막았다


def test_xlsx_at_the_entry_limit_is_parsed(tmp_path: Path, settings: Settings) -> None:
    path = _xlsx(tmp_path / "edge.xlsx", {"S": [["Item", "Hex bolt"]]})
    with zipfile.ZipFile(path) as archive:
        have = len(archive.infolist())
    _with_members(path, settings.upload.max_zip_entries - have)
    assert [b["text"] for b in ExcelParser(settings.upload).parse(path)] == ["Item: Hex bolt"]


def _patch_eocd_counts(path: Path, count: int) -> None:
    data = bytearray(path.read_bytes())
    data[-22 + 8:-22 + 12] = count.to_bytes(2, "little") * 2  # 이 디스크·전체 항목 수
    path.write_bytes(bytes(data))


def test_xlsx_with_broken_eocd_keeps_the_existing_message(tmp_path: Path, settings: Settings) -> None:
    path = _xlsx(tmp_path / "broken.xlsx", {"S": [["Item", "Hex bolt"]]})
    _patch_eocd_counts(path, 0xFFFE)  # 항목 수가 중앙 디렉터리 크기와 맞지 않는다
    assert zipfile.is_zipfile(path)
    with pytest.raises(ParseError, match=r"엑셀\(ZIP\) 파일이 아닙니다"):
        ExcelParser(settings.upload).parse(path)


def test_xlsx_understating_its_entry_count_is_caught_after_opening(tmp_path: Path, settings: Settings) -> None:
    path = _xlsx(tmp_path / "liar.xlsx", {"S": [["Item", "Hex bolt"]]})
    with zipfile.ZipFile(path) as archive:
        have = len(archive.infolist())
    _with_members(path, settings.upload.max_zip_entries - have + 1)
    _patch_eocd_counts(path, 1)
    with pytest.raises(ParseError, match="ZIP 항목"):
        ExcelParser(settings.upload).parse(path)


# ------------------------------------------------------------------ xlsx 열기 예외·중앙 디렉터리 시작(후속 R2·R3)


@pytest.mark.parametrize("error", [zipfile.BadZipFile("bad"), ValueError("bad"), OSError("bad"),
                                   NotImplementedError("bad"), EOFError("bad")])
def test_xlsx_zipfile_open_errors_become_not_zip(tmp_path: Path, settings: Settings,
                                                 monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """R3: 선검사를 통과한 뒤 zipfile.ZipFile이 내는 예외는 ParseError(NOT_ZIP)다(500이 아니라 failed로 끝난다)."""
    path = _xlsx(tmp_path / "x.xlsx", {"S": [["Item", "Hex bolt"]]})

    def broken(*args: object, **kwargs: object) -> zipfile.ZipFile:
        raise error

    monkeypatch.setattr(zipfile, "ZipFile", broken)
    with pytest.raises(ParseError, match=r"엑셀\(ZIP\) 파일이 아닙니다"):
        ExcelParser(settings.upload).parse(path)


def test_xlsx_with_a_broken_central_directory_entry_is_not_zip(tmp_path: Path, settings: Settings) -> None:
    """R3 실제 손상: 중앙 디렉터리 첫 항목의 서명을 지우면 EOCD 선검사는 통과하고 ZipFile이 BadZipFile을 낸다."""
    from registry.parsing.zipdir import zip_directory

    path = _xlsx(tmp_path / "cd.xlsx", {"S": [["Item", "Hex bolt"]]})
    data = bytearray(path.read_bytes())
    start = zip_directory(bytes(data)).cd_offset
    data[start:start + 4] = b"XXXX"
    path.write_bytes(bytes(data))
    with pytest.raises(ParseError, match=r"엑셀\(ZIP\) 파일이 아닙니다"):
        ExcelParser(settings.upload).parse(path)


def test_xlsx_start_dir_disagreeing_with_the_precheck_is_not_zip(tmp_path: Path, settings: Settings,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """R2: zipfile이 계산한 중앙 디렉터리 시작이 선검사 값과 다르면(위치 규칙이 바뀐 파이썬 등) 상한을 믿지 않고 거부한다."""
    from dataclasses import replace

    from registry.parsing import excel as excel_module

    path = _xlsx(tmp_path / "shift.xlsx", {"S": [["Item", "Hex bolt"]]})
    real = excel_module.zip_directory
    monkeypatch.setattr(excel_module, "zip_directory", lambda p: replace(real(p), cd_offset=real(p).cd_offset + 1))
    with pytest.raises(ParseError, match=r"엑셀\(ZIP\) 파일이 아닙니다"):
        ExcelParser(settings.upload).parse(path)


def test_spec_xlsx_files_still_parse_after_the_extra_checks(parsers: ParserRegistry) -> None:
    for spec in (p for p in SPECS if p.suffix == ".xlsx"):
        assert parsers.parse(spec)


# ------------------------------------------------------------------ 원문 줄 범위(CR-006 H18, split_spans·decode_text)


def _projection(text: str) -> list[tuple[str, str]]:
    return [(kind, body) for kind, body, _, _ in split_spans(text)]


def test_split_spans_projection_matches_split_blocks_for_every_spec() -> None:
    for spec in (p for p in SPECS if p.suffix in {".md", ".txt"}):
        text, _ = decode_text(spec.read_bytes())
        assert _projection(text) == split_blocks(text), spec.name


SPAN_LINES = ["", " ", "\t", " \t ", chr(0x3000), "\x0c", chr(0x3000) + " ", "| 품명 | 규격 |", "|---|---|",
              "| :--- | ---: |", "| 볼트 | M8 |", "|  |  |", "|", "품명: 육각볼트", "길이 = 30", "L=30mm",
              "설명 줄", "# 제목", "  들여쓴 줄  ", "http://x.y 콜론", "키:값", "a | b"]
SPAN_BREAKS = ["\n", "\r\n", "\r"]


def test_split_spans_projection_matches_split_blocks_on_random_text() -> None:
    import random

    rng = random.Random(20261101)
    for _ in range(2000):
        parts = [rng.choice(SPAN_LINES) for _ in range(rng.randint(0, 14))]
        text = "".join(line + rng.choice(SPAN_BREAKS) for line in parts)
        if rng.random() < 0.5:
            text = text.rstrip("\r\n")
        assert _projection(text) == split_blocks(text), repr(text)


def test_split_spans_line_ranges() -> None:
    text = ("# 제목\r\n\r\n설명 첫 줄\r\n" + chr(0x3000) + "\r\n설명 둘째 줄\r\n품명: 육각볼트\r\n\r\n"
            "| 품명 | 규격 |\r| --- | --- |\r| 볼트 | M8 |\r\n \t \n길이 = 30")
    assert split_spans(text) == [
        ("text", "# 제목", 1, 1),
        ("text", "설명 첫 줄\n설명 둘째 줄", 3, 5),  # 사이의 전각 공백 줄(4)은 문단 경계가 아니고 범위에 든다
        ("kv", "품명: 육각볼트", 6, 6),
        ("table_row", "품명=볼트 | 규격=M8", 10, 10),
        ("kv", "길이 = 30", 12, 12),
    ]
    assert normalized_lines(text)[9] == "| 볼트 | M8 |" and len(normalized_lines(text)) == 12


def test_split_spans_text_block_ranges_cover_their_lines() -> None:
    for spec in (p for p in SPECS if p.suffix in {".md", ".txt"}):
        text, _ = decode_text(spec.read_bytes())
        lines = normalized_lines(text)
        for kind, body, start, end in split_spans(text):
            assert 1 <= start <= end <= len(lines)
            if kind == "text":
                assert body == "\n".join(line.strip() for line in lines[start - 1:end] if line.strip()), spec.name
            elif kind == "kv":
                assert start == end and lines[start - 1].strip() == body, spec.name
            else:  # 표 행은 머리글과 합친 텍스트라 그 줄이 표 행인지만 본다
                assert start == end and lines[start - 1].strip().startswith("|"), spec.name


def test_decode_text_returns_the_encoding_in_parser_order() -> None:
    assert decode_text((chr(0xFEFF) + "품명: 볼트").encode("utf-8")) == ("품명: 볼트", "utf-8-sig")
    assert decode_text("품명: 볼트".encode("cp949")) == ("품명: 볼트", "cp949")
    with pytest.raises(ParseError, match="인코딩"):
        decode_text(b"\xff\xfe\xfa")


def test_text_encoding_literal_matches_parser_encodings() -> None:
    from typing import get_args

    from registry.contracts import TextEncoding
    from registry.parsing.text import ENCODINGS

    assert get_args(TextEncoding) == ENCODINGS


# ------------------------------------------------------------------ 긴 줄(원칙 16, CR-006 H18·H45)
# 상한 안의 텍스트는 길이에 비례하는 시간에 나뉘어야 한다. 키 뒤에 공백이 길게 이어지는 한 줄이 정규식 역추적으로
# 요청 스레드(A-25)와 parse 노드를 묶으면 안 된다. 선형이면 수 밀리초, 2차 역추적이면 수십 초라 제한을 넉넉히 둔다.
LONG_LINE_SECONDS = 1.0


@pytest.mark.parametrize(("line", "kind"), [("a" + " " * 10_000 + "x", "text"), ("a" + " " * 10_000 + "=x", "text"),
                                            ("키" + " " * 10_000 + ":", "text"), ("a" + " " * 10_000 + "= x", "kv")])
def test_long_whitespace_line_splits_in_linear_time(line: str, kind: str) -> None:
    import time

    started = time.perf_counter()
    blocks, spans = split_blocks(line), split_spans(line)
    assert time.perf_counter() - started < LONG_LINE_SECONDS
    assert blocks == [(k, body) for k, body, _, _ in spans] == [(kind, line)]


def test_kv_line_classifies_lines_like_the_original_rule() -> None:
    """역추적을 없앤 KV_LINE이 예전 규칙(키 1~40자, 뒤 공백, ': ' 또는 ' = ', 값)과 같은 줄을 kv로 본다."""
    import random
    import re

    from registry.parsing.text import KV_LINE, MAX_KEY_LENGTH

    original = re.compile(rf"^(?P<key>[^:=|]{{1,{MAX_KEY_LENGTH}}}?)\s*(?::\s+|\s+=\s+)(?P<value>\S.*)$")
    rng = random.Random(20261102)
    for _ in range(20000):
        line = "".join(rng.choice(["a", "키", " ", "\t", chr(0x3000), ":", "=", "|"])
                       for _ in range(rng.randint(0, MAX_KEY_LENGTH + 6)))
        old, new = original.match(line), KV_LINE.match(line)
        assert (old and old.groupdict()) == (new and new.groupdict()), repr(line)


def test_many_paragraphs_get_line_ranges_in_linear_time() -> None:
    """A-25 줄 범위도 문단 수에 비례해야 한다(문단마다 처음부터 줄을 세면 문단 수의 제곱이다). 선형이면 0.1초대다."""
    import time

    count = 100_000
    text = "a\n\n" * count
    started = time.perf_counter()
    spans = split_spans(text)
    assert time.perf_counter() - started < 2 * LONG_LINE_SECONDS
    assert len(spans) == count and spans[-1] == ("text", "a", 2 * count - 1, 2 * count - 1)


# ------------------------------------------------------------------ 희소 셀·병합 범위(원칙 16, 시트당 행 상한)
# 값이 있는 셀이 몇 개뿐인 작은 xlsx가 빈 격자(최대 행 × 최대 열)나 병합 범위 전체를 만들게 하면 안 된다.
# 값 셀 수에 비례하면 수 밀리초이고 격자를 만들면 수십 초·수 GB라 제한을 넉넉히 둔다.
EXCEL_SECONDS = 3.0


def _with_merged_range(path: Path, *refs: str, sheet: int = 1) -> Path:
    """sheet번째 시트 XML의 sheetData 뒤에 병합 범위들을 넣는다(openpyxl로 만들면 만드는 쪽이 범위 전체를 채운다)."""
    member = f"xl/worksheets/sheet{sheet}.xml"
    cells = "".join(f'<mergeCell ref="{ref}"/>' for ref in refs)
    with zipfile.ZipFile(path) as archive:
        items = [(info, archive.read(info)) for info in archive.infolist()]
    assert member in {info.filename for info, _ in items}, member
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for info, data in items:
            if info.filename == member:
                data = data.replace(b"</sheetData>", f'</sheetData><mergeCells count="{len(refs)}">{cells}'
                                    f"</mergeCells>".encode())
            archive.writestr(info, data)
    return path


@pytest.fixture
def refuse_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """열기 전에 거부되는지 본다. 시간을 재지 않고 load_workbook이 불리면 실패하게 한다(KAN-79)."""
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("병합 칸 상한은 openpyxl로 열기 전에 거부해야 한다")

    monkeypatch.setattr(openpyxl, "load_workbook", refuse)


def _merged_cells_parser(settings: Settings, max_merged_cells: int) -> ExcelParser:
    return ExcelParser(settings.upload.model_copy(update={"max_merged_cells": max_merged_cells}))


def test_sparse_xlsx_parses_in_time_proportional_to_its_values(tmp_path: Path, parsers: ParserRegistry) -> None:
    path = tmp_path / "sparse.xlsx"
    book = openpyxl.Workbook()
    book.active["A1"] = "품명"
    book.active.cell(row=20_000, column=200, value="x")
    book.save(path)
    started = time.perf_counter()
    blocks = parsers.parse(path)
    assert time.perf_counter() - started < EXCEL_SECONDS
    assert [(b["block_id"], b["text"]) for b in blocks] == [("Sheet!A1", "품명"), ("Sheet!A20000", "x")]


def test_xlsx_merged_range_over_the_row_limit_is_refused_quickly(tmp_path: Path, settings: Settings,
                                                                 parsers: ParserRegistry) -> None:
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["품명"]]}), "A1:AX20000")
    assert settings.upload.max_rows_per_sheet < 20_000
    started = time.perf_counter()
    with pytest.raises(ParseError, match="행"):
        parsers.parse(path)
    assert time.perf_counter() - started < EXCEL_SECONDS


def test_xlsx_merged_range_within_the_row_limit_still_fills_its_cells(tmp_path: Path,
                                                                      parsers: ParserRegistry) -> None:
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["품명", "규격"], ["볼트", "M8"], [None, "M10"]]}),
                              "A2:A3")
    assert [b["text"] for b in parsers.parse(path)] == ["품명: 규격", "볼트: M8", "볼트: M10"]


def test_xlsx_wide_merged_range_within_the_row_limit_is_refused_before_opening(tmp_path: Path, settings: Settings,
                                                                               parsers: ParserRegistry,
                                                                               refuse_open: None) -> None:
    """A1:XFD500(4.8KB 파일, 약 819만 칸)은 시트당 행 상한(500) 안이라 행 검사를 지나므로 칸 합계가 막는다(m3, KAN-79)."""
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["품명"]]}), "A1:XFD500")
    assert 500 <= settings.upload.max_rows_per_sheet and 500 * 16_384 > settings.upload.max_merged_cells
    with pytest.raises(ParseError, match="칸 8,192,000개가 파일 상한"):
        parsers.parse(path)


def test_xlsx_with_full_row_merged_titles_still_parses(tmp_path: Path, settings: Settings,
                                                       parsers: ParserRegistry) -> None:
    """엑셀에서 줄 전체를 골라 병합한 제목 줄(A1:XFD1, 16,384칸)이 여러 개인 정상 파일은 통과한다(KAN-79 상한 근거)."""
    refs = [f"A{r}:XFD{r}" for r in range(1, 6)]
    assert len(refs) * 16_384 <= settings.upload.max_merged_cells
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["제목"], [], [], [], [], ["품명", "볼트"]]}), *refs)
    assert [b["text"] for b in parsers.parse(path)] == ["제목=품명 | 제목=볼트"]


@pytest.mark.parametrize("limit, refused", [(2, False), (1, True)])
def test_xlsx_merged_cells_at_the_limit_pass_and_above_it_are_refused(limit: int, refused: bool, tmp_path: Path,
                                                                     settings: Settings) -> None:
    """A2:A3은 2칸이다. 합계가 상한과 같으면 통과하고 넘으면 거부한다."""
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["품명", "규격"], ["볼트", "M8"], [None, "M10"]]}),
                              "A2:A3")
    parser = _merged_cells_parser(settings, limit)
    if refused:
        with pytest.raises(ParseError, match="칸 2개가 파일 상한 1개"):
            parser.parse(path)
    else:
        assert [b["text"] for b in parser.parse(path)] == ["품명: 규격", "볼트: M8", "볼트: M10"]


def test_xlsx_merged_cells_are_summed_across_sheets(tmp_path: Path, settings: Settings, refuse_open: None) -> None:
    """시트마다 상한 아래(4칸 ≤ 7)여도 파일 합계(8칸)가 넘으면 거부한다. 시트 수는 연 뒤에 검사하므로 시트를 늘려 우회하지 못한다."""
    path = _xlsx(tmp_path / "merged.xlsx", {"S": [["품명"]], "T": [["규격"]]})
    path = _with_merged_range(_with_merged_range(path, "A1:B2", sheet=1), "A1:B2", sheet=2)
    with pytest.raises(ParseError, match="칸 8개가 파일 상한 7개"):
        _merged_cells_parser(settings, 7).parse(path)


def test_xlsx_overlapping_merged_ranges_are_counted_each(tmp_path: Path, settings: Settings,
                                                         refuse_open: None) -> None:
    """겹치는 병합 범위도 openpyxl이 범위마다 칸을 만들므로 범위마다 더한다(합집합이 아니다)."""
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["품명"]]}), "A1:B2", "A1:B2")
    with pytest.raises(ParseError, match="칸 8개가 파일 상한 7개"):
        _merged_cells_parser(settings, 7).parse(path)


@pytest.mark.parametrize("ref", ["A:A", "1:3"])
def test_xlsx_with_an_unbounded_merged_range_is_a_parse_error(ref: str, tmp_path: Path,
                                                              parsers: ParserRegistry) -> None:
    """openpyxl이 열 수 없는 병합 범위(열·행 전체)는 TypeError로 새지 않고 재시도하지 않는 ParseError다."""
    path = _with_merged_range(_xlsx(tmp_path / "merged.xlsx", {"S": [["품명"]]}), ref)
    with pytest.raises(ParseError):
        parsers.parse(path)
