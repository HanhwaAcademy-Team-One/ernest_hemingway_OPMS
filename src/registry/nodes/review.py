"""08 review. 판단은 decision.py의 순수 함수가 하고, 노드는 interrupt와 재개 후 쓰기만 한다.

interrupt 앞에는 부수 효과가 없다. payload를 운영 DB(review_payload)에 남기는 일은 그래프를 돌린 쪽(service.py)이 한다.
재개 후 쓰기(review_action, edit의 human 이벤트, 반려 상태)는 action_id = "{review_id}-r{현재 라운드}"와 event_key로 멱등하다.
쓰기 도중 죽어 다시 실행돼도 LangGraph가 체크포인트의 재개 값을 다시 주므로 interrupt하지 않고 같은 쓰기를 한다.

반려로 끝나면 그 검토 건의 active 예약을 record_resume보다 먼저 폐기한다(CR-001 T6·R3). 폐기가 실패하면 운영 DB는 아직
대기 상태라 registry retry로 깔끔하게 이어진다. 폐기는 active에만 매치하므로 다시 실행하면 None이고 아무것도 하지 않는다.
폐기할지는 decision.reservation_void_reason(apply_decision의 결과)이 정한다.

review_mode="agent"(CR-013 8단계)는 decision.agent_decide가 결정을 내면 interrupt하지 않는다. 이때는 interrupt를 받는 쪽이
없으므로 노드가 결정 뒤에 그 라운드 payload를 남긴다(감사 기록). 결정(review_action)을 payload보다 먼저 쓴다: 웹 재개는
'최신 payload 라운드에 결정이 없을 때'(service.paused_round)만 들어오므로, 자동 처리 중인 건에 사람이 끼어들 틈이 없다.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from registry.context import RegistryContext, require, resolve_context
from registry.decision import (agent_decide, apply_decision, auto_decide, build_payload, current_round,
                               reservation_void_reason)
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
    # 협력사 마스터는 단가 패널이 협력사를 보일 때만 읽는다(문서에서 읽은 이름을 코드로 찾거나 업로드에서 지정한 코드의 이름을 보인다)
    needs_master = bool(state.get("supplier")) or bool((state.get("doc_supplier") or {}).get("value"))
    payload = build_payload(
        state, ontology.load(state["ontology_version"]),
        review_no=task["review_no"] if task else state["review_id"], doc_no=task["doc_no"] if task else state["doc_id"],
        suppliers=require(ctx.products, "products").list_suppliers() if needs_master else (),
    )
    shown = payload.model_dump(mode="json")
    agent = agent_decide(shown) if ctx.review_mode == "agent" else None
    if ctx.review_mode == "auto":
        decision: Any = auto_decide(state)
    elif agent is not None:
        decision = agent
    else:
        decision = interrupt(shown)
    delta = apply_decision(state, decision, ontology.current_version(), ontology.load)
    void_reason = reservation_void_reason(delta)
    if void_reason is not None:  # Neo4j 폐기를 운영 DB 기록보다 먼저(R3)
        require(ctx.products, "products").void_active_reservation(state["review_id"], void_reason)
    record_resume(ops, state, decision, delta, rnd)
    if agent is not None:  # 결정 뒤에 payload(위 독스트링의 쓰기 순서). 같은 라운드는 덮어써 다시 실행돼도 같다
        ops.record_payload(state["review_id"], rnd, shown)
    return {**delta, "review_round": rnd}
