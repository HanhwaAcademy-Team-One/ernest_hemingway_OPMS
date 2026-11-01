"""웹 등록 판단의 가능 여부(CR-010 J7·J8). 순수 함수 하나. 화면은 이 결과(allowed·blockers)만 본다.

- accept: 상태가 WEB_DECISIONS["accept"]의 출발 상태(draft·declined)이고 현재 기준 check_proposal에 오류가 없을 때만
  (check_ok가 거짓이면 blocker basis_check_failed, 25 D1)
- decline: 상태가 WEB_DECISIONS["decline"]의 출발 상태(draft·accepted)이면 기준 검사와 무관하게 된다(25 R1)
- invalid는 blocker invalid_proposal(관리자가 CLI로 reject, 25 S4), 그 밖에 출발 상태가 아닌 판단은 status_not_decidable
- web_decisions가 꺼져 있으면 allowed가 비고 blocker는 web_decisions_disabled 하나(J8)
check_ok가 None이면 기준 검사를 하지 않았다는 뜻이다(A-35 decline 경로, Neo4j를 부르지 않는다). 그때 accept는 allowed에
넣지 않고 blocker도 붙이지 않는다(판정하지 않았으므로). accept 판정에는 늘 참·거짓을 넘긴다.
neo4j·sqlalchemy·ontology.loader를 import하지 않는다(G15).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

from registry.proposals.records import DECISIONS, WEB_DECISIONS, ProposalDecision, ProposalStatus

# contracts.ProposalDecisionBlocker와 같다(get_args 비교 테스트). 순서가 응답 blockers의 순서다
DecisionBlocker = Literal["web_decisions_disabled", "invalid_proposal", "status_not_decidable", "basis_check_failed"]
BLOCKERS: tuple[DecisionBlocker, ...] = get_args(DecisionBlocker)
INVALID_STATUS: ProposalStatus = "invalid"
CHECKED_DECISION: ProposalDecision = "accept"  # 현재 기준 검사가 오류 없을 때만 되는 판단(J7)


@dataclass(frozen=True)
class DecisionOptions:
    """allowed는 DECISIONS 순서(accept, decline), blockers는 BLOCKERS 순서이고 겹치지 않는다."""

    allowed: tuple[ProposalDecision, ...]
    blockers: tuple[DecisionBlocker, ...]


def _blocker(decision: ProposalDecision, status: ProposalStatus, check_ok: bool | None) -> DecisionBlocker | None:
    """이 판단을 막는 이유. 막지 않으면 None. check_ok None인 accept는 따로 다룬다(decision_options)."""
    if status not in WEB_DECISIONS[decision][0]:
        return "invalid_proposal" if status == INVALID_STATUS else "status_not_decidable"
    if decision == CHECKED_DECISION and check_ok is False:
        return "basis_check_failed"
    return None


def decision_options(status: ProposalStatus, check_ok: bool | None, enabled: bool) -> DecisionOptions:
    """판단 가능 여부(J7). enabled = settings.proposal_review.web_decisions."""
    if not enabled:
        return DecisionOptions(allowed=(), blockers=("web_decisions_disabled",))
    allowed: list[ProposalDecision] = []
    found: set[DecisionBlocker] = set()
    for decision in DECISIONS:
        blocker = _blocker(decision, status, check_ok)
        if blocker is not None:
            found.add(blocker)
        elif decision != CHECKED_DECISION or check_ok is True:
            allowed.append(decision)
    return DecisionOptions(allowed=tuple(allowed), blockers=tuple(b for b in BLOCKERS if b in found))
