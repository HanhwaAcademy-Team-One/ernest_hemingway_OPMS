"""제안 레코드 접점(CR-003 records.py): 상태 군·전이 표·오류 코드와 고정 문장. CR-010: 웹 판단 상태·전이·반복 판정."""

from __future__ import annotations

from dataclasses import fields
from typing import get_args

import pytest

from registry.proposals import records
from registry.proposals.records import (
    DECISION_CHANNELS, DECISIONS, ERROR_CODES, ERROR_MESSAGES, IN_FLIGHT_STATUSES, JUDGED_STATUSES, STATUS_GROUPS, STATUSES,
    SUGGESTION_BASE_STATUSES, TERMINAL_STATUSES, TRANSITIONS, WEB_DECISIONS, DecisionRecord, GenerateFailed,
    ProposalDecision, ProposalErrorCode, ProposalRecord, ProposalStatus, can_transition, decision_target, is_replay,
    proposal_key,
)
from registry.stores.ops_repo import OntologyProposalDecisionRow, OntologyProposalRow

# 설계서 3절 '상태 전이' 표(CR-003)와 CR-010 4.5절 표를 그대로 옮긴 것. records.TRANSITIONS가 이것과 같아야 한다
CR003_TRANSITIONS = {
    ("queued", "running"), ("running", "draft"), ("running", "invalid"), ("queued", "failed"), ("running", "failed"),
    ("failed", "queued"), ("draft", "approved"), ("approved", "draft"), ("draft", "rejected"), ("invalid", "rejected"),
    ("approved", "applied"), ("draft", "superseded"), ("invalid", "superseded"), ("approved", "superseded"),
}
# CR-010 4.5절 표의 행마다(전 → 후, 누가)
CR010_ROWS = [
    ({"draft", "declined"}, "accepted", "A-35 accept"),
    ({"draft", "accepted"}, "declined", "A-35 decline"),
    ({"draft", "accepted"}, "approved", "proposal apply"),
    ({"draft", "invalid", "accepted", "declined"}, "rejected", "proposal reject"),
    ({"draft", "invalid", "accepted", "declined", "approved"}, "superseded", "mark-synced"),
    ({"approved"}, "draft", "apply --revert"),
]
CR010_TRANSITIONS = {(src, dst) for sources, dst, _ in CR010_ROWS for src in sources}
# KAN-88: 검사 탈락(invalid)도 failed처럼 A-17 같은 키로 다시 요청할 수 있다(자동 시도 실패 뒤 버튼을 켜 두려고)
KAN88_TRANSITIONS = {("invalid", "queued")}
DESIGN_TRANSITIONS = CR003_TRANSITIONS | CR010_TRANSITIONS | KAN88_TRANSITIONS


def _pairs() -> set[tuple[str, str]]:
    return {(src, dst) for src, targets in TRANSITIONS.items() for dst in targets}


def test_literals_are_the_design_values() -> None:
    assert STATUSES == get_args(ProposalStatus) == (
        "queued", "running", "failed", "draft", "invalid", "accepted", "declined", "approved", "applied", "rejected",
        "superseded")
    assert ERROR_CODES == get_args(ProposalErrorCode) == (
        "round_changed", "llm_error", "budget_exceeded", "no_prepared_response", "server_restarted", "reset", "internal")


def test_status_groups_partition_all_statuses() -> None:
    groups = list(STATUS_GROUPS.values())
    assert list(STATUS_GROUPS) == ["in_flight", "generated", "judged", "approved", "closed"]
    assert len(groups) == 5
    assert sum(len(g) for g in groups) == len(STATUSES)  # 서로소
    assert frozenset().union(*groups) == frozenset(STATUSES)


def test_transitions_cover_all_groups() -> None:
    """모든 상태가 표에 있고, 종결 군만 나가는 전이가 없으며, 나머지 군(judged 포함)은 모두 나가는 전이가 있다."""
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
                                      ("invalid", "approved"), ("failed", "running"), ("queued", "draft"),
                                      # CR-010: 웹 판단은 draft·accepted·declined 사이에서만. declined는 apply로 가지 않는다
                                      ("invalid", "accepted"), ("invalid", "declined"), ("declined", "approved"),
                                      ("accepted", "draft"), ("declined", "draft"), ("accepted", "applied"),
                                      ("approved", "accepted"), ("rejected", "accepted"), ("superseded", "declined"),
                                      ("queued", "accepted"), ("failed", "declined")])
def test_can_transition_refuses_others(src: ProposalStatus, dst: ProposalStatus) -> None:
    assert not can_transition(src, dst)


def test_named_status_sets() -> None:
    assert IN_FLIGHT_STATUSES == {"queued", "running"}  # 시작 정리(E36)
    assert TERMINAL_STATUSES == {"applied", "rejected", "superseded"}
    assert SUGGESTION_BASE_STATUSES == {"approved", "applied", "superseded"}  # class_suggestion 대상(E23), draft 아님
    assert JUDGED_STATUSES == {"accepted", "declined"}  # 웹 판단(CR-010 J1). 종결이 아니다
    assert records.REQUEUE_STATUSES == {"failed", "invalid"}  # A-17 같은 키 재요청(E2, KAN-88)
    assert all(can_transition(s, "queued") for s in records.REQUEUE_STATUSES)
    assert not JUDGED_STATUSES & (TERMINAL_STATUSES | SUGGESTION_BASE_STATUSES | IN_FLIGHT_STATUSES)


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
                 "ProposalDeps",
                 # CR-010 C10-0 접점(C10-1·C10-2가 읽는다)
                 "JUDGED_STATUSES", "WEB_DECISIONS", "DECISIONS", "ProposalDecision", "DecisionRecord",
                 "ProposalSummaryRecord", "DecisionAudit", "DecisionProblem", "DigestMismatch", "is_replay"):
        assert hasattr(records, name), name


# ---------------------------------------------------------------- CR-010 웹 판단(4.5절)


@pytest.mark.parametrize(("sources", "dst", "who"), CR010_ROWS, ids=[row[2] for row in CR010_ROWS])
def test_every_cr010_row_is_in_the_table(sources: set[ProposalStatus], dst: ProposalStatus, who: str) -> None:
    for src in sources:
        assert can_transition(src, dst), (who, src, dst)


def test_judged_statuses_have_exactly_the_design_exits() -> None:
    """accepted: 웹 decline / apply / CLI reject / mark-synced. declined: 웹 accept / CLI reject / mark-synced."""
    assert TRANSITIONS["accepted"] == {"declined", "approved", "rejected", "superseded"}
    assert TRANSITIONS["declined"] == {"accepted", "rejected", "superseded"}
    assert TRANSITIONS["draft"] == {"accepted", "declined", "approved", "rejected", "superseded"}


def test_web_decisions_are_inside_the_transition_table() -> None:
    """WEB_DECISIONS의 모든 (출발, 도착)이 전이 표 안이고, 도착은 judged 상태, 출발은 draft·accepted·declined다."""
    assert DECISIONS == get_args(ProposalDecision) == ("accept", "decline")
    assert tuple(WEB_DECISIONS) == DECISIONS
    assert WEB_DECISIONS["accept"] == ({"draft", "declined"}, "accepted")
    assert WEB_DECISIONS["decline"] == ({"draft", "accepted"}, "declined")
    for sources, dst in WEB_DECISIONS.values():
        assert dst in JUDGED_STATUSES
        assert sources <= {"draft", "accepted", "declined"}
        assert all(can_transition(src, dst) for src in sources)
    # judged로 가는 전이는 모두 웹 판단이다(그 밖의 경로로 accepted·declined가 생기지 않는다)
    into_judged = {(src, dst) for src, targets in TRANSITIONS.items() for dst in targets if dst in JUDGED_STATUSES}
    assert into_judged == {(src, dst) for sources, dst in WEB_DECISIONS.values() for src in sources}


def test_decision_target_and_channels() -> None:
    assert (decision_target("accept"), decision_target("decline")) == ("accepted", "declined")
    with pytest.raises(ValueError, match="알 수 없는 판단"):
        decision_target("approve")  # type: ignore[arg-type]
    assert DECISION_CHANNELS == ("web",)


def _last(decision: ProposalDecision = "accept", *, reviewer: str = "kim", comment: str = "",
          digest: str = "v1:" + "0" * 64) -> DecisionRecord:
    return DecisionRecord(decision_id="D1", proposal_id="P1", seq=1, decision=decision, from_status="draft",
                          to_status=decision_target(decision), reviewer=reviewer, comment=comment, channel="web",
                          content_digest=digest, basis_version="0.3.0", decided_at="2026-11-02T00:00:00+00:00")


def test_is_replay_needs_the_target_status_and_the_same_decision_row() -> None:
    """J10: 지금 상태 = 이 판단의 도착 상태이고 마지막 판단의 (판단, 이름, 메모, 지문)이 요청과 같을 때만 반복이다."""
    digest = "v1:" + "0" * 64
    same = {"decision": "accept", "reviewer": "kim", "comment": "", "digest": digest}
    assert is_replay("accepted", _last(), **same)  # type: ignore[arg-type]
    assert not is_replay("draft", _last(), **same)  # type: ignore[arg-type]  # 상태가 도착 상태가 아니다(revert 뒤)
    assert not is_replay("accepted", None, **same)  # type: ignore[arg-type]
    for changes in ({"reviewer": "lee"}, {"comment": "다름"}, {"digest": "v1:" + "1" * 64}):
        assert not is_replay("accepted", _last(), **{**same, **changes})  # type: ignore[arg-type]
    assert not is_replay("accepted", _last("decline"), **same)  # type: ignore[arg-type]
    assert is_replay("declined", _last("decline", comment="근거"), decision="decline", reviewer="kim", comment="근거",
                     digest=digest)


def test_decision_record_fields_match_the_row_columns() -> None:
    """DecisionRecord는 ontology_proposal_decision 행 하나다(컬럼 이름이 같다)."""
    columns = {c.name for c in OntologyProposalDecisionRow.__table__.columns}
    assert {f.name for f in fields(DecisionRecord)} == columns
