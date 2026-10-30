"""운영 DB의 근거·이력 행(PRD 10.7절 evidence·evidence_event). State만 받는 순수 함수다. 쓰기는 노드가 OpsRepo로 한다.

event_key = "{review_id}|{prop_key}|{stage}|r{현재 라운드}|t{retry_count}". 같은 노드가 다시 실행돼도 같은 키라 중복되지 않는다.
- code 이벤트(stage normalize): 그 라운드의 정규화 값
- llm 이벤트(stage extract): extraction_attempts의 시도마다. t는 그 시도의 retry_count. 라운드마다 그 시점의 시도 목록을 남긴다
- human 이벤트(stage review): edit로 받은 값. register 이벤트(stage register): 마스터에 실제로 남은 값
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from registry.state import PropValue

State = Mapping[str, Any]


def event_key(review_id: str, prop_key: str, stage: str, review_round: int, retry_count: int) -> str:
    return f"{review_id}|{prop_key}|{stage}|r{review_round}|t{retry_count}"


def _event(state: State, pv: Mapping[str, Any], *, stage: str, review_round: int, retry_count: int, actor: str,
           value: Any = None, use_value: bool = False) -> dict[str, Any]:
    evidence = pv.get("evidence") or {}
    return {"event_key": event_key(state["review_id"], pv["prop_key"], stage, review_round, retry_count),
            "review_id": state["review_id"], "prop_key": pv["prop_key"], "stage": stage, "review_round": review_round,
            "retry_count": retry_count, "actor": actor, "value": value if use_value else pv.get("value"),
            "unit": pv.get("unit"), "raw_value": pv.get("raw_value"), "methods": list(evidence.get("methods") or []),
            "confidence": evidence.get("confidence"), "trace_id": evidence.get("trace_id"),
            "ontology_version": state.get("ontology_version")}


def evidence_rows(state: State) -> list[dict[str, Any]]:
    """최신값 뷰(normalized). source는 사람 값이면 override."""
    overrides = state.get("overrides") or {}
    rows = []
    for key, pv in (state.get("normalized") or {}).items():
        evidence = pv.get("evidence") or {}
        rows.append({"prop_key": key, "value": pv.get("value"), "unit": pv.get("unit"), "raw_value": pv.get("raw_value"),
                     "candidates": pv.get("candidates"), "raw_text": evidence.get("raw_text"),
                     "block_id": evidence.get("block_id"), "methods": list(evidence.get("methods") or []),
                     "confidence": evidence.get("confidence"), "trace_id": evidence.get("trace_id"),
                     "source": "override" if key in overrides else "extracted"})
    return rows


def staging_events(state: State, review_round: int) -> list[dict[str, Any]]:
    """stage_review가 남기는 이벤트: 현재 라운드의 code 이벤트와 시도별 llm 이벤트."""
    retry = int(state.get("retry_count") or 0)
    events = [_event(state, pv, stage="normalize", review_round=review_round, retry_count=retry, actor="code")
              for pv in (state.get("normalized") or {}).values()]
    for attempt in state.get("extraction_attempts") or []:
        events += [_event(state, pv, stage="extract", review_round=review_round, retry_count=attempt["retry_count"],
                          actor="llm") for pv in attempt["props"].values()]
    return events


def human_events(state: State, overrides: Mapping[str, PropValue], keys: list[str], review_round: int,
                 reviewer: str) -> list[dict[str, Any]]:
    retry = int(state.get("retry_count") or 0)
    return [_event(state, overrides[k], stage="review", review_round=review_round, retry_count=retry, actor=reviewer)
            for k in keys if k in overrides]


def register_events(state: State, final_values: Mapping[str, Any]) -> list[dict[str, Any]]:
    """마스터에 실제로 남은 값(final_value). 라운드는 승인한 라운드(State의 review_round)."""
    normalized = state.get("normalized") or {}
    retry = int(state.get("retry_count") or 0)
    rnd = int(state.get("review_round") or 0)
    events = []
    for key, value in final_values.items():
        pv = normalized.get(key) or {"prop_key": key, "value": None, "unit": None, "raw_value": None,
                                     "evidence": {"methods": [], "confidence": None, "trace_id": None}}
        events.append(_event(state, pv, stage="register", review_round=rnd, retry_count=retry, actor="system",
                             value=value, use_value=True))
    return events
