"""07 stage_review. 검토 대기 기록(PRD 7절): review_task(in_review, 클래스·규칙 버전·모델·프롬프트 버전), evidence(최신값),
evidence_event(현재 라운드의 code 이벤트와 시도별 llm 이벤트). 이벤트 키가 결정적이라 다시 실행돼도 중복되지 않는다.

운영 DB에 검토 건이 없는 실행(Studio에서 직접 입력)은 review_task를 건너뛰고 근거·이력만 남긴다.

review_mode="agent"(CR-013)이고 이 라운드를 에이전트가 자동 승인하면 상태를 검토 대기로 바꾸지 않는다(처리 중 그대로).
자동 승인 건이 검토 대기 목록·처리 현황에 잠깐 '검토 대기'로 보이지 않게 하려는 것이다. 판단은 바로 다음 review 노드와 같은
순수 함수(decision.agent_decide)를 같은 State로 부르므로 어긋나지 않는다. 자동 승인 뒤 예약·등록에서 되돌아오면 라우터가
여기로 다시 보내(routing.back_to_human) 그때 검토 대기로 바꾼다(라운드 2라 자동 승인하지 않는다).
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.decision import agent_decide, build_payload, current_round
from registry.history import evidence_rows, staging_events
from registry.llm.client import prompt_versions
from registry.state import PipelineState


def agent_will_approve(ctx: RegistryContext, state: PipelineState) -> bool:
    """review 노드가 이 State로 자동 승인할 것인가. 판정은 표시 번호와 무관하므로 번호 자리에는 ULID를 넣는다."""
    if ctx.review_mode != "agent":
        return False
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    payload = build_payload(state, snapshot, review_no=state["review_id"], doc_no=state["doc_id"])
    return agent_decide(payload.model_dump(mode="json")) is not None


def stage_review(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    ops = require(ctx.ops, "ops")
    settings = require(ctx.settings, "settings")
    waits = not agent_will_approve(ctx, state)
    if ops.get_review_task(state["review_id"]) is not None:
        fields: dict[str, Any] = {"class_code": state.get("class_code"), "ontology_version": state.get("ontology_version"),
                                  "model": settings.LLM_MODEL, "prompt_versions": prompt_versions()}
        ops.update_review_task(state["review_id"], **({"status": "in_review"} if waits else {}), **fields)
    ops.upsert_evidence(state["review_id"], evidence_rows(state))
    ops.add_evidence_events(staging_events(state, current_round(state)))
    return {"status": "in_review"} if waits else {}
