"""라우터의 모든 분기를 State dict로 직접 검증한다(PRD 8절)."""

from __future__ import annotations

from typing import Any

import pytest
from langgraph.graph import END

from registry import routing
from registry.issues import make_issue
from tests.ontology_util import BASE

SPECS = BASE.property_specs("HexBolt")
EXTRACTED = {"class_code": "HexBolt", "property_specs": SPECS}


def _error(stage: str, code: str, prop_key: str | None = None) -> dict[str, Any]:
    return {stage: [make_issue(stage, code, prop_key, code, level="error")]}  # type: ignore[arg-type]


@pytest.mark.parametrize(("state", "expected"), [
    ({"class_code": "HexBolt", "class_confidence": 0.70}, "extract"),
    ({"class_code": "HexBolt", "class_confidence": 0.95}, "extract"),
    ({"class_code": "HexBolt", "class_confidence": 0.6999}, "stage_review"),
    ({"class_code": None, "class_confidence": 0.9}, "stage_review"),
    ({}, "stage_review"),
])
def test_route_after_mapping(state: dict[str, Any], expected: str) -> None:
    assert routing.route_after_mapping(state) == expected


@pytest.mark.parametrize(("state", "expected"), [
    ({"retry_targets": ["length"]}, "extract"),
    ({"retry_targets": []}, "dedupe"),
    ({"retry_targets": [], "issues_by_stage": _error("validate", "format", "length")}, "dedupe"),  # 오류가 남아도
])
def test_route_after_validate(state: dict[str, Any], expected: str) -> None:
    assert routing.route_after_validate(state) == expected


@pytest.mark.parametrize(("state", "expected"), [
    ({**EXTRACTED, "decision": {"action": "approve"}, "issues_by_stage": _error("review", "invalid_decision")}, "review"),
    ({"decision": {"action": "reject"}}, END),
    ({"decision": {"action": "auto_hold"}}, END),
    ({"decision": {"action": "set_class", "class_code": "HexBolt"}}, "extract"),
    ({**EXTRACTED, "decision": {"action": "edit", "edits": {"length": 30}}}, "normalize"),
    ({**EXTRACTED, "decision": {"action": "approve"}, "repinned": True}, "normalize"),
    ({**EXTRACTED, "decision": {"action": "approve"}, "issues_by_stage": _error("validate", "format", "length")}, "review"),
    ({**EXTRACTED, "decision": {"action": "approve"}}, "reserve_part_no"),
    # 되돌아온 이유(reserve·register)는 승인을 막지 않는다(DECISIONS D11). 재개 때 비워지므로 실제로는 남지 않는다
    ({**EXTRACTED, "decision": {"action": "approve"}, "issues_by_stage": _error("reserve", "link_not_found")},
     "reserve_part_no"),
    # 중복 다시 확인(CR-004 D6): 값은 그대로 두고 dedupe부터. 반영하지 않은 결정이면 invalid_decision 검사가 먼저다
    ({**EXTRACTED, "decision": {"action": "recheck"}}, "dedupe"),
    ({"decision": {"action": "recheck"}, "issues_by_stage": _error("review", "invalid_decision")}, "review"),
])
def test_route_after_review(state: dict[str, Any], expected: str) -> None:
    assert routing.route_after_review(state) == expected


def test_route_after_review_rejects_unknown_action() -> None:
    with pytest.raises(ValueError):
        routing.route_after_review({"decision": {}})


@pytest.mark.parametrize(("state", "expected"), [
    ({"part_no": None}, "review"),
    ({}, "review"),
    ({"part_no": "P-00000000004"}, "register"),
    ({"part_no": "P-00000000001", "issues_by_stage": _error("reserve", "link_conflict")}, "register"),  # part_no로만 분기
    # CR-013: 에이전트가 자동 승인한 건은 stage_review를 거쳐 검토 대기로 바꾼 뒤 멈춘다
    ({"part_no": None, "decision": {"action": "approve", "reviewer": "agent"}}, "stage_review"),
    ({"part_no": None, "decision": {"action": "approve", "reviewer": "kim"}}, "review"),
    ({"part_no": "P-00000000004", "decision": {"action": "approve", "reviewer": "agent"}}, "register"),
])
def test_route_after_reserve(state: dict[str, Any], expected: str) -> None:
    assert routing.route_after_reserve(state) == expected


@pytest.mark.parametrize(("state", "expected"), [
    ({"register_outcome": "committed"}, END),
    ({"register_outcome": "dry_run"}, END),
    ({"register_outcome": "rolled_back"}, "review"),
    ({"register_outcome": "stale"}, "dedupe"),
    # 이슈가 아니라 register_outcome으로 분기한다
    ({"register_outcome": "rolled_back",
      "issues_by_stage": {"register": [make_issue("register", "ontology_changed", None, "버전 바뀜")]}}, "review"),
    ({"register_outcome": "committed", "issues_by_stage": _error("register", "revalidation_failed")}, END),
    ({"register_outcome": "stale", "issues_by_stage": {}}, "dedupe"),
    # CR-013: 에이전트 자동 승인의 되돌림은 stage_review로(검토 대기로 바꾼 뒤 멈춤). stale은 원래 dedupe → stage_review
    ({"register_outcome": "rolled_back", "decision": {"reviewer": "agent"}}, "stage_review"),
    ({"register_outcome": "rolled_back", "decision": {"reviewer": "kim"}}, "review"),
    ({"register_outcome": "committed", "decision": {"reviewer": "agent"}}, END),
    ({"register_outcome": "stale", "decision": {"reviewer": "agent"}}, "dedupe"),
])
def test_route_after_register(state: dict[str, Any], expected: str) -> None:
    assert routing.route_after_register(state) == expected


def test_route_after_register_rejects_missing_outcome() -> None:
    with pytest.raises(ValueError):
        routing.route_after_register({})
