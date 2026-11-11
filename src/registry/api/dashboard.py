"""A-39~A-41 대시보드 통계(KAN-128). 운영 DB에서 읽은 값을 세어 계약 모델로 옮긴다.

- A-39 문서: 검토 건 기준, A-11(`list_documents`)의 total과 같은 행
- A-39 제안: A-33(`ProposalStore.page`)의 total과 같은 행(자동 시도 실패는 빠진다, KAN-88)
- A-40 반려 사유: 지금 rejected인 검토 건의 마지막 반려. 사유를 읽을 수 없는 옛 행은 unknown(추측하지 않는다)
- A-41 에이전트: `registry agent report`와 같은 셈(agent_report.compare). 기간은 첫 라운드 판정 시각, 비율은 여기서 계산한다
- 상태·사유 순서는 계약의 Literal 순서이고 0건도 넣는다(화면은 순서·색을 다시 정하지 않는다)
체크포인터·실행기는 쓰지 않는다(API 요청 스레드 규칙).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, cast, get_args

from registry import agent_report as report
from registry.agent_review import RULE_VERSION
from registry.api.deps import ApiServices
from registry.context import require
from registry.contracts import (
    AgentCurrentStats, AgentStatsView, AgentTrendPoint, DocStatus, DocStatusCount, DocStatusCounts, ProposalStatus,
    ProposalStatusCount, ProposalStatusCounts, RejectReason, RejectReasonCount, RejectReasonStatsView, StatusCountsView,
)
from registry.stores.agent_report_rows import first_round_rows
from registry.stores.dashboard_rows import last_reject_rows
from registry.stores.ops_repo import SqlOpsRepo

DOC_STATUSES: tuple[DocStatus, ...] = get_args(DocStatus)
PROPOSAL_STATUSES: tuple[ProposalStatus, ...] = get_args(ProposalStatus)
REJECT_REASONS: tuple[RejectReason, ...] = get_args(RejectReason)
APPROVED_JUDGED = (report.NEW, report.LINK)  # 에이전트 승인 판정


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _stamp(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


def _parse(iso: str) -> datetime:
    """저장 시각(ISO 8601). 시간대가 없는 옛 값은 UTC로 본다(저장 시계가 UTC다)."""
    parsed = datetime.fromisoformat(iso)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _ops(svc: ApiServices) -> SqlOpsRepo:
    return cast(SqlOpsRepo, require(svc.ctx.ops, "ops"))  # 집계 도구는 Protocol 밖의 읽기 SQL이다(agent_report_rows와 같다)


def status_counts(svc: ApiServices) -> StatusCountsView:
    docs = require(svc.ctx.ops, "ops").count_documents_by_status()
    proposals = svc.proposals.store.count_by_status()
    doc_items = [DocStatusCount(status=s, count=docs.get(s, 0)) for s in DOC_STATUSES]
    proposal_items = [ProposalStatusCount(status=s, count=proposals.get(s, 0)) for s in PROPOSAL_STATUSES]
    return StatusCountsView(
        documents=DocStatusCounts(total=sum(i.count for i in doc_items), items=doc_items),
        proposals=ProposalStatusCounts(total=sum(i.count for i in proposal_items), items=proposal_items),
        counted_at=_stamp(_utc_now()),
    )


# ---------------------------------------------------------------- A-40 반려 사유


def count_reject_reasons(rows: Iterable[Mapping[str, Any]], since: datetime | None) -> tuple[Counter[str], int]:
    """(사유별 건수, 읽을 수 없는 행 수). since를 주면 그 시각 이후에 반려한 건만 센다."""
    counted: Counter[str] = Counter()
    unknown = 0
    for row in rows:
        if since is not None and _parse(row["created_at"]) < since:
            continue
        if row["reject_reason"] in REJECT_REASONS:
            counted[row["reject_reason"]] += 1
        else:
            unknown += 1
    return counted, unknown


def reject_reasons(svc: ApiServices, period: Literal["all", "recent"]) -> RejectReasonStatsView:
    days = svc.settings.dashboard.reject_recent_days
    now = _utc_now()
    counted, unknown = count_reject_reasons(last_reject_rows(_ops(svc)), None if period == "all" else now - timedelta(days=days))
    items = [RejectReasonCount(reason=r, count=counted[r]) for r in REJECT_REASONS]
    return RejectReasonStatsView(period=period, recent_days=days, total=sum(i.count for i in items) + unknown, items=items,
                                 unknown=unknown, counted_at=_stamp(now))


# ---------------------------------------------------------------- A-41 검토 에이전트


def _rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def month_start(day: date) -> date:
    return day.replace(day=1)


def recent_weeks(today: date, count: int) -> list[date]:
    """이번 주를 포함해 오래된 주부터 count개의 월요일."""
    this_week = week_start(today)
    return [this_week - timedelta(weeks=n) for n in range(count - 1, -1, -1)]


def recent_months(today: date, count: int) -> list[date]:
    """이번 달을 포함해 오래된 달부터 count개의 첫날."""
    index = today.year * 12 + today.month - 1  # 달 나눗셈으로 해를 넘긴다
    return [date((index - n) // 12, (index - n) % 12 + 1, 1) for n in range(count - 1, -1, -1)]


def trend_points(judged: Sequence[tuple[date, bool]], starts: Sequence[date],
                 start_of: Callable[[date], date]) -> list[AgentTrendPoint]:
    """judged: (판정 날짜, 에이전트 승인 여부). 범위 밖 기간의 판정은 뺀다. 판정이 없는 기간도 점을 둔다(비율 null)."""
    total: Counter[date] = Counter()
    approved: Counter[date] = Counter()
    for day, ok in judged:
        start = start_of(day)
        total[start] += 1
        approved[start] += ok
    return [AgentTrendPoint(period_start=s.isoformat(), judged=total[s], agent_approved=approved[s],
                            auto_approval_rate=_rate(approved[s], total[s])) for s in starts]


def current_stats(compared: Sequence[report.Compared]) -> AgentCurrentStats:
    judged = Counter(c.judged for c in compared)
    outcome = Counter(c.outcome for c in compared)
    approved = judged[report.NEW] + judged[report.LINK]
    pending_approved = sum(1 for c in compared if c.outcome == report.PENDING and c.judged in APPROVED_JUDGED)
    match, serious = outcome[report.MATCH], outcome[report.SERIOUS]
    return AgentCurrentStats(
        judged_total=len(compared), judged_new=judged[report.NEW], judged_link=judged[report.LINK], judged_human=judged[report.HUMAN],
        auto_approval_rate=_rate(approved, len(compared)), match=match, serious_mismatch=serious, note=outcome[report.NOTE],
        auto_registered=outcome[report.AUTO], approved_pending=pending_approved, match_rate=_rate(match, match + serious),
        human_ok=outcome[report.HUMAN_OK], missed=outcome[report.MISSED], human_pending=outcome[report.PENDING] - pending_approved,
    )


def build_agent_stats(rows: Sequence[Mapping[str, Any]], *, now: datetime, utc_offset_minutes: int, weeks: int, months: int) -> AgentStatsView:
    """first_round_rows의 행으로 만든다. compare는 입력 순서대로 결과를 낸다."""
    offset = timedelta(minutes=utc_offset_minutes)
    compared = report.compare(rows).rows
    judged = [((_parse(row["judged_at"]) + offset).date(), c.judged in APPROVED_JUDGED) for row, c in zip(rows, compared, strict=True)]
    today = (now + offset).date()
    return AgentStatsView(rule_version=RULE_VERSION, current=current_stats(compared),
                          weekly=trend_points(judged, recent_weeks(today, weeks), week_start),
                          monthly=trend_points(judged, recent_months(today, months), month_start),
                          counted_at=_stamp(now))


def agent_stats(svc: ApiServices) -> AgentStatsView:
    conf = svc.settings.dashboard
    return build_agent_stats(first_round_rows(_ops(svc)), now=_utc_now(), utc_offset_minutes=conf.utc_offset_minutes,
                             weeks=conf.trend_weeks, months=conf.trend_months)
