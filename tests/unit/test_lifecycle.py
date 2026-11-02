"""이슈 수명(무효화 표)과 판단(PRD 6절, DECISIONS D11)."""

from __future__ import annotations

from typing import Any

import pytest

from registry import lifecycle
from registry.issues import make_issue
from tests.ontology_util import BASE

SPECS = BASE.property_specs("HexBolt")
EXTRACTED = {"class_code": "HexBolt", "property_specs": SPECS}


def _issue(stage: str, code: str, prop_key: str | None = None, level: str = "error") -> dict[str, Any]:
    return make_issue(stage, code, prop_key, code, level=level)  # type: ignore[arg-type]


def _state(*issues: dict[str, Any], **extra: Any) -> dict[str, Any]:
    by_stage: dict[str, list[dict[str, Any]]] = {}
    for issue in issues:
        by_stage.setdefault(issue["stage"], []).append(issue)
    return {**EXTRACTED, "issues_by_stage": by_stage, **extra}


# ---------------------------------------------------------------- 무효화 표: 행마다

@pytest.mark.parametrize(("event", "stages"), [
    ("resume", {"reserve", "register"}),
    ("set_class", {"map_class", "extract", "normalize", "validate", "dedupe", "reserve", "register"}),
])
def test_invalidation_rows(event: str, stages: set[str]) -> None:
    assert lifecycle.invalidate(event) == {stage: [] for stage in stages}


def test_invalidation_table_has_only_tested_events() -> None:
    assert set(lifecycle.INVALIDATION) == {"resume", "set_class"}


def test_review_stage_is_never_invalidated_by_table() -> None:
    """review 이슈는 review가 재개 때마다 자기 단계로 교체한다."""
    assert all("review" not in stages for stages in lifecycle.INVALIDATION.values())


def test_resume_invalidation_clears_returned_issues_through_reducer() -> None:
    from registry.state import merge_issues

    state = _state(_issue("reserve", "link_not_found"), _issue("register", "revalidation_failed", "length"),
                   _issue("validate", "format", "length"))
    merged = merge_issues(state["issues_by_stage"], lifecycle.invalidate("resume"))
    assert merged == {"reserve": [], "register": [], "validate": state["issues_by_stage"]["validate"]}


# ---------------------------------------------------------------- active_issues

def test_overrides_hide_only_extract_issues_of_that_property() -> None:
    state = _state(_issue("extract", "evidence_mismatch", "length", "warning"),
                   _issue("extract", "evidence_mismatch", "material", "warning"),
                   _issue("normalize", "unit_unconvertible", "length"),
                   overrides={"length": {}})
    codes = [(i["stage"], i["prop_key"]) for i in lifecycle.active_issues(state)]
    assert ("extract", "length") not in codes
    assert ("extract", "material") in codes
    assert ("normalize", "length") in codes


def test_unit_unconvertible_from_human_value_still_blocks_approve() -> None:
    state = _state(_issue("normalize", "unit_unconvertible", "length"), overrides={"length": {}})
    assert lifecycle.approve_blockers(state) == ["unit_unconvertible:length"]


def test_same_code_and_prop_keeps_later_stage() -> None:
    state = _state(_issue("extract", "ambiguous", "material", "warning"),
                   _issue("normalize", "ambiguous", "material", "warning"))
    active = lifecycle.active_issues(state)
    assert [(i["stage"], i["code"]) for i in active] == [("normalize", "ambiguous")]


def test_active_issues_follow_stage_order() -> None:
    state = _state(_issue("dedupe", "duplicate_confirmed", None, "warning"), _issue("map_class", "low_confidence",
                                                                                     None, "warning"))
    assert [i["stage"] for i in lifecycle.active_issues(state)] == ["map_class", "dedupe"]


# ---------------------------------------------------------------- approve_blockers: error이고 kind가 state (D11)

def test_duplicate_unresolved_alone_does_not_block_approve() -> None:
    state = _state(_issue("reserve", "duplicate_unresolved"))
    assert lifecycle.approve_blockers(state) == []
    assert "approve" in lifecycle.allowed_actions(state)
    assert [i["code"] for i in lifecycle.active_issues(state)] == ["duplicate_unresolved"]  # payload.issues에는 남는다
    assert [i["code"] for i in lifecycle.returned_issues(state)] == ["duplicate_unresolved"]  # auto_decide ①이 본다


def test_invalid_decision_alone_does_not_block_approve() -> None:
    state = _state(_issue("review", "invalid_decision"))
    assert lifecycle.approve_blockers(state) == []
    assert "approve" in lifecycle.allowed_actions(state)


def test_register_feedback_does_not_block_approve() -> None:
    state = _state(_issue("register", "revalidation_failed", "length"), _issue("register", "duplicate_appeared"),
                   _issue("register", "part_no_collision"))
    assert lifecycle.approve_blockers(state) == []


@pytest.mark.parametrize(("code", "prop_key"), [("unresolved_concept", "material"), ("missing_required", "length")])
def test_state_errors_block(code: str, prop_key: str) -> None:
    state = _state(_issue("validate", code, prop_key), _issue("reserve", "duplicate_unresolved"),
                   _issue("review", "invalid_decision"))
    assert lifecycle.approve_blockers(state) == [f"{code}:{prop_key}"]


def test_class_removed_blocks_and_removes_approve() -> None:
    state = _state(_issue("review", "class_removed"), property_specs=[])
    assert lifecycle.approve_blockers(state) == ["class_removed:-"]  # prop_key가 없으면 "-"
    assert "approve" not in lifecycle.allowed_actions(state)


def test_warnings_do_not_block() -> None:
    state = _state(_issue("normalize", "inferred", "threadSize", "warning"),
                   _issue("register", "ontology_changed", None, "warning"))
    assert lifecycle.approve_blockers(state) == []


def test_blockers_follow_issue_kind_not_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    """단계 목록이나 예외 코드 목록을 따로 두지 않고 등록부의 kind만 본다."""
    from registry import issues

    monkeypatch.setitem(issues.ISSUE_CODES, "link_not_found", issues.IssueCode("state", ("reserve",)))
    state = _state(_issue("reserve", "link_not_found"))
    assert lifecycle.approve_blockers(state) == ["link_not_found:-"]


# ---------------------------------------------------------------- allowed_actions

@pytest.mark.parametrize(("state", "expected"), [
    ({}, ["set_class", "reject"]),
    ({"class_code": "HexBolt", "property_specs": []}, ["set_class", "reject"]),  # 저신뢰 매핑: 추출 전
    ({"class_code": None, "property_specs": SPECS}, ["set_class", "reject"]),
    (EXTRACTED, ["approve", "edit", "set_class", "reject"]),
])
def test_allowed_actions(state: dict[str, Any], expected: list[str]) -> None:
    assert lifecycle.allowed_actions(state) == expected  # 추출 뒤에도 넷(gold가 고정, recheck 없음, CR-004 D7)


# ---------------------------------------------------------------- resume_actions(CR-004 D7)

@pytest.mark.parametrize(("allowed", "expected"), [
    (lifecycle.FULL_ACTIONS, ["approve", "edit", "set_class", "reject", "recheck"]),
    (lifecycle.CLASS_ONLY_ACTIONS, ["set_class", "reject"]),
    ([], []),
])
def test_resume_actions_for(allowed: list[str], expected: list[str]) -> None:
    assert lifecycle.resume_actions_for(allowed) == expected
    assert lifecycle.resume_actions_for(allowed) is not allowed  # 받은 목록을 고치지 않는다


@pytest.mark.parametrize("state", [{}, {"class_code": "HexBolt", "property_specs": []}, EXTRACTED])
def test_resume_actions_of_state_follow_allowed_actions(state: dict[str, Any]) -> None:
    assert lifecycle.resume_actions(state) == lifecycle.resume_actions_for(lifecycle.allowed_actions(state))
    assert lifecycle.RECHECK not in lifecycle.allowed_actions(state)
