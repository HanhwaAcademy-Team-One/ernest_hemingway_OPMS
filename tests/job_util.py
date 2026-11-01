"""영속 작업 큐 테스트 도구(CR-009 C9-U3). 단위(임시 SQLite 파일)와 tests/postgres가 함께 쓴다.

시계는 주입한다(Clock: 벽시계·단조 시계를 테스트가 옮긴다). 실제 시간을 기다리지 않는다(sleep 없음).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import event

from registry.config import JobSettings, Settings, load_settings, node_budget_seconds
from registry.ids import new_ulid
from registry.jobs import Job
from registry.stores.job_store import SqlJobQueue
from registry.stores.ops_repo import SqlOpsRepo, TaskStatus
from tests.conftest import TEST_ENV

START = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)


def settings() -> Settings:
    return load_settings(environ=TEST_ENV, dotenv_path=None)


def job_settings(**changes: Any) -> JobSettings:
    """배포 settings.yaml의 job 절(lease 300, safety 60, heartbeat 15, poll 15, max_attempts 3). 바꿀 값만 준다."""
    return settings().job.model_copy(update=changes)


NODE_BUDGET = node_budget_seconds(settings())


@dataclass
class Clock:
    """주입 시계 둘. advance는 둘 다, wall_only·mono_only는 한쪽만 옮긴다(절전·NTP 흉내)."""

    wall_now: datetime = START
    mono_now: float = 1000.0

    def wall(self) -> datetime:
        return self.wall_now

    def mono(self) -> float:
        return self.mono_now

    def advance(self, seconds: float) -> None:
        self.wall_now += timedelta(seconds=seconds)
        self.mono_now += seconds

    def wall_only(self, seconds: float) -> None:
        self.wall_now += timedelta(seconds=seconds)

    def mono_only(self, seconds: float) -> None:
        self.mono_now += seconds

    def later(self, seconds: float) -> Clock:
        """같은 단조 기준, 벽시계가 seconds 뒤인 다른 시계(다른 프로세스·재시작한 서버)."""
        return Clock(self.wall_now + timedelta(seconds=seconds), self.mono_now)


def make_queue(ops: SqlOpsRepo, clock: Clock, *, max_queue: int = 10, **changes: Any) -> SqlJobQueue:
    return SqlJobQueue(ops, max_queue=max_queue, settings=job_settings(**changes), node_budget_seconds=NODE_BUDGET,
                       wall=clock.wall, monotonic=clock.mono)


def put(queue: Any, *jobs: Job) -> None:
    for job in jobs:
        with queue.slot() as submit:
            submit(job)


def review(ops: SqlOpsRepo, status: TaskStatus = "processing") -> str:
    """운영 DB에 검토 건 하나(문서 포함)."""
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="x.md", path="x.md",
                       sha256="0" * 64, size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id, status=status)
    return review_id


@dataclass
class Statements:
    """엔진에 나간 SQL 문장(before_cursor_execute). 대문자로 줄인 앞부분만 본다."""

    seen: list[str] = field(default_factory=list)

    def about_job(self) -> list[str]:
        return [s for s in self.seen if " JOB" in s or "JOB " in s]

    def writes(self) -> list[str]:
        return [s for s in self.seen if s.startswith(("BEGIN IMMEDIATE", "UPDATE", "INSERT", "DELETE"))
                or "PG_ADVISORY_XACT_LOCK" in s]


@contextmanager
def recorded(ops: SqlOpsRepo) -> Iterator[Statements]:
    found = Statements()

    def listen(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        found.seen.append(" ".join(statement.split()).upper())

    engine = ops.engine  # 바탕 엔진(읽기·쓰기 엔진은 그 실행 옵션 사본이라 바탕 엔진의 이벤트를 함께 받는다)
    event.listen(engine, "before_cursor_execute", listen)
    try:
        yield found
    finally:
        event.remove(engine, "before_cursor_execute", listen)


def jobs_of(ops: SqlOpsRepo, review_id: str | None = None) -> list[dict[str, Any]]:
    from registry.stores.job_store import list_jobs

    return [dict(r) for r in list_jobs(ops, review_id)]


def drain(queue: Any, on_take: Callable[[Job], None] | None = None) -> list[Job]:
    """take(block=False)를 None까지 부르고, 꺼낸 것을 넣은 순서로 done한다. 검토 건별 직렬을 보려면 쓰지 않는다."""
    taken: list[Job] = []
    while (job := queue.take(block=False)) is not None:
        if on_take is not None:
            on_take(job)
        taken.append(job)
    for job in taken:
        queue.done(job)
    return taken
