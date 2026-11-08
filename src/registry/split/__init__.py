"""한 문서 여러 부품(다중 후보) 분할 규칙(CR-012 3.3·3.4·4.2절). 순수 함수다. 입출력은 파서의 DocLayout과 스냅샷뿐이다.

공개 이름은 4.2절 그대로다: plan_candidates, propose, needs_confirmation, decide와 그 타입. 애매함 없는 분할은 can_auto_confirm이
가려 사람 확인 없이 확정한다(11/09).
규칙은 SplitRule 전략의 순서 있는 목록(DEFAULT_RULES)이고 propose·plan_candidates의 rules 인자로 바꿔 끼울 수 있다.
"""

from registry.split.decision import decide
from registry.split.model import (
    BlockRef,
    CandidatePlan,
    DocPlan,
    InvalidSplitDecision,
    OptionMethod,
    SplitDecision,
    SplitError,
    SplitMethod,
    SplitOption,
    SplitProposal,
    SplitReason,
    SplitTooFew,
)
from registry.split.plan import can_auto_confirm, needs_confirmation, plan_candidates, propose
from registry.split.reasons import REASON_MESSAGES
from registry.split.rules import DEFAULT_RULES, RuleContext, RuleOutcome, SplitRule

__all__ = [
    "DEFAULT_RULES", "REASON_MESSAGES", "BlockRef", "CandidatePlan", "DocPlan", "InvalidSplitDecision", "OptionMethod",
    "RuleContext", "RuleOutcome", "SplitDecision", "SplitError", "SplitMethod", "SplitOption", "SplitProposal",
    "SplitReason", "SplitRule", "SplitTooFew", "can_auto_confirm", "decide", "needs_confirmation", "plan_candidates", "propose",
]
