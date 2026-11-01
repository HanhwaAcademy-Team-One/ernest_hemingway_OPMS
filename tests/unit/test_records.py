"""제안 레코드 접점(CR-003 records.py): 상태 군·전이 표·오류 코드와 고정 문장."""

from __future__ import annotations

from dataclasses import fields
from typing import get_args

import pytest

from registry.proposals import records
from registry.proposals.records import (
    ERROR_CODES, ERROR_MESSAGES, IN_FLIGHT_STATUSES, STATUS_GROUPS, STATUSES, SUGGESTION_BASE_STATUSES, TERMINAL_STATUSES,
    TRANSITIONS, GenerateFailed, ProposalErrorCode, ProposalRecord, ProposalStatus, can_transition, proposal_key,
)
from registry.stores.ops_repo import OntologyProposalRow

# 설계서 3절 '상태 전이' 표를 그대로 옮긴 것. records.TRANSITIONS가 이것과 같아야 한다
DESIGN_TRANSITIONS = {
    ("queued", "running"), ("running", "draft"), ("running", "invalid"), ("queued", "failed"), ("running", "failed"),
    ("failed", "queued"), ("draft", "approved"), ("approved", "draft"), ("draft", "rejected"), ("invalid", "rejected"),
    ("approved", "applied"), ("draft", "superseded"), ("invalid", "superseded"), ("approved", "superseded"),
}


def _pairs() -> set[tuple[str, str]]:
    return {(src, dst) for src, targets in TRANSITIONS.items() for dst in targets}


def test_literals_are_the_design_values() -> None:
    assert STATUSES == get_args(ProposalStatus) == (
        "queued", "running", "failed", "draft", "invalid", "approved", "applied", "rejected", "superseded")
    assert ERROR_CODES == get_args(ProposalErrorCode) == (
        "round_changed", "llm_error", "budget_exceeded", "no_prepared_response", "server_restarted", "reset", "internal")


def test_status_groups_partition_all_statuses() -> None:
    groups = list(STATUS_GROUPS.values())
    assert len(groups) == 4
    assert sum(len(g) for g in groups) == len(STATUSES)  # 서로소
    assert frozenset().union(*groups) == frozenset(STATUSES)


def test_transitions_cover_all_four_groups() -> None:
    """모든 상태가 표에 있고, 종결 군만 나가는 전이가 없으며, 나머지 세 군은 모두 나가는 전이가 있다."""
    assert set(TRANSITIONS) == set(STATUSES)
    for name, group in STATUS_GROUPS.items():
        for status in group:
            assert bool(TRANSITIONS[status]) == (name != "closed"), (name, status)
    reached = {dst for _, dst in _pairs()} | {"queued"}  # queued는 request가 만든다
    assert reached == set(STATUSES)


def test_transitions_equal_the_design_table() -> None:
    assert _pairs() == DESIGN_TRANSITIONS


@pytest.mark.parametrize("src, dst", sorted(DESIGN_TRANSITIONS))
def test_can_transition_allows_table_rows(src: ProposalStatus, dst: ProposalStatus) -> None:
    assert can_transition(src, dst)


@pytest.mark.parametrize("src, dst", [("draft", "applied"), ("rejected", "draft"), ("applied", "superseded"),
                                      ("invalid", "approved"), ("failed", "running"), ("queued", "draft")])
def test_can_transition_refuses_others(src: ProposalStatus, dst: ProposalStatus) -> None:
    assert not can_transition(src, dst)


def test_named_status_sets() -> None:
    assert IN_FLIGHT_STATUSES == {"queued", "running"}  # 시작 정리(E36)
    assert TERMINAL_STATUSES == {"applied", "rejected", "superseded"}
    assert SUGGESTION_BASE_STATUSES == {"approved", "applied", "superseded"}  # class_suggestion 대상(E23), draft 아님


def test_error_messages_cover_every_error_code() -> None:
    assert set(ERROR_MESSAGES) == set(ERROR_CODES)
    for message in ERROR_MESSAGES.values():
        assert message.strip() and "{" not in message  # 고정 문장(서식 자리가 없다, E42)


def test_generate_failed_keeps_code_and_detail() -> None:
    exc = GenerateFailed("round_changed", "payload 라운드 2, 제안 라운드 1")
    assert exc.code == "round_changed" and exc.detail.startswith("payload")
    assert GenerateFailed("llm_error").code == "llm_error"
    with pytest.raises(ValueError, match="닫힌 오류 코드"):
        GenerateFailed("timeout")  # type: ignore[arg-type]


def test_proposal_key_format() -> None:
    assert proposal_key("01HZX", 2, "0.3.0", "1.0.0") == "01HZX|r2|0.3.0|1.0.0"  # E22


def test_record_fields_match_the_row_columns() -> None:
    """ProposalRecord는 ontology_proposal 행 하나다. 컬럼 이름이 같아야 한다(check_result 포함, 2R4)."""
    columns = {c.name for c in OntologyProposalRow.__table__.columns}
    assert {f.name for f in fields(ProposalRecord)} == columns
    assert "check_result" in columns


def test_records_module_has_the_fixed_public_names() -> None:
    """U3b·U4·U5가 읽는 이름(설계서 'U3a 접점 고정')."""
    for name in ("ProposalStatus", "ProposalErrorCode", "ERROR_MESSAGES", "TRANSITIONS", "ProposalRecord",
                 "GenerateResult", "GenerateFailed", "ProposalGenerator", "ProposalStore", "OntologyHistory",
                 "ProposalDeps"):
        assert hasattr(records, name), name
