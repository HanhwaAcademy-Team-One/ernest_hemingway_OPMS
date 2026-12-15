"""문서 분할 규칙(CR-012 3.3절, 7.1절 '분할·품명 칸·속성 겹침·제목 범위·표시 이름·회귀(분할)').

문서는 tmp_path 파일로 쓰고 실제 파서(TextParser·CsvParser·ExcelParser)의 layout을 거쳐 분할을 돌린다(파서와 분할이 맞물리는지).
규칙이 필요한 테스트는 tests/fixtures/ontology를 컴파일한 BASE 스냅샷을 쓴다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pytest

from registry.config import PROJECT_ROOT, Settings, SplitSettings
from registry.parsing.base import DocLayout, ParseError, ParserRegistry, build_parsers
from registry.parsing.text import TextParser
from registry.split import DocPlan, SplitDecision, SplitProposal, decide, needs_confirmation, plan_candidates, propose
from registry.split.rules import candidate_label
from tests.ontology_util import BASE

VERSION = "test-v1"
DATA = PROJECT_ROOT / "data"
MULTI_SPECS = ("spec_09_mixed_table.csv", "spec_10_mixed_sections.md")  # 여러 부품 사양서(CR-012 gold). 나머지는 모두 single
CORPUS = sorted(p for d in ("specs", "samples") for p in (DATA / d).iterdir()
                if p.suffix in {".md", ".txt", ".xlsx"} and p.name != "README.md" and p.name not in MULTI_SPECS)


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


@pytest.fixture
def cfg(settings: Settings) -> SplitSettings:
    return settings.split


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def proposal_of(parsers: ParserRegistry, cfg: SplitSettings, path: Path) -> SplitProposal:
    return propose(parsers.layout(path), BASE, cfg, VERSION)


def texts(proposal: SplitProposal, ids: list[str]) -> list[str]:
    by_id = {b.block_id: b.text for b in proposal.blocks}
    return [by_id[i] for i in ids]


MIXED_TABLE = """협력사: 한빛정밀

| 품명 | 규격 | 길이 | 재질 |
| --- | --- | --- | --- |
| 육각볼트 | M10 | 50 | SUS304 |
| 육각플랜지볼트 | M8 | 30 | SUS304 |
| 스프링핀 | M8 |  | SUS304 |
|  | 비고 |  | 전 품목 SUS304 |
| 합계 | 3종 |  |  |
"""

MIXED_SECTIONS = """# 견적 발췌

협력사: 한빛정밀
전 품목 재질 SUS304

## 육각볼트 M10

나사 규격: M10
길이: 50

### 세부

이면폭: 17

## 육각플랜지볼트 M8

나사 규격: M8
길이: 30
"""


# ---------------------------------------------------------------- 표 행


def test_mixed_table_splits_into_table_rows_with_common_blocks(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    proposal = proposal_of(parsers, cfg, write(tmp_path, "mixed.md", MIXED_TABLE))
    assert proposal.recommended == "table_rows" and proposal.reasons == ["multiple_candidates"]
    assert proposal.alternative is None and proposal.split is not None and proposal.split.method == "table_rows"
    candidates = proposal.split.candidates
    assert [c.candidate_no for c in candidates] == [1, 2, 3, 4]
    # ① 품명 칸에 값이 있는 행이 후보(온톨로지에 없는 '스프링핀'와 '합계'도), ② 품명 칸이 빈 행과 표 밖 블록은 공통 블록
    assert [texts(proposal, c.block_ids)[0].split(" | ")[0] for c in candidates] == [
        "품명=육각볼트", "품명=육각플랜지볼트", "품명=스프링핀", "품명=합계"]
    common = texts(proposal, candidates[0].common_block_ids)
    assert common == ["협력사: 한빛정밀", "규격=비고 | 재질=전 품목 SUS304"]
    assert all(c.common_block_ids == candidates[0].common_block_ids and len(c.block_ids) == 1 for c in candidates)
    assert needs_confirmation(proposal)


def test_plan_candidates_gives_the_same_split_as_a_plan(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    layout = parsers.layout(write(tmp_path, "mixed.md", MIXED_TABLE))
    plan = plan_candidates(layout, BASE, cfg, VERSION)
    assert isinstance(plan, DocPlan) and plan.method == "table_rows" and plan.version == VERSION
    assert plan.candidates == propose(layout, BASE, cfg, VERSION).split.candidates  # type: ignore[union-attr]
    assert plan.signals["ambiguous"] is False


def test_item_name_column_marks_part_rows_without_class_terms(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """견적서 머리글 '품명|규격|수량|단가'는 속성 표기가 없어도 품명 칸으로 나뉜다. 클래스 표기와 무관하다."""
    path = write(tmp_path, "quote.md", "| 품명 | 규격 | 수량 | 단가 |\n| --- | --- | --- | --- |\n"
                 "| 스프링핀 | M8 | 10 | 5 |\n| 평행핀 | M8 | 20 | 3 |\n| 너트 | M8 | 5 | 9 |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "table_rows" and len(proposal.split.candidates) == 3  # type: ignore[union-attr]


def test_item_name_headers_come_from_the_settings_not_the_code(cfg: SplitSettings, tmp_path: Path) -> None:
    path = write(tmp_path, "quote.md", "| 부품이름 | 규격 | 수량 |\n| --- | --- | --- |\n| 스프링핀 | M8 | 10 |\n| 평행핀 | M8 | 20 |\n")
    known = TextParser(("부품이름",)).layout(path)
    unknown = TextParser(("품명",)).layout(path)
    assert propose(known, BASE, cfg, VERSION).recommended == "table_rows"
    assert propose(unknown, BASE, cfg, VERSION).recommended == "single"


def test_attribute_tables_are_not_split(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """'항목|값|단위': 첫 열이 속성 이름이다. 행 안에 '품명'이 있어도 나누지 않는다."""
    path = write(tmp_path, "attrs.md", "| 항목 | 값 | 단위 |\n| --- | --- | --- |\n| 품명 | 육각볼트 |  |\n"
                 "| 길이 | 50 | mm |\n| 재질 | SUS304 |  |\n| 나사 규격 | M10 |  |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "single" and proposal.reasons == [] and not needs_confirmation(proposal)


def test_header_property_terms_make_a_part_list_without_item_column(parsers: ParserRegistry, cfg: SplitSettings,
                                                                    tmp_path: Path) -> None:
    path = write(tmp_path, "props.md", "| 나사 규격 | 길이 | 재질 |\n| --- | --- | --- |\n| M10 | 50 | SUS304 |\n| M8 | 30 | SUS316 |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "table_rows" and len(proposal.split.candidates) == 2  # type: ignore[union-attr]


def test_header_with_a_single_property_term_is_not_a_part_list(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    path = write(tmp_path, "one.md", "| 구분 | 길이 |\n| --- | --- |\n| A | 50 |\n| B | 30 |\n")
    assert proposal_of(parsers, cfg, path).recommended == "single"


def test_single_data_row_is_not_split(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    path = write(tmp_path, "one-row.md", "| 품명 | 규격 |\n| --- | --- |\n| 육각볼트 | M10 |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "single" and not needs_confirmation(proposal)


def test_class_rows_in_a_table_without_item_column_stay_ambiguous(parsers: ParserRegistry, cfg: SplitSettings,
                                                                  tmp_path: Path) -> None:
    path = write(tmp_path, "bom.md", "| 구분 | 내용 | 수량 |\n| --- | --- | --- |\n| 1 | 육각볼트 M10 | 100 |\n"
                 "| 2 | 육각플랜지볼트 M8 | 50 |\n| 3 | 비고 | 1 |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "single" and proposal.split is None
    assert proposal.reasons == ["class_rows_without_item_column"] and proposal.signals["ambiguous"] is True
    assert proposal.alternative is not None and proposal.alternative.method == "table_rows"
    assert [len(c.block_ids) for c in proposal.alternative.candidates] == [1, 1]  # 클래스 표기 행만 후보, 나머지는 공통
    assert len(proposal.alternative.candidates[0].common_block_ids) == 1
    assert needs_confirmation(proposal)


# 이름 칸이 없고 클래스 표기가 든 행이 하나뿐인 표(육각볼트만 온톨로지에 있다). 리벳은 온톨로지에 없는 부품이다.
# KAN-112 전에는 셋째 행이 육각너트였는데, 너트 계열이 생겨 클래스 표기 행이 둘이 되므로 바꿨다(아래 너트 행 테스트)
# 스프링핀·리벳은 온톨로지에 없는 부품이다(KAN-112에서 너트, KAN-115에서 와셔가 클래스가 되어 바꿨다)
UNNAMED_TABLE = ("| 내역 | 수량 | 단가 |\n| --- | --- | --- |\n| 육각볼트 M10x50 | 100 | 120 |\n"
                 "| 스프링핀 M8 | 200 | 20 |\n| 리벳 M5 | 100 | 35 |\n")


def test_table_rows_without_a_name_column_wait_for_confirmation(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """이름 칸을 못 찾은 표에 데이터 행이 여럿이면 모르는 채로 한 부품이라 하지 않고 묻는다(데이터 행마다 후보인 안을 남긴다)."""
    proposal = proposal_of(parsers, cfg, write(tmp_path, "unnamed.md", f"협력사: 한빛정밀\n\n{UNNAMED_TABLE}"))
    assert proposal.recommended == "single" and proposal.split is None
    assert proposal.reasons == ["unclassified_table_rows"] and proposal.signals["ambiguous"] is True and needs_confirmation(proposal)
    assert proposal.alternative is not None and proposal.alternative.method == "table_rows"
    assert [len(c.block_ids) for c in proposal.alternative.candidates] == [1, 1, 1]
    assert texts(proposal, proposal.alternative.candidates[0].common_block_ids) == ["협력사: 한빛정밀"]


def test_a_nut_row_makes_two_class_rows_without_an_item_column(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """너트 계열이 온톨로지에 있으면(KAN-112) 육각너트 행도 클래스 표기 행이다. 이름 칸이 없는 표에 그런 행이 둘이면
    '모르는 표'가 아니라 '부품 이름이 든 행이 여럿'으로 묻고, 클래스 표기 행만 후보다(스프링핀 행은 공통)."""
    table = UNNAMED_TABLE.replace("| 리벳 M5 |", "| 육각너트 M10 |")
    proposal = proposal_of(parsers, cfg, write(tmp_path, "nut-row.md", table))
    assert proposal.recommended == "single" and proposal.split is None
    assert proposal.reasons == ["class_rows_without_item_column"] and needs_confirmation(proposal)
    assert proposal.alternative is not None and proposal.alternative.method == "table_rows"
    assert [len(c.block_ids) for c in proposal.alternative.candidates] == [1, 1]
    assert [texts(proposal, c.block_ids)[0].split(" | ")[0] for c in proposal.alternative.candidates] == [
        "내역=육각볼트 M10x50", "내역=육각너트 M10"]


def test_a_washer_row_makes_two_class_rows_without_an_item_column(parsers: ParserRegistry, cfg: SplitSettings,
                                                                  tmp_path: Path) -> None:
    """와셔 계열이 온톨로지에 있으면(KAN-115) 스프링와셔 행도 클래스 표기 행이다. 너트 행과 같은 판단이다."""
    table = UNNAMED_TABLE.replace("| 스프링핀 M8 |", "| 스프링와셔 M8 |")
    proposal = proposal_of(parsers, cfg, write(tmp_path, "washer-row.md", table))
    assert proposal.recommended == "single" and proposal.split is None
    assert proposal.reasons == ["class_rows_without_item_column"] and needs_confirmation(proposal)
    assert proposal.alternative is not None and proposal.alternative.method == "table_rows"
    assert [texts(proposal, c.block_ids)[0].split(" | ")[0] for c in proposal.alternative.candidates] == [
        "내역=육각볼트 M10x50", "내역=스프링와셔 M8"]


def test_two_data_rows_are_enough_and_one_is_not(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    two = "| 내역 | 수량 |\n| --- | --- |\n| 육각볼트 M10 | 100 |\n| 스프링핀 M8 | 200 |\n"
    one = "| 내역 | 수량 |\n| --- | --- |\n| 육각볼트 M10 | 100 |\n"
    assert proposal_of(parsers, cfg, write(tmp_path, "two.md", two)).reasons == ["unclassified_table_rows"]
    single = proposal_of(parsers, cfg, write(tmp_path, "one.md", one))
    assert single.recommended == "single" and single.reasons == [] and not needs_confirmation(single)


def test_attribute_table_with_an_unknown_header_is_not_asked_about(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """첫 열이 속성 이름이면 머리글을 몰라도 한 부품의 속성표다."""
    path = write(tmp_path, "attrs.md", "| 구분 | 내용 |\n| --- | --- |\n| 길이 | 50 |\n| 재질 | SUS304 |\n| 나사 규격 | M10 |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "single" and proposal.reasons == [] and not needs_confirmation(proposal)


def test_a_table_with_a_name_column_keeps_the_existing_path(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """품명 칸이 있으면 규칙 1이 판정한다: 이름이 있는 행이 하나뿐이면 새 이유로 되묻지 않는다."""
    path = write(tmp_path, "one-named.md", "| 품명 | 비고 |\n| --- | --- |\n| 육각볼트 | M10 |\n|  | 전 품목 SUS304 |\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "single" and proposal.reasons == [] and not needs_confirmation(proposal)


def test_class_rows_reason_wins_over_the_unclassified_rows_reason(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    path = write(tmp_path, "bom.md", "| 구분 | 내용 | 수량 |\n| --- | --- | --- |\n| 1 | 육각볼트 M10 | 100 |\n"
                 "| 2 | 육각플랜지볼트 M8 | 50 |\n| 3 | 비고 | 1 |\n")
    assert proposal_of(parsers, cfg, path).reasons == ["class_rows_without_item_column"]


def test_sections_that_split_win_over_a_small_unnamed_table(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """제목 섹션이 나누는 문서는 그대로 sections로 확인한다(섹션 안의 작은 표가 이유를 바꾸지 않는다)."""
    table = "| 내역 | 수량 |\n| --- | --- |\n| 가 | 1 |\n| 나 | 2 |\n"
    text = MIXED_SECTIONS.replace("길이: 50", f"길이: 50\n\n{table}")
    proposal = proposal_of(parsers, cfg, write(tmp_path, "sections.md", text))
    assert proposal.recommended == "sections" and proposal.reasons == ["multiple_candidates"]


def test_two_unnamed_tables_are_asked_about_without_an_alternative(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    proposal = proposal_of(parsers, cfg, write(tmp_path, "two.md", f"{UNNAMED_TABLE}\n중간 문단\n\n{UNNAMED_TABLE}"))
    assert proposal.recommended == "single" and proposal.reasons == ["unclassified_table_rows"] and proposal.alternative is None


def test_too_many_unnamed_rows_are_asked_about_without_failing(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """나누지 않는 안이라 상한을 넘어도 실패시키지 않는다(안만 남기지 않는다)."""
    rows = "".join(f"| 내역{i:03d} | {i} |\n" for i in range(cfg.max_candidates + 1))
    proposal = proposal_of(parsers, cfg, write(tmp_path, "many.md", f"| 내역 | 수량 |\n| --- | --- |\n{rows}"))
    assert proposal.reasons == ["unclassified_table_rows"] and proposal.alternative is None


def test_disabled_split_does_not_ask_about_unnamed_tables(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    off = cfg.model_copy(update={"enabled": False})
    proposal = propose(parsers.layout(write(tmp_path, "unnamed.md", UNNAMED_TABLE)), BASE, off, VERSION)
    assert proposal.reasons == [] and not needs_confirmation(proposal)


def test_unnamed_csv_and_excel_tables_are_asked_about_too(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    csv_path = write(tmp_path, "unnamed.csv", "내역,수량,단가\n육각볼트 M10x50,100,120\n스프링핀 M8,200,20\n")
    xlsx_path = tmp_path / "unnamed.xlsx"
    book = openpyxl.Workbook()
    for row in (["내역", "수량", "단가"], ["육각볼트 M10x50", 100, 120], ["스프링핀 M8", 200, 20]):
        book.active.append(row)
    book.save(xlsx_path)
    for path in (csv_path, xlsx_path):
        proposal = proposal_of(parsers, cfg, path)
        assert proposal.reasons == ["unclassified_table_rows"], path.name
        assert proposal.alternative is not None and len(proposal.alternative.candidates) == 2, path.name


def test_the_unnamed_table_alternative_can_be_chosen(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    proposal = proposal_of(parsers, cfg, write(tmp_path, "unnamed.md", UNNAMED_TABLE))
    plan = decide(proposal, SplitDecision("split", use="alternative"))
    assert plan.method == "table_rows" and [c.candidate_no for c in plan.candidates] == [1, 2, 3]
    assert decide(proposal, SplitDecision("no_split")).method == "single"


def test_new_header_words_make_a_name_column(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """칸 전체 일치 판정에 필요한 흔한 머리글('품명 및 규격' 등)은 품명 칸이라 바로 나뉜다(확인은 받는다)."""
    for word in ("품명 및 규격", "품명/규격", "Product Name", "Description of goods"):
        path = write(tmp_path, "quote.md", f"| {word} | 수량 |\n| --- | --- |\n| 스프링핀 M8 | 10 |\n| 평행핀 M8 | 20 |\n")
        proposal = proposal_of(parsers, cfg, path)
        assert proposal.recommended == "table_rows" and proposal.reasons == ["multiple_candidates"], word


def test_two_part_list_tables_are_ambiguous(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    table = "| 품명 | 규격 |\n| --- | --- |\n| 육각볼트 | M10 |\n| 육각플랜지볼트 | M8 |\n"
    proposal = proposal_of(parsers, cfg, write(tmp_path, "two.md", f"{table}\n중간 문단\n\n{table}"))
    assert proposal.recommended == "single" and proposal.reasons == ["multiple_part_tables"]
    assert proposal.signals["ambiguous"] is True and proposal.alternative is None


def test_candidate_limit_is_a_parse_error(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    rows = "".join(f"| 부품{i:03d} | M8 |\n" for i in range(cfg.max_candidates + 1))
    path = write(tmp_path, "many.md", f"| 품명 | 규격 |\n| --- | --- |\n{rows}")
    with pytest.raises(ParseError, match=rf"후보 {cfg.max_candidates + 1}개가 상한 {cfg.max_candidates}개를 넘습니다. 파일을 나눠 올려 주세요"):
        proposal_of(parsers, cfg, path)
    ok = write(tmp_path, "limit.md", f"| 품명 | 규격 |\n| --- | --- |\n{rows[: rows.rindex('| 부품050')]}")
    assert len(proposal_of(parsers, cfg, ok).split.candidates) == cfg.max_candidates  # type: ignore[union-attr]


def test_disabled_split_is_always_single(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    off = cfg.model_copy(update={"enabled": False})
    layout = parsers.layout(write(tmp_path, "mixed.md", MIXED_TABLE))
    proposal = propose(layout, BASE, off, VERSION)
    assert proposal.recommended == "single" and proposal.reasons == [] and proposal.split is None
    assert not needs_confirmation(proposal)
    plan = plan_candidates(layout, BASE, off, VERSION)
    assert plan.method == "single" and len(plan.candidates) == 1 and plan.candidates[0].common_block_ids == []


# ---------------------------------------------------------------- csv·엑셀 (파서와 맞물림)


def test_csv_quote_with_meta_lines_splits_into_table_rows(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    path = write(tmp_path, "quote.csv", "협력사,한빛정밀,,\n견적번호,Q-1105,견적일,2026-11-05\n품명,규격,수량,단가\n"
                 "육각볼트,M10x50,100,150\n육각볼트,M10x60,50,160\n육각플랜지볼트,M8x30,20,300\n스프링핀,M8,10,5\n"
                 ",비고 전 품목 SUS304,,\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "table_rows" and len(proposal.split.candidates) == 4  # type: ignore[union-attr]
    common = texts(proposal, proposal.split.candidates[0].common_block_ids)  # type: ignore[union-attr]
    assert any("Q-1105" in t for t in common) and any("비고" in t for t in common)  # 메타 줄과 품명이 빈 행
    assert proposal.signals["delimiter"] == "," and proposal.signals["encoding"] == "utf-8-sig"


def test_excel_quote_splits_with_cell_block_ids(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    path = tmp_path / "quote.xlsx"
    book = openpyxl.Workbook()
    for row in (["견적번호", "Q-1105", "견적일", "2026-11-05"], ["품명", "규격", "수량", "단가"],
                ["육각볼트", "M10", 100, 150], ["스프링핀", "M8", 10, 5]):
        book.active.append(row)
    book.save(path)
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "table_rows"
    assert [c.block_ids for c in proposal.split.candidates] == [["Sheet!A3"], ["Sheet!A4"]]  # type: ignore[union-attr]
    assert proposal.blocks[0].sheet == "Sheet" and proposal.blocks[0].cell is not None


# ---------------------------------------------------------------- 제목 섹션


def test_mixed_sections_split_with_the_prefix_as_common(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    proposal = proposal_of(parsers, cfg, write(tmp_path, "mixed.md", MIXED_SECTIONS))
    assert proposal.recommended == "sections" and proposal.reasons == ["multiple_candidates"]
    first, second = proposal.split.candidates  # type: ignore[union-attr]
    assert texts(proposal, first.common_block_ids) == ["# 견적 발췌", "협력사: 한빛정밀", "전 품목 재질 SUS304"]
    assert second.common_block_ids == first.common_block_ids
    # 더 깊은 제목(###)과 그 아래 블록은 앞 후보에 속하고, 마지막 후보는 문서 끝까지다
    assert texts(proposal, first.block_ids) == ["## 육각볼트 M10", "나사 규격: M10", "길이: 50", "### 세부", "이면폭: 17"]
    assert texts(proposal, second.block_ids) == ["## 육각플랜지볼트 M8", "나사 규격: M8", "길이: 30"]
    assert [first.label, second.label] == ["육각볼트 M10", "육각플랜지볼트 M8"]  # 제목 글


def test_sections_without_class_terms_are_a_single_part(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """'1. 개요 / 2. 치수 / 3. 재질': 같은 수준 제목이 여럿이어도 클래스 표기가 든 제목이 2개 미만이면 나누지 않는다."""
    path = write(tmp_path, "single.md", "# 육각볼트 사양서\n\n## 1. 개요\n\n구조용 볼트\n\n## 2. 치수\n\n길이: 50\n\n## 3. 재질\n\n재질: SUS304\n")
    proposal = proposal_of(parsers, cfg, path)
    assert proposal.recommended == "single" and proposal.reasons == [] and not needs_confirmation(proposal)


def test_the_shallowest_level_with_repeats_is_used(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """문서 제목(#) 하나는 수준 고르기에 걸리지 않고, 같은 수준이 2개 이상인 가장 얕은 수준(##)이 후보다."""
    proposal = proposal_of(parsers, cfg, write(tmp_path, "mixed.md", MIXED_SECTIONS))
    assert [len(c.block_ids) for c in proposal.split.candidates] == [5, 3]  # type: ignore[union-attr]


def test_same_level_heading_without_class_term_is_a_candidate_too(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    doc = MIXED_SECTIONS + "\n## 비고\n\n나사 규격: 전 품목 공통\n"
    proposal = proposal_of(parsers, cfg, write(tmp_path, "note.md", doc))
    assert [c.label for c in proposal.split.candidates] == ["육각볼트 M10", "육각플랜지볼트 M8", "비고"]  # type: ignore[union-attr]


def test_shallower_heading_after_the_first_candidate_is_ambiguous(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    doc = "## 육각볼트\n\n나사 규격: M10\n\n# 별첨\n\n메모\n\n## 육각플랜지볼트\n\n나사 규격: M8\n"
    proposal = proposal_of(parsers, cfg, write(tmp_path, "shallow.md", doc))
    assert proposal.recommended == "single" and proposal.reasons == ["hidden_headings"]
    assert proposal.signals["ambiguous"] is True and proposal.alternative is None


def test_repeated_shallow_headings_without_class_terms_do_not_hide_the_candidate_level(
        parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """같은 수준 제목이 2개인 얕은 수준(# 1. 개요 / # 2. 품목)에 클래스 표기가 없어도 더 깊은 수준(##)의 부품 제목으로 나눈다."""
    doc = ("# 1. 개요\n\n한빛정밀 견적\n\n# 2. 품목\n\n## 육각볼트 M10\n\n나사 규격: M10\n\n"
           "## 육각플랜지볼트 M8\n\n나사 규격: M8\n")
    proposal = proposal_of(parsers, cfg, write(tmp_path, "shallow-repeat.md", doc))
    assert proposal.recommended == "sections" and proposal.reasons == ["multiple_candidates"]
    assert [c.label for c in proposal.split.candidates] == ["육각볼트 M10", "육각플랜지볼트 M8"]  # type: ignore[union-attr]
    assert texts(proposal, proposal.split.candidates[0].common_block_ids) == [  # type: ignore[union-attr]
        "# 1. 개요", "한빛정밀 견적", "# 2. 품목"]


def test_shallow_heading_after_deeper_candidates_is_ambiguous_not_silently_single(
        parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """후보 수준(##)보다 얕은 제목(# 부록)이 후보 뒤에 다시 나오면 구조가 예상 밖이라 확인을 받는다(이유 없는 single이 아니다)."""
    doc = "# 견적\n\n## 육각볼트 M10\n\n나사 규격: M10\n\n## 육각플랜지볼트 M8\n\n나사 규격: M8\n\n# 부록\n\n메모\n"
    proposal = proposal_of(parsers, cfg, write(tmp_path, "appendix.md", doc))
    assert proposal.recommended == "single" and proposal.reasons == ["hidden_headings"]
    assert proposal.signals["ambiguous"] is True and needs_confirmation(proposal) and proposal.alternative is None


def test_deeper_class_headings_below_a_shallow_repeat_with_one_class_term_are_not_dropped(
        parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """얕은 수준에 클래스 표기가 1개뿐이어도 더 깊은 수준에 클래스 표기 제목이 2개 이상이면 확인 없이 single로 끝나지 않는다."""
    doc = "# 개요\n\n메모\n\n# 육각볼트 사양\n\n## 육각볼트 치수\n\n나사 규격: M10\n\n## 육각볼트 재질\n\n재질: SUS304\n"
    proposal = proposal_of(parsers, cfg, write(tmp_path, "deeper.md", doc))
    assert proposal.recommended == "single" and proposal.reasons == ["no_shared_property"] and needs_confirmation(proposal)
    assert proposal.alternative is not None and proposal.alternative.method == "sections"


@pytest.mark.parametrize("hidden", [
    "재질 SUS304 사용\n## 육각너트 M10\n나사 규격: M12",  # ① 빈 줄 없이 문장 뒤에 온 제목
    "## 육각너트: M10",  # ② 콜론이 있어 kv로 읽힌 제목
    "```\n# 주석\n```",  # ③ 코드 블록 안 주석
], ids=["after-sentence", "colon-kv", "code-block"])
def test_hidden_heading_stops_the_section_split(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path, hidden: str) -> None:
    doc = f"## 육각볼트\n\n나사 규격: M10\n\n## 육각플랜지볼트\n\n나사 규격: M8\n{hidden}\n"
    layout = parsers.layout(write(tmp_path, "hidden.md", doc))
    assert layout.hidden_headings >= 1
    proposal = propose(layout, BASE, cfg, VERSION)
    assert proposal.recommended == "single" and proposal.reasons == ["hidden_headings"]
    assert proposal.alternative is None and proposal.signals["hidden_headings"] == layout.hidden_headings


def test_stray_hidden_heading_in_a_single_part_document_is_not_ambiguous(parsers: ParserRegistry, cfg: SplitSettings,
                                                                         tmp_path: Path) -> None:
    doc = "# 육각볼트 M10 사양서\n\n나사 규격: M10\n\n```\n# 주석\n```\n"
    layout = parsers.layout(write(tmp_path, "stray.md", doc))
    assert layout.hidden_headings == 1
    proposal = propose(layout, BASE, cfg, VERSION)
    assert proposal.recommended == "single" and proposal.reasons == [] and not needs_confirmation(proposal)


# ---------------------------------------------------------------- 속성 겹침


@pytest.mark.parametrize(("first", "second"), [
    ("볼트 치수", "볼트 재질 및 표면처리"),  # ① 조상 클래스 표기
    ("육각볼트 치수", "육각볼트 재질"),  # ② 리프 이름 반복
], ids=["ancestor-term", "leaf-name"])
def test_sections_of_one_part_share_no_property(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path, first: str, second: str) -> None:
    doc = f"# 육각볼트 M10 사양서\n\n## {first}\n\n나사 규격: M10\n길이: 50\n\n## {second}\n\n재질: SUS304\n표면처리: 아연도금\n"
    proposal = proposal_of(parsers, cfg, write(tmp_path, "one-part.md", doc))
    assert proposal.recommended == "single" and proposal.reasons == ["no_shared_property"]
    assert proposal.signals["ambiguous"] is True and needs_confirmation(proposal)
    assert proposal.alternative is not None and proposal.alternative.method == "sections"  # 담당자가 나눌 수도 있다
    assert [c.label for c in proposal.alternative.candidates] == [first, second]


def test_sections_that_repeat_a_property_split(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """③ spec_10 모양: 공통 문단에 두 클래스 표기가 모두 있고, 두 섹션 모두 나사 규격을 다룬다."""
    doc = ("협력사 한빛정밀 견적. 육각볼트와 육각플랜지볼트를 납품한다. 전 품목 재질 SUS304.\n\n"
           "## 육각볼트\n\n나사 규격: M10\n길이: 50\n\n## 육각플랜지볼트\n\n나사 규격: M8\n플랜지 지름: 17\n")
    proposal = proposal_of(parsers, cfg, write(tmp_path, "spec10.md", doc))
    assert proposal.recommended == "sections" and len(proposal.split.candidates) == 2  # type: ignore[union-attr]
    assert len(proposal.split.candidates[0].common_block_ids) == 1  # type: ignore[union-attr]


# ---------------------------------------------------------------- 표와 제목이 함께


def test_table_and_sections_together_are_ambiguous(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    doc = ("## 육각볼트\n\n나사 규격: M10\n\n## 육각플랜지볼트\n\n나사 규격: M8\n\n"
           "| 품명 | 규격 |\n| --- | --- |\n| 육각볼트 | M10 |\n| 육각플랜지볼트 | M8 |\n")
    proposal = proposal_of(parsers, cfg, write(tmp_path, "both.md", doc))
    assert proposal.recommended == "single" and proposal.reasons == ["table_and_sections"]
    assert proposal.alternative is not None and proposal.alternative.method == "table_rows"
    assert proposal.signals["ambiguous"] is True


# ---------------------------------------------------------------- 표시 이름


def test_label_drops_invisible_characters_and_newlines_and_truncates() -> None:
    bidi, zero_width = chr(0x202E), chr(0x200B)
    raw = f"품명={bidi}육각{zero_width}볼트\n두번째 줄\r\n세번째\x00"
    assert candidate_label(raw, 100) == "품명=육각볼트 두번째 줄 세번째"
    assert candidate_label("가" * 100, 40) == "가" * 40
    assert candidate_label(bidi + zero_width, 40) == ""


def test_candidate_label_comes_from_the_first_own_text(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    proposal = proposal_of(parsers, cfg, write(tmp_path, "mixed.md", MIXED_TABLE))
    first = proposal.split.candidates[0]  # type: ignore[union-attr]
    assert first.label == "품명=육각볼트 | 규격=M10 | 길이=50 | 재질=SUS304"[: cfg.label_max_chars]
    assert len(first.label) <= cfg.label_max_chars


# ---------------------------------------------------------------- 신호


def test_plan_signals_are_recorded_for_the_chosen_option(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    signals = proposal_of(parsers, cfg, write(tmp_path, "mixed.md", MIXED_TABLE)).signals
    assert signals["block_count"] == 6 and signals["kind_counts"] == {"kv": 1, "table_row": 5}
    assert signals["longest_block"] > 0 and signals["replacement_char_ratio"] == 0.0
    assert signals["column_mismatch_ratio"] == 0.0 and signals["candidate_size_spread"] == 0
    assert signals["ambiguous"] is False and signals["hidden_headings"] == 0
    assert signals["common_property_kv_count"] == 0


def test_signals_count_property_kv_blocks_in_the_common_part(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    signals = proposal_of(parsers, cfg, write(tmp_path, "mixed.md", MIXED_SECTIONS)).signals
    assert signals["common_property_kv_count"] == 0 and signals["candidate_size_spread"] == 2
    doc = MIXED_SECTIONS.replace("협력사: 한빛정밀", "재질: SUS304")
    assert proposal_of(parsers, cfg, write(tmp_path, "common.md", doc)).signals["common_property_kv_count"] == 1


def test_signals_carry_the_layout_extras(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    path = write(tmp_path, "quote.csv", "품명;규격;수량\n육각볼트;M10;5\n스프링핀;M8;7\n품명;규격;수량\n")
    signals = proposal_of(parsers, cfg, path).signals
    assert signals["delimiter"] == ";" and signals["header_repeats"] == 1


# ---------------------------------------------------------------- 회귀: 기존 문서는 모두 하나


@pytest.mark.parametrize("path", CORPUS, ids=lambda p: p.name)
def test_every_existing_document_stays_single_without_ambiguity(parsers: ParserRegistry, cfg: SplitSettings, path: Path) -> None:
    layout: DocLayout = parsers.layout(path)
    proposal = propose(layout, BASE, cfg, VERSION)
    assert proposal.recommended == "single" and proposal.reasons == [] and not needs_confirmation(proposal)
    plan = plan_candidates(layout, BASE, cfg, VERSION)
    assert plan.method == "single" and len(plan.candidates) == 1
    assert plan.candidates[0].block_ids == [b["block_id"] for b in layout.blocks] and plan.candidates[0].common_block_ids == []


def test_the_corpus_is_not_empty() -> None:
    assert len(CORPUS) == 12 + 7 + 28  # data/specs 12건(spec_11은 KAN-115, spec_12~14는 KAN-121) + 견적서 7건(quote_01~07, 협력사·단가) + samples 28건(26~28은 KAN-121)


@pytest.mark.parametrize(("name", "method", "count"), [("spec_09_mixed_table.csv", "table_rows", 5),
                                                      ("spec_10_mixed_sections.md", "sections", 2)])
def test_the_multi_part_specs_wait_for_confirmation(parsers: ParserRegistry, cfg: SplitSettings,
                                                    name: str, method: str, count: int) -> None:
    proposal = propose(parsers.layout(DATA / "specs" / name), BASE, cfg, VERSION)
    assert proposal.recommended == method and needs_confirmation(proposal)
    assert proposal.split is not None and len(proposal.split.candidates) == count


def test_rules_never_name_classes_or_properties() -> None:
    """원칙 1: 규칙 코드에 클래스·속성 이름이 없다."""
    import re

    import registry.split as pkg

    source = "\n".join(p.read_text(encoding="utf-8") for p in Path(pkg.__file__).parent.glob("*.py"))
    code = re.sub(r'""".*?"""|#.*', "", source, flags=re.S)
    for name in (*BASE.classes, *BASE.properties):
        assert not re.search(rf'["\']{re.escape(name)}["\']', code), name


def test_rules_are_data_driven_by_the_snapshot(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """스냅샷의 표기를 바꾸면 결과가 바뀐다(코드가 표기를 갖고 있지 않다)."""
    layout = parsers.layout(write(tmp_path, "mixed.md", MIXED_SECTIONS.replace("육각플랜지볼트", "핀")))
    assert propose(layout, BASE, cfg, VERSION).recommended == "single"  # '핀'은 이 온톨로지의 클래스 표기가 아니다
    code, some = next(iter(BASE.classes.items()))
    pin = BASE.model_copy(update={"classes": {**BASE.classes, code: some.model_copy(update={"terms": [*some.terms, "핀"]})}})
    assert propose(layout, pin, cfg, VERSION).recommended == "sections"


def test_extra_rule_runs_before_the_defaults(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path) -> None:
    """규칙은 순서 있는 전략 목록이다. 앞에 끼운 규칙이 처음 맞는 하나가 된다."""
    from registry.split.rules import DEFAULT_RULES, RuleContext, RuleOutcome

    seen: list[Any] = []

    def never_splits(ctx: RuleContext) -> RuleOutcome | None:
        seen.append(ctx)
        return RuleOutcome(reasons=("hidden_headings",))

    layout = parsers.layout(write(tmp_path, "mixed.md", MIXED_TABLE))
    proposal = propose(layout, BASE, cfg, VERSION, rules=(never_splits, *DEFAULT_RULES))
    assert len(seen) == 1 and proposal.recommended == "single" and proposal.reasons == ["hidden_headings"]
