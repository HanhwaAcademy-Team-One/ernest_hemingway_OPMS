"""01 parse와 파서(PRD Step 4). 상한·형식 오류는 ParseError이고, 그래프로 돌리면 status=failed와 이유가 남는다."""

from __future__ import annotations

import zipfile
from pathlib import Path

import openpyxl
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import PROJECT_ROOT, Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.parsing.base import ParseError, ParserRegistry, build_parsers
from registry.parsing.excel import ExcelParser
from registry.parsing.text import split_blocks

SPECS = sorted(p for p in (PROJECT_ROOT / "data" / "specs").iterdir() if p.suffix in {".md", ".txt", ".xlsx"})


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload)


def _xlsx(path: Path, sheets: dict[str, list[list[object]]]) -> Path:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        ws = book.create_sheet(title)
        for row in rows:
            ws.append(row)
    book.save(path)
    return path


# ------------------------------------------------------------------ 사양서 8건

def test_every_spec_yields_blocks(parsers: ParserRegistry) -> None:
    assert len(SPECS) == 8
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
    path = tmp_path / "spec.pdf"
    path.write_bytes(b"%PDF-1.7")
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
    "빈 문서": (_empty, "읽을 내용"),
}


@pytest.mark.parametrize("case", list(FAILURES))
def test_limits_and_bad_files_raise_parse_error(case: str, tmp_path: Path, settings: Settings,
                                                parsers: ParserRegistry) -> None:
    make, reason = FAILURES[case]
    with pytest.raises(ParseError, match=reason):
        parsers.parse(make(tmp_path, settings))


def test_file_size_limit(tmp_path: Path, settings: Settings) -> None:
    small = build_parsers(settings.upload.model_copy(update={"max_bytes": 10}))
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
    assert graph.get_state({"configurable": {"thread_id": review_id}}).next == ("parse",)  # 이어 실행하면 parse부터


# ------------------------------------------------------------------ 노드

def test_parse_node_pins_current_version(ctx: RegistryContext) -> None:
    graph = build_graph().compile(checkpointer=InMemorySaver())
    result = service.start_run(graph, ctx, PROJECT_ROOT / "data" / "specs" / "spec_04_flange_inch.md")
    assert result.state["ontology_version"] == require(ctx.ontology, "ontology").current_version()
    assert result.state["blocks"][2]["text"] == "품명: 육각플랜지볼트"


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
