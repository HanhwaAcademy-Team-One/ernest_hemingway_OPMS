"""애매함 없는 분할의 자동 확정 판단(split.can_auto_confirm, 사용자 결정 11/09). 순수 함수라 실제 문서의 분할안과 고쳐 만든 분할안의
표로 본다. 서비스 쪽(기록·멱등·실패)은 test_planning_auto_confirm.py가 본다."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from registry.config import Settings, SplitAutoConfirmSettings, SplitSettings
from registry.parsing.base import ParserRegistry, build_parsers
from registry.split import SplitProposal, can_auto_confirm, needs_confirmation, propose
from registry.split.plan import AUTO_CONFIRM_METHODS, AUTO_CONFIRM_REASONS
from tests.conftest import with_auto_confirm
from tests.ontology_util import BASE

VERSION = "test-v1"
TABLE = "| 품명 | 규격 | 재질 |\n| --- | --- | --- |\n| 육각볼트 | M10 | SUS304 |\n| 스프링와셔 | M8 | SUS304 |\n| 합계 | 2종 |  |\n"
SECTIONS = "# 견적\n\n## 육각볼트 M10\n\n나사 규격: M10\n\n## 육각플랜지볼트 M8\n\n나사 규격: M8\n"
TWO_TABLES = f"{TABLE}\n중간 문단\n\n{TABLE}"
TABLE_AND_SECTIONS = f"{SECTIONS}\n{TABLE}"
HIDDEN_HEADING = "## 육각볼트\n\n나사 규격: M10\n\n# 별첨\n\n메모\n\n## 육각플랜지볼트\n\n나사 규격: M8\n"
NO_SHARED = "# 육각볼트 M10 사양서\n\n## 볼트 치수\n\n나사 규격: M10\n길이: 50\n\n## 볼트 재질\n\n재질: SUS304\n표면처리: 아연도금\n"
CLASS_ROWS = "| 구분 | 내용 | 수량 |\n| --- | --- | --- |\n| 1 | 육각볼트 M10 | 100 |\n| 2 | 육각플랜지볼트 M8 | 50 |\n"
UNNAMED = "| 내역 | 수량 | 단가 |\n| --- | --- | --- |\n| 육각볼트 M10x50 | 100 | 120 |\n| 스프링와셔 M8 | 200 | 20 |\n"
ONE_PART = "# 육각볼트 사양서\n\n나사 규격: M10\n길이: 50\n"


@pytest.fixture
def cfg(settings: Settings) -> SplitSettings:
    return with_auto_confirm(settings, enabled=True).split


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


@pytest.fixture
def make(parsers: ParserRegistry, cfg: SplitSettings, tmp_path: Path):  # noqa: ANN201
    def build(content: str, name: str = "doc.md") -> SplitProposal:
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        return propose(parsers.layout(path), BASE, cfg, VERSION)

    return build


def test_the_allowed_methods_and_reasons_are_constants_not_settings() -> None:
    assert AUTO_CONFIRM_METHODS == {"table_rows", "sections"}
    assert AUTO_CONFIRM_REASONS == {"multiple_candidates"}
    # 설정은 조이는 키뿐이다: 켜고 끄기, 후보 수 상한, 애매한 분할을 넘길지(허용 이유를 푸는 키는 없다)
    assert set(SplitAutoConfirmSettings.model_fields) == {"enabled", "max_candidates", "resolve_ambiguous"}


@pytest.mark.parametrize(("name", "content", "expected"), [
    ("table with a name column", TABLE, True),          # 합계 행도 후보다(담당자가 반려한다)
    ("sections", SECTIONS, True),
    ("two part tables", TWO_TABLES, False),             # multiple_part_tables
    ("table and sections", TABLE_AND_SECTIONS, False),  # table_and_sections(alternative가 남는다)
    ("hidden headings", HIDDEN_HEADING, False),
    ("no shared property", NO_SHARED, False),           # 구역으로 나눈 안이 alternative
    ("class rows without item column", CLASS_ROWS, False),
    ("unclassified table rows", UNNAMED, False),
    ("single without ambiguity", ONE_PART, False),      # 확인이 필요 없다: 자동 확정할 분할도 없다
])
def test_real_documents(make, cfg: SplitSettings, name: str, content: str, expected: bool) -> None:  # noqa: ANN001
    proposal = make(content)
    assert can_auto_confirm(proposal, cfg) is expected, name
    if expected:
        assert needs_confirmation(proposal) and proposal.reasons == ["multiple_candidates"] and proposal.alternative is None


def test_other_reasons_mixed_in_are_refused(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    assert can_auto_confirm(proposal, cfg)
    for reason in ("unclassified_table_rows", "multiple_part_tables", "table_and_sections", "hidden_headings",
                   "no_shared_property", "class_rows_without_item_column"):
        assert not can_auto_confirm(replace(proposal, reasons=["multiple_candidates", reason]), cfg), reason  # type: ignore[list-item]
        assert not can_auto_confirm(replace(proposal, reasons=[reason]), cfg), reason  # type: ignore[list-item]
    assert not can_auto_confirm(replace(proposal, reasons=[]), cfg)


def test_an_alternative_or_an_ambiguous_signal_is_refused(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    assert not can_auto_confirm(replace(proposal, alternative=proposal.split), cfg)
    assert not can_auto_confirm(replace(proposal, signals={**proposal.signals, "ambiguous": True}), cfg)


def test_single_recommendation_or_a_missing_option_is_refused(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    assert not can_auto_confirm(replace(proposal, recommended="single"), cfg)
    assert not can_auto_confirm(replace(proposal, split=None), cfg)


def test_fewer_than_two_candidates_are_refused(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    one = replace(proposal.split, candidates=proposal.split.candidates[:1])  # type: ignore[union-attr, type-var]
    assert not can_auto_confirm(replace(proposal, split=one), cfg)


def test_candidate_count_limit_is_inclusive_and_settings_only_tighten(make, settings: Settings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    count = len(proposal.split.candidates)  # type: ignore[union-attr]
    assert count == 3
    assert can_auto_confirm(proposal, with_auto_confirm(settings, True, max_candidates=count).split)
    assert not can_auto_confirm(proposal, with_auto_confirm(settings, True, max_candidates=count - 1).split)
    assert not can_auto_confirm(proposal, with_auto_confirm(settings, True, max_candidates=1).split)


def test_disabled_always_leaves_the_confirmation_to_a_person(make, settings: Settings) -> None:  # noqa: ANN001
    for content in (TABLE, SECTIONS):
        assert not can_auto_confirm(make(content), with_auto_confirm(settings, enabled=False).split)
