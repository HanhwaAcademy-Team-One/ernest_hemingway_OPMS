"""결정 이력 순수 함수(CR-004 D17·D18, review_history.history_entries)."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from registry.contracts import COMMENT_MAX_LEN, ReviewHistoryView
from registry.review_history import decision_rounds, history_entries, history_view


def issue(stage: str, code: str, level: str = "error", prop_key: str | None = None) -> dict[str, Any]:
    return {"stage": stage, "level": level, "prop_key": prop_key, "code": code, "message": f"{code} 메시지", "data": None}


def action(rnd: int, kind: str = "approve", **payload: Any) -> dict[str, Any]:
    return {"action_id": f"R1-r{rnd}", "review_round": rnd, "reviewer": "kim", "action": kind,
            "payload": {"action": kind, "reviewer": "kim", "review_round": rnd, **payload},
            "created_at": f"2026-11-01T00:00:0{rnd}+00:00"}


def one(actions: list[dict[str, Any]], issues: dict[int, Any], status: str = "in_review") -> Any:
    entries, omitted = history_entries(actions, issues, status)
    assert omitted == 0 and len(entries) == 1
    return entries[0]


# ---------------------------------------------------------------- 결과(D17)


def test_invalid_decision_in_next_payload_is_not_applied() -> None:
    entry = one([action(1, "edit", edits={"nope": "1"})], {2: [issue("review", "invalid_decision")]})
    assert entry.outcome == "not_applied"
    assert [i.code for i in entry.returned_issues] == ["invalid_decision"]


@pytest.mark.parametrize(("stage", "code"), [
    ("reserve", "duplicate_unresolved"), ("reserve", "link_not_found"),
    ("register", "duplicate_appeared"), ("register", "supplier_part_taken"),
])
def test_reserve_or_register_issue_is_returned(stage: str, code: str) -> None:
    entry = one([action(1)], {2: [issue(stage, code)]})
    assert entry.outcome == "returned"
    assert [i.code for i in entry.returned_issues] == [code]


def test_invalid_decision_wins_over_reserve_issue() -> None:
    entry = one([action(1)], {2: [issue("reserve", "duplicate_unresolved"), issue("review", "invalid_decision")]})
    assert entry.outcome == "not_applied"


def test_next_payload_without_feedback_is_applied() -> None:
    entry = one([action(1, "edit", edits={"material": "SUS304"})],
                {2: [issue("validate", "missing_required", prop_key="strengthGrade")]})
    assert entry.outcome == "applied" and entry.returned_issues == []
    assert entry.edits == {"material": "SUS304"}


@pytest.mark.parametrize(("status", "expected"), [
    ("registered", "applied"), ("rejected", "applied"), ("needs_review", "applied"),
    ("failed", "failed"), ("processing", "pending"), ("in_review", "pending"),
])
def test_without_next_payload_outcome_follows_status(status: str, expected: str) -> None:
    assert one([action(1)], {}, status).outcome == expected


def test_returned_issues_are_feedback_only() -> None:
    entry = one([action(1)], {2: [issue("dedupe", "duplicate_confirmed", "warning"),
                                  issue("register", "duplicate_appeared"),
                                  issue("validate", "made_up_old_code"),  # 등록부에 없는 옛 코드는 state로 본다
                                  {"code": "duplicate_unresolved", "stage": "reserve"}]})  # 계약 밖 모양은 뺀다
    assert entry.outcome == "returned"
    assert [i.code for i in entry.returned_issues] == ["duplicate_appeared"]


def test_non_list_next_issues_are_ignored() -> None:
    assert one([action(1)], {2: "broken"}).outcome == "applied"


# ---------------------------------------------------------------- 계약 타입으로 거르기(D18)


def test_fields_from_decision_payload() -> None:
    entry = one([action(1, "approve", link_to="P-00000000001", accept_conflicts=True,
                        confirm_doc_supplier_part_no=True, comment="연결합니다")], {}, "registered")
    assert (entry.link_to, entry.accept_conflicts, entry.confirm_doc_supplier_part_no) == ("P-00000000001", True, True)
    assert (entry.comment, entry.comment_truncated, entry.reviewer) == ("연결합니다", False, "kim")
    assert entry.decided_at == "2026-11-01T00:00:01+00:00" and entry.action_id == "R1-r1"


def test_discarded_edits_and_class_code() -> None:
    entry = one([action(1, "set_class", class_code="HexBolt", discarded_edits={"note": "x", "length": 40.0})], {})
    assert entry.class_code == "HexBolt" and entry.discarded_edits == {"note": "x", "length": 40.0}


def test_invalid_field_values_become_null_or_empty() -> None:
    entry = one([action(1, "reject", reject_reason="BAD", edits=["not", "a", "dict"], discarded_edits={"a": [1]},
                        link_to=3, class_code={"x": 1}, accept_conflicts="yes", comment=7)], {})
    assert entry.reject_reason is None and entry.edits == {} and entry.discarded_edits == {}
    assert entry.link_to is None and entry.class_code is None and entry.accept_conflicts is False
    assert (entry.comment, entry.comment_truncated) == ("", False)


def test_valid_reject_reason_is_kept() -> None:
    assert one([action(1, "reject", reject_reason="LOW_QUALITY")], {}, "rejected").reject_reason == "LOW_QUALITY"


def test_unknown_action_is_omitted_and_logged_without_text(caplog: pytest.LogCaptureFixture) -> None:
    secret = "메모 원문"
    bad = {**action(2, "teleport"), "payload": {"comment": secret}}
    with caplog.at_level(logging.WARNING, logger="registry.review_history"):
        entries, omitted = history_entries([action(1), bad], {}, "in_review")
    assert omitted == 1 and [e.action_id for e in entries] == ["R1-r1"]
    assert "R1-r2" in caplog.text and secret not in caplog.text


def test_broken_row_is_omitted() -> None:
    entries, omitted = history_entries([{"action": "approve", "review_round": 1}], {}, "in_review")  # action_id 없음
    assert (entries, omitted) == ([], 1)


def test_long_comment_is_truncated() -> None:
    entry = one([action(1, "reject", reject_reason="OTHER", comment="가" * (COMMENT_MAX_LEN + 1))], {}, "rejected")
    assert entry.comment == "가" * COMMENT_MAX_LEN and entry.comment_truncated is True
    exact = one([action(1, "reject", reject_reason="OTHER", comment="가" * COMMENT_MAX_LEN)], {}, "rejected")
    assert exact.comment_truncated is False


def test_entries_are_in_round_order() -> None:
    actions = [action(3, "approve"), action(1, "edit", edits={"a": "1"}), action(2, "recheck")]
    entries, _ = history_entries(actions, {2: [], 3: [issue("register", "duplicate_appeared")], 4: []}, "registered")
    assert [(e.review_round, e.action, e.outcome) for e in entries] == [
        (1, "edit", "applied"), (2, "recheck", "returned"), (3, "approve", "applied")]


def test_auto_hold_is_a_history_action() -> None:
    assert one([action(1, "auto_hold")], {}, "needs_review").outcome == "applied"


def test_decision_rounds_are_decision_round_plus_one() -> None:
    actions = [action(1, "edit"), action(3, "approve"), action(4, "teleport")]
    assert decision_rounds(actions) == [2, 4]


# ---------------------------------------------------------------- 조립(history_view)


class FakeOps:
    def __init__(self, task: dict[str, Any] | None, actions: list[dict[str, Any]],
                 payloads: dict[int, list[dict[str, Any]]]) -> None:
        self.task, self.actions, self.payloads = task, actions, payloads
        self.asked: list[list[int]] = []

    def get_review_task(self, review_id: str) -> dict[str, Any] | None:
        return self.task

    def list_review_actions(self, review_id: str) -> list[dict[str, Any]]:
        return self.actions

    def list_review_payload_issues(self, review_id: str, rounds: list[int]) -> dict[int, list[dict[str, Any]]]:
        self.asked.append(list(rounds))
        return {r: self.payloads[r] for r in rounds if r in self.payloads}

    def review_history_rows(self, review_id: str, payload_rounds: Any) -> dict[str, Any] | None:
        """운영 구현은 한 읽기 트랜잭션이다(B2-FIX). 가짜는 위 세 메서드를 차례로 부른다(라운드가 비면 payload를 읽지 않는다)."""
        if self.task is None:
            return None
        rounds = list(payload_rounds(self.actions))
        issues = self.list_review_payload_issues(review_id, rounds) if rounds else {}
        return {"task": self.task, "actions": self.actions, "payload_issues": issues}


def task(status: str, part_no: str | None = None) -> dict[str, Any]:
    return {"review_id": "R1", "review_no": "rv-0001", "status": status, "part_no": part_no}


def test_history_view_none_when_task_missing() -> None:
    assert history_view(FakeOps(None, [], {}), "R1") is None  # type: ignore[arg-type]


def test_history_view_reads_only_decision_rounds_plus_one() -> None:
    ops = FakeOps(task("registered", "P-00000000009"), [action(1, "edit"), action(2, "approve")],
                  {1: [issue("review", "invalid_decision")], 2: [], 3: []})
    view = history_view(ops, "R1")  # type: ignore[arg-type]
    assert isinstance(view, ReviewHistoryView)
    assert ops.asked == [[2, 3]]
    assert (view.review_no, view.status, view.part_no, view.omitted) == ("rv-0001", "registered", "P-00000000009", 0)
    assert [e.outcome for e in view.entries] == ["applied", "applied"]


def test_history_view_without_decisions_skips_payload_read() -> None:
    ops = FakeOps(task("uploaded"), [], {})
    view = history_view(ops, "R1")  # type: ignore[arg-type]
    assert view is not None and view.entries == [] and ops.asked == []


def test_part_no_only_when_registered() -> None:
    view = history_view(FakeOps(task("in_review", "P-00000000009"), [], {}), "R1")  # type: ignore[arg-type]
    assert view is not None and view.part_no is None
