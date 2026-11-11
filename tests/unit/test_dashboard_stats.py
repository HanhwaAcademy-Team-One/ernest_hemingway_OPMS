"""A-40 반려 사유, A-41 검토 에이전트 통계(KAN-128 2차). 셈은 순수 함수로, 저장소 읽기와 응답은 TestClient(임시 SQLite)로 본다."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient

from registry.agent_review import RULE_VERSION
from registry.api.app import create_app
from registry.api.dashboard import build_agent_stats, count_reject_reasons, recent_months, recent_weeks
from registry.contracts import AgentStatsView, RejectReason, RejectReasonStatsView
from registry.ids import new_ulid
from registry.stores.ops_repo import ReviewActionRow, ReviewPayloadRow
from tests.api_util import Api, ApiFactory, api_factory
from tests.proposal_util import stage_review
from tests.unit.test_agent_report import HUMAN_PAYLOAD, LINK_PAYLOAD, NEW_PAYLOAD, act

KST = 540
NOW = datetime(2026, 11, 11, 3, 0, tzinfo=UTC)  # 수요일 12:00 KST
REJECTS = "/api/v1/stats/reject-reasons"
AGENT = "/api/v1/stats/agent"


class NoRunner:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"대시보드 통계가 실행기를 썼다: {name}")


@pytest.fixture
def api(tmp_path: Path) -> Iterator[Api]:
    for make in api_factory(tmp_path):
        base: ApiFactory = make
        built = base()
        svc = dataclasses.replace(built.services, runner=NoRunner())
        yield Api(client=TestClient(create_app(svc)), services=svc)


def row(given: dict[str, Any], *actions: dict[str, Any], status: str = "registered", at: str = "2026-11-10T01:00:00+00:00") -> dict[str, Any]:
    return {"review_no": "rv-0001", "filename": "a.md", "status": status, "payload": given, "judged_at": at, "actions": list(actions)}


def build(rows: list[dict[str, Any]], *, weeks: int = 3, months: int = 2, now: datetime = NOW) -> AgentStatsView:
    return build_agent_stats(rows, now=now, utc_offset_minutes=KST, weeks=weeks, months=months)


# ---------------------------------------------------------------- A-40 셈


def test_count_reject_reasons_keeps_unreadable_rows_apart() -> None:
    rows = [{"reject_reason": "NOT_PART", "created_at": "2026-11-10T00:00:00+00:00"},
            {"reject_reason": None, "created_at": "2026-11-10T00:00:00+00:00"},
            {"reject_reason": "옛_사유", "created_at": "2026-11-10T00:00:00+00:00"}]
    counted, unknown = count_reject_reasons(rows, None)
    assert counted == {"NOT_PART": 1} and unknown == 2


def test_count_reject_reasons_cuts_by_decision_time() -> None:
    rows = [{"reject_reason": "OTHER", "created_at": "2026-11-01T00:00:00+00:00"},
            {"reject_reason": "OTHER", "created_at": "2026-10-01T00:00:00+00:00"}]
    counted, _ = count_reject_reasons(rows, datetime(2026, 10, 15, tzinfo=UTC))
    assert counted["OTHER"] == 1


# ---------------------------------------------------------------- A-40 저장소·응답


def stage_reject(api: Api, *rejects: tuple[int, str | None, str], status: str = "rejected") -> str:
    """반려 행들: (라운드, 사유, 시각)."""
    review_id, _ = stage_review(api.ops, status=status)
    with api.ops.write_session() as s:
        for rnd, reason, at in rejects:
            s.add(ReviewActionRow(action_id=f"{review_id}-r{rnd}", review_id=review_id, review_round=rnd, reviewer="kim", action="reject",
                                  payload={"action": "reject", "reject_reason": reason}, created_at=at))
    return review_id


def rejects(api: Api, **params: str) -> RejectReasonStatsView:
    res = api.client.get(REJECTS, params=params)
    assert res.status_code == 200, res.text
    return RejectReasonStatsView.model_validate(res.json())


def test_reject_reasons_empty_lists_every_reason_in_contract_order(api: Api) -> None:
    view = rejects(api)
    assert [i.reason for i in view.items] == list(get_args(RejectReason))
    assert view.period == "all" and view.total == 0 and view.unknown == 0
    assert view.recent_days == api.services.settings.dashboard.reject_recent_days


def test_reject_reasons_count_the_last_reject_of_rejected_reviews_only(api: Api) -> None:
    at = datetime.now(UTC).isoformat(timespec="seconds")
    stage_reject(api, (1, "OTHER", at), (2, "NOT_PART", at))  # 마지막 반려만
    stage_reject(api, (1, "LOW_QUALITY", at), status="in_review")  # 지금 반려 상태가 아니면 세지 않는다
    stage_reject(api, (1, None, at))  # 사유를 읽을 수 없는 옛 행
    view = rejects(api)
    assert {i.reason: i.count for i in view.items if i.count} == {"NOT_PART": 1}
    assert view.unknown == 1 and view.total == 2


def test_reject_reasons_recent_uses_settings_days(api: Api) -> None:
    days = api.services.settings.dashboard.reject_recent_days
    now = datetime.now(UTC)
    stage_reject(api, (1, "OTHER", (now - timedelta(days=days - 1)).isoformat(timespec="seconds")))
    stage_reject(api, (1, "OTHER", (now - timedelta(days=days + 1)).isoformat(timespec="seconds")))
    assert rejects(api, period="recent").total == 1
    assert rejects(api, period="all").total == 2


def test_reject_reasons_rejects_unknown_period(api: Api) -> None:
    res = api.client.get(REJECTS, params={"period": "year"})
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_REQUEST"


# ---------------------------------------------------------------- A-41 현재 성능


def test_current_stats_count_like_agent_report() -> None:
    view = build([
        row(NEW_PAYLOAD, act("approve")),  # 일치
        row(LINK_PAYLOAD, act("approve", link_to="P-1")),  # 일치
        row(NEW_PAYLOAD, act("edit")),  # 심각한 불일치
        row(NEW_PAYLOAD, act("approve"), status="in_review"),  # 참고
        row(NEW_PAYLOAD, act("approve", reviewer="agent")),  # 자동 등록
        row(NEW_PAYLOAD, status="in_review"),  # 승인 판정·결정 전
        row(HUMAN_PAYLOAD, act("approve")),  # 놓친 후보
        row(HUMAN_PAYLOAD, act("edit")),  # 사람 검토 맞음
        row(HUMAN_PAYLOAD, status="in_review"),  # 사람 검토 판정·결정 전
    ])
    c = view.current
    assert (c.judged_total, c.judged_new, c.judged_link, c.judged_human) == (9, 5, 1, 3)
    assert (c.match, c.serious_mismatch, c.note, c.auto_registered, c.approved_pending) == (2, 1, 1, 1, 1)
    assert (c.human_ok, c.missed, c.human_pending) == (1, 1, 1)
    assert c.auto_approval_rate == pytest.approx(6 / 9)
    assert c.match_rate == pytest.approx(2 / 3)
    assert view.rule_version == RULE_VERSION


def test_rates_are_null_without_a_denominator() -> None:
    assert build([]).current.auto_approval_rate is None
    only_auto = build([row(NEW_PAYLOAD, act("approve", reviewer="agent"))])  # 자동 등록만 있으면 비교 대상이 없다
    assert only_auto.current.match_rate is None and only_auto.current.auto_approval_rate == 1


# ---------------------------------------------------------------- A-41 시기별


def test_recent_weeks_are_mondays_oldest_first() -> None:
    assert recent_weeks(date(2026, 11, 11), 3) == [date(2026, 10, 26), date(2026, 11, 2), date(2026, 11, 9)]


def test_recent_months_cross_the_year() -> None:
    assert recent_months(date(2026, 2, 15), 4) == [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)]


def test_weekly_keeps_empty_periods_with_null_rate() -> None:
    view = build([row(NEW_PAYLOAD, at="2026-11-10T01:00:00+00:00"), row(HUMAN_PAYLOAD, at="2026-11-10T02:00:00+00:00"),
                  row(NEW_PAYLOAD, at="2026-10-27T01:00:00+00:00")])
    assert [(p.period_start, p.judged, p.agent_approved) for p in view.weekly] == [
        ("2026-10-26", 1, 1), ("2026-11-02", 0, 0), ("2026-11-09", 2, 1)]
    assert [p.auto_approval_rate for p in view.weekly] == [1, None, 0.5]


def test_periods_follow_the_configured_offset_not_utc() -> None:
    # UTC 일요일 15:30 = KST 월요일 00:30: 한국 시간으로는 다음 주다
    view = build([row(NEW_PAYLOAD, at="2026-11-08T15:30:00+00:00")])
    assert [p.judged for p in view.weekly] == [0, 0, 1]
    # UTC 10/31 16:00 = KST 11/01 01:00: 한국 시간으로는 다음 달이다
    assert [p.judged for p in build([row(NEW_PAYLOAD, at="2026-10-31T16:00:00+00:00")]).monthly] == [0, 1]


def test_today_uses_the_offset_too() -> None:
    sunday_utc = datetime(2026, 11, 8, 16, 0, tzinfo=UTC)  # KST로는 월요일
    assert build([], now=sunday_utc).weekly[-1].period_start == "2026-11-09"


def test_rows_before_the_window_only_count_in_current() -> None:
    view = build([row(NEW_PAYLOAD, at="2026-01-05T00:00:00+00:00")])
    assert view.current.judged_total == 1
    assert sum(p.judged for p in view.weekly) == 0 and sum(p.judged for p in view.monthly) == 0


def test_naive_stored_time_is_read_as_utc() -> None:
    view = build([row(NEW_PAYLOAD, at="2026-11-08T15:30:00")])
    assert [p.judged for p in view.weekly] == [0, 0, 1]


# ---------------------------------------------------------------- A-41 저장소·응답


def stage_judged(api: Api, payload: dict[str, Any], at: str, *, status: str = "registered", reviewer: str | None = None) -> str:
    review_id, _ = stage_review(api.ops, status=status)
    with api.ops.write_session() as s:
        s.add(ReviewPayloadRow(review_id=review_id, review_round=1, payload=payload, created_at=at))
        if reviewer:
            s.add(ReviewActionRow(action_id=new_ulid(), review_id=review_id, review_round=1, reviewer=reviewer, action="approve",
                                  payload={"action": "approve", "link_to": None}, created_at=at))
    return review_id


def test_agent_stats_route_reads_first_round_payloads(api: Api) -> None:
    at = datetime.now(UTC).isoformat(timespec="seconds")
    stage_judged(api, NEW_PAYLOAD, at, reviewer="kim")
    stage_judged(api, NEW_PAYLOAD, at, reviewer="agent")
    stage_judged(api, HUMAN_PAYLOAD, at, status="in_review")
    res = api.client.get(AGENT)
    assert res.status_code == 200, res.text
    view = AgentStatsView.model_validate(res.json())
    conf = api.services.settings.dashboard
    assert len(view.weekly) == conf.trend_weeks and len(view.monthly) == conf.trend_months
    assert view.current.judged_total == 3 and view.current.match == 1 and view.current.auto_registered == 1
    assert view.weekly[-1].judged == 3 and view.weekly[-1].agent_approved == 2
    assert view.monthly[-1].auto_approval_rate == pytest.approx(2 / 3)


def test_review_without_first_round_payload_is_not_judged(api: Api) -> None:
    stage_review(api.ops, status="processing")
    assert AgentStatsView.model_validate(api.client.get(AGENT).json()).current.judged_total == 0
