"""운영 DB의 작업 내역·문서 상태 조회(KAN-130 S2): list_review_actions_between·review_action_tallies·review_action_reviewers·
document_status_counts, 그리고 이를 조립하는 review_activity.activity_page. SQLite(파일)로, Neo4j 없이."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from registry.ids import new_ulid
from registry.review_activity import SCAN_CHUNK, activity_page, iso_bound
from registry.review_history import history_view
from registry.stores.ops_repo import ReviewActionRow, SqlOpsRepo

D1 = "2026-11-09T05:00:00+00:00"
D2 = "2026-11-09T06:00:00+00:00"
D3 = "2026-11-10T01:00:00+00:00"
OLD = "2026-10-01T00:00:00+00:00"


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def add_task(ops: SqlOpsRepo, status: str = "in_review", class_code: str | None = None) -> str:
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="x.md", path="x.md", sha256="0" * 64,
                       size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    if class_code is not None:
        ops.update_review_task(review_id, class_code=class_code)
    return review_id


def decide(ops: SqlOpsRepo, review_id: str, when: str, *, rnd: int = 1, reviewer: str = "kim", action: str = "approve",
           **payload: Any) -> str:
    """결정을 기록하고 시각을 when으로 맞춘다(테스트가 시각을 정한다)."""
    action_id = new_ulid()  # review_action.action_id는 40자까지다
    ops.record_review_action(action_id=action_id, review_id=review_id, review_round=rnd, reviewer=reviewer, action=action,
                             payload={"action": action, **payload})
    with ops.write_session() as s:
        row = s.get(ReviewActionRow, action_id)
        assert row is not None
        row.created_at = when
    return action_id


ALL = {"approve", "edit", "set_class", "reject", "recheck", "auto_hold"}


def between(ops: SqlOpsRepo, **kw: Any) -> tuple[list[Any], int]:
    args: dict[str, Any] = dict(since=None, until=None, reviewers=None, actions=ALL, offset=0, limit=50)
    return ops.list_review_actions_between(**{**args, **kw})


# ---------------------------------------------------------------- list_review_actions_between


def test_between_filters_by_period_reviewer_and_action_and_orders_newest_first(ops: SqlOpsRepo) -> None:
    a, b = add_task(ops), add_task(ops)
    decide(ops, a, D1, reviewer="kim")
    decide(ops, a, D2, rnd=2, reviewer="lee", action="reject")
    decide(ops, b, D3, reviewer="kim", action="edit")
    decide(ops, b, OLD, rnd=2, reviewer="kim")
    rows, total = between(ops)
    assert total == 4 and [r["created_at"] for r in rows] == [D3, D2, D1, OLD]  # 최신 결정부터
    rows, total = between(ops, since=D1, until=D3)  # since 포함, until 미포함
    assert total == 2 and [r["created_at"] for r in rows] == [D2, D1]
    assert between(ops, reviewers={"kim"}, actions={"approve"})[1] == 2
    assert [r["action"] for r in between(ops, reviewers=["lee"])[0]] == ["reject"]
    assert between(ops, reviewers=[])[1] == 0 and between(ops, actions=[])[1] == 0  # 빈 컬렉션은 0건
    assert between(ops, reviewers=None)[1] == 4  # None은 거르지 않음
    assert between(ops, since="2026-12-01T00:00:00+00:00")[1] == 0


def test_between_pages_and_counts_the_whole_match(ops: SqlOpsRepo) -> None:
    review = add_task(ops)
    for n in range(5):
        decide(ops, review, f"2026-11-09T0{n}:00:00+00:00", rnd=n + 1, action="edit")
    rows, total = between(ops, offset=1, limit=2)
    assert total == 5 and [r["created_at"][11:13] for r in rows] == ["03", "02"]


def test_between_carries_the_review_values_and_the_next_round_issues(ops: SqlOpsRepo) -> None:
    review = add_task(ops, status="registered")
    decide(ops, review, D1, rnd=1, action="edit")
    decide(ops, review, D2, rnd=2)
    ops.record_payload(review, 2, {"issues": [{"stage": "review", "code": "invalid_decision"}]})
    rows, _ = between(ops)
    by_round = {r["review_round"]: r for r in rows}
    assert by_round[1]["next_issues"] == [{"stage": "review", "code": "invalid_decision"}]  # 라운드 2 payload의 issues
    assert by_round[2]["next_issues"] is None  # 라운드 3 payload는 없다
    task = ops.get_review_task(review)
    assert task is not None and by_round[1]["review_no"] == task["review_no"] and by_round[1]["status"] == "registered"
    assert by_round[1]["review_id"] == review


def test_between_skips_decisions_without_a_review_task(ops: SqlOpsRepo) -> None:
    decide(ops, "01ORPHAN" + "0" * 18, D1)
    assert between(ops) == ([], 0)


def test_read_functions_never_write(ops: SqlOpsRepo) -> None:
    """읽기 세션은 쓰기 문장을 막는다: 조회 함수는 데이터를 바꾸지 않는다."""
    review = add_task(ops)
    decide(ops, review, D1)
    before = ops.row_counts()
    between(ops)
    ops.review_action_tallies(since=None, until=None, reviewers=None, actions=ALL)
    ops.review_action_reviewers(actions=ALL, limit=5)
    ops.document_status_counts(class_codes=None)
    assert ops.row_counts() == before


# ---------------------------------------------------------------- 집계·검토자


def test_tallies_group_by_reviewer_and_action_and_count_distinct_reviews(ops: SqlOpsRepo) -> None:
    a, b = add_task(ops), add_task(ops)
    decide(ops, a, D1, reviewer="kim")
    decide(ops, a, D2, rnd=2, reviewer="kim", action="edit")
    decide(ops, b, D2, reviewer="lee")
    decide(ops, b, OLD, rnd=2, reviewer="lee")
    t = ops.review_action_tallies(since=D1, until=None, reviewers=None, actions=ALL)
    assert sorted(t["rows"]) == [("kim", "approve", 1), ("kim", "edit", 1), ("lee", "approve", 1)] and t["reviews"] == 2
    only = ops.review_action_tallies(since=None, until=None, reviewers=["lee"], actions={"approve"})
    assert only["rows"] == [("lee", "approve", 2)] and only["reviews"] == 1


def test_reviewers_are_distinct_sorted_and_limited(ops: SqlOpsRepo) -> None:
    review = add_task(ops)
    for n, name in enumerate(["lee", "kim", "kim", "Park"], 1):
        decide(ops, review, f"2026-11-09T0{n}:00:00+00:00", rnd=n, reviewer=name)
    decide(ops, review, D3, rnd=9, reviewer="system", action="class_assignment")  # 결정 행동이 아니면 이름 목록에 넣지 않는다
    assert ops.review_action_reviewers(actions=ALL, limit=10) == ["Park", "kim", "lee"]
    assert ops.review_action_reviewers(actions=ALL, limit=2) == ["Park", "kim"]


def test_document_status_counts_by_class_and_unclassified(ops: SqlOpsRepo) -> None:
    for status, code in [("in_review", "HexBolt"), ("in_review", "HexBolt"), ("registered", "HexBolt"), ("rejected", "HexNut"),
                         ("uploaded", None), ("processing", None), ("failed", None), ("failed", "HexBolt")]:
        add_task(ops, status, code)
    assert ops.document_status_counts(class_codes=["HexBolt"]) == {"in_review": 2, "registered": 1, "failed": 1}
    assert ops.document_status_counts(class_codes=["HexBolt", "HexNut"]) == {"in_review": 2, "registered": 1, "failed": 1, "rejected": 1}
    assert ops.document_status_counts(class_codes=[]) == {}
    assert ops.document_status_counts(class_codes=None, unclassified=True) == {"uploaded": 1, "processing": 1, "failed": 1}
    assert ops.document_status_counts(class_codes=["HexBolt"], unclassified=True) == {"uploaded": 1, "processing": 1, "failed": 1}  # 클래스는 무시
    assert sum(ops.document_status_counts(class_codes=None).values()) == 8


# ---------------------------------------------------------------- activity_page(조립)


def page(ops: SqlOpsRepo, **kw: Any) -> Any:
    args: dict[str, Any] = dict(since=None, until=None, reviewers=None, action=None, outcome=None, page=1, size=20, scan_limit=1000)
    return activity_page(ops, **{**args, **kw})


def test_activity_page_outcomes_match_the_review_history(ops: SqlOpsRepo) -> None:
    """결과(outcome)는 결정 이력(A-20, review_history)과 같은 규칙으로 유도한다."""
    review = add_task(ops, status="registered")
    decide(ops, review, D1, rnd=1, action="edit")
    decide(ops, review, D2, rnd=2, action="approve")
    ops.record_payload(review, 2, {"issues": [{"stage": "reserve", "level": "error", "code": "duplicate_unresolved",
                                               "prop_key": None, "message": "m", "data": None}]})
    found = page(ops)
    mine = {i.entry.action_id: i.entry.outcome for i in found.items}
    by_time = {i.entry.decided_at: i.entry.outcome for i in found.items}
    view = history_view(ops, review)
    assert view is not None and mine == {e.action_id: e.outcome for e in view.entries}
    assert by_time[D1] == "returned" and by_time[D2] == "applied"
    assert found.total == 2 and found.complete and found.reviews == 1 and found.by_action == {"edit": 1, "approve": 1}


def test_activity_page_without_an_outcome_reads_only_the_page_and_counts_everything(ops: SqlOpsRepo) -> None:
    review = add_task(ops, status="registered")
    for n in range(7):
        decide(ops, review, f"2026-11-09T0{n}:00:00+00:00", rnd=n + 1, action="edit", reviewer="kim" if n % 2 else "lee")
    found = page(ops, size=3, page=2, scan_limit=1)  # scan_limit은 outcome 조건이 있을 때만 쓰인다
    assert found.total == 7 and found.complete and len(found.items) == 3
    assert [i.entry.decided_at[11:13] for i in found.items] == ["03", "02", "01"]
    assert found.by_reviewer == {"kim": 3, "lee": 4} and found.reviews == 1


def test_activity_page_outcome_filter_scans_newest_first_up_to_the_limit(ops: SqlOpsRepo) -> None:
    review = add_task(ops, status="registered")  # 다음 payload가 없고 등록됨 → 전부 applied
    for n in range(5):
        decide(ops, review, f"2026-11-09T0{n}:00:00+00:00", rnd=n + 1, action="approve")
    full = page(ops, outcome="applied", scan_limit=10)
    assert full.total == 5 and full.complete and full.scanned == 5
    cut = page(ops, outcome="applied", scan_limit=2)
    assert cut.total == 2 and not cut.complete and cut.scanned == 2
    assert [i.entry.decided_at[11:13] for i in cut.items] == ["04", "03"]  # 최신 결정부터 따진다
    none = page(ops, outcome="failed", scan_limit=10)
    assert none.total == 0 and none.complete


def test_activity_page_outcome_filter_reads_in_chunks(ops: SqlOpsRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("registry.review_activity.SCAN_CHUNK", 2)
    review = add_task(ops, status="registered")
    for n in range(5):
        decide(ops, review, f"2026-11-09T0{n}:00:00+00:00", rnd=n + 1, action="approve")
    calls: list[int] = []
    real = ops.list_review_actions_between

    def spy(**kw: Any) -> Any:
        calls.append(kw["limit"])
        return real(**kw)

    monkeypatch.setattr(ops, "list_review_actions_between", spy)
    found = page(ops, outcome="applied", scan_limit=5)
    assert found.total == 5 and found.complete and calls == [2, 2, 1]
    assert SCAN_CHUNK > 0


def test_activity_page_period_boundaries_use_utc_iso_seconds(ops: SqlOpsRepo) -> None:
    review = add_task(ops, status="registered")
    decide(ops, review, "2026-11-08T14:59:59+00:00", rnd=1)
    decide(ops, review, "2026-11-08T15:00:00+00:00", rnd=2)
    decide(ops, review, "2026-11-09T14:59:59+00:00", rnd=3)
    decide(ops, review, "2026-11-09T15:00:00+00:00", rnd=4)
    start, end = datetime(2026, 11, 8, 15, tzinfo=UTC), datetime(2026, 11, 9, 15, tzinfo=UTC)
    found = page(ops, since=start, until=end)
    assert [i.entry.decided_at for i in found.items] == ["2026-11-09T14:59:59+00:00", "2026-11-08T15:00:00+00:00"]
    assert iso_bound(start) == "2026-11-08T15:00:00+00:00" and iso_bound(None) is None


def test_activity_page_ignores_unknown_actions_and_filters_by_the_asked_one(ops: SqlOpsRepo) -> None:
    review = add_task(ops, status="registered")
    decide(ops, review, D1, rnd=1, action="class_assignment")  # 계약 밖 행동은 이력(A-20)처럼 뺀다
    decide(ops, review, D2, rnd=2, action="reject", reject_reason="NOT_PART")
    assert page(ops).total == 1
    assert page(ops, action="approve").total == 0 and page(ops, action="reject").total == 1
    assert page(ops, action="class_assignment").total == 0
