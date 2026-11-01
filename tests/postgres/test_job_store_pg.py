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
