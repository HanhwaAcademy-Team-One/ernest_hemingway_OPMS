"""웹 판단 가능 여부(CR-010 J7·J8). 순수 함수 하나. A-34(판단 상태)와 A-35(허용 판정)가 같은 함수를 쓴다.

- accept: 상태가 WEB_DECISIONS["accept"]의 출발 상태(draft·declined)이고 현재 기준 check_proposal에 오류가 없을 때만
  (check_ok가 참). 거짓이면 basis_check_failed(25 D1). None(기준을 계산하지 않음)이면 허용하지 않고 이유도 붙이지 않는다
- decline: 상태가 출발 상태(draft·accepted)면 된다. 기준과 무관하다(25 R1)
- invalid는 invalid_proposal(관리자가 CLI로 reject, 25 S4), 그 밖에 출발 상태가 아니면 status_not_decidable
- settings.proposal_review.web_decisions가 거짓이면 allowed 없음, blockers [web_decisions_disabled](J8)
blockers는 allowed에서 빠진 이유이고 계약 Literal(ProposalDecisionBlocker) 순서다. allowed는 DECISIONS 순서(accept, decline)다.
neo4j·sqlalchemy·ontology.loader를 import하지 않는다(G15).
"""

from __future__ import annotations

from typing import get_args

from registry.contracts import ProposalDecisionBlocker
from registry.proposals.records import DECISIONS, WEB_DECISIONS, ProposalDecision, ProposalStatus

BLOCKERS: tuple[ProposalDecisionBlocker, ...] = get_args(ProposalDecisionBlocker)
INVALID: ProposalStatus = "invalid"


def decision_options(status: ProposalStatus, check_ok: bool | None, enabled: bool
                     ) -> tuple[list[ProposalDecision], list[ProposalDecisionBlocker]]:
    """(allowed, blockers). check_ok는 현재 기준 검사에 오류가 없는가(모르면 None)."""
    if not enabled:
        return [], ["web_decisions_disabled"]
    allowed: list[ProposalDecision] = []
    reasons: set[ProposalDecisionBlocker] = set()
    for decision in DECISIONS:
        reason = _blocker(decision, status, check_ok)
        if reason is None and not (decision == "accept" and check_ok is None):
            allowed.append(decision)
        elif reason is not None:
            reasons.add(reason)
    return allowed, [b for b in BLOCKERS if b in reasons]


def _blocker(decision: ProposalDecision, status: ProposalStatus, check_ok: bool | None) -> ProposalDecisionBlocker | None:
    sources, _ = WEB_DECISIONS[decision]
    if status not in sources:
        return "invalid_proposal" if status == INVALID else "status_not_decidable"
    if decision == "accept" and check_ok is False:
        return "basis_check_failed"
    return None
