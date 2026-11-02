"""영속 작업 큐 on PostgreSQL(CR-009 C9-U3, 마커 postgres): 방언 차이(FOR UPDATE SKIP LOCKED, 부분 인덱스, RETURNING)와
실제 연결 둘의 경합, 회수·펜스가 단위(임시 SQLite)와 같은 결과인지, 서버 재시작(새 큐 인스턴스·새 저장기)을 넘어 작업이 잇는지.
순서는 Event와 DB 상태로 맞춘다(sleep 없음)."""

from __future__ import annotations

import dataclasses
import threading
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from registry import service
from registry.api.runner import ABANDONED, Runner
from registry.config import Settings, load_settings
from registry.context import PgCheckpointLocation, RegistryContext, checkpoint_location, open_graph_at
from registry.jobs import Job, LeaseLost
from registry.service import Graph
from registry.stores.job_store import ServerBusy, SqlJobAudit, supersede_for_cli
from registry.stores.ops_repo import JobRow, SqlOpsRepo
from tests.conftest import TEST_ENV
from tests.fakes import proposal_deps
from tests.job_util import Clock, job_settings, jobs_of, make_queue, put, review
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres

LEASE = 300
FAIL_AFTER = 30.0


def _settings(url: str) -> Settings:
    return load_settings(environ={**TEST_ENV, "DATABASE_URL": url}, dotenv_path=None)


def _location(postgres: PostgresTestDB) -> PgCheckpointLocation:
    location = checkpoint_location(_settings(postgres.url), server=True)
    assert isinstance(location, PgCheckpointLocation)
    return location


# ---------------------------------------------------------------- 꺼내기: 두 인스턴스, SKIP LOCKED, 부분 인덱스


def test_two_instances_take_different_reviews_and_one_per_review(pg_ops: SqlOpsRepo) -> None:
    clock = Clock()
    a, b = make_queue(pg_ops, clock), make_queue(pg_ops, clock)
    put(a, Job("R1", "start"), Job("R1", "retry"), Job("R2", "start"))
    first, second = a.take(block=False), b.take(block=False)
    assert first is not None and second is not None
    assert (first.review_id, second.review_id) == ("R1", "R2")
    assert a.take(block=False) is None and b.take(block=False) is None  # R1의 둘째 작업은 R1이 도는 동안 꺼내지 않는다
    a.done(first)
    third = b.take(block=False)
    assert third is not None and (third.review_id, third.kind) == ("R1", "retry")


def test_skip_locked_skips_a_row_locked_by_another_connection(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    """꺼내기의 FOR UPDATE SKIP LOCKED: 다른 연결이 행 잠금을 쥔 queued는 기다리지 않고 건너뛴다(advisory 잠금은 그 연결에 없다)."""
    queue = make_queue(pg_ops, Clock())
    put(queue, Job("A", "start"), Job("B", "start"))
    with clean_postgres.connect() as conn, conn.begin():
        locked = conn.execute(text("SELECT job_id FROM job WHERE review_id = 'A' FOR UPDATE")).scalar_one()
        job = queue.take(block=False)
        assert job is not None and job.review_id == "B"
        assert conn.execute(text("SELECT status FROM job WHERE job_id = :j"), {"j": locked}).scalar_one() == "queued"
    again = queue.take(block=False)
    assert again is not None and again.review_id == "A"


def test_partial_indexes_on_postgres(clean_postgres: Engine, pg_ops: SqlOpsRepo) -> None:
    with clean_postgres.connect() as conn:
        defs = dict(conn.execute(text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'job'")).all())
    running, action = defs["uq_job_running_review"], defs["uq_job_action"]
    assert running.startswith("CREATE UNIQUE INDEX") and "WHERE" in running and "'running'" in running
    assert action.startswith("CREATE UNIQUE INDEX") and action.endswith("WHERE (action_id IS NOT NULL)")
    assert {"ix_job_queued", "ix_job_review", "pk_job"} <= set(defs)
    base = {"kind": "start", "action_id": None, "proposal_id": None, "decision": {}, "attempts": 1,
            "claimed_by": "x", "claimed_at": "t", "heartbeat_at": "t", "error": None, "created_at": "t",
            "updated_at": "t"}
    with pg_ops.write_session() as s:
        s.add(JobRow(job_id="J1", review_id="R", status="running", **base))
    with pytest.raises(IntegrityError):
        with pg_ops.write_session() as s:
            s.add(JobRow(job_id="J2", review_id="R", status="running", **base))


# ---------------------------------------------------------------- 회수·펜스·넘겨받기(단위와 같은 결과)


def test_recovery_fence_and_cap_match_the_unit_results(pg_ops: SqlOpsRepo) -> None:
    rid = review(pg_ops)
    clock = Clock()
    old = make_queue(pg_ops, clock)
    put(old, Job(rid, "start"))
    job = old.take(block=False)
    assert job is not None and job.attempt == 1
    new = make_queue(pg_ops, clock.later(LEASE + 1))
    again = new.take(block=False)
    assert again is not None and again.job_id == job.job_id and again.attempt == 2
    with pytest.raises(LeaseLost):
        old.assert_held(job)  # 시간·표시는 통과, DB 소유 확인에서 진다
    old.done(job, abandoned=True)  # 펜스에 져서 아무것도 하지 않는다
    assert [(r["status"], r["claimed_by"]) for r in jobs_of(pg_ops)] == [("running", new.claimed_by)]
    newest = make_queue(pg_ops, clock.later(2 * (LEASE + 1)))
    assert newest.take(block=False) is not None  # 3회째
    final = make_queue(pg_ops, clock.later(3 * (LEASE + 1)))
    assert final.take(block=False) is None
    assert [(r["status"], r["error"]) for r in jobs_of(pg_ops)] == [("failed", "lease_expired")]
    task = pg_ops.get_review_task(rid)
    assert task is not None and (task["status"], task["failed_reason"]) == ("failed", "job_attempts_exhausted")
    found = SqlJobAudit(pg_ops, job_settings(), wall=final.wall).findings()
    assert found.exhausted_total == 1 and found.uncleaned == []


def test_supersede_on_postgres(pg_ops: SqlOpsRepo) -> None:
    rid = review(pg_ops)
    clock = Clock()
    server = make_queue(pg_ops, clock)
    put(server, Job(rid, "start"))
    assert server.take(block=False) is not None
    with pytest.raises(ServerBusy):
        supersede_for_cli(pg_ops, rid, from_={"failed", "processing"}, settings=job_settings(), wall=clock.wall)
    assert supersede_for_cli(pg_ops, rid, from_={"failed", "processing"}, settings=job_settings(),
                             wall=clock.later(LEASE + 1).wall) == 1
    assert [(r["status"], r["error"]) for r in jobs_of(pg_ops)] == [("failed", "superseded_by_cli")]


def test_supersede_fails_the_action_of_a_taken_over_resume_on_postgres(pg_ops: SqlOpsRepo) -> None:
    """b3-fd: 넘겨받은 재개 작업의 api_action도 같은 트랜잭션에서 failed(superseded_by_cli)."""
    rid = review(pg_ops)
    clock = Clock()
    server = make_queue(pg_ops, clock)
    decision = {"action": "approve", "reviewer": "kim", "review_round": 1}
    pg_ops.create_action(action_id=f"{rid}-r1", review_id=rid, review_round=1, kind="approve", request=decision)
    put(server, Job(rid, "approve", f"{rid}-r1", decision))
    assert supersede_for_cli(pg_ops, rid, from_={"failed", "processing"}, settings=job_settings(),
                             wall=clock.wall) == 1
    action = pg_ops.get_action(f"{rid}-r1")
    assert action is not None and (action["status"], action["error"]) == ("failed", "superseded_by_cli")
    assert SqlJobAudit(pg_ops, job_settings(), wall=clock.wall).findings().orphans.action_ids == ()


# ---------------------------------------------------------------- 실행기: 재시작을 넘어 잇기(PostgresSaver)


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    path = tmp_path / "spec.md"
    path.write_text("BOLT, HEX M8-30 SUS304", encoding="utf-8")
    return path


@pytest.fixture
def pg_ctx(clean_ctx: RegistryContext, pg_ops: SqlOpsRepo) -> RegistryContext:
    """clean_ctx(되풀이하는 가짜 모델·메모리 제품 저장소)에 PostgreSQL 운영 DB를 붙인다."""
    return dataclasses.replace(clean_ctx, ops=pg_ops)


def _runner(ctx: RegistryContext, location: PgCheckpointLocation, queue: Any, *, sync: bool,
            on_stage: Any = None, workers: int = 1) -> Runner:
    def opener() -> AbstractContextManager[Graph]:
        return open_graph_at(location)  # 실행기마다 새 저장기·풀(재시작)

    return Runner(ctx, opener, max_queue=20, sync=sync, workers=workers, on_stage=on_stage,
                  proposals=proposal_deps(ctx.ops), queue=queue)


def _submit_start(ctx: RegistryContext, runner: Runner, spec: Path) -> str:
    review_id, _ = service.register_document(ctx, spec, status="uploaded")
    with runner.slot() as submit:
        service.claim_review(ctx, review_id, from_={"uploaded"})
        submit(Job(review_id, "start"))
    return review_id


def test_restart_recovers_a_dead_servers_job_end_to_end(postgres: PostgresTestDB, pg_ctx: RegistryContext,
                                                        pg_ops: SqlOpsRepo, spec: Path) -> None:
    """서버가 문서 처리 중(extract 앞) 죽음 → 다시 켠 서버(새 인스턴스·새 저장기)가 임대가 끝난 뒤 회수해 in_review까지 잇는다."""
    location, clock = _location(postgres), Clock()
    old_queue = make_queue(pg_ops, clock)

    def die(_rid: str, stage: str) -> None:
        if stage == "extract":
            raise LeaseLost("서버 강제 종료")

    old = _runner(pg_ctx, location, old_queue, sync=True, on_stage=die)
    review_id = _submit_start(pg_ctx, old, spec)
    job = old_queue.take(block=False)
    assert job is not None
    with open_graph_at(location) as graph:
        assert old.execute(graph, job) == ABANDONED  # done을 부르지 않는다(죽음)
    old.close()
    assert pg_ops.get_review_task(review_id)["status"] == "processing"  # type: ignore[index]
    early = _runner(pg_ctx, location, make_queue(pg_ops, clock.later(LEASE - 1)), sync=True)
    assert early.run_pending() == 0  # 임대가 아직 살아 있다
    new = _runner(pg_ctx, location, make_queue(pg_ops, clock.later(LEASE + 1)), sync=True)
    assert new.run_pending() == 1
    new.close()
    task = pg_ops.get_review_task(review_id)
    assert task is not None and task["status"] == "in_review" and pg_ops.current_payload(review_id) is not None
    assert [(r["status"], r["attempts"]) for r in jobs_of(pg_ops, review_id)] == [("done", 2)]


class Gate:
    """on_stage: 정한 (검토 건, 단계)에 닿으면 reached를 켜고 release까지 붙잡는다."""

    def __init__(self, keys: list[tuple[str, str]]) -> None:
        self.reached = {key: threading.Event() for key in keys}
        self.release = threading.Event()

    def __call__(self, review_id: str, stage: str) -> None:
        if (event := self.reached.get((review_id, stage))) is not None:
            event.set()
            self.release.wait(FAIL_AFTER)


def test_thread_runner_closed_mid_processing_hands_queued_jobs_to_the_next_start(
        postgres: PostgresTestDB, pg_ctx: RegistryContext, pg_ops: SqlOpsRepo, spec: Path) -> None:
    """작업 스레드 2로 spec 셋: 둘이 도는 중에 실행기를 닫으면 도는 둘은 끝나고 셋째(queued)는 남는다 → 새 실행기가 끝까지 간다."""
    location = _location(postgres)
    ids: list[str] = []
    gate = Gate([])
    old_queue = make_queue(pg_ops, Clock(), max_queue=20)
    old = _runner(pg_ctx, location, old_queue, sync=False, on_stage=gate, workers=2)
    for _ in range(3):
        review_id, _ = service.register_document(pg_ctx, spec, status="uploaded")
        ids.append(review_id)
    gate.reached = {(ids[0], "extract"): threading.Event(), (ids[1], "extract"): threading.Event()}
    old.start()
    try:
        for review_id in ids:
            with old.slot() as submit:
                service.claim_review(pg_ctx, review_id, from_={"uploaded"})
                submit(Job(review_id, "start"))
        assert all(event.wait(FAIL_AFTER) for event in gate.reached.values())
        old_queue.close()  # 새 꺼내기를 막은 뒤 놓는다(셋째는 다음 시작으로)
    finally:
        gate.release.set()
        old.close()
    statuses = {r["review_id"]: r["status"] for r in jobs_of(pg_ops)}
    assert [statuses[i] for i in ids] == ["done", "done", "queued"]
    finished = threading.Event()
    new = _runner(pg_ctx, location, make_queue(pg_ops, Clock(), max_queue=20), sync=False,
                  on_stage=lambda rid, stage: finished.set() if (rid, stage) == (ids[2], "review") else None)
    new.start()
    try:
        assert finished.wait(FAIL_AFTER)
    finally:
        new.close()  # 도는 작업은 끝까지 마친다
    assert [pg_ops.get_review_task(i)["status"] for i in ids] == ["in_review"] * 3  # type: ignore[index]
    assert [r["status"] for r in jobs_of(pg_ops)] == ["done"] * 3


def test_check12_and_check13_on_postgres(pg_ops: SqlOpsRepo) -> None:
    clock = Clock()
    live, idle = review(pg_ops), review(pg_ops)
    queue = make_queue(pg_ops, clock)
    put(queue, Job(live, "start"))
    assert queue.take(block=False) is not None
    audit = SqlJobAudit(pg_ops, job_settings(), wall=clock.later(LEASE + 1).wall)
    assert {r["review_id"] for r in service.audit_processing(pg_ops, audit)} == {idle}
    found = audit.findings()
    assert [r["review_id"] for r in found.expired_running] == [live] and found.count == 1


# ---------------------------------------------------------------- B3-FIX-B(CR-009 마무리 검토): PostgreSQL에서 같은 결과


def _approve(ctx: RegistryContext, runner: Runner, review_id: str) -> str:
    action_id = f"{review_id}-r1"
    decision = {"action": "approve", "reviewer": "kim", "review_round": 1}
    assert isinstance(ctx.ops, SqlOpsRepo)
    with runner.slot() as submit:
        ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve",
                              request=decision, claim={"in_review"})
        submit(Job(review_id, "approve", action_id, decision))
    return action_id


def test_recovered_start_settles_and_a_web_approve_keeps_its_processing(postgres: PostgresTestDB,
                                                                       pg_ctx: RegistryContext, pg_ops: SqlOpsRepo,
                                                                       spec: Path) -> None:
    """db D1 on PostgreSQL(PostgresSaver·실제 연결): 첫 시도가 검토 대기까지 기록하고 done 전에 죽음 → 재시작한 서버에서 회수보다
    먼저 승인 → 회수된 start는 진입하지 않고(settled), 승인 작업이 그 processing을 이어 registered까지 간다."""
    from registry.api.runner import SETTLED

    location, clock = _location(postgres), Clock()
    old_queue = make_queue(pg_ops, clock)
    old = _runner(pg_ctx, location, old_queue, sync=True)
    review_id = _submit_start(pg_ctx, old, spec)
    job = old_queue.take(block=False)
    assert job is not None
    with open_graph_at(location) as graph:
        assert old.execute(graph, job) == "in_review"  # done을 부르지 않는다(죽음)
    old.close()
    new_queue = make_queue(pg_ops, clock.later(LEASE + 1))
    new = _runner(pg_ctx, location, new_queue, sync=True)
    action_id = _approve(pg_ctx, new, review_id)
    first = new_queue.take(block=False)
    assert first is not None and (first.kind, first.attempt) == ("start", 2)
    with open_graph_at(location) as graph:
        assert new.execute(graph, first) == SETTLED
    new_queue.done(first)
    assert pg_ops.get_review_task(review_id)["status"] == "processing"  # type: ignore[index]
    assert new.run_pending() == 1
    new.close()
    task, action = pg_ops.get_review_task(review_id), pg_ops.get_action(action_id)
    assert task is not None and task["status"] == "registered"
    assert action is not None and action["status"] == "done"
    assert [(r["kind"], r["status"]) for r in jobs_of(pg_ops, review_id)] == [("start", "done"), ("approve", "done")]


def test_recovered_entry_yields_to_a_later_live_job_on_postgres(pg_ops: SqlOpsRepo) -> None:
    rid = review(pg_ops, "in_review")
    clock = Clock()
    old = make_queue(pg_ops, clock)
    put(old, Job(rid, "start"))
    assert old.take(block=False) is not None
    new = make_queue(pg_ops, clock.later(LEASE + 1))
    put(new, Job(rid, "approve", action_id="a1"))
    assert pg_ops.transition_review_task(rid, from_={"in_review"}, to="processing")
    again = new.take(block=False)
    assert again is not None and again.attempt == 2
    assert new.enter_recovered(again, frozenset({"in_review", "processing"})) is False
    new.done(again)
    alone = review(pg_ops, "in_review")
    put(old, Job(alone, "start"))
    assert old.take(block=False) is not None
    later = make_queue(pg_ops, clock.later(2 * (LEASE + 1)))
    recovered = later.take(block=False)
    assert recovered is not None and recovered.review_id == alone
    assert later.enter_recovered(recovered, frozenset({"in_review", "processing"})) is True
    assert pg_ops.get_review_task(alone)["status"] == "processing"  # type: ignore[index]


def test_cli_entry_refuses_then_takes_over_a_leftover_row_on_postgres(pg_ops: SqlOpsRepo,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D1 on PostgreSQL: done 쓰기에 실패하고 죽은 서버의 running 행. CLI resume 진입(in_review → processing)은 임대 안이면
    ServerBusy, 끝났으면 넘겨받고 claim. 다시 켠 서버는 회수할 것이 없다."""
    from registry.stores.job_store import SqlJobQueue

    rid = review(pg_ops)
    clock = Clock()
    server = make_queue(pg_ops, clock)
    put(server, Job(rid, "start"))
    job = server.take(block=False)
    assert job is not None
    assert pg_ops.transition_review_task(rid, from_={"processing"}, to="in_review")

    def broken(_self: Any, _job: Job) -> None:
        raise OSError("done 쓰기 실패")

    monkeypatch.setattr(SqlJobQueue, "_finish", broken)
    server.done(job)
    monkeypatch.undo()
    with pytest.raises(ServerBusy):
        supersede_for_cli(pg_ops, rid, from_={"in_review"}, settings=job_settings(), wall=clock.later(10).wall)
    assert supersede_for_cli(pg_ops, rid, from_={"in_review"}, settings=job_settings(),
                             wall=clock.later(LEASE + 1).wall) == 1
    assert make_queue(pg_ops, clock.later(LEASE + 100)).take(block=False) is None
    assert pg_ops.get_review_task(rid)["status"] == "processing"  # type: ignore[index]


def test_done_retry_and_conditional_cleanup_on_postgres(pg_ops: SqlOpsRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D1 ② + 25 S1 on PostgreSQL: done 쓰기 실패는 다음 하트비트가 다시 쓰고, 상한 실패의 정리는 나중에 넣은 살아 있는
    작업이 있으면 검토 건을 failed로 바꾸지 않는다(회수와 같은 트랜잭션)."""
    from registry.stores.job_store import SqlJobQueue

    clock = Clock()
    first_id = review(pg_ops)
    queue = make_queue(pg_ops, clock)
    put(queue, Job(first_id, "start"))
    job = queue.take(block=False)
    assert job is not None

    def broken(_self: Any, _job: Job) -> None:
        raise OSError("done 쓰기 실패")

    monkeypatch.setattr(SqlJobQueue, "_finish", broken)
    queue.done(job)
    monkeypatch.undo()
    assert queue.held == {job.job_id}
    clock.advance(15)
    queue.beat()
    assert queue.held == frozenset() and [r["status"] for r in jobs_of(pg_ops, first_id)] == ["done"]

    rid = review(pg_ops)
    capped = make_queue(pg_ops, clock, max_attempts=1)
    put(capped, Job(rid, "start"))
    assert capped.take(block=False) is not None
    later = make_queue(pg_ops, clock.later(LEASE + 1), max_attempts=1)
    put(later, Job(rid, "retry"))
    following = later.take(block=False)
    assert following is not None and following.kind == "retry"
    task = pg_ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"
    assert [(r["kind"], r["status"]) for r in jobs_of(pg_ops, rid)] == [("start", "failed"), ("retry", "running")]


def test_failing_cleanup_rolls_back_only_itself_on_postgres(pg_ops: SqlOpsRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    """db 검토(b3-fc) on PostgreSQL: 정리 문장의 DB 오류는 트랜잭션을 중단 상태로 만든다. 저장점 롤백이 그 상태를 풀어 회수와
    꺼내기가 같은 트랜잭션에서 커밋된다(큐가 멈추지 않는다). 정리가 빠진 상한 실패는 검사 13이 보고한다."""
    from registry.stores import job_store

    clock = Clock()
    rid, other = review(pg_ops), review(pg_ops)
    first = make_queue(pg_ops, clock, max_attempts=1)
    put(first, Job(rid, "start"), Job(other, "start"))
    taken = first.take(block=False)
    assert taken is not None and taken.review_id == rid
    calls: list[str] = []

    def broken(s: Any, review_id: str, *_a: Any, **_k: Any) -> bool:
        calls.append(review_id)
        s.execute(text("SELECT 1 / 0"))  # 실제 DB 오류(division_by_zero): 저장점이 없으면 이후 문장이 모두 실패한다
        return True

    monkeypatch.setattr(job_store, "_transition", broken)
    later = make_queue(pg_ops, clock.later(LEASE + 1), max_attempts=1)
    following = later.take(block=False)
    assert following is not None and following.review_id == other
    assert later.take(block=False) is None and calls == [rid]
    monkeypatch.undo()
    assert [(r["status"], r["error"]) for r in jobs_of(pg_ops, rid)] == [("failed", "lease_expired")]
    task = pg_ops.get_review_task(rid)
    assert task is not None and task["status"] == "processing"
    found = SqlJobAudit(pg_ops, job_settings(), wall=later.wall).findings()
    assert [r["review_id"] for r in found.uncleaned] == [rid] and found.expired_running == []
