"""분기 규칙(PRD 8절). State만 읽는 순수 함수다. 이슈 판단은 lifecycle.py로만 하고, 이슈 등급으로 성공 여부를 추정하지 않는다."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from langgraph.graph import END

from registry import lifecycle
from registry.config import get_settings

State = Mapping[str, Any]


def route_after_mapping(state: State) -> Literal["extract", "stage_review"]:
    threshold = get_settings().mapping.threshold
    if state.get("class_code") and state.get("class_confidence", 0.0) >= threshold:
        return "extract"
    return "stage_review"


def route_after_validate(state: State) -> Literal["extract", "dedupe"]:
    return "extract" if state.get("retry_targets") else "dedupe"


def route_after_review(state: State) -> str:
    if lifecycle.has_issue(state, "review", "invalid_decision"):
        return "review"  # 반영하지 않고 다시 멈춘다
    action = (state.get("decision") or {}).get("action")
    if action == "recheck":
        return "dedupe"  # 값은 그대로, 후보만 지금 마스터로 다시 계산한다(CR-004 D6)
    if action in ("reject", "auto_hold"):
        return END
    if action == "set_class":
        return "extract"
    if action == "edit":
        return "normalize"
    if action == "approve":
        if state.get("repinned"):
            return "normalize"  # 새 버전으로 재검증 후 다시 검토. repinned는 다음 재개에서 다시 계산된다
        if lifecycle.approve_blockers(state):
            return "review"
        return "reserve_part_no"
    raise ValueError(f"알 수 없는 검토 결정: {action!r}")


def route_after_reserve(state: State) -> Literal["review", "register"]:
    return "review" if state.get("part_no") is None else "register"


def route_after_register(state: State) -> str:
    outcome = state.get("register_outcome")
    if outcome in ("committed", "dry_run"):
        return END
    if outcome == "rolled_back":
        return "review"
    if outcome == "stale":
        return "dedupe"  # 등록 순간 confirmed가 새로 나타남. 새 후보를 반영해 다시 검토한다
    raise ValueError(f"알 수 없는 등록 결과: {outcome!r}")
