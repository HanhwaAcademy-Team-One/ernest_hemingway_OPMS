"""작업 내역 조회(KAN-130 S2, K15 개선안). 검토 건 전체의 결정을 기간·검토자·행동·결과로 읽는다.

원천은 운영 DB review_action(결정)과 그 다음 라운드의 review_payload(결과 유도)뿐이고 체크포인터는 읽지 않는다.
- 기간·검토자·행동은 OpsRepo의 한 조회(SQL 조건)로 거르고, 결과(outcome)는 결정 이력(review_history)과 같은 규칙으로 유도한다
  (review_history.history_entries 재사용, 판단을 새로 만들지 않는다)
- outcome 조건이 없으면 쪽만 읽고(SQL의 OFFSET·LIMIT), 건수·행동별·검토자별 집계는 SQL이 센다. 문서 목록을 훑거나 건별로 이력을 읽지 않는다
- outcome 조건이 있으면 결과는 유도값이라 SQL로 거를 수 없어 최신 결정부터 scan_limit건까지 따져 본다. 넘기면 complete=False로 알린다
읽기 전용이다. 메모·이름은 로그에 남기지 않는다.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from typing import Any, get_args

from registry.chat.activity_types import ReviewActionItem, ReviewActionPage
from registry.contracts import HistoryAction
from registry.review_history import history_entries
from registry.stores.ops_repo import OpsRepo, ReviewActionRecord

log = logging.getLogger(__name__)

ACTIONS: frozenset[str] = frozenset(get_args(HistoryAction))
SCAN_CHUNK = 200  # outcome 조건이 있을 때 한 번에 읽는 결정 수(읽기 묶음 크기)


def iso_bound(moment: datetime | None) -> str | None:
    """시각 경계를 review_action.created_at과 같은 형식(UTC ISO, 초 단위)으로. None이면 경계 없음."""
    return None if moment is None else moment.astimezone(UTC).isoformat(timespec="seconds")


def _items(rows: Sequence[ReviewActionRecord]) -> list[ReviewActionItem]:
    """결정 행을 이력 항목으로(결과 유도·계약 걸러내기는 review_history와 같다). 계약에 맞지 않는 행은 뺀다."""
    out: list[ReviewActionItem] = []
    for row in rows:
        action: dict[str, Any] = {k: row[k] for k in ("action_id", "review_round", "reviewer", "action", "payload", "created_at")}  # type: ignore[literal-required]
        nxt = {} if row["next_issues"] is None else {row["review_round"] + 1: row["next_issues"]}
        entries, _ = history_entries([action], nxt, row["status"])
        out.extend(ReviewActionItem(review_id=row["review_id"], review_no=row["review_no"], entry=e) for e in entries)
    return out


def _page_of(items: list[ReviewActionItem], page: int, size: int) -> list[ReviewActionItem]:
    start = (page - 1) * size
    return items[start:start + size]


def _tally(items: Sequence[ReviewActionItem]) -> tuple[dict[str, int], dict[str, int], int]:
    by_action = Counter(i.entry.action for i in items)
    by_reviewer = Counter(i.entry.reviewer for i in items)
    return dict(by_action), dict(by_reviewer), len({i.review_id for i in items})


def activity_page(ops: OpsRepo, *, since: datetime | None, until: datetime | None, reviewers: Collection[str] | None,
                  action: str | None, outcome: str | None, page: int, size: int, scan_limit: int) -> ReviewActionPage:
    """조건에 맞는 결정 이력 한 쪽(최신 결정부터)과 전체 집계. since(포함)·until(미포함)은 시각 경계다."""
    low, high = iso_bound(since), iso_bound(until)
    actions = {action} & ACTIONS if action else set(ACTIONS)
    if outcome is None:
        return _plain(ops, low, high, reviewers, actions, page, size)
    return _by_outcome(ops, low, high, reviewers, actions, outcome, page, size, scan_limit)


def _plain(ops: OpsRepo, since: str | None, until: str | None, reviewers: Collection[str] | None, actions: Collection[str],
           page: int, size: int) -> ReviewActionPage:
    tallies = ops.review_action_tallies(since=since, until=until, reviewers=reviewers, actions=actions)
    by_action: Counter[str] = Counter()
    by_reviewer: Counter[str] = Counter()
    for reviewer, kind, count in tallies["rows"]:
        by_action[kind] += count
        by_reviewer[reviewer] += count
    rows, total = ops.list_review_actions_between(since=since, until=until, reviewers=reviewers, actions=actions,
                                                  offset=(page - 1) * size, limit=size)
    return ReviewActionPage(items=_items(rows), total=total, page=page, size=size, complete=True, scanned=total,
                            reviews=tallies["reviews"], by_action=dict(by_action), by_reviewer=dict(by_reviewer))


def _by_outcome(ops: OpsRepo, since: str | None, until: str | None, reviewers: Collection[str] | None,
                actions: Collection[str], outcome: str, page: int, size: int, scan_limit: int) -> ReviewActionPage:
    kept: list[ReviewActionItem] = []
    offset, total = 0, 0
    while True:
        rows, total = ops.list_review_actions_between(
            since=since, until=until, reviewers=reviewers, actions=actions, offset=offset,
            limit=min(SCAN_CHUNK, scan_limit - offset))
        kept.extend(i for i in _items(rows) if i.entry.outcome == outcome)
        offset += len(rows)
        if not rows or offset >= total or offset >= scan_limit:
            break
    by_action, by_reviewer, reviews = _tally(kept)
    return ReviewActionPage(items=_page_of(kept, page, size), total=len(kept), page=page, size=size, complete=offset >= total,
                            scanned=offset, reviews=reviews, by_action=by_action, by_reviewer=by_reviewer)


__all__ = ["ACTIONS", "SCAN_CHUNK", "activity_page", "iso_bound"]
