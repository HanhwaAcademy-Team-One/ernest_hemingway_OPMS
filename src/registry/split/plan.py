"""분할 판단: 규칙 목록에서 처음 맞는 하나로 분할안을 만들고(propose), 확인이 필요한지 본다(CR-012 3.3·3.4절)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from registry.config import SplitAutoConfirmSettings, SplitSettings
from registry.ontology.compiled import CompiledOntology
from registry.parsing.base import DocLayout, ParseError
from registry.split.model import (
    BlockRef, CandidatePlan, DocPlan, SplitDecision, SplitMethod, SplitOption, SplitProposal, SplitReason,
)
from registry.split.rules import DEFAULT_RULES, RuleContext, SplitRule
from registry.split.signals import plan_signals


@dataclass(frozen=True)
class Evaluation:
    recommended: SplitMethod
    split: SplitOption | None
    alternative: SplitOption | None
    reasons: list[SplitReason]

    @property
    def ambiguous(self) -> bool:
        return self.recommended == "single" and bool(self.reasons)


def _also_splits(rule: SplitRule, ctx: RuleContext) -> bool:
    try:
        outcome = rule(ctx)
    except ParseError:  # 후보가 상한을 넘는 분할도 '나누려 한다'는 뜻이다
        return True
    return outcome is not None and outcome.split is not None


def evaluate(ctx: RuleContext, rules: Sequence[SplitRule]) -> Evaluation:
    """위에서부터 처음 맞는 규칙 하나가 정한다. 그 규칙이 나눌 때 아래 규칙도 나누려 하면(표와 제목이 함께 보임)
    어느 쪽도 고르지 않고 single + ambiguous로 두며 앞 규칙의 안을 alternative로 남긴다."""
    for i, rule in enumerate(rules):
        outcome = rule(ctx)
        if outcome is None:
            continue
        if outcome.split is None:
            return Evaluation("single", None, outcome.alternative, list(outcome.reasons))
        if any(_also_splits(later, ctx) for later in rules[i + 1:]):
            return Evaluation("single", None, outcome.split, ["table_and_sections"])
        return Evaluation(outcome.split.method, outcome.split, None, ["multiple_candidates"])
    return Evaluation("single", None, None, [])


def single_candidate(block_ids: list[str]) -> CandidatePlan:
    """나누지 않는 계획: 문서 전체가 후보 1개다(표시 이름은 쓰지 않는다. 후보가 하나면 화면에 후보 표시가 없다)."""
    return CandidatePlan(candidate_no=1, block_ids=list(block_ids), common_block_ids=[], label="")


def _evaluate(layout: DocLayout, snapshot: CompiledOntology, cfg: SplitSettings,
              rules: Sequence[SplitRule]) -> tuple[RuleContext, Evaluation]:
    ctx = RuleContext.build(layout, snapshot, cfg)
    return ctx, (evaluate(ctx, rules) if cfg.enabled else Evaluation("single", None, None, []))


def plan_candidates(layout: DocLayout, snapshot: CompiledOntology, cfg: SplitSettings, version: str, *,
                    rules: Sequence[SplitRule] = DEFAULT_RULES) -> DocPlan:
    """규칙의 판단을 그대로 계획으로 바꾼다(사람 확인 전). 나누지 않으면 문서 전체가 후보 1개다.
    split.enabled가 false면 규칙을 돌리지 않고 single이다(M10). 후보 수가 상한을 넘으면 ParseError."""
    ctx, ev = _evaluate(layout, snapshot, cfg, rules)
    option = ev.split
    return DocPlan(method=ev.recommended, version=version,
                   candidates=option.candidates if option else [single_candidate([b["block_id"] for b in layout.blocks])],
                   signals=plan_signals(ctx, option or ev.alternative, ambiguous=ev.ambiguous))


def propose(layout: DocLayout, snapshot: CompiledOntology, cfg: SplitSettings, version: str, *,
            rules: Sequence[SplitRule] = DEFAULT_RULES) -> SplitProposal:
    """확인 화면에 보일 분할안. 확인이 필요 없는 문서(single, 애매함 없음)도 같은 모양이다."""
    ctx, ev = _evaluate(layout, snapshot, cfg, rules)
    blocks = [BlockRef(block_id=b["block_id"], kind=b["kind"], text=b["text"], sheet=b["sheet"], cell=b["cell"])
              for b in layout.blocks]
    return SplitProposal(version=version, recommended=ev.recommended, split=ev.split, alternative=ev.alternative,
                         reasons=ev.reasons, blocks=blocks,
                         signals=plan_signals(ctx, ev.split or ev.alternative, ambiguous=ev.ambiguous))


def needs_confirmation(proposal: SplitProposal) -> bool:
    """recommended가 single이 아니거나 reasons가 있으면 True(M17 '항상')."""
    return proposal.recommended != "single" or bool(proposal.reasons)


# 사람 확인 없이 확정해도 되는 분할의 조건(사용자 결정 11/09). 설정으로 넓힐 수 없다: 설정(split.auto_confirm)은 조이기만 한다
AUTO_CONFIRM_METHODS: frozenset[SplitMethod] = frozenset({"table_rows", "sections"})
AUTO_CONFIRM_REASONS: frozenset[SplitReason] = frozenset({"multiple_candidates"})  # 다른 이유가 하나라도 섞이면 사람이 본다


def can_auto_confirm(proposal: SplitProposal, cfg: SplitSettings) -> bool:
    """애매함 없이 나뉜 분할안인가: 표 행/제목 구역으로 나뉘어 후보가 2개 이상이고, 확인 이유가 multiple_candidates뿐이며,
    규칙이 물러난 안(alternative)도 애매함 신호도 없고, 후보 수가 settings.split.auto_confirm.max_candidates 이하다.
    needs_confirmation이 참인 분할안에만 뜻이 있다(확인이 필요 없는 문서는 확인 단계를 지나지 않는다)."""
    auto = cfg.auto_confirm
    option = proposal.split
    return (auto.enabled and proposal.recommended in AUTO_CONFIRM_METHODS and option is not None
            and 2 <= len(option.candidates) <= auto.max_candidates
            and set(proposal.reasons) == AUTO_CONFIRM_REASONS
            and proposal.alternative is None and not proposal.signals.get("ambiguous"))


@dataclass(frozen=True)
class AutoDecision:
    """사람 확인 없이 내리는 분할 결정. resolved_ambiguity는 '애매함 없음'이 아니었는데 규칙의 추천대로 넘겼다는 뜻이다
    (서비스가 결정자 이름을 달리 남겨 기록에서 구분한다)."""

    decision: SplitDecision
    resolved_ambiguity: bool


def auto_decision(proposal: SplitProposal, cfg: SplitSettings) -> AutoDecision | None:
    """확인이 필요한 분할안을 사람 대기 없이 넘길 결정(사용자 결정 11/09). 없으면 None(사람이 확인한다).

    - 애매함 없는 분할(can_auto_confirm)은 이대로 나눈다.
    - 그 밖(이유가 섞였거나 규칙이 나누지 않은 애매한 분할)은 resolve_ambiguous일 때 규칙의 추천을 그대로 따른다: 추천이 나눔이면
      나누고(후보 수가 auto_confirm.max_candidates 이하일 때만), 추천이 single이면 문서 전체를 후보 1개로 둔다.
      물러난 안(alternative)은 고르지 않는다: 고르면 참고용 표가 부품 N개로 쪼개질 수 있어 추천을 따르는 쪽이 예측 가능하다.
    어느 쪽이든 이유(reasons)와 애매함 신호는 분할안·plan_signals에 그대로 남아 이후 검토와 감사가 쓴다.
    needs_confirmation이 참인 분할안에만 뜻이 있다(확인이 필요 없는 분할안은 None)."""
    auto = cfg.auto_confirm
    if not auto.enabled or not needs_confirmation(proposal):
        return None
    if can_auto_confirm(proposal, cfg):
        return AutoDecision(SplitDecision(action="split"), resolved_ambiguity=False)
    return _follow_recommendation(proposal, auto) if auto.resolve_ambiguous else None


def _follow_recommendation(proposal: SplitProposal, auto: SplitAutoConfirmSettings) -> AutoDecision | None:
    if proposal.recommended == "single":
        return AutoDecision(SplitDecision(action="no_split"), resolved_ambiguity=True)
    option = proposal.split
    if proposal.recommended in AUTO_CONFIRM_METHODS and option is not None and 2 <= len(option.candidates) <= auto.max_candidates:
        return AutoDecision(SplitDecision(action="split"), resolved_ambiguity=True)
    return None
