"""분할 확인 결정을 확정 계획으로 바꾼다(CR-012 3.4절 '확인 동작'). 순수 함수다."""

from __future__ import annotations

from dataclasses import replace

from registry.split.model import (
    DocPlan,
    InvalidSplitDecision,
    SplitDecision,
    SplitOption,
    SplitProposal,
    SplitTooFew,
)
from registry.split.plan import single_candidate


def _chosen_option(proposal: SplitProposal, decision: SplitDecision) -> SplitOption:
    option = proposal.split if decision.use == "proposal" else proposal.alternative
    if option is None:
        raise InvalidSplitDecision(f"고를 수 없는 안입니다(use={decision.use})")
    return option


def decide(proposal: SplitProposal, decision: SplitDecision) -> DocPlan:
    """no_split이면 문서 전체가 후보 1개인 single 계획. split이면 고른 안에서 exclude 후보의 블록을 모든 후보의 공통 블록으로 옮기고
    남은 후보를 원래 순서로 1..N 다시 번호 매긴다. 남은 후보가 2개 미만이면 SplitTooFew, 없는 후보 번호·고를 수 없는 안이면
    InvalidSplitDecision."""
    if decision.action == "no_split":
        if decision.exclude:
            raise InvalidSplitDecision("나누지 않기에는 뺄 후보를 줄 수 없습니다")
        return DocPlan(method="single", version=proposal.version,
                       candidates=[single_candidate([b.block_id for b in proposal.blocks])], signals=proposal.signals)
    option = _chosen_option(proposal, decision)
    excluded = set(decision.exclude)
    unknown = sorted(excluded - {c.candidate_no for c in option.candidates})
    if unknown:
        raise InvalidSplitDecision(f"분할안에 없는 후보 번호입니다: {unknown}")
    kept = [c for c in option.candidates if c.candidate_no not in excluded]
    if len(kept) < 2:
        raise SplitTooFew(f"남은 후보가 {len(kept)}개입니다. 나누려면 2개 이상이어야 합니다")
    owned = {block_id for c in kept for block_id in c.block_ids}
    common = [b.block_id for b in proposal.blocks if b.block_id not in owned]
    return DocPlan(method=option.method, version=proposal.version, signals=proposal.signals,
                   candidates=[replace(c, candidate_no=no, common_block_ids=list(common)) for no, c in enumerate(kept, start=1)])
