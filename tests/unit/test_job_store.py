"""영속 작업 큐(CR-009 C9-U3, G20~G28): SqlJobQueue·SqlJobAudit·supersede_for_cli를 임시 SQLite 파일과 주입 시계로 본다.
방언 공통 SQL이라 임대·회수·펜싱 논리는 Docker 없이 여기서, FOR UPDATE SKIP LOCKED 경합은 tests/postgres/test_job_store_pg.py가 본다.
순서는 테스트가 정한다(동기 호출). 실제 시간을 기다리지 않는다."""

from __future__ import annotations

import ast
import inspect
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text, update
from sqlalchemy.exc import IntegrityError

from registry import job_recovery, schema
from registry.config import PROJECT_ROOT
from registry.jobs import Job, LeaseLost, MemoryJobQueue, QueueClosed, QueueFull
from registry.migrations import SCRIPT_DIR
from registry.proposals.records import ERROR_MESSAGES
from registry.stores import job_store, ops_repo
from registry.stores.job_store import (
    LIVE_STATUSES, ServerBusy, SqlJobAudit, SqlJobQueue, fail_orphans, instance_id, is_live, supersede_for_cli,
)
from registry.stores.ops_repo import JobRow, ReviewBusy, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.job_util import Clock, job_settings, jobs_of, make_queue, put, recorded, review

LEASE, SAFETY = 300, 60


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def clock() -> Clock:
    return Clock()


def row(ops: SqlOpsRepo, job: Job) -> dict[str, Any]:
    found = [r for r in jobs_of(ops) if r["job_id"] == job.job_id]
    assert len(found) == 1
    return found[0]


def force(ops: SqlOpsRepo, job_id: str, **values: Any) -> None:
    """테스트가 작업 행을 직접 바꾼다(다른 쪽이 가져간 상황)."""
    with ops.write_session() as s:
        s.execute(update(JobRow).where(JobRow.job_id == job_id).values(**values))


def proposal(ops: SqlOpsRepo, review_id: str, status: str = "queued") -> str:
    store = SqlProposalStore(ops)
    task = ops.get_review_task(review_id)
    assert task is not None
    record, _ = store.request(proposal_id=job_store.new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1",
                              review_id=review_id, doc_id=task["doc_id"], review_round=1, base_version="0.3.0",
                              prompt_version="1", requested_by="kim")
    if status == "running":
        assert store.transition(record.proposal_id, from_={"queued"}, to="running")
    return record.proposal_id


def action(ops: SqlOpsRepo, review_id: str) -> str:
    action_id = f"{review_id}-r1"
    ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve",
                      request={"action": "approve", "reviewer": "kim"})
    return action_id


# ---------------------------------------------------------------- 넣기·꺼내기 순서(P3): 메모리 큐와 같다


def take_all_script(queue: Any, jobs: list[Job]) -> list[tuple[str, str]]:
    """같은 표본을 넣고 '꺼낼 수 있는 만큼 꺼내기 → 가장 먼저 꺼낸 것 하나 끝내기'를 되풀이한 꺼낸 순서."""
    put(queue, *jobs)
    order: list[tuple[str, str]] = []
    running: list[Job] = []
    while True:
        while (job := queue.take(block=False)) is not None:
            order.append((job.review_id, job.proposal_id or job.kind))
            running.append(job)
        if not running:
            return order
        queue.done(running.pop(0))


def test_order_matches_memory_queue(ops: SqlOpsRepo, clock: Clock) -> None:
    sample = [Job("A", "start"), Job("A", "propose", proposal_id="pa"), Job("B", "start"), Job("C", "start"),
              Job("B", "approve", action_id="B-r1"), Job("A", "retry"), Job("C", "propose", proposal_id="pc")]
    memory = take_all_script(MemoryJobQueue(20), sample)
    durable = take_all_script(make_queue(ops, clock, max_queue=20), sample)
    assert durable == memory
    assert memory[:3] == [("A", "start"), ("B", "start"), ("C", "start")]  # 도는 건을 건너뛴다


def test_insert_order_survives_a_frozen_or_backward_wall_clock(ops: SqlOpsRepo, clock: Clock) -> None:
    """Windows 시계 해상도·NTP: 벽시계가 같거나 뒤로 가도 넣은 순서대로 꺼낸다(created_at을 마이크로초씩 민다)."""
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    clock.wall_only(-5)
    put(queue, Job("B", "start"), Job("C", "start"))
    assert [j.review_id for j in iter(lambda: queue.take(block=False), None)] == ["A", "B", "C"]


def test_take_fills_job_id_and_attempt_and_job_fields(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("R", "approve", action_id="R-r1", decision={"action": "approve", "reviewer": "kim"}))
    job = queue.take(block=False)
    assert job is not None and job.job_id is not None and job.attempt == 1
    assert (job.kind, job.action_id, job.decision) == ("approve", "R-r1", {"action": "approve", "reviewer": "kim"})
    stored = row(ops, job)
    assert stored["status"] == "running" and stored["claimed_by"] == queue.claimed_by and stored["attempts"] == 1
    assert stored["heartbeat_at"] == "2026-11-02T09:00:00.000000+00:00"  # UTC ISO 마이크로초(고정 폭)
    queue.done(job)
    assert row(ops, job)["status"] == "done"
    with pytest.raises(RuntimeError, match="꺼내지 않은"):
        queue.done(job)


def test_pending_queue_full_slot_release_and_close(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock, max_queue=2)
    put(queue, Job("A", "start"))
    with queue.slot():
        assert queue.pending == 2  # queued 행 + 자리
        with pytest.raises(QueueFull):
            with queue.slot():
                pass
    assert queue.pending == 1  # 넣지 않고 나간 자리는 돌아온다
    with pytest.raises(ValueError):
        with queue.slot():
            raise ValueError("운영 DB 쓰기 실패")
    taken = queue.take(block=False)
    assert taken is not None and queue.pending == 0  # 도는 작업은 세지 않는다
    put(queue, Job("B", "start"), Job("C", "start"))
    queue.max_queue = 5
    with queue.slot() as submit:
        submit(Job("D", "start"))
        with pytest.raises(RuntimeError, match="자리 하나에 작업 하나"):
            submit(Job("E", "start"))
    queue.close()
    with pytest.raises(QueueClosed):
        with queue.slot():
            pass
    assert queue.take(block=False) is None and queue.take(block=True) is None  # 닫은 뒤에는 꺼내지 않는다
    assert sorted(r["status"] for r in jobs_of(ops)) == ["queued", "queued", "queued", "running"]  # 다음 시작으로 넘긴다
    queue.done(taken)


def test_submit_failure_raises_and_writes_nothing(ops: SqlOpsRepo, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    """넣기의 두 번째 트랜잭션(G22)이 실패하면 예외가 올라간다(넣는 쪽이 진입을 되돌린다). 자리는 돌아온다."""
    queue = make_queue(ops, clock, max_queue=1)

    def boom(_job: Job) -> None:
        raise RuntimeError("작업 행 INSERT 실패")

    monkeypatch.setattr(queue, "_insert", boom)
    with pytest.raises(RuntimeError, match="INSERT"):
        with queue.slot() as submit:
            submit(Job("A", "start"))
    assert jobs_of(ops) == [] and queue.pending == 0


# ---------------------------------------------------------------- 하트비트(G24 ②)


def test_heartbeat_refreshes_only_own_rows_and_marks_lost_on_fence(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"), Job("B", "start"))
    a, b = queue.take(block=False), queue.take(block=False)
    assert a is not None and b is not None
    clock.advance(15)
    force(ops, b.job_id or "", claimed_by="other:1:X")  # B는 다른 쪽이 가져갔다
    queue.beat()
    assert row(ops, a)["heartbeat_at"] == "2026-11-02T09:00:15.000000+00:00"
    assert row(ops, b)["heartbeat_at"] == "2026-11-02T09:00:00.000000+00:00"
    queue.assert_held(a)
    with pytest.raises(LeaseLost, match="하트비트"):
        queue.assert_held(b)
    queue.done(a)
    queue.done(b)


def test_heartbeat_with_other_attempts_is_lost(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    a = queue.take(block=False)
    assert a is not None
    force(ops, a.job_id or "", attempts=2)  # 그사이 다시 꺼내졌다
    queue.beat()
    with pytest.raises(LeaseLost):
        queue.assert_held(a)
    queue.done(a)


class FlakyWrites:
    """ops를 감싸 write_session을 처음 fail번만 실패시킨다(하트비트 예외)."""

    def __init__(self, inner: SqlOpsRepo, fail: int) -> None:
        self.inner, self.fail = inner, fail

    @contextmanager
    def write_session(self) -> Iterator[Any]:
        if self.fail:
            self.fail -= 1
            raise OSError("연결 끊김")
        with self.inner.write_session() as s:
            yield s

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def test_heartbeat_exception_counts_one_round_and_next_success_refreshes(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    job = queue.take(block=False)
    assert job is not None
    queue.ops = FlakyWrites(ops, fail=1)  # type: ignore[assignment]
    clock.advance(50)
    queue.beat()  # 실패: 이번 회차만 센다
    assert queue.heartbeat_failures == 1
    queue.assert_held(job)  # 50초 < 57초(fence)
    clock.advance(5)
    queue.beat()  # 성공: 마지막 성공이 갱신된다
    clock.advance(10)
    queue.assert_held(job)  # 마지막 성공 뒤 10초
    assert row(ops, job)["heartbeat_at"] == "2026-11-02T09:00:55.000000+00:00"
    queue.ops = ops
    queue.done(job)


def test_heartbeat_thread_survives_exceptions(ops: SqlOpsRepo, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    """스레드 본문은 beat를 부르고, beat는 예외를 밖으로 내지 않는다. 멈춤 신호(_stop)가 오면 끝난다."""
    queue = make_queue(ops, clock)
    calls: list[int] = []
    waits = iter([False, False, True])
    monkeypatch.setattr(queue, "beat", lambda: calls.append(1))
    monkeypatch.setattr(queue._stop, "wait", lambda _t: next(waits))
    queue._beat_loop()
    assert calls == [1, 1]


# ---------------------------------------------------------------- 자기 펜싱(G24 ③)


@pytest.fixture
def held(ops: SqlOpsRepo, clock: Clock) -> tuple[SqlJobQueue, Job]:
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    job = queue.take(block=False)
    assert job is not None
    return queue, job


def test_fence_seconds_from_settings(held: tuple[SqlJobQueue, Job]) -> None:
    queue, _ = held
    assert queue.fence_seconds == LEASE - queue.node_budget_seconds - SAFETY == 57
    assert queue.node_limit_seconds == queue.node_budget_seconds + SAFETY


def test_time_condition_just_before_and_at_the_limit(held: tuple[SqlJobQueue, Job], clock: Clock) -> None:
    queue, job = held
    clock.advance(queue.fence_seconds - 0.001)
    queue.assert_held(job)
    clock.advance(0.001)
    with pytest.raises(LeaseLost, match="임대 시간"):
        queue.assert_held(job)
    with pytest.raises(LeaseLost):  # 한 번 잃으면 계속 잃음
        queue.assert_held(job)


def test_wall_clock_going_back_is_covered_by_monotonic(held: tuple[SqlJobQueue, Job], clock: Clock) -> None:
    queue, job = held
    clock.mono_only(queue.fence_seconds)
    clock.wall_only(-600)  # NTP가 벽시계를 뒤로 돌렸다
    with pytest.raises(LeaseLost):
        queue.assert_held(job)


def test_sleep_not_counted_by_monotonic_is_covered_by_wall(held: tuple[SqlJobQueue, Job], clock: Clock) -> None:
    queue, job = held
    clock.wall_only(queue.fence_seconds)  # Linux CLOCK_MONOTONIC은 절전 시간을 세지 않는다
    with pytest.raises(LeaseLost):
        queue.assert_held(job)


@pytest.mark.parametrize("change", [{"claimed_by": "other:1:X"}, {"attempts": 2}, {"status": "failed"},
                                    {"status": "queued", "claimed_by": None}], ids=["owner", "attempts", "failed", "queued"])
def test_db_ownership_is_checked_even_when_time_and_mark_pass(ops: SqlOpsRepo, held: tuple[SqlJobQueue, Job],
                                                               change: dict[str, Any]) -> None:
    queue, job = held
    queue.assert_held(job)
    force(ops, job.job_id or "", **change)
    with pytest.raises(LeaseLost, match="가져갔다"):
        queue.assert_held(job)


def test_fence_reads_one_statement_in_one_read_session(ops: SqlOpsRepo, held: tuple[SqlJobQueue, Job]) -> None:
    queue, job = held
    with recorded(ops) as seen:
        queue.assert_held(job)
    about = seen.about_job()
    assert len(about) == 1 and about[0].startswith("SELECT") and seen.writes() == []


def test_memory_queue_has_no_lease() -> None:
    queue = MemoryJobQueue(2)
    put(queue, Job("A", "start"))
    job = queue.take(block=False)
    assert job is not None and job.job_id is None and job.attempt == 0 and queue.durable is False
    queue.assert_held(job)  # 아무것도 하지 않는다
    queue.done(job, abandoned=True)  # 보통 done과 같다
    assert queue.running == frozenset()


# ---------------------------------------------------------------- 포기(G24 ⑥·G42)와 상한


def test_abandon_requeues_keeping_attempts_then_fails_at_the_cap(ops: SqlOpsRepo, clock: Clock) -> None:
    rid = review(ops)
    aid = action(ops, rid)
    queue = make_queue(ops, clock, max_attempts=3)
    put(queue, Job(rid, "approve", action_id=aid))
    for attempt in (1, 2):
        job = queue.take(block=False)
        assert job is not None and job.attempt == attempt
        queue.done(job, abandoned=True)
        stored = row(ops, job)
        assert (stored["status"], stored["attempts"], stored["claimed_by"]) == ("queued", attempt, None)
    job = queue.take(block=False)
    assert job is not None and job.attempt == 3
    queue.done(job, abandoned=True)
    stored = row(ops, job)
    assert (stored["status"], stored["error"]) == ("failed", "lease_abandoned")
    task, act = ops.get_review_task(rid), ops.get_action(aid)
    assert task is not None and (task["status"], task["failed_reason"]) == ("failed", "job_attempts_exhausted")
    assert act is not None and act["status"] == "failed"
    assert queue.take(block=False) is None


def test_abandon_after_takeover_does_nothing(ops: SqlOpsRepo, held: tuple[SqlJobQueue, Job]) -> None:
    queue, job = held
    force(ops, job.job_id or "", claimed_by="other:1:X", attempts=2)
    queue.done(job, abandoned=True)
    stored = row(ops, job)
    assert (stored["status"], stored["claimed_by"], stored["attempts"]) == ("running", "other:1:X", 2)
    assert queue.held == frozenset()


def test_recovery_and_abandon_share_next_state(ops: SqlOpsRepo, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []
    real = job_recovery.next_state

    def spy(attempts: int, max_attempts: int) -> Any:
        calls.append((attempts, max_attempts))
        return real(attempts, max_attempts)

    monkeypatch.setattr(job_recovery, "next_state", spy)
    old = make_queue(ops, clock)
    put(old, Job("A", "start"), Job("B", "start"))
    a, b = old.take(block=False), old.take(block=False)
    assert a is not None and b is not None
    old.done(b, abandoned=True)  # 포기
    new = make_queue(ops, clock.later(LEASE + 1))
    assert new.take(block=False) is not None  # 회수(A) + 꺼냄
    assert calls == [(1, 3), (1, 3)]


@pytest.mark.parametrize(("attempts", "cap", "state"), [(1, 3, "queued"), (2, 3, "queued"), (3, 3, "failed"),
                                                         (4, 3, "failed"), (1, 1, "failed")])
def test_next_state_table(attempts: int, cap: int, state: str) -> None:
    assert job_recovery.next_state(attempts, cap) == state


# ---------------------------------------------------------------- 오래 걸리는 노드(G24 ②, db v2 사소 2)


def test_long_node_is_not_refreshed_and_becomes_recoverable(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("SLOW", "start"), Job("FAST", "start"))
    slow, fast = queue.take(block=False), queue.take(block=False)
    assert slow is not None and fast is not None
    queue.assert_held(slow)  # 노드 시작(t=0)
    clock.advance(queue.node_limit_seconds + 1)
    # FAST는 방금 노드를 시작했다(시간 조건은 하트비트 성공 기준이라 FAST도 넘었다. 여기서는 노드 시작 알림만 흉내 낸다)
    with queue._cond:
        queue._held[fast.job_id or ""].node_mono = clock.mono()
    queue.beat()
    assert row(ops, slow)["heartbeat_at"] == "2026-11-02T09:00:00.000000+00:00"  # 갱신하지 않았다
    assert row(ops, fast)["heartbeat_at"] != "2026-11-02T09:00:00.000000+00:00"
    other = make_queue(ops, clock.later(LEASE - queue.node_limit_seconds))  # 하트비트가 멈춘 지 임대만큼 지난 다른 인스턴스
    recovered = other.take(block=False)
    assert recovered is not None and recovered.review_id == "SLOW" and recovered.attempt == 2


# ---------------------------------------------------------------- 회수(G25)


def test_other_instance_recovers_expired_running_keeping_attempts(ops: SqlOpsRepo, clock: Clock) -> None:
    old = make_queue(ops, clock)
    put(old, Job("A", "start"))
    job = old.take(block=False)
    assert job is not None
    new = make_queue(ops, clock.later(LEASE))  # 정확히 임대만큼: 아직 만료 아님(heartbeat_at < now - lease)
    assert new.take(block=False) is None and row(ops, job)["status"] == "running"
    new = make_queue(ops, clock.later(LEASE + 0.001))
    again = new.take(block=False)
    assert again is not None and again.job_id == job.job_id and again.attempt == 2
    assert row(ops, job)["claimed_by"] == new.claimed_by


def test_recovery_cap_fails_job_and_cleans_up_in_the_same_transaction(ops: SqlOpsRepo, clock: Clock) -> None:
    """상한(3)에 닿은 회수는 failed(lease_expired)이고, 결과 정리는 회수와 같은 쓰기 세션이다(B3-FIX-B, 25 S1: 커밋 뒤 따로 정리하면
    그 틈에 CLI가 잡은 processing을 덮을 수 있다)."""
    rid = review(ops)
    aid = action(ops, rid)
    prid = review(ops, "in_review")
    pid = proposal(ops, prid, "running")
    first = make_queue(ops, clock)
    put(first, Job(rid, "approve", action_id=aid), Job(prid, "propose", proposal_id=pid))
    for _ in range(2):
        assert first.take(block=False) is not None
    for n in range(2):  # 2·3회째 꺼냄(다른 인스턴스가 회수해서)
        clock.wall_now = clock.later(LEASE + 1).wall_now
        later = make_queue(ops, clock)
        taken = [later.take(block=False), later.take(block=False)]
        assert all(j is not None and j.attempt == n + 2 for j in taken)
    clock.wall_now = clock.later(LEASE + 1).wall_now
    last = make_queue(ops, clock)
    with recorded(ops) as seen:
        assert last.take(block=False) is None  # 둘 다 상한이라 failed
    assert sorted((r["status"], r["error"]) for r in jobs_of(ops)) == [("failed", "lease_expired")] * 2
    assert sum(1 for s in seen.seen if s.startswith("BEGIN IMMEDIATE")) == 1  # 회수와 정리가 쓰기 세션 하나
    task, act, prop = ops.get_review_task(rid), ops.get_action(aid), SqlProposalStore(ops).get(pid)
    assert task is not None and (task["status"], task["failed_reason"]) == ("failed", "job_attempts_exhausted")
    assert act is not None and act["status"] == "failed"
    assert prop is not None and (prop.status, prop.error_code) == ("failed", "server_restarted")
    assert prop.error == ERROR_MESSAGES["server_restarted"]


def _broken_cleanup(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """결과 정리의 검토 건 전이가 매번 실제 DB 오류를 낸다(없는 표 읽기). 부른 review_id를 모은다."""
    calls: list[str] = []

    def broken(s: Any, review_id: str, *_a: Any, **_k: Any) -> bool:
        calls.append(review_id)
        s.execute(text("SELECT * FROM no_such_table"))
        return True

    monkeypatch.setattr(job_store, "_transition", broken)
    return calls


def test_failing_cleanup_rolls_back_only_itself_and_the_queue_moves_on(ops: SqlOpsRepo, clock: Clock,
                                                                       monkeypatch: pytest.MonkeyPatch,
                                                                       caplog: pytest.LogCaptureFixture) -> None:
    """db 검토(B3-FIX-B 뒤): 정리 문장이 매번 실패해도 회수·꺼내기는 그대로 커밋된다(정리만 저장점으로 롤백, 로그).
    회수까지 롤백되면 다음 폴링이 같은 행을 먼저 회수하다 또 실패해 큐 전체가 멈춘다. 정리가 빠진 상한 실패는 검사 13이 보고한다."""
    rid, other = review(ops), review(ops)
    first = make_queue(ops, clock, max_attempts=1)
    put(first, Job(rid, "start"), Job(other, "start"))
    taken = first.take(block=False)
    assert taken is not None and taken.review_id == rid
    calls = _broken_cleanup(monkeypatch)
    later = make_queue(ops, clock.later(LEASE + 1), max_attempts=1)
    with caplog.at_level(logging.WARNING, logger=job_store.__name__):
        following = later.take(block=False)  # 정리가 실패해도 예외 없이 다음 작업을 꺼낸다
    assert following is not None and following.review_id == other
    assert later.take(block=False) is None  # 같은 행을 다시 회수하지 않는다(정리를 되풀이하지 않는다)
    assert calls == [rid]
    assert any("정리" in r.getMessage() and rid in r.getMessage() and r.exc_info for r in caplog.records)
    assert [(r["status"], r["error"]) for r in jobs_of(ops, rid)] == [("failed", "lease_expired")]
    task = ops.get_review_task(rid)
    assert task is not None and (task["status"], task["failed_reason"]) == ("processing", None)
    found = SqlJobAudit(ops, job_settings(), wall=clock.later(LEASE + 1).wall).findings()
    assert [r["review_id"] for r in found.uncleaned] == [rid] and found.expired_running == []


def test_failing_cleanup_on_abandon_still_fails_the_row_and_releases_it(ops: SqlOpsRepo, clock: Clock,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """포기도 같다: 상한의 포기는 정리가 실패해도 행을 failed(lease_abandoned)로 쓰고 놓는다(끝내는 중으로 남지 않는다)."""
    rid = review(ops)
    aid = action(ops, rid)
    queue = make_queue(ops, clock, max_attempts=1)
    put(queue, Job(rid, "approve", action_id=aid))
    job = queue.take(block=False)
    assert job is not None
    calls = _broken_cleanup(monkeypatch)
    queue.done(job, abandoned=True)
    assert calls == [rid] and queue.held == frozenset()
    assert (row(ops, job)["status"], row(ops, job)["error"]) == ("failed", "lease_abandoned")
    task, act = ops.get_review_task(rid), ops.get_action(aid)
    assert task is not None and task["status"] == "processing"
    assert act is not None and act["status"] != "failed"  # 저장점 안의 정리 전체가 롤백됐다
    found = SqlJobAudit(ops, job_settings(), wall=clock.wall).findings()
    assert [r["review_id"] for r in found.uncleaned] == [rid]


def test_own_instance_is_never_recovered(ops: SqlOpsRepo, clock: Clock) -> None:
    """25 D1: 같은 인스턴스가 꺼낸 행은 시계를 아무리 옮겨도 그 인스턴스의 take가 회수하지 않는다. 하트비트는 '잃음'으로만
    표시하고, done(abandoned=True) 뒤에야 다시 꺼낸다."""
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    job = queue.take(block=False)
    assert job is not None
    clock.advance(10_000)
    assert queue.take(block=False) is None and row(ops, job)["status"] == "running"
    queue.beat()
    assert row(ops, job)["heartbeat_at"] == "2026-11-02T09:00:00.000000+00:00"  # 임대를 넘은 자기 작업은 갱신하지 않는다
    with pytest.raises(LeaseLost):
        queue.assert_held(job)
    queue.done(job, abandoned=True)
    again = queue.take(block=False)
    assert again is not None and again.attempt == 2


def test_queued_zero_with_expired_running_is_recovered_by_one_poll(ops: SqlOpsRepo, clock: Clock) -> None:
    """25 D4 = db D1: 재시작 직후의 흔한 모양(남은 작업이 모두 running, queued 0)에서도 사전 검사가 회수를 연다."""
    old = make_queue(ops, clock)
    put(old, Job("A", "start"), Job("B", "start"))
    assert old.take(block=False) is not None and old.take(block=False) is not None
    new = make_queue(ops, clock.later(LEASE + 1))
    first = new.take(block=False)
    assert first is not None and first.review_id == "A" and first.attempt == 2
    second = new.take(block=False)
    assert second is not None and second.review_id == "B" and second.attempt == 2


def test_pre_check_skips_the_write_lock_when_nothing_to_take(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    job = queue.take(block=False)  # 자기 running 하나만 남는다
    assert job is not None
    with recorded(ops) as seen:
        assert queue.take(block=False) is None
    assert seen.writes() == [] and any(s.startswith("SELECT") for s in seen.about_job())
    queue.done(job)


def test_new_instance_takes_old_queued_and_instances_differ(ops: SqlOpsRepo, clock: Clock) -> None:
    old = make_queue(ops, clock)
    put(old, Job("A", "start"))
    old.close()
    new = make_queue(ops, clock)
    host_pid = old.claimed_by.rsplit(":", 1)[0]
    assert new.claimed_by != old.claimed_by and new.claimed_by.rsplit(":", 1)[0] == host_pid  # 같은 호스트·pid
    job = new.take(block=False)
    assert job is not None and job.attempt == 1


def test_claimed_by_fits_120_chars() -> None:
    value = instance_id(host="h" * 255, pid=4_294_967_295)
    assert len(value) <= 120 and value.startswith("h" * 63 + ":4294967295:")
    assert JobRow.__table__.c.claimed_by.type.length == 120


# ---------------------------------------------------------------- '살아 있는 작업' 판정 하나(G27 ①, db v2 사소 3)


def test_is_live_sample() -> None:
    assert [is_live({"status": s}) for s in ("queued", "running", "done", "failed")] == [True, True, False, False]
    assert LIVE_STATUSES == ("queued", "running")


def _status_in_calls(path: Path) -> list[str]:
    """JobRow.status.in_(X)의 X 표현들."""
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "in_":
            target = ast.unparse(node.func.value)
            if target == "JobRow.status":
                found.append(ast.unparse(node.args[0]))
    return found


def test_live_predicate_is_the_single_constant() -> None:
    """정적: job 표의 '살아 있는' 조건은 LIVE_STATUSES 하나로만 쓴다. 검사 12·orphans·시작 정리·넘겨받기가 모두 _live()를 쓴다."""
    path = PROJECT_ROOT / "src" / "registry" / "stores" / "job_store.py"
    assert _status_in_calls(path) == ["LIVE_STATUSES"]
    source = path.read_text(encoding="utf-8")
    for func in (SqlJobAudit.live_reviews, job_store._orphans, job_store._uncleaned, supersede_for_cli):
        assert "_live()" in inspect.getsource(func), func.__name__
    assert "fail_orphans" in source and "_orphans(s)" in inspect.getsource(fail_orphans)
    for other in ("service.py", "context.py", "api/app.py", "api/runner.py", "cli.py"):
        text_ = (PROJECT_ROOT / "src" / "registry" / other).read_text(encoding="utf-8")
        assert "JobRow" not in text_, other


# ---------------------------------------------------------------- 부분 고유 인덱스(G23)·개정


def _insert(ops: SqlOpsRepo, **values: Any) -> None:
    base = {"job_id": job_store.new_ulid(), "kind": "start", "review_id": "R", "action_id": None, "proposal_id": None,
            "decision": {}, "status": "queued", "attempts": 0, "claimed_by": None, "claimed_at": None,
            "heartbeat_at": None, "error": None, "created_at": "t", "updated_at": "t"}
    with ops.write_session() as s:
        s.add(JobRow(**{**base, **values}))


def test_partial_unique_indexes(ops: SqlOpsRepo) -> None:
    _insert(ops, status="queued")
    _insert(ops, status="queued")  # 같은 검토 건의 queued는 여럿
    _insert(ops, status="running")
    with pytest.raises(IntegrityError):
        _insert(ops, status="running")
    _insert(ops, review_id="S", action_id=None)
    _insert(ops, review_id="S", action_id="S-r1")
    with pytest.raises(IntegrityError):
        _insert(ops, review_id="T", action_id="S-r1")


def test_partial_index_conditions_in_sqlite_master_and_revision(ops: SqlOpsRepo, tmp_path: Path) -> None:
    """db R3: 부분 인덱스 조건이 create_all과 개정(0002_job) 양쪽에서 같다. 개정의 상수는 모델 상수와 같은 문장이다."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'alembic.sqlite').as_posix()}")
    try:
        with engine.begin() as conn:
            schema.upgrade_head(conn)
        for source in (ops.engine, engine):
            with source.connect() as conn:
                sql = dict(conn.execute(text("SELECT name, sql FROM sqlite_master WHERE type = 'index' "
                                             "AND tbl_name = 'job'")).all())
            assert sql["uq_job_running_review"].endswith("WHERE status = 'running'")
            assert sql["uq_job_action"].endswith("WHERE action_id IS NOT NULL")
            assert {"ix_job_queued", "ix_job_review"} <= set(sql)
        with engine.connect() as conn:
            schema.check(conn)  # alembic check(0002 뒤)
    finally:
        engine.dispose()
    revision = (SCRIPT_DIR / "versions" / "0002_job.py").read_text(encoding="utf-8")
    assert f'JOB_RUNNING_WHERE = "{ops_repo.JOB_RUNNING_WHERE}"' in revision
    assert f'JOB_ACTION_WHERE = "{ops_repo.JOB_ACTION_WHERE}"' in revision


# ---------------------------------------------------------------- 감사(검사 12·13)와 시작 정리(G26)


def test_live_reviews_orphans_and_fail_orphans(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    live_rid, idle_rid = review(ops), review(ops)
    live_action, idle_action = action(ops, live_rid), action(ops, idle_rid)
    live_pid, idle_pid = proposal(ops, review(ops, "in_review")), proposal(ops, review(ops, "in_review"), "running")
    put(queue, Job(live_rid, "approve", action_id=live_action), Job("X", "propose", proposal_id=live_pid))
    audit = SqlJobAudit(ops, job_settings(), wall=clock.wall)
    assert audit.live_reviews([live_rid, idle_rid]) == {live_rid}  # propose 작업은 검사 12의 증거가 아니다
    assert audit.live_reviews([]) == set()
    found = audit.orphans()
    assert (found.proposal_ids, found.action_ids) == ((idle_pid,), (idle_action,))
    cleaned = fail_orphans(ops)
    assert (cleaned.proposal_ids, cleaned.action_ids) == ((idle_pid,), (idle_action,))
    store = SqlProposalStore(ops)
    assert [(p.status, p.error_code) for p in (store.get(idle_pid), store.get(live_pid)) if p] == [
        ("failed", "server_restarted"), ("queued", None)]
    assert [ops.get_action(a)["status"] for a in (idle_action, live_action)] == ["failed", "queued"]  # type: ignore[index]
    assert audit.orphans().count == 0


def test_findings_report_expired_running_orphans_and_queued(ops: SqlOpsRepo, clock: Clock) -> None:
    queue = make_queue(ops, clock)
    rid = review(ops)
    put(queue, Job(rid, "start"), Job("Q", "start"))
    assert queue.take(block=False) is not None
    orphan_action = action(ops, review(ops))
    found = SqlJobAudit(ops, job_settings(), wall=clock.later(LEASE + 1).wall).findings()
    assert [r["review_id"] for r in found.expired_running] == [rid]
    assert found.orphans.action_ids == (orphan_action,) and found.queued == 1 and found.uncleaned == []
    assert found.count == 2
    fresh = SqlJobAudit(ops, job_settings(), wall=clock.wall).findings()
    assert fresh.expired_running == [] and fresh.count == 1


# ---------------------------------------------------------------- CLI 넘겨받기(G27 ③)


def test_supersede_takes_queued_and_expired_running_in_one_transaction(ops: SqlOpsRepo, clock: Clock) -> None:
    rid = review(ops)
    server = make_queue(ops, clock)
    put(server, Job(rid, "start"), Job(rid, "retry"))
    running = server.take(block=False)
    assert running is not None
    with recorded(ops) as seen:
        taken = supersede_for_cli(ops, rid, from_={"failed", "processing"}, settings=job_settings(),
                                  wall=clock.later(LEASE + 1).wall)
    assert taken == 2
    assert [(r["status"], r["error"]) for r in jobs_of(ops, rid)] == [("failed", "superseded_by_cli")] * 2
    assert sum(1 for s in seen.seen if s.startswith("BEGIN IMMEDIATE")) == 1  # 쓰기 세션 하나(읽기·claim·넘겨받기)
    later = make_queue(ops, clock.later(LEASE + 2))
    assert later.take(block=False) is None  # 서버를 다시 켜도 그 건을 꺼내지 않는다
    with pytest.raises(LeaseLost):
        server.assert_held(running)  # 옛 작업자는 DB 소유 확인에서 포기한다
    server.done(running, abandoned=True)
    assert [r["status"] for r in jobs_of(ops, rid)] == ["failed", "failed"]


def test_supersede_refuses_a_fresh_running_and_changes_nothing(ops: SqlOpsRepo, clock: Clock) -> None:
    rid = review(ops)
    server = make_queue(ops, clock)
    put(server, Job(rid, "start"))
    assert server.take(block=False) is not None
    clock.advance(42)
    with pytest.raises(ServerBusy, match="42초 전") as exc:
        supersede_for_cli(ops, rid, from_={"failed", "processing"}, settings=job_settings(), wall=clock.wall)
    assert exc.value.last_heartbeat_seconds_ago == 42
    assert [r["status"] for r in jobs_of(ops, rid)] == ["running"]
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"


def test_supersede_claim_loss_rolls_back(ops: SqlOpsRepo, clock: Clock) -> None:
    rid = review(ops, "in_review")
    server = make_queue(ops, clock)
    put(server, Job(rid, "approve", action_id="a"))
    with pytest.raises(ReviewBusy):
        supersede_for_cli(ops, rid, from_={"failed", "processing"}, settings=job_settings(), wall=clock.wall)
    assert [r["status"] for r in jobs_of(ops, rid)] == ["queued"]


def test_supersede_fence_mismatch_rolls_back_the_claim(ops: SqlOpsRepo, clock: Clock,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """읽은 attempts와 지금 행이 다르면(그사이 다시 꺼내짐) 넘겨받지 않고 claim도 롤백한다."""
    rid = review(ops)
    server = make_queue(ops, clock)
    put(server, Job(rid, "start"))
    real_claim = ops_repo._claim

    def claim_then_bump(s: Any, review_id: str, from_: Any) -> None:
        real_claim(s, review_id, from_)
        s.execute(update(JobRow).where(JobRow.review_id == review_id).values(attempts=JobRow.attempts + 1))

    monkeypatch.setattr(job_store, "_claim", claim_then_bump)
    with pytest.raises(ServerBusy):
        supersede_for_cli(ops, rid, from_={"failed", "processing"}, settings=job_settings(), wall=clock.wall)
    assert [(r["status"], r["attempts"]) for r in jobs_of(ops, rid)] == [("queued", 0)]
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"


def test_supersede_claims_with_the_session_helper_not_the_public_method(ops: SqlOpsRepo, clock: Clock,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """db v2 사소 1: claim은 같은 세션의 _claim(_transition)이다. 공개 transition_review_task(자기 세션)는 부르지 않는다."""
    rid = review(ops, "failed")
    called: list[str] = []
    monkeypatch.setattr(ops, "transition_review_task", lambda *a, **k: called.append("public"))
    assert supersede_for_cli(ops, rid, from_={"failed", "processing"}, settings=job_settings(), wall=clock.wall) == 0
    task = ops.get_review_task(rid)
    assert called == [] and task is not None and task["status"] == "processing"


# ---------------------------------------------------------------- B3-FIX-B(CR-009 마무리 검토 25·db)


def _broken_finish(_self: SqlJobQueue, _job: Job) -> None:
    raise OSError("done 쓰기 실패")


def test_done_write_failure_keeps_the_row_finishing_and_the_next_beat_writes_done(
        ops: SqlOpsRepo, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D1 ②: done()의 _finish가 일시 실패하면 그 행을 '끝내는 중'으로 쥔 채 두고 하트비트 회차마다 done을 다시 쓴다
    (재시작까지 running으로 남지 않는다). 그동안 같은 검토 건의 다음 작업은 꺼내지 않는다."""
    rid = review(ops)
    queue = make_queue(ops, clock)
    put(queue, Job(rid, "start"), Job(rid, "retry"))
    job = queue.take(block=False)
    assert job is not None
    monkeypatch.setattr(SqlJobQueue, "_finish", _broken_finish)
    queue.done(job)  # 예외를 올리지 않는다
    assert row(ops, job)["status"] == "running" and queue.held == {job.job_id}
    assert queue.take(block=False) is None
    clock.advance(15)
    queue.beat()  # 아직 실패: 그대로 쥔다(하트비트 갱신 대신 done을 다시 시도한다)
    assert row(ops, job)["status"] == "running" and queue.held == {job.job_id}
    monkeypatch.undo()
    clock.advance(15)
    queue.beat()
    assert row(ops, job)["status"] == "done" and queue.held == frozenset()
    following = queue.take(block=False)
    assert following is not None and following.kind == "retry"


def test_finishing_row_taken_by_another_instance_is_dropped(ops: SqlOpsRepo, clock: Clock,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"))
    job = queue.take(block=False)
    assert job is not None
    monkeypatch.setattr(SqlJobQueue, "_finish", _broken_finish)
    queue.done(job)
    monkeypatch.undo()
    force(ops, job.job_id or "", claimed_by="other:1:x")  # 그사이 다른 인스턴스가 회수했다
    queue.beat()
    assert queue.held == frozenset() and row(ops, job)["status"] == "running"  # 남의 행은 건드리지 않는다


def test_recovered_entry_yields_to_a_later_live_job(ops: SqlOpsRepo, clock: Clock) -> None:
    """db D1: 회수된 작업의 진입은 펜스·'나중에 넣은 살아 있는 파이프라인 작업 없음'·조건부 전이를 쓰기 세션 하나에서 본다."""
    rid = review(ops, "in_review")
    old = make_queue(ops, clock)
    put(old, Job(rid, "start"))
    assert old.take(block=False) is not None
    new = make_queue(ops, clock.later(LEASE + 1))
    put(new, Job(rid, "approve", action_id="a1"))  # 나중에 넣은 웹 승인. 그 진입이 processing을 잡았다
    assert ops.transition_review_task(rid, from_={"in_review"}, to="processing")
    again = new.take(block=False)
    assert again is not None and (again.kind, again.attempt) == ("start", 2)
    with recorded(ops) as seen:
        assert new.enter_recovered(again, frozenset({"in_review", "processing"})) is False
    assert sum(1 for s in seen.seen if s.startswith("BEGIN IMMEDIATE")) == 1
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"


def test_recovered_entry_enters_alone_and_refuses_a_lost_lease(ops: SqlOpsRepo, clock: Clock) -> None:
    rid = review(ops, "in_review")
    old = make_queue(ops, clock)
    put(old, Job(rid, "start"))
    assert old.take(block=False) is not None
    new = make_queue(ops, clock.later(LEASE + 1))
    again = new.take(block=False)
    assert again is not None and again.attempt == 2
    assert new.enter_recovered(again, frozenset({"in_review", "processing"})) is True
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"
    force(ops, again.job_id or "", claimed_by="other:1:x")
    with pytest.raises(LeaseLost):
        new.enter_recovered(again, frozenset({"in_review", "processing"}))


def test_memory_queue_never_enters_a_recovered_job() -> None:
    queue = MemoryJobQueue(3)
    with pytest.raises(RuntimeError):
        queue.enter_recovered(Job("A", "start"), frozenset({"processing"}))


def test_cli_resume_refuses_or_takes_over_a_leftover_running_row(ops: SqlOpsRepo, clock: Clock,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D1 재현: 서버가 start의 결과(in_review)를 쓴 뒤 done 쓰기에 실패하고 죽어 행이 running으로 남는다. CLI resume의 진입
    (in_review → processing)은 이제 그 행을 본다: 임대 안이면 ServerBusy(쓰지 않음), 임대가 끝났으면 넘겨받은 뒤 claim한다.
    그러면 재시작한 서버가 회수해 CLI가 쥔 processing에 들어갈 행이 남지 않는다."""
    rid = review(ops)
    server = make_queue(ops, clock)
    put(server, Job(rid, "start"))
    job = server.take(block=False)
    assert job is not None
    assert ops.transition_review_task(rid, from_={"processing"}, to="in_review")  # 결과 기록
    monkeypatch.setattr(SqlJobQueue, "_finish", _broken_finish)
    server.done(job)  # 쓰기 실패. 그 뒤 프로세스가 죽어 다시 시도하지 못한다
    monkeypatch.undo()
    with pytest.raises(ServerBusy) as busy:
        supersede_for_cli(ops, rid, from_={"in_review"}, settings=job_settings(), wall=clock.later(10).wall)
    assert busy.value.reason == "running"
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "in_review" and row(ops, job)["status"] == "running"
    assert supersede_for_cli(ops, rid, from_={"in_review"}, settings=job_settings(),
                             wall=clock.later(LEASE + 1).wall) == 1
    assert [(r["status"], r["error"]) for r in jobs_of(ops, rid)] == [("failed", "superseded_by_cli")]
    assert make_queue(ops, clock.later(LEASE + 100)).take(block=False) is None  # 재시작이 회수할 행이 없다
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"  # CLI가 쥔 그대로


def test_supersede_refuses_while_the_owner_instance_still_beats_other_jobs(ops: SqlOpsRepo, clock: Clock) -> None:
    """25 R2: 노드가 node_limit을 넘겨 하트비트가 멈춘 작업의 임대가 끝났어도, 같은 서버 프로세스(claimed_by)가 다른 작업의
    하트비트를 임대 안에 썼으면 그 프로세스가 살아 있다(걸린 노드가 돌아와 체크포인트를 쓸 수 있다). 넘겨받지 않고 거부한다."""
    stuck_id, other_id = review(ops), review(ops)
    server = make_queue(ops, clock)
    put(server, Job(stuck_id, "start"), Job(other_id, "start"))
    stuck, other = server.take(block=False), server.take(block=False)
    assert stuck is not None and other is not None and stuck.review_id == stuck_id
    for _ in range(40):  # 600초: stuck은 node_limit 뒤로 갱신되지 않고, other는 노드를 넘기며 계속 갱신된다
        clock.advance(15)
        server.assert_held(other)
        server.beat()
    assert row(ops, stuck)["heartbeat_at"] < job_store.iso(clock.wall_now - timedelta(seconds=LEASE))
    with pytest.raises(ServerBusy, match="살아 있") as busy:
        supersede_for_cli(ops, stuck_id, from_={"processing"}, settings=job_settings(), wall=clock.wall)
    assert busy.value.reason == "alive"
    assert row(ops, stuck)["status"] == "running"
    server.done(other)  # 다른 running 작업이 없으면 살아 있다는 증거가 없다: 넘겨받는다(남은 위험, DECISIONS)
    assert supersede_for_cli(ops, stuck_id, from_={"processing"}, settings=job_settings(), wall=clock.wall) == 1


def test_server_busy_reasons_have_distinct_messages() -> None:
    assert "42초 전" in str(ServerBusy("R", 42.0))
    assert "다시 꺼냈" in str(ServerBusy("R", None, reason="retaken"))
    assert "살아 있" in str(ServerBusy("R", 400.0, reason="alive"))


def test_capped_recovery_does_not_fail_a_review_that_a_later_live_job_holds(ops: SqlOpsRepo, clock: Clock) -> None:
    """25 S1: 상한 실패의 정리(processing → failed)는 그 검토 건에 이 행 말고 살아 있는 파이프라인 작업이 없을 때만 한다."""
    rid = review(ops)
    first = make_queue(ops, clock, max_attempts=1)
    put(first, Job(rid, "start"))
    assert first.take(block=False) is not None
    later = make_queue(ops, clock.later(LEASE + 1), max_attempts=1)
    put(later, Job(rid, "retry"))  # 나중에 넣은 살아 있는 작업(그 작업이 processing을 쥔다)
    following = later.take(block=False)  # 회수(상한 → failed)와 retry 꺼내기
    assert following is not None and following.kind == "retry"
    task = ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing" and task["failed_reason"] is None
    assert [(r["kind"], r["status"], r["error"]) for r in jobs_of(ops, rid)] == [
        ("start", "failed", "lease_expired"), ("retry", "running", None)]


def test_ownership_read_error_falls_back_to_the_time_condition(held: tuple[SqlJobQueue, Job], clock: Clock,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """db R1: 펜스의 DB 소유 확인 자체가 실패(연결 끊김·statement_timeout)하면 LeaseLost가 아니라 시간 조건만으로 판정한다.
    그래야 실패 기록 앞 펜스가 DB 오류를 내 _record_failed를 건너뛰지 않는다."""
    from sqlalchemy.exc import OperationalError

    queue, job = held

    def broken(_job: Job) -> bool:
        raise OperationalError("SELECT job_id FROM job", {}, ConnectionError("연결 끊김"))

    monkeypatch.setattr(queue, "_owns", broken)
    queue.assert_held(job)  # 시간 조건 안: 쥔 것으로 본다(예외 없음)
    clock.advance(queue.fence_seconds)
    with pytest.raises(LeaseLost, match="임대 시간"):
        queue.assert_held(job)


def test_pre_check_skips_the_write_lock_when_queued_jobs_all_wait_behind_running_ones(ops: SqlOpsRepo,
                                                                                    clock: Clock) -> None:
    """db 사소 1: queued가 모두 '같은 검토 건이 running'이면 폴링마다 쓰기 잠금을 잡지 않는다."""
    queue = make_queue(ops, clock)
    put(queue, Job("A", "start"), Job("A", "retry"))
    job = queue.take(block=False)
    assert job is not None
    with recorded(ops) as seen:
        assert queue.take(block=False) is None
    assert seen.writes() == []
    queue.done(job)
    following = queue.take(block=False)
    assert following is not None and following.kind == "retry"


# ---------------------------------------------------------------- 조립(G21): 방언으로 고른다


def test_queue_selection_by_backend(ops: SqlOpsRepo) -> None:
    from registry.config import load_settings
    from registry.context import _job_parts, uses_durable_queue
    from tests.conftest import TEST_ENV

    pg_url = "postgresql+psycopg://u:p@127.0.0.1:5432/registry"
    pg = load_settings(environ={**TEST_ENV, "DATABASE_URL": pg_url}, dotenv_path=None)
    sqlite = load_settings(environ=TEST_ENV, dotenv_path=None)
    demo = load_settings(environ={**TEST_ENV, "DATABASE_URL": pg_url, "REGISTRY_BACKEND": "gold"}, dotenv_path=None)
    assert [uses_durable_queue(s) for s in (pg, sqlite, demo)] == [True, False, False]
    assert _job_parts(sqlite, ops) == {}
    parts = _job_parts(pg, ops)  # 운영 DB 객체는 그대로 넘긴다(여기서는 SQLite 파일이지만 조립 모양만 본다)
    queue = parts["make_queue"](7)
    assert isinstance(queue, SqlJobQueue) and queue.max_queue == 7 and queue.durable
    assert isinstance(parts["jobs"], SqlJobAudit)
