"""08 review. 판단은 decision.py의 순수 함수가 하고, 노드는 interrupt와 재개 후 쓰기만 한다.

interrupt 앞에는 부수 효과가 없다. payload를 운영 DB(review_payload)에 남기는 일은 그래프를 돌린 쪽(service.py)이 한다.
재개 후 쓰기(review_action, edit의 human 이벤트, 반려 상태)는 action_id = "{review_id}-r{현재 라운드}"와 event_key로 멱등하다.
쓰기 도중 죽어 다시 실행돼도 LangGraph가 체크포인트의 재개 값을 다시 주므로 interrupt하지 않고 같은 쓰기를 한다.

반려로 끝나면 그 검토 건의 active 예약을 record_resume보다 먼저 폐기한다(CR-001 T6·R3). 폐기가 실패하면 운영 DB는 아직
대기 상태라 registry retry로 깔끔하게 이어진다. 폐기는 active에만 매치하므로 다시 실행하면 None이고 아무것도 하지 않는다.
폐기할지는 decision.reservation_void_reason(apply_decision의 결과)이 정한다.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from registry.context import RegistryContext, require, resolve_context
from registry.decision import apply_decision, auto_decide, build_payload, current_round, reservation_void_reason
from registry.history import human_events
from registry.state import PipelineState
from registry.stores.ops_repo import OpsRepo


def action_id(review_id: str, review_round: int) -> str:
    return f"{review_id}-r{review_round}"


def record_resume(ops: OpsRepo, state: PipelineState, decision: Mapping[str, Any], delta: Mapping[str, Any],
                  rnd: int) -> None:
    reviewer = str(decision.get("reviewer") or "")
    ops.record_review_action(action_id=action_id(state["review_id"], rnd), review_id=state["review_id"],
                             review_round=rnd, reviewer=reviewer, action=str(decision.get("action")),
                             payload=dict(decision))
    if decision.get("action") == "edit" and "overrides" in delta:  # 계약에 맞지 않아 반영하지 않은 edit는 쓰지 않는다
        keys = list((decision.get("edits") or {}).keys())
        ops.add_evidence_events(human_events(state, delta["overrides"], keys, rnd, reviewer))
    status = delta.get("status")
    if status in ("rejected", "needs_review") and ops.get_review_task(state["review_id"]) is not None:
        ops.update_review_task(state["review_id"], status=status)


def review(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    ontology = require(ctx.ontology, "ontology")
    ops = require(ctx.ops, "ops")
    rnd = current_round(state)
    # 표시 번호는 운영 DB에만 있다. 운영 DB에 없는 실행(Studio에서 직접 입력)은 ULID를 그대로 보인다
    task = ops.get_review_task(state["review_id"])
    payload = build_payload(
        state, ontology.load(state["ontology_version"]),
        review_no=task["review_no"] if task else state["review_id"], doc_no=task["doc_no"] if task else state["doc_id"],
    )
    if ctx.review_mode == "auto":
        decision: Any = auto_decide(state)
    else:
        decision = interrupt(payload.model_dump(mode="json"))
    delta = apply_decision(state, decision, ontology.current_version(), ontology.load)
    void_reason = reservation_void_reason(delta)
    if void_reason is not None:  # Neo4j 폐기를 운영 DB 기록보다 먼저(R3)
        require(ctx.products, "products").void_active_reservation(state["review_id"], void_reason)
    record_resume(ops, state, decision, delta, rnd)
    return {**delta, "review_round": rnd}
