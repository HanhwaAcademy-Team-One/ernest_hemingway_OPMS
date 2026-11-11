"""시연용 대량 사양서 data/samples/bulk(KAN-130 S8)와 생성 스크립트 scripts/gen_demo_bulk.py 검사.

LLM·Neo4j·Docker 없이 돈다. 파일은 커밋된 것을 읽고, 업로드 정책 → 파서 → 분할 계획(실제 온톨로지 ontology/)까지를 부른다.
분류·추출은 LLM이 하므로 '예상 결과'는 여기서 검증하지 못한다. 대신 중복 판정(신규·확정·의심)은 파이프라인의 similarity.py로
스크립트가 계산한 기대와 맞는지 교차 검사한다.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import openpyxl
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology
from registry.parsing.base import DocLayout, ParseError, ParserRegistry, build_parsers
from registry.similarity import dedupe_scope, score_candidates
from registry.split import SplitProposal, auto_decision, needs_confirmation, propose
from registry.uploads.policy import check_document
from tests.conftest import TEST_ENV

BULK = PROJECT_ROOT / "data" / "samples" / "bulk"
SCRIPT = PROJECT_ROOT / "scripts" / "gen_demo_bulk.py"
README = BULK / "README.md"
SAMPLES_README = PROJECT_ROOT / "data" / "samples" / "README.md"

# 정상 처리 파일: 이름 → (형식, 후보 수). 후보 수는 분할 계획의 결과이고 README 표와 같다(바꾸면 README도 고친다)
NORMAL = {
    "B01_new_hex_bolts_clean.csv": 50,
    "B02_variants_and_duplicates.xlsx": 46,
    "B03_rule_warnings_and_errors.pdf": 45,
    "B04_nuts_pitch_and_pairs.csv": 46,  # KAN-131: 강도 등급이 핵심 속성이 되어 신규 너트 후보가 늘었다
    "B05_washers_units_and_tooth.xlsx": 46,
    "B06_supplier_part_numbers.xlsx": 49,
    "B07_unknown_classes_proposal.md": 48,
    "B08_mixed_quote_with_non_parts.pdf": 48,
    "B09_ambiguous_missing_odd_values.txt": 45,
    "B10_security_and_odd_input.csv": 45,
}
FAILING = {
    "F1_fail_over_candidate_limit.csv": "후보 상한 초과",
    "F2_fail_not_a_spec_notice.txt": "사양서가 아님",
    "F3_fail_corrupt_workbook.xlsx": "손상 파일",
    "F4_fail_scanned_no_text.pdf": "글자 층 없음",
}
FORMATS = {"csv": 3, "xlsx": 3, "pdf": 2, "txt": 1, "md": 1}  # 정상 파일의 형식 구성
EXPECTED_TOTAL = sum(NORMAL.values())


@pytest.fixture(scope="module")
def cfg() -> Settings:
    """운영 기본 설정(settings.yaml). 분할 자동 확정이 켜져 있다."""
    return load_settings(environ=TEST_ENV, dotenv_path=None)


@pytest.fixture(scope="module")
def snapshot(cfg: Settings) -> CompiledOntology:
    return compile_ontology(PROJECT_ROOT / "ontology", issue_levels=cfg.issue_levels)


@pytest.fixture(scope="module")
def parsers(cfg: Settings) -> ParserRegistry:
    return build_parsers(cfg.upload, cfg.split)


@pytest.fixture(scope="module")
def gen() -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("gen_demo_bulk", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["gen_demo_bulk"] = module  # dataclass가 모듈을 찾는다
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("gen_demo_bulk", None)


@pytest.fixture(scope="module")
def docs(gen: ModuleType) -> dict[str, Any]:
    return {doc.name: doc for doc in (build() for build in gen.BUILDERS)}


def proposal_of(parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings, name: str) -> tuple[DocLayout, SplitProposal]:
    layout = parsers.layout(BULK / name)
    return layout, propose(layout, snapshot, cfg.split, "demo-bulk")


# ---------------------------------------------------------------- ① 파일 목록·형식·크기


def test_bulk_folder_has_exactly_the_planned_files() -> None:
    names = {p.name for p in BULK.iterdir() if p.is_file()}
    assert names == {*NORMAL, *FAILING, "README.md"}


def test_normal_files_mix_the_planned_formats() -> None:
    counted: dict[str, int] = {}
    for name in NORMAL:
        counted[name.rsplit(".", 1)[1]] = counted.get(name.rsplit(".", 1)[1], 0) + 1
    assert counted == FORMATS


@pytest.mark.parametrize("name", [*NORMAL, *FAILING])
def test_files_are_small_and_not_empty(name: str, cfg: Settings) -> None:
    size = (BULK / name).stat().st_size
    assert 0 < size <= cfg.upload.max_bytes
    assert size <= 1_000_000  # 저장소에 커밋하는 시연 파일이라 작게 둔다


# ---------------------------------------------------------------- ② 업로드 정책 통과, 후보 수 ≤ 50, 합계 ≥ 100


@pytest.mark.parametrize("name", [*NORMAL, *FAILING])
def test_every_file_passes_the_upload_policy(name: str, cfg: Settings) -> None:
    """실패 파일도 업로드는 통과한다(거부되어 문서가 만들어지지 않으면 '실패 시연'이 되지 않는다)."""
    path = BULK / name
    assert check_document(path.name, path.read_bytes(), cfg.upload) == name.rsplit(".", 1)[1]
    assert len(name) <= cfg.upload.max_name_chars


@pytest.mark.parametrize("name", NORMAL)
def test_normal_files_split_into_the_expected_number_of_candidates(
        name: str, parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings) -> None:
    layout, proposal = proposal_of(parsers, snapshot, cfg, name)
    assert proposal.recommended == "table_rows" and proposal.split is not None
    assert len(proposal.split.candidates) == NORMAL[name] <= cfg.split.max_candidates
    assert len(layout.tables) == 1 and len(layout.blocks) <= cfg.upload.max_blocks
    # 후보는 표 행 하나씩이고 서로 블록을 나눠 갖지 않는다
    owned = [bid for c in proposal.split.candidates for bid in c.block_ids]
    assert len(owned) == len(set(owned)) == NORMAL[name]


@pytest.mark.parametrize("name", NORMAL)
def test_normal_files_are_split_automatically_without_waiting_for_a_person(
        name: str, parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings) -> None:
    _, proposal = proposal_of(parsers, snapshot, cfg, name)
    assert needs_confirmation(proposal) and proposal.reasons == ["multiple_candidates"]  # 애매함 없이 여러 후보로 나뉜다
    decision = auto_decision(proposal, cfg.split)
    assert decision is not None and decision.decision.action == "split" and not decision.resolved_ambiguity


def test_normal_total_is_at_least_one_hundred_and_matches_the_readme() -> None:
    assert EXPECTED_TOTAL >= 100
    assert max(NORMAL.values()) <= 50


def test_candidate_limit_boundary_is_shown_by_b01_and_f1(cfg: Settings) -> None:
    """B01은 정확히 상한(50)이라 통과하고 F1은 하나 더(51)라 문서 전체가 실패한다."""
    assert NORMAL["B01_new_hex_bolts_clean.csv"] == cfg.split.max_candidates


# ---------------------------------------------------------------- PDF: 쪽을 넘는 표(KAN-116)


@pytest.mark.parametrize("name", ["B03_rule_warnings_and_errors.pdf", "B08_mixed_quote_with_non_parts.pdf"])
def test_pdf_tables_span_pages_and_are_joined(name: str, parsers: ParserRegistry) -> None:
    layout = parsers.layout(BULK / name)
    assert layout.extra_signals["pages"] >= 2
    assert len(layout.tables) == 1  # 쪽마다 따로 찾은 표를 한 표로 이었다
    rows = [b for b in layout.blocks if b["kind"] == "table_row"]
    assert {b["page"] for b in rows} >= {1, 2}  # 행이 둘 이상의 쪽에 있다
    assert layout.tables[0].item_col == 1  # 품명 칸


def test_b08_non_part_rows_with_a_name_are_candidates_but_blank_name_rows_are_not(
        parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings) -> None:
    layout, proposal = proposal_of(parsers, snapshot, cfg, "B08_mixed_quote_with_non_parts.pdf")
    assert proposal.split is not None
    labels = [c.label for c in proposal.split.candidates]
    assert sum("소계" in label for label in labels) == 3 and any("합계" in label for label in labels)
    table_rows = [b for b in layout.blocks if b["kind"] == "table_row"]
    assert len(table_rows) == len(labels) + 3  # 이름 칸이 빈 비고 행 3개는 후보가 아니라 공통 블록
    candidate_ids = {bid for c in proposal.split.candidates for bid in c.block_ids}
    common = [b["text"] for b in table_rows if b["block_id"] not in candidate_ids]
    assert len(common) == 3 and all(text.startswith("비고=※") for text in common)


# ---------------------------------------------------------------- 파서가 읽은 형식별 특징


def test_b04_is_a_cp949_semicolon_csv(parsers: ParserRegistry) -> None:
    layout = parsers.layout(BULK / "B04_nuts_pitch_and_pairs.csv")
    assert layout.extra_signals["encoding"] == "cp949" and layout.extra_signals["delimiter"] == ";"


@pytest.mark.parametrize("name", ["B02_variants_and_duplicates.xlsx", "B05_washers_units_and_tooth.xlsx", "B06_supplier_part_numbers.xlsx"])
def test_multi_sheet_workbooks_have_one_part_table(name: str, parsers: ParserRegistry, cfg: Settings) -> None:
    """시트가 여럿이어도 부품 목록 표는 하나다(둘 이상이면 어느 표로 나눌지 몰라 나누지 않는다)."""
    book = openpyxl.load_workbook(BULK / name, read_only=True)
    try:
        assert 3 <= len(book.sheetnames) <= cfg.upload.max_sheets
    finally:
        book.close()
    assert len(parsers.layout(BULK / name).tables) == 1


def test_b10_multiline_cells_stay_in_one_candidate(parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings) -> None:
    layout, proposal = proposal_of(parsers, snapshot, cfg, "B10_security_and_odd_input.csv")
    text = "\n".join(b["text"] for b in layout.blocks)
    assert text.count("이 줄도 같은 칸이다") == 1 and proposal.split is not None  # 보안 행은 종류별 대표만 남겼다(등록 통과 70%)


# ---------------------------------------------------------------- ③ 실패 파일 재현


def test_f1_fails_at_planning_with_the_candidate_limit(parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings) -> None:
    layout = parsers.layout(BULK / "F1_fail_over_candidate_limit.csv")  # 파서는 통과한다(블록 수 상한 안)
    assert len(layout.tables[0].block_ids) == cfg.split.max_candidates + 1
    with pytest.raises(ParseError, match=rf"후보 {cfg.split.max_candidates + 1}개가 상한 {cfg.split.max_candidates}개를 넘습니다"):
        propose(layout, snapshot, cfg.split, "demo-bulk")


def test_f2_plans_as_a_single_candidate_and_fails_later_in_map_class(
        parsers: ParserRegistry, snapshot: CompiledOntology, cfg: Settings) -> None:
    """부품 값이 없는 안내문: 계획 단계는 통과한다(후보 1개). 실패는 LLM이 필요한 map_class에서 나므로 여기서는 계획까지만 본다.
    map_class의 비사양서 실패(KAN-119)는 test_non_spec_failure와 data/gold spec_07·sample_24가 같은 형태를 검증한다."""
    layout, proposal = proposal_of(parsers, snapshot, cfg, "F2_fail_not_a_spec_notice.txt")
    assert proposal.recommended == "single" and not needs_confirmation(proposal)
    assert all(b["kind"] != "table_row" for b in layout.blocks) and not layout.tables
    assert len(layout.blocks) >= 6  # 긴 안내문(문단 여러 개)


def test_f3_fails_in_the_parser_not_in_the_upload_policy(parsers: ParserRegistry, cfg: Settings) -> None:
    path = BULK / "F3_fail_corrupt_workbook.xlsx"
    assert path.read_bytes().startswith(b"PK\x03\x04")  # 업로드 정책의 xlsx 매직은 통과한다
    with pytest.raises(ParseError, match="엑셀\\(ZIP\\) 파일이 아닙니다"):
        parsers.layout(path)


def test_f4_scanned_pdf_has_no_text_layer(parsers: ParserRegistry) -> None:
    path = BULK / "F4_fail_scanned_no_text.pdf"
    assert path.read_bytes().startswith(b"%PDF-")
    with pytest.raises(ParseError, match="읽을 내용이 없습니다"):
        parsers.layout(path)


@pytest.fixture
def graph() -> service.Graph:
    return build_graph().compile(checkpointer=InMemorySaver())


def started_failure(graph: service.Graph, ctx: RegistryContext, name: str) -> dict[str, Any]:
    """파일을 업로드 정책 뒤 서비스로 올려 시작한다: 계획 단계에서 예외가 나고 그 검토 건이 failed가 된다."""
    ctx = dataclasses.replace(ctx, settings=load_settings(environ=TEST_ENV, dotenv_path=None))  # 운영 기본 설정
    data = (BULK / name).read_bytes()
    review_id, _ = service.register_upload(ctx, data, ext=name.rsplit(".", 1)[1], filename=name, status="uploaded",
                                           supplier=None, supplier_part_no=None)
    with pytest.raises(ParseError):
        service.start_document(graph, ctx, review_id)
    task = require(ctx.ops, "ops").get_review_task(review_id)
    assert task is not None
    return dict(task)


@pytest.mark.parametrize(("name", "reason"), [
    ("F1_fail_over_candidate_limit.csv", "상한"),
    ("F3_fail_corrupt_workbook.xlsx", "엑셀(ZIP) 파일이 아닙니다"),
    ("F4_fail_scanned_no_text.pdf", "읽을 내용이 없습니다"),
])
def test_uploaded_failing_files_end_as_failed_reviews_with_a_reason(
        name: str, reason: str, graph: service.Graph, ctx: RegistryContext) -> None:
    task = started_failure(graph, ctx, name)
    assert task["status"] == "failed" and reason in task["failed_reason"]
    assert task["candidate_no"] is None  # 형제 검토 건이 생기지 않았다(문서 전체가 실패)


# ---------------------------------------------------------------- 중복 판정 교차 검사(파이프라인 similarity.py)


def pipeline_matches(gen: ModuleType, snapshot: CompiledOntology, cfg: Settings, code: str, props: dict[str, Any]) -> list[dict[str, Any]]:
    """dedupe 노드와 같은 방식(계열·blocking 조회 → score_candidates)으로 시드 품번을 찾는다."""
    values = {key: {"value": value, "candidates": None} for key, value in props.items()}
    scope = dedupe_scope(snapshot, code, values)
    assert scope is not None
    family = set(snapshot.descendants(scope.family_root))
    found = [{"part_no": p["part_no"], "class_code": p["class"], "values": p["props"]} for p in gen.SEED
             if p["class"] in family and snapshot.blocking_key(p["class"], p["props"]) == scope.blocking_key]
    return list(score_candidates(snapshot, code, values, found, cfg=cfg.dedupe, decimal_places=cfg.normalize.decimal_places))


@pytest.mark.parametrize("name", ["B01_new_hex_bolts_clean.csv", "B02_variants_and_duplicates.xlsx", "B04_nuts_pitch_and_pairs.csv",
                                  "B05_washers_units_and_tooth.xlsx"])
def test_script_expectations_for_duplicates_match_the_pipeline_similarity(
        name: str, gen: ModuleType, docs: dict[str, Any], snapshot: CompiledOntology, cfg: Settings) -> None:
    """'신규·확정 중복·의심 중복'은 LLM이 값을 맞게 읽었다는 전제에서 파이프라인 dedupe가 내는 판정과 같아야 한다."""
    checked = 0
    for row in docs[name].rows:
        if row.props is None or not row.intent.startswith(("신규", "확정 중복", "의심 중복")):
            continue
        found = pipeline_matches(gen, snapshot, cfg, row.code, row.props)
        if row.intent.startswith("신규"):
            assert not found, (row.cells, found)
        elif row.intent.startswith("확정 중복"):
            assert found and found[0]["verdict"] == "confirmed" and found[0]["part_no"] in row.note, (row.cells, found)
        else:
            assert found and found[0]["verdict"] == "suspected", (row.cells, found)
            assert (len(found) > 1) == ("후보 여럿" in row.intent), (row.cells, found)
        checked += 1
    assert checked >= 30


def test_b02_has_each_duplicate_kind(docs: dict[str, Any]) -> None:
    intents = [r.intent for r in docs["B02_variants_and_duplicates.xlsx"].rows]
    # 중복 행은 종류별 대표만 남겼다(등록 통과 비중 70%). 종류가 하나도 빠지지 않았는지만 본다
    assert intents.count("확정 중복") >= 4 and intents.count("의심 중복") >= 2 and intents.count("의심 중복(후보 여럿)") >= 1
    notes = " ".join(r.note for r in docs["B02_variants_and_duplicates.xlsx"].rows)
    assert "허용 오차 안" in notes and "허용 오차 밖" in notes


# ---------------------------------------------------------------- 시드·온톨로지에서 파생한 값

def test_script_does_not_hardcode_part_numbers_or_class_branches() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert re.search(r"P-\d{11}", text) is None  # 품번은 시드에서 읽는다
    assert re.search(r"[\"']DH-0620[\"']", text) is None  # 협력사 품번도 시드에서 읽는다


def test_b07_uses_only_classes_missing_from_the_ontology(gen: ModuleType, snapshot: CompiledOntology) -> None:
    codes = {family["code"] for family in gen.FAMILIES}
    existing = {leaf["class_code"] for leaf in snapshot.leaf_classes()} | set(snapshot.classes)
    assert codes and not codes & existing
    similar = {row[-1] for row in gen.SIMILAR_ROWS}
    assert similar <= existing  # 모호한 행이 닮은 클래스는 실제로 있다


def test_normal_files_mostly_pass_registration(gen: ModuleType, docs: dict[str, Any]) -> None:
    """정상 파일의 등록 통과 행(신규·정상 기대, 사람 확인 표지 없음)이 전체의 70% 이상이다(자동등록 시연이 검토로 막히지 않게)."""
    rows = [r for name in NORMAL for r in docs[name].rows]
    passed = sum(gen.passes(r.intent) for r in rows)
    assert passed / len(rows) >= gen.PASS_TARGET, (passed, len(rows))
    for name in NORMAL:  # 어느 파일도 절반 아래로 내려가지 않는다
        share = sum(gen.passes(r.intent) for r in docs[name].rows) / len(docs[name].rows)
        assert share >= 0.5, (name, share)


def test_b06_uses_supplier_part_numbers_from_the_seed(gen: ModuleType, docs: dict[str, Any]) -> None:
    owned = {sp["supplier_part_no"] for p in gen.SEED for sp in p.get("supplier_parts", []) if sp["supplier"] == "SupplierD"}
    cells = {row.cells[8] for row in docs["B06_supplier_part_numbers.xlsx"].rows}  # NO 다음 8번째 칸이 협력사 품번
    assert len(owned & cells) >= 2 and any("DH-9001" == c for c in cells)  # 같은 새 협력사 품번이 두 번(시드 번호는 대표만)
    assert sum(row.cells[8] == "DH-9001" for row in docs["B06_supplier_part_numbers.xlsx"].rows) == 2


# ---------------------------------------------------------------- ④ 생성 스크립트 재현성


def test_regenerating_gives_the_same_bytes_for_non_pdf_files(gen: ModuleType, docs: dict[str, Any]) -> None:
    compared = 0
    for name, doc in docs.items():
        content = gen.render(doc)
        if isinstance(content, str):  # PDF는 Chrome이 만든다(메타 정보가 매번 달라 바이트로 비교하지 않는다)
            assert name.endswith(".pdf") and (BULK / name).read_bytes().startswith(b"%PDF-")
            continue
        assert content == (BULK / name).read_bytes(), name
        compared += 1
    assert compared == len(NORMAL) + len(FAILING) - 3  # PDF 3개(B03·B08·F4)를 뺀 나머지


def test_main_writes_the_same_files_with_skip_pdf(gen: ModuleType, tmp_path: Path) -> None:
    assert gen.main(["--out", str(tmp_path), "--skip-pdf"]) == 0
    written = {p.name for p in tmp_path.iterdir()}
    assert written == {n for n in [*NORMAL, *FAILING] if not n.endswith(".pdf")}
    for name in written:
        assert (tmp_path / name).read_bytes() == (BULK / name).read_bytes(), name


def test_pdf_text_comes_from_the_same_rows_as_the_generator(gen: ModuleType, docs: dict[str, Any], parsers: ParserRegistry) -> None:
    """커밋된 PDF를 파서로 읽은 표 행의 품명이 생성 스크립트의 행과 같다(PDF를 다시 만들지 않고 커밋본을 읽는다)."""
    for name in ("B03_rule_warnings_and_errors.pdf", "B08_mixed_quote_with_non_parts.pdf"):
        rows = [b["text"] for b in parsers.layout(BULK / name).blocks if b["kind"] == "table_row" and "품명=" in b["text"]]
        names = [row.cells[1] for row in docs[name].rows]
        assert len(rows) == len(names)
        assert all(f"품명={item}" in text for item, text in zip(names, rows, strict=True))


def test_generator_reports_missing_chrome_clearly(gen: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHROME_BIN", raising=False)
    with pytest.raises(SystemExit, match="--skip-pdf"):
        gen.find_chrome(lambda _path: False)
    monkeypatch.setenv("CHROME_BIN", "/custom/chrome")
    assert gen.find_chrome(lambda path: path == "/custom/chrome") == "/custom/chrome"


# ---------------------------------------------------------------- ⑤ 개인·회사 식별 정보 없음

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<![\d-])(?:\+82[- ]?)?0\d{1,2}[-. ]\d{3,4}[-. ]\d{4}(?![\d-])")
RRN = re.compile(r"\d{6}-[1-4]\d{6}")
URL = re.compile(r"https?://[^\s\"')]+")


def texts_of(path: Path, parsers: ParserRegistry) -> list[str]:
    if path.suffix == ".xlsx":
        try:
            book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:  # F3은 일부러 손상시킨 파일
            return []
        try:
            return [str(c) for sheet in book.worksheets for row in sheet.iter_rows(values_only=True) for c in row if c is not None]
        finally:
            book.close()
    if path.suffix == ".pdf":
        try:
            return [b["text"] for b in parsers.layout(path).blocks]
        except ParseError:
            return []
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return [data.decode(encoding)]
        except UnicodeDecodeError:
            continue
    raise AssertionError(path.name)


@pytest.mark.parametrize("name", [*NORMAL, *FAILING, "README.md"])
def test_files_have_no_email_phone_or_resident_numbers(name: str, parsers: ParserRegistry) -> None:
    for text in texts_of(BULK / name, parsers):
        assert not EMAIL.search(text), (name, EMAIL.search(text))
        assert not PHONE.search(text), (name, PHONE.search(text))
        assert not RRN.search(text), (name, RRN.search(text))
        for url in URL.findall(text):
            assert ".invalid" in url or "claude" in url or "example" in url, (name, url)  # 실제 주소를 넣지 않았다


def test_every_normal_file_says_it_is_virtual_data(parsers: ParserRegistry) -> None:
    """파일 안에 '가상'이라고 밝힌 문구가 있다(실제 거래 자료로 오해하지 않게)."""
    for name in NORMAL:
        joined = "\n".join(texts_of(BULK / name, parsers))
        assert "가상" in joined, name


# ---------------------------------------------------------------- README와 기존 안내


def test_bulk_readme_lists_every_file_with_its_candidate_count() -> None:
    text = README.read_text(encoding="utf-8")
    for name, count in NORMAL.items():
        row = next((line for line in text.splitlines() if line.startswith("|") and name in line), None)
        assert row is not None, name
        assert f"| {count} |" in row, (name, row)
    for name in FAILING:
        assert any(line.startswith("|") and name in line for line in text.splitlines()), name
    assert f"정상 처리 파일 합계 {EXPECTED_TOTAL}건" in text
    for must in ("registry run", "묶음 업로드", "OPENAI_API_KEY", "seed load", "data/demo_seed", "sample_01", "--skip-pdf"):
        assert must in text, must


def test_samples_readme_points_to_the_bulk_readme_and_keeps_the_28_samples() -> None:
    text = SAMPLES_README.read_text(encoding="utf-8")
    assert "bulk/README.md" in text
    assert len(re.findall(r"^\| sample_\d\d_", text, flags=re.MULTILINE)) == 28
