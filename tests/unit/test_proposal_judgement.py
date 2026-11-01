"""웹 등록 판단 가능 여부(CR-010 J7·J8, proposals/judgement.py): 상태 11 × enabled 2 × check_ok 셋(참·거짓·None) 표."""

from __future__ import annotations

import typing

import pytest

from registry import contracts as c
from registry.proposals.judgement import BLOCKERS, DecisionOptions, decision_options
from registry.proposals.records import STATUSES, ProposalStatus

ACCEPT_FROM = {"draft", "declined"}
DECLINE_FROM = {"draft", "accepted"}


def expected(status: ProposalStatus, check_ok: bool | None, enabled: bool) -> DecisionOptions:
    """표를 코드와 따로 적는다(J7): accept는 상태 + 현재 기준 검사, decline은 상태만, invalid는 invalid_proposal."""
    if not enabled:
        return DecisionOptions((), ("web_decisions_disabled",))
    allowed, blockers = [], []
    if status in ACCEPT_FROM:
        if check_ok is True:
            allowed.append("accept")
        elif check_ok is False:
            blockers.append("basis_check_failed")
    if status in DECLINE_FROM:
        allowed.append("decline")
    if status == "invalid":
        blockers.append("invalid_proposal")
    elif status not in ACCEPT_FROM & DECLINE_FROM:  # 두 판단 중 하나라도 출발 상태가 아니다
        blockers.append("status_not_decidable")
    order = typing.get_args(c.ProposalDecisionBlocker)
    return DecisionOptions(tuple(allowed), tuple(sorted(blockers, key=order.index)))


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("check_ok", [True, False, None])
def test_decision_table(status: ProposalStatus, enabled: bool, check_ok: bool | None) -> None:
    assert decision_options(status, check_ok, enabled) == expected(status, check_ok, enabled)


@pytest.mark.parametrize("status", STATUSES)
def test_decline_does_not_depend_on_the_basis_check(status: ProposalStatus) -> None:
    results = {"decline" in decision_options(status, ok, True).allowed for ok in (True, False, None)}
    assert len(results) == 1
    assert results == {status in DECLINE_FROM}


def test_examples_of_the_design() -> None:
    assert decision_options("draft", True, True) == DecisionOptions(("accept", "decline"), ())
    assert decision_options("draft", False, True) == DecisionOptions(("decline",), ("basis_check_failed",))
    assert decision_options("accepted", True, True) == DecisionOptions(("decline",), ("status_not_decidable",))
    assert decision_options("declined", True, True) == DecisionOptions(("accept",), ("status_not_decidable",))
    assert decision_options("invalid", False, True) == DecisionOptions((), ("invalid_proposal",))
    assert decision_options("applied", True, True) == DecisionOptions((), ("status_not_decidable",))
    assert decision_options("draft", True, False) == DecisionOptions((), ("web_decisions_disabled",))
    assert decision_options("draft", None, True) == DecisionOptions(("decline",), ())  # accept는 판정하지 않았다


def test_blockers_match_the_contract_literal() -> None:
    assert BLOCKERS == typing.get_args(c.ProposalDecisionBlocker)
