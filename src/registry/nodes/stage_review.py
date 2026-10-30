"""07 stage_review. 검토 대기 기록(PRD 7절): review_task(in_review, 클래스·규칙 버전·모델·프롬프트 버전), evidence(최신값),
evidence_event(현재 라운드의 code 이벤트와 시도별 llm 이벤트). 이벤트 키가 결정적이라 다시 실행돼도 중복되지 않는다.

운영 DB에 검토 건이 없는 실행(Studio에서 직접 입력)은 review_task를 건너뛰고 근거·이력만 남긴다.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.decision import current_round
from registry.history import evidence_rows, staging_events
from registry.llm.client import prompt_versions
from registry.state import PipelineState


def stage_review(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    ops = require(ctx.ops, "ops")
    settings = require(ctx.settings, "settings")
    if ops.get_review_task(state["review_id"]) is not None:
        ops.update_review_task(state["review_id"], status="in_review", class_code=state.get("class_code"),
                               ontology_version=state.get("ontology_version"), model=settings.LLM_MODEL,
                               prompt_versions=prompt_versions())
    ops.upsert_evidence(state["review_id"], evidence_rows(state))
    ops.add_evidence_events(staging_events(state, current_round(state)))
    return {"status": "in_review"}
