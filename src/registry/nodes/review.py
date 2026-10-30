"""08 review. 판단은 decision.py의 순수 함수가 하고, 노드는 interrupt와 (Step 8부터) 재개 후 쓰기만 한다.

interrupt 앞에는 부수 효과가 없다. payload를 운영 DB(review_payload)에 남기는 일은 그래프를 돌린 쪽(service.py)이 한다.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from registry.context import RegistryContext, require, resolve_context
from registry.decision import apply_decision, auto_decide, build_payload, current_round
from registry.state import PipelineState


def review(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    ontology = require(ctx.ontology, "ontology")
    rnd = current_round(state)
    # 표시 번호는 운영 DB에만 있다. 운영 DB에 없는 실행(Studio에서 직접 입력)은 ULID를 그대로 보인다
    task = require(ctx.ops, "ops").get_review_task(state["review_id"])
    payload = build_payload(
        state, ontology.load(state["ontology_version"]),
        review_no=task["review_no"] if task else state["review_id"], doc_no=task["doc_no"] if task else state["doc_id"],
    )
    if ctx.review_mode == "auto":
        decision: Any = auto_decide(state)
    else:
        decision = interrupt(payload.model_dump(mode="json"))
    delta = apply_decision(state, decision, ontology.current_version(), ontology.load)
    # Step 8: review_action·human 이벤트·반려 상태를 action_id = "{review_id}-r{rnd}"로 멱등하게 기록한다
    return {**delta, "review_round": rnd}
