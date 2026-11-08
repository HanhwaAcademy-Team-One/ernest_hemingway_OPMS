"""애매한 분할의 자동 해소 판단(split.auto_decision, 사용자 결정 11/09). 순수 함수라 실제 문서의 분할안과 고쳐 만든 분할안의 표로 본다.
서비스 쪽(기록·결정자·후보 1개 처리·경합)은 test_split_auto_resolve_flow.py가 본다."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from registry.config import Settings, SplitSettings
from registry.parsing.base import ParserRegistry, build_parsers
from registry.split import AutoDecision, SplitDecision, SplitProposal, auto_decision, needs_confirmation, propose
from tests.conftest import with_auto_confirm
from tests.ontology_util import BASE
from tests.unit.test_split_auto_confirm import (
    CLASS_ROWS, HIDDEN_HEADING, NO_SHARED, ONE_PART, SECTIONS, TABLE, TABLE_AND_SECTIONS, TWO_TABLES, UNNAMED,
)

VERSION = "test-v1"
NO_SPLIT = SplitDecision(action="no_split")
SPLIT = SplitDecision(action="split")


@pytest.fixture
def cfg(settings: Settings) -> SplitSettings:
    return with_auto_confirm(settings, enabled=True, resolve_ambiguous=True).split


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


@pytest.mark.parametrize(("name", "content", "reason"), [
    ("unclassified rows", UNNAMED, "unclassified_table_rows"),
    ("two part tables", TWO_TABLES, "multiple_part_tables"),
    ("table and sections", TABLE_AND_SECTIONS, "table_and_sections"),
    ("hidden headings", HIDDEN_HEADING, "hidden_headings"),
    ("no shared property", NO_SHARED, "no_shared_property"),
    ("class rows without item column", CLASS_ROWS, "class_rows_without_item_column"),
])
def test_an_ambiguous_document_follows_the_rules_recommendation_not_to_split(make, cfg: SplitSettings,  # noqa: ANN001
                                                                             name: str, content: str, reason: str) -> None:
    proposal = make(content)
    assert proposal.recommended == "single" and proposal.reasons == [reason] and proposal.signals["ambiguous"], name
    assert auto_decision(proposal, cfg) == AutoDecision(NO_SPLIT, resolved_ambiguity=True)


def test_the_alternative_is_never_chosen(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE_AND_SECTIONS)
    assert proposal.alternative is not None  # 표 행으로 나누는 안이 남아 있어도
    decided = auto_decision(proposal, cfg)
    assert decided is not None and decided.decision == NO_SPLIT and decided.decision.use == "proposal"


def test_a_clean_split_is_not_marked_as_resolved_ambiguity(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    for content in (TABLE, SECTIONS):
        assert auto_decision(make(content), cfg) == AutoDecision(SPLIT, resolved_ambiguity=False)


def test_a_recommended_split_with_other_reasons_mixed_in_still_splits_as_resolved_ambiguity(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    for reason in ("unclassified_table_rows", "multiple_part_tables", "table_and_sections", "hidden_headings",
                   "no_shared_property", "class_rows_without_item_column"):
        mixed = replace(proposal, reasons=["multiple_candidates", reason])  # type: ignore[list-item]
        assert auto_decision(mixed, cfg) == AutoDecision(SPLIT, resolved_ambiguity=True), reason
    with_alternative = replace(proposal, alternative=proposal.split)
    assert auto_decision(with_alternative, cfg) == AutoDecision(SPLIT, resolved_ambiguity=True)
    ambiguous_signal = replace(proposal, signals={**proposal.signals, "ambiguous": True})
    assert auto_decision(ambiguous_signal, cfg) == AutoDecision(SPLIT, resolved_ambiguity=True)


def test_candidate_count_over_the_auto_limit_is_left_to_a_person(make, settings: Settings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    count = len(proposal.split.candidates)  # type: ignore[union-attr]
    assert count == 3
    mixed = replace(proposal, reasons=["multiple_candidates", "hidden_headings"])
    at_limit = with_auto_confirm(settings, True, resolve_ambiguous=True, max_candidates=count).split
    assert auto_decision(mixed, at_limit) == AutoDecision(SPLIT, resolved_ambiguity=True)  # 상한과 같으면 넘긴다
    over = with_auto_confirm(settings, True, resolve_ambiguous=True, max_candidates=count - 1).split
    assert auto_decision(mixed, over) is None and auto_decision(proposal, over) is None
    # 나누지 않는 결정에는 후보 수 상한이 닿지 않는다
    assert auto_decision(make(UNNAMED), over) == AutoDecision(NO_SPLIT, resolved_ambiguity=True)


def test_a_recommended_split_without_enough_candidates_is_left_to_a_person(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    mixed = replace(proposal, reasons=["multiple_candidates", "hidden_headings"])
    one = replace(proposal.split, candidates=proposal.split.candidates[:1])  # type: ignore[union-attr, type-var]
    assert auto_decision(replace(mixed, split=one), cfg) is None
    assert auto_decision(replace(mixed, split=None), cfg) is None


def test_resolve_ambiguous_off_keeps_ambiguous_documents_with_a_person(make, settings: Settings) -> None:  # noqa: ANN001
    off = with_auto_confirm(settings, True, resolve_ambiguous=False).split
    for content in (UNNAMED, TWO_TABLES, TABLE_AND_SECTIONS, HIDDEN_HEADING, NO_SHARED, CLASS_ROWS):
        assert auto_decision(make(content), off) is None
    mixed = replace(make(TABLE), reasons=["multiple_candidates", "hidden_headings"])
    assert auto_decision(mixed, off) is None
    for content in (TABLE, SECTIONS):  # 애매함 없는 분할은 이전 단계 그대로 자동 확정이다
        assert auto_decision(make(content), off) == AutoDecision(SPLIT, resolved_ambiguity=False)


def test_disabled_leaves_everything_to_a_person(make, settings: Settings) -> None:  # noqa: ANN001
    off = with_auto_confirm(settings, enabled=False, resolve_ambiguous=True).split
    for content in (TABLE, SECTIONS, UNNAMED, TWO_TABLES, TABLE_AND_SECTIONS, HIDDEN_HEADING, NO_SHARED, CLASS_ROWS):
        assert auto_decision(make(content), off) is None


def test_a_proposal_that_needs_no_confirmation_has_nothing_to_decide(make, cfg: SplitSettings) -> None:  # noqa: ANN001
    proposal = make(ONE_PART)
    assert not needs_confirmation(proposal) and auto_decision(proposal, cfg) is None
