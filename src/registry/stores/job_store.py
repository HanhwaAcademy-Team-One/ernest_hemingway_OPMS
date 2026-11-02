"""영속 작업 큐(CR-009 G20~G28, M3): 운영 DB job 표의 SqlJobQueue, 읽기 전용 감사 SqlJobAudit, CLI 넘겨받기 supersede_for_cli.

SQL은 방언 공통이다(SQLAlchemy Core, 문자열 조립 없음). 그래서 단위 테스트가 임시 SQLite 파일로 임대·회수·펜싱을 Docker 없이 보고,
PostgreSQL에서만 의미가 있는 FOR UPDATE SKIP LOCKED 경합은 tests/postgres가 본다. 운영 조립은 PostgreSQL일 때만 이것을 고른다(G21).

넣기(G22): 넣는 쪽이 '처리 중' 진입(트랜잭션 1)을 커밋한 뒤 slot 안의 submit이 작업 행을 쓴다(트랜잭션 2).
꺼내기(G23): 읽기 세션의 사전 검사(queued 있음 또는 다른 인스턴스의 만료 running 있음)가 참일 때만 쓰기 세션(G7 잠금)을 열고,
그 안에서 ① 회수(G25) ② 꺼내기(돌고 있지 않은 검토 건의 가장 먼저 넣은 queued, FOR UPDATE SKIP LOCKED)를 한다.
결과 정리(회수·포기가 상한에서 failed로 만든 작업의 검토 건·api_action·제안)는 **같은 쓰기 세션**의 문장으로 한다(B3-FIX-B:
G25 ③의 '커밋 뒤 정리'는 그 틈에 CLI가 잡은 processing을 덮을 수 있었다. 세션 도우미만 쓰므로 중첩 쓰기는 없다).
정리는 그 세션의 저장점 안이다. 정리가 실패하면 정리만 롤백하고(로그) 회수·포기·꺼내기는 커밋한다. 빠진 정리는 검사 13이 보고한다.
검토 건의 processing → failed는 그 검토 건에 이 행 말고 살아 있는 파이프라인 작업 행이 없을 때만이다(25 S1).
임대(G24): 이 인스턴스가 쥔 작업마다 하트비트 스레드가 heartbeat_at을 갱신하고, assert_held가 시간 조건과 DB 소유를 함께 본다.
인스턴스 표지 claimed_by는 프로세스 시작(이 객체 생성)마다 새 ULID를 넣어, 같은 호스트에서 다시 켠 서버도 다른 인스턴스다.
회수는 다른 인스턴스의 행만 한다(G25 ①). 자기 작업은 하트비트가 '잃음'으로 표시하고 작업자가 다음 펜스에서 포기한다.
done()의 쓰기가 DB 오류로 실패하면 그 행을 '끝내는 중'으로 쥔 채 두고 하트비트 회차마다 다시 쓴다(B3-FIX-B, 25 D1 ②).
시계: 임대·넘겨받기의 신선/만료 판정은 각 프로세스의 벽시계와 DB의 heartbeat_at(쓴 쪽 벽시계)을 비교한다. 서버와 CLI가 같은
호스트(시계 하나)라는 전제이고, 다중 호스트는 DB 시계로 바꾼다(DECISIONS F6, db R6 (a)).

'살아 있는 작업 행'의 판정은 is_live(row)와 SQL 조건 LIVE_STATUSES 하나다(G27 ①). 검사 12·시작 정리·orphans가 모두 이것을 쓴다.
행은 지우지 않는다(G28).
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypedDict

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from registry import job_recovery
from registry.ids import new_ulid
from registry.jobs import PIPELINE_KINDS, Job, JobKind, LeaseLost, QueueClosed, QueueFull
from registry.proposals.records import ERROR_MESSAGES, IN_FLIGHT_STATUSES
from registry.stores.ops_repo import (
    ApiActionRow, JobRow, OntologyProposalRow, ReviewTaskRow, SqlOpsRepo, TaskStatus, _claim, _now, _transition,
)

if TYPE_CHECKING:
    from registry.config import JobSettings

log = logging.getLogger(__name__)

JobStatus = Literal["queued", "running", "done", "failed"]
LIVE_STATUSES: tuple[JobStatus, ...] = ("queued", "running")  # '살아 있는 작업 행'(G27 ①). is_live와 SQL 조건이 이 상수 하나를 쓴다
LEASE_EXPIRED = "lease_expired"  # 회수가 상한에서 failed로 만든 작업(G25 ②)
LEASE_ABANDONED = "lease_abandoned"  # 포기가 상한에서 failed로 만든 작업(G24 ⑥)
SUPERSEDED_BY_CLI = "superseded_by_cli"  # CLI resume·retry가 넘겨받은 작업(G27 ③, B3-FIX-B)
EXHAUSTED_ERRORS: tuple[str, ...] = (LEASE_EXPIRED, LEASE_ABANDONED)
ATTEMPTS_EXHAUSTED = "job_attempts_exhausted"  # 회수 상한으로 실패한 검토 건의 failed_reason(G25 ③)
ACTION_IN_FLIGHT: tuple[str, ...] = ("queued", "running")  # 진행 중인 api_action(시작 정리·검사 13)
HOST_CHARS = 63  # claimed_by의 호스트 부분 상한(String(120)을 넘지 않게, db 사소 1)
MAX_CLAIM_TRIES = 3  # 꺼내기 UPDATE가 고유 인덱스에 막혔을 때 다시 시도하는 횟수(G23 방어선)


class JobRecord(TypedDict):
    job_id: str
    kind: str
    review_id: str
    action_id: str | None
    proposal_id: str | None
    decision: dict[str, Any]
    status: str
    attempts: int
    claimed_by: str | None
    claimed_at: str | None
    heartbeat_at: str | None
    error: str | None
    created_at: str
    updated_at: str


def is_live(row: Mapping[str, Any]) -> bool:
    """살아 있는 작업 행(G27 ①): queued, 또는 running(임대 만료와 무관. 만료 running은 곧 회수돼 이어진다)."""
    return row["status"] in LIVE_STATUSES


def _live() -> ColumnElement[bool]:
    """is_live의 SQL판(같은 상수)."""
    return JobRow.status.in_(LIVE_STATUSES)


def _ready(row: Any = JobRow) -> ColumnElement[bool]:
    """꺼낼 수 있는 queued(G23 ②): 같은 검토 건에 running이 없다. 꺼내기(_claim)와 사전 검사(_worth_locking)가 같이 쓴다."""
    running = aliased(JobRow)
    busy = exists().where(running.review_id == row.review_id, running.status == "running")
    return and_(row.status == "queued", ~busy)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    """job 표의 시각 문자열: UTC ISO 마이크로초(고정 폭이라 문자열 비교 = 시각 비교). 다른 표의 초 단위 _now()와 섞지 않는다."""
    if moment.tzinfo is None:
        raise ValueError("job 표의 시각은 시간대가 있는 값만 받는다(UTC)")
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def instance_id(host: str | None = None, pid: int | None = None) -> str:
    """인스턴스 표지 '{호스트 앞 63자}:{pid}:{새 ULID}'(G24 ①). 부를 때마다 새 ULID라 같은 호스트·pid여도 다른 인스턴스다."""
    name = (socket.gethostname() if host is None else host)[:HOST_CHARS]
    return f"{name}:{os.getpid() if pid is None else pid}:{new_ulid()}"


def _record(row: Mapping[str, Any]) -> JobRecord:
    return JobRecord(**{name: row[name] for name in JobRecord.__annotations__})  # type: ignore[typeddict-item]


_COLUMNS = tuple(JobRow.__table__.c)


def _held_by(job_id: str, claimed_by: str, attempts: int) -> ColumnElement[bool]:
    """펜스 조건(G24): 그 작업 행이 아직 이 인스턴스·이 꺼냄 회차의 running이다."""
    return and_(JobRow.job_id == job_id, JobRow.claimed_by == claimed_by, JobRow.attempts == attempts,
                JobRow.status == "running")


# ---------------------------------------------------------------- 결과 정리(G25 ③, 커밋 뒤)


def _fail_action(s: Session, action_id: str, reason: str) -> bool:
    stmt = (update(ApiActionRow)
            .where(ApiActionRow.action_id == action_id, ApiActionRow.status.in_(ACTION_IN_FLIGHT))
            .values(status="failed", error=reason, updated_at=_now()))
    return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult


def _fail_proposal(s: Session, proposal_id: str) -> bool:
    """제안 queued·running → failed(server_restarted). fail_stale과 같은 결과를 한 행에만(전이 표의 queued·running → failed)."""
    stmt = (update(OntologyProposalRow)
            .where(OntologyProposalRow.proposal_id == proposal_id,
                   OntologyProposalRow.status.in_(sorted(IN_FLIGHT_STATUSES)))
            .values(status="failed", error_code="server_restarted", error=ERROR_MESSAGES["server_restarted"],
                    updated_at=_now()))
    return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult


def _others_live(s: Session, review_id: str, job_id: str) -> bool:
    """그 검토 건에 이 행 말고 살아 있는 파이프라인 작업 행이 있는가(그 행이 processing을 쥔다, 25 S1)."""
    other = and_(JobRow.review_id == review_id, JobRow.job_id != job_id, _live(), JobRow.kind.in_(sorted(PIPELINE_KINDS)))
    return bool(s.scalar(select(exists().where(other))))


def _clean_up(s: Session, record: Mapping[str, Any]) -> None:
    """상한에서 failed가 된 작업 하나의 결과 정리(G25 ③). 그 작업 행을 failed로 바꾼 **같은 쓰기 세션**에서 부른다(B3-FIX-B).
    파이프라인: 검토 건 processing → failed(job_attempts_exhausted)는 그 검토 건에 다른 살아 있는 파이프라인 작업 행이 없을 때만
    (있으면 그 작업이 processing을 쥔다), 재개면 자기 api_action failed. propose: 제안 failed(server_restarted). 모두 조건부·멱등이다.
    회수·포기는 _clean_up_isolated로 부른다(정리 예외는 저장점까지만 롤백한다)."""
    if record["kind"] == "propose":
        if record["proposal_id"]:
            _fail_proposal(s, record["proposal_id"])
        return
    if _others_live(s, record["review_id"], record["job_id"]):
        log.warning("상한 실패 작업의 검토 건을 failed로 바꾸지 않음(다른 살아 있는 작업이 쥠): %s %s",
                    record["review_id"], record["job_id"])
    else:
        _transition(s, record["review_id"], {"processing"}, "failed", {"failed_reason": ATTEMPTS_EXHAUSTED})
    if record["action_id"]:
        _fail_action(s, record["action_id"], ATTEMPTS_EXHAUSTED)


def _clean_up_isolated(s: Session, record: Mapping[str, Any]) -> None:
    """_clean_up을 저장점 안에서(db 검토, B3-FIX-B 뒤). 정리 문장이 실패하면 그 정리만 저장점으로 롤백하고 로그를 남긴다.
    회수·포기(작업 행 failed)와 같은 세션의 꺼내기는 그대로 커밋된다. 세션째 롤백하면 정리가 매번 실패할 때 다음 폴링이 같은 행을
    먼저 회수하다 또 실패해 큐 전체가 멈춘다. 정리가 빠진 상한 실패는 검사 13(uncleaned)이 보고한다(G25 ③).
    PostgreSQL은 실패한 문장이 트랜잭션을 중단 상태로 만들지만 저장점 롤백이 그 상태를 푼다."""
    try:
        with s.begin_nested():
            _clean_up(s, record)
    except Exception:
        log.warning("상한 실패 작업의 결과 정리 실패(정리만 롤백, 검사 13이 보고): %s %s %s", record["kind"],
                    record["review_id"], record["job_id"], exc_info=True)


def clean_up_failed(ops: SqlOpsRepo, record: Mapping[str, Any]) -> None:
    """_clean_up을 쓰기 세션 하나로(Protocol 밖 도구). 회수·포기는 이것이 아니라 자기 세션에서 _clean_up_isolated를 부른다."""
    with ops.write_session() as s:
        _clean_up(s, record)


# ---------------------------------------------------------------- 대기열


@dataclass
class _Held:
    """이 인스턴스가 쥔 작업 하나의 임대 상태(SqlJobQueue._cond가 지킨다)."""

    attempt: int
    beat_mono: float  # 마지막으로 성공한 하트비트(또는 꺼냄)의 단조 시각
    beat_wall: datetime  # 같은 때의 벽시계
    node_mono: float  # 작업자가 마지막으로 알린 노드 시작(펜스)의 단조 시각
    lost: bool = False  # 하트비트가 펜스에 졌다(다른 쪽이 가져감)
    finishing: bool = False  # done()의 쓰기가 실패해 하트비트 회차마다 다시 쓴다(B3-FIX-B). 하트비트 갱신은 하지 않는다
    abandoned: bool = False  # finishing일 때: 포기(done(abandoned=True))를 다시 쓴다
    ending: Job | None = None  # finishing일 때: 다시 쓸 작업


class SqlJobQueue:
    """운영 DB job 표의 대기열(CR-009 G20~G26). JobQueue Protocol 구현.
    지역 상태(자리 수, 닫힘, 쥔 작업의 임대)는 threading.Condition 하나가 지킨다(I5). DB 입출력은 그 잠금 밖에서 한다.
    하트비트 스레드(registry-job-heartbeat)는 처음 block=True take(작업 스레드 모드)에서 띄운다. 동기 모드(block=False)는
    부르는 쪽이 beat()를 부른다. 시계는 둘을 주입한다: wall은 DB에 쓰는 시각·회수 비교, monotonic은 자기 펜싱 경과(G24 ③)."""

    durable = True

    def __init__(self, ops: SqlOpsRepo, *, max_queue: int, settings: JobSettings, node_budget_seconds: float,
                 wall: Callable[[], datetime] = _utc_now, monotonic: Callable[[], float] = time.monotonic) -> None:
        self.ops = ops
        self.max_queue = max_queue
        self.settings = settings
        self.node_budget_seconds = node_budget_seconds
        self.wall = wall
        self.monotonic = monotonic
        self.claimed_by = instance_id()  # 프로세스 시작마다 새 값(G24 ①)
        self.heartbeat_failures = 0  # 예외로 끝난 하트비트 갱신 수(로그·테스트용)
        self.take_failures = 0  # 예외로 끝난 꺼내기 수(작업 스레드 모드, 로그·테스트용)
        self._cond = threading.Condition()
        self._reserved = 0
        self._closed = False
        self._generation = 0  # 넣기·끝내기·닫기마다 는다. 기다리기 직전에 바뀌었으면 기다리지 않는다(깨우기 유실 방지)
        self._held: dict[str, _Held] = {}
        self._last_created: datetime | None = None
        self._heartbeat: threading.Thread | None = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ 시간 규칙

    @property
    def fence_seconds(self) -> float:
        """자기 펜싱 한계(G24 ③ⓑ): 마지막 하트비트 성공 뒤 이만큼 지나면 다음 노드를 시작하지 않는다."""
        return self.settings.lease_seconds - self.node_budget_seconds - self.settings.safety_seconds

    @property
    def node_limit_seconds(self) -> float:
        """노드 하나가 이보다 오래 걸리면 하트비트가 그 작업을 갱신하지 않는다(G24 ②, db v2 사소 2)."""
        return self.node_budget_seconds + self.settings.safety_seconds

    def _cutoff(self, now: datetime) -> str:
        return iso(now - timedelta(seconds=self.settings.lease_seconds))

    def _created_at(self) -> datetime:
        """넣은 순서(P3)를 지키는 created_at: 벽시계가 같거나 뒤로 가면(Windows 시계 해상도, NTP) 마이크로초 하나씩 민다."""
        now = self.wall()
        with self._cond:
            if self._last_created is not None and now <= self._last_created:
                now = self._last_created + timedelta(microseconds=1)
            self._last_created = now
        return now

    # ------------------------------------------------------------ 넣기

    @property
    def pending(self) -> int:
        queued = self._queued_count()
        with self._cond:
            return queued + self._reserved

    def _queued_count(self) -> int:
        with self.ops.read_session() as s:
            return int(s.scalar(select(func.count()).select_from(JobRow).where(JobRow.status == "queued")) or 0)

    @contextmanager
    def slot(self) -> Iterator[Callable[[Job], None]]:
        with self._cond:
            if self._closed:
                raise QueueClosed("실행기가 닫혔다")
        queued = self._queued_count()
        with self._cond:
            if self._closed:
                raise QueueClosed("실행기가 닫혔다")
            if queued + self._reserved >= self.max_queue:
                raise QueueFull(f"대기열이 가득 찼다({self.max_queue}건)")
            self._reserved += 1
        submitted = False

        def submit(job: Job) -> None:
            nonlocal submitted
            if submitted:
                raise RuntimeError("자리 하나에 작업 하나")
            self._insert(job)  # 실패하면 넣지 않은 것이다(넣는 쪽이 진입을 되돌린다, G22)
            with self._cond:
                self._reserved -= 1
                submitted = True
                self._generation += 1
                self._cond.notify_all()

        try:
            yield submit
        finally:
            if not submitted:
                with self._cond:
                    self._reserved -= 1
                    self._cond.notify_all()

    def _insert(self, job: Job) -> None:
        moment = iso(self._created_at())
        row = JobRow(job_id=new_ulid(), kind=job.kind, review_id=job.review_id, action_id=job.action_id,
                     proposal_id=job.proposal_id, decision=dict(job.decision), status="queued", attempts=0,
                     claimed_by=None, claimed_at=None, heartbeat_at=None, error=None, created_at=moment,
                     updated_at=moment)
        with self.ops.write_session() as s:
            s.add(row)

    # ------------------------------------------------------------ 꺼내기

    def take(self, *, block: bool) -> Job | None:
        if block:
            self._ensure_heartbeat()
        while True:
            with self._cond:
                if self._closed:
                    return None  # 남은 queued는 다음 시작으로 넘긴다(G26)
                generation = self._generation
            try:
                job = self._take_once()
            except Exception:
                if not block:
                    raise  # 동기 모드: 부르는 쪽(테스트)이 본다
                self.take_failures += 1  # 작업 스레드를 죽이지 않는다. 롤백됐으니 다음 폴링이 다시 한다
                log.warning("작업 꺼내기 실패(다음 폴링에 다시): %s", self.claimed_by, exc_info=True)
                job = None
            if job is not None or not block:
                return job
            with self._cond:
                if self._closed:
                    return None
                if generation == self._generation:
                    self._cond.wait(timeout=self.settings.poll_seconds)

    def _worth_locking(self, cutoff: str) -> bool:
        """사전 검사(G23, 25 D4): 꺼낼 수 있는 queued(같은 검토 건이 running이 아닌 것, _claim과 같은 조건)가 있거나 다른 인스턴스의
        만료 running이 있을 때만 쓰기 잠금을 잡는다(db 사소 1: 같은 검토 건 뒤에서 기다리는 queued만 있으면 잡지 않는다)."""
        expired = and_(JobRow.status == "running", JobRow.claimed_by != self.claimed_by, JobRow.heartbeat_at < cutoff)
        with self.ops.read_session() as s:
            return bool(s.scalar(select(or_(exists().where(_ready(aliased(JobRow))), exists().where(expired)))))

    def _take_once(self) -> Job | None:
        mono, now = self.monotonic(), self.wall()
        cutoff = self._cutoff(now)
        if not self._worth_locking(cutoff):
            return None
        for _ in range(MAX_CLAIM_TRIES):
            try:
                with self.ops.write_session() as s:
                    self._recover(s, now, cutoff)
                    claimed = self._claim(s, now)
            except IntegrityError:  # 같은 검토 건의 running 둘(부분 고유 인덱스). 롤백됐으니 다시 꺼낸다(G23)
                log.warning("작업 꺼내기가 고유 인덱스에 막혀 다시 시도한다(%s)", self.claimed_by, exc_info=True)
                continue
            return self._hold(claimed, mono, now) if claimed is not None else None
        return None

    def _recover(self, s: Session, now: datetime, cutoff: str) -> None:
        """G25 ①②: 다른 인스턴스의 만료 running을 next_state로. 상한에 닿아 failed가 되면 같은 세션의 저장점에서 결과를 정리한다
        (_clean_up_isolated: 정리가 실패해도 회수·꺼내기는 커밋된다)."""
        stmt = (select(*_COLUMNS)
                .where(JobRow.status == "running", JobRow.claimed_by != self.claimed_by, JobRow.heartbeat_at < cutoff)
                .order_by(JobRow.created_at, JobRow.job_id)
                .with_for_update(skip_locked=True))
        for row in s.execute(stmt).mappings().all():
            state = job_recovery.next_state(row["attempts"], self.settings.max_attempts)
            values: dict[str, Any] = {"status": state, "updated_at": iso(now)}
            values |= {"claimed_by": None} if state == "queued" else {"error": LEASE_EXPIRED}
            fence = _held_by(row["job_id"], row["claimed_by"], row["attempts"])
            if s.execute(update(JobRow).where(fence).values(**values)).rowcount != 1:  # type: ignore[attr-defined]
                continue
            log.warning("만료된 작업을 회수했다(%s): %s %s %s 꺼냄 %d회 이전 %s", state, row["kind"], row["review_id"],
                        row["job_id"], row["attempts"], row["claimed_by"])
            if state == "failed":
                _clean_up_isolated(s, {**row, **values})

    def _claim(self, s: Session, now: datetime) -> JobRecord | None:
        """G23 ②: 돌고 있지 않은 검토 건의 가장 먼저 넣은 queued 하나를 running으로(FOR UPDATE SKIP LOCKED, RETURNING)."""
        pick_row = aliased(JobRow)
        pick = (select(pick_row.job_id)
                .where(_ready(pick_row))
                .order_by(pick_row.created_at, pick_row.job_id)
                .limit(1)
                .with_for_update(skip_locked=True)
                .scalar_subquery())
        moment = iso(now)
        stmt = (update(JobRow)
                .where(JobRow.job_id == pick, JobRow.status == "queued")
                .values(status="running", claimed_by=self.claimed_by, claimed_at=moment, heartbeat_at=moment,
                        attempts=JobRow.attempts + 1, updated_at=moment)
                .returning(*_COLUMNS))
        row = s.execute(stmt).mappings().first()
        return _record(row) if row is not None else None

    def _hold(self, record: JobRecord, mono: float, now: datetime) -> Job:
        with self._cond:
            self._held[record["job_id"]] = _Held(attempt=record["attempts"], beat_mono=mono, beat_wall=now,
                                                 node_mono=mono)
        waited = max((now - datetime.fromisoformat(record["created_at"])).total_seconds(), 0.0)
        kind: JobKind = record["kind"]  # type: ignore[assignment]  # 넣을 때 JobKind만 쓴다
        return Job(record["review_id"], kind, action_id=record["action_id"], decision=dict(record["decision"] or {}),
                   proposal_id=record["proposal_id"], enqueued_at=mono - waited, job_id=record["job_id"],
                   attempt=record["attempts"])

    # ------------------------------------------------------------ 임대

    def assert_held(self, job: Job) -> None:
        """G24 ③: ⓐ 하트비트가 '잃음'으로 표시했거나 ⓑ 마지막 성공 뒤 경과(max(단조, 벽시계))가 fence_seconds 이상이거나
        ⓒ DB의 작업 행이 이 인스턴스·이 회차의 running이 아니면 LeaseLost. 통과하면 '현재 노드 시작'을 지금으로 적는다.
        ⓒ의 읽기 자체가 DB 오류면 LeaseLost를 내지 않고 ⓐⓑ만으로 판정한다(db R1: 실패 기록 앞 펜스가 DB 오류로 _record_failed를
        건너뛰면 검토 건이 processing에 남는다. 시간 조건이 통과했으면 아직 다른 쪽이 가져갈 수 없다)."""
        if job.job_id is None:
            raise LeaseLost(f"영속 큐에서 꺼낸 작업이 아니다: {job.kind} {job.review_id}")
        mono, now = self.monotonic(), self.wall()
        with self._cond:
            held = self._lease(job)
            elapsed = max(mono - held.beat_mono, (now - held.beat_wall).total_seconds())
            if elapsed >= self.fence_seconds:
                held.lost = True
                raise LeaseLost(f"임대 시간이 모자란다(마지막 하트비트 {elapsed:.1f}초 전): {job.kind} {job.review_id}")
        try:
            owned = self._owns(job)
        except Exception:  # db R1: 소유 읽기 자체의 DB 오류는 '잃음'의 증거가 아니다. 시간 조건(위)만으로 판정한다
            log.warning("펜스의 DB 소유 확인이 실패해 시간 조건만으로 판정한다(쥔 것으로 본다): %s %s", job.kind, job.job_id,
                        exc_info=True)
            owned = True
        if not owned:
            with self._cond:
                if (held := self._held.get(job.job_id)) is not None:
                    held.lost = True
            raise LeaseLost(f"작업 행을 다른 쪽이 가져갔다: {job.kind} {job.review_id} {job.job_id}")
        with self._cond:
            if (held := self._held.get(job.job_id)) is not None:
                if mono - held.node_mono > self.node_budget_seconds:  # db R1: 값 조정의 근거로 남긴다
                    log.warning("직전 노드가 node_budget(%.0f초)을 넘겨 %.0f초 걸렸다: %s %s", self.node_budget_seconds,
                                mono - held.node_mono, job.kind, job.review_id)
                held.node_mono = mono

    def enter_recovered(self, job: Job, from_: Collection[str]) -> bool:
        """JobQueue.enter_recovered(B3-FIX-B, db D1). 시간 조건 펜스(assert_held) 뒤 쓰기 세션 하나에서: 이 작업 행이 아직 이
        인스턴스·이 회차의 running인가(아니면 LeaseLost) → 같은 검토 건에 이 행보다 나중에 넣은(created_at이 큰) 살아 있는
        파이프라인 작업 행이 있으면 진입하지 않는다(False) → 이 작업 것이 아닌 진행 중 api_action이 있어도 진입하지 않는다(False:
        웹 재개가 api_action과 processing 진입을 커밋했고 작업 행은 아직 없다, 넣기 틈 G22. b3-fc: settle이 그 processing을
        in_review로 되돌리지 않게) → 검토 건 from_ → processing 조건부 전이(지면 False)."""
        self.assert_held(job)
        assert job.job_id is not None
        with self.ops.write_session() as s:
            mine = s.scalar(select(JobRow.created_at).where(_held_by(job.job_id, self.claimed_by, job.attempt)))
            if mine is None:
                raise LeaseLost(f"작업 행을 다른 쪽이 가져갔다: {job.kind} {job.review_id} {job.job_id}")
            later = and_(JobRow.review_id == job.review_id, JobRow.job_id != job.job_id, JobRow.created_at > mine, _live(),
                         JobRow.kind.in_(sorted(PIPELINE_KINDS)))
            if s.scalar(select(exists().where(later))):
                log.warning("회수한 작업보다 나중에 넣은 살아 있는 작업이 있어 진입하지 않는다: %s %s", job.kind, job.review_id)
                return False
            foreign = and_(ApiActionRow.review_id == job.review_id, ApiActionRow.status.in_(ACTION_IN_FLIGHT),
                           ApiActionRow.action_id != (job.action_id or ""))
            if s.scalar(select(exists().where(foreign))):
                log.warning("회수한 작업의 것이 아닌 진행 중 재개 요청이 있어 진입하지 않는다: %s %s", job.kind, job.review_id)
                return False
            statuses: set[TaskStatus] = set(from_)  # type: ignore[arg-type]  # 부르는 쪽이 TaskStatus만 넘긴다
            return _transition(s, job.review_id, statuses, "processing", {})

    def _lease(self, job: Job) -> _Held:
        """_cond 안에서 부른다."""
        held = self._held.get(job.job_id or "")
        if held is None or held.attempt != job.attempt:
            raise LeaseLost(f"쥐고 있지 않은 작업이다: {job.kind} {job.review_id} {job.job_id}")
        if held.lost:
            raise LeaseLost(f"하트비트가 임대를 잃었다: {job.kind} {job.review_id} {job.job_id}")
        return held

    def _owns(self, job: Job) -> bool:
        """DB 소유 확인(G24 ③ⓒ): 읽기 세션 하나, 문장 하나."""
        assert job.job_id is not None
        with self.ops.read_session() as s:
            return s.scalar(select(JobRow.job_id).where(_held_by(job.job_id, self.claimed_by, job.attempt))) is not None

    def beat(self) -> None:
        """하트비트 한 회차(G24 ②). 쥔 작업마다 펜스 조건으로 heartbeat_at을 갱신한다. rowcount 0이면 '잃음'.
        예외는 그 작업의 이번 회차 실패로만 센다(스레드를 죽이지 않는다). 현재 노드가 node_limit_seconds를 넘긴 작업은
        갱신하지 않는다(경고 로그). 그러면 시한 없는 호출에 걸린 작업도 임대가 끝나 검사 13이 보고하고 다음 시작이 회수한다
        (그때까지 running으로 남는다: 자기 인스턴스는 회수하지 않는다. 처치는 서버 재시작, db R6 (b)).
        먼저 '끝내는 중'(done 쓰기가 실패한 행)의 done을 다시 쓴다(B3-FIX-B). 그 행은 하트비트를 갱신하지 않는다."""
        self._retry_ends()
        mono, now = self.monotonic(), self.wall()
        with self._cond:
            snapshot = [(job_id, h.attempt, h.node_mono) for job_id, h in self._held.items()
                        if not h.lost and not h.finishing]
            for job_id, held in self._held.items():
                if held.finishing:
                    continue
                # 자기 작업이 임대를 넘겼으면(절전·정지 뒤 깨어남) 갱신하지 않고 '잃음'으로만 표시한다(G25 ①). 작업자가 다음
                # 펜스에서 포기(done(abandoned=True))한 뒤에야 다시 꺼낸다. 자기 인스턴스는 회수하지 않는다
                elapsed = max(mono - held.beat_mono, (now - held.beat_wall).total_seconds())
                if not held.lost and elapsed >= self.settings.lease_seconds:
                    held.lost = True
                    log.warning("하트비트가 임대를 넘겨 작업을 '잃음'으로 표시한다(%.0f초): %s", elapsed, job_id)
            snapshot = [(j, a, n) for j, a, n in snapshot if not self._held[j].lost]
        for job_id, attempt, node_mono in snapshot:
            if mono - node_mono > self.node_limit_seconds:
                log.warning("노드가 %.0f초째 끝나지 않아 하트비트를 갱신하지 않는다(임대가 끝나게 둔다): %s",
                            mono - node_mono, job_id)
                continue
            try:
                with self.ops.write_session() as s:
                    stmt = update(JobRow).where(_held_by(job_id, self.claimed_by, attempt)).values(heartbeat_at=iso(now))
                    count = s.execute(stmt).rowcount  # type: ignore[attr-defined]
            except Exception:
                self.heartbeat_failures += 1
                log.warning("하트비트 갱신 실패(이번 회차만): %s", job_id, exc_info=True)
                continue
            with self._cond:
                held = self._held.get(job_id)
                if held is None or held.attempt != attempt:
                    continue
                if count == 1:
                    held.beat_mono, held.beat_wall = mono, now
                else:
                    held.lost = True
                    log.warning("하트비트가 펜스에 졌다(다른 쪽이 작업을 가져감): %s", job_id)

    def _ensure_heartbeat(self) -> None:
        with self._cond:
            if self._heartbeat is not None or self._closed:
                return
            thread = threading.Thread(target=self._beat_loop, name="registry-job-heartbeat", daemon=True)
            self._heartbeat = thread
        thread.start()

    def _beat_loop(self) -> None:
        while not self._stop.wait(self.settings.heartbeat_seconds):
            self.beat()

    # ------------------------------------------------------------ 끝내기·닫기

    def done(self, job: Job, *, abandoned: bool = False) -> None:
        """G24 ⑥. 펜스 조건으로 done(또는 포기면 next_state)을 쓴다. 펜스에 지면 아무것도 하지 않는다(경고만).
        DB 오류면 예외를 올리지 않고(실행기의 작업 스레드를 죽이지 않는다) 그 행을 '끝내는 중'으로 쥔 채 둔다. 하트비트 회차마다
        같은 쓰기를 다시 하고, 써지거나 펜스에 지면 놓는다(B3-FIX-B, 25 D1 ②: 실패 한 번으로 재시작까지 running이 남지 않게).
        그동안 같은 검토 건의 다음 작업은 꺼내지 않는다(DB 행이 running이다)."""
        with self._cond:
            held = self._held.get(job.job_id or "")
            if held is None or held.attempt != job.attempt or held.finishing:
                raise RuntimeError(f"꺼내지 않은 작업이다: {job.kind} {job.review_id}")
        if self._end(job, abandoned=abandoned):
            self._release(job.job_id or "")
            return
        with self._cond:
            held.finishing, held.abandoned, held.ending = True, abandoned, job

    def _end(self, job: Job, *, abandoned: bool) -> bool:
        """done의 쓰기 한 번. 썼거나 펜스에 졌으면 True, DB 오류면 False(로그)."""
        try:
            if abandoned:
                self._abandon(job)
            else:
                self._finish(job)
        except Exception:
            log.exception("작업 끝을 job 표에 쓰지 못함(쥔 채 하트비트 회차마다 다시 쓴다): %s %s", job.kind, job.job_id)
            return False
        return True

    def _release(self, job_id: str) -> None:
        with self._cond:
            self._held.pop(job_id, None)
            self._generation += 1
            self._cond.notify_all()
            if self._closed and not self._held:
                self._stop.set()

    def _retry_ends(self) -> None:
        with self._cond:
            ending = [(h.ending, h.abandoned) for h in self._held.values() if h.finishing and h.ending is not None]
        for job, abandoned in ending:
            if self._end(job, abandoned=abandoned):
                log.warning("끝내는 중이던 작업의 끝을 다시 써 놓았다: %s %s", job.kind, job.job_id)
                self._release(job.job_id or "")

    def _finish(self, job: Job) -> None:
        assert job.job_id is not None
        with self.ops.write_session() as s:
            stmt = (update(JobRow).where(_held_by(job.job_id, self.claimed_by, job.attempt))
                    .values(status="done", updated_at=iso(self.wall())))
            if s.execute(stmt).rowcount != 1:  # type: ignore[attr-defined]
                log.warning("작업 끝(done)을 쓰지 않음(다른 쪽이 가져감. 결과는 이미 운영 DB에 있다): %s %s", job.kind,
                            job.job_id)

    def _abandon(self, job: Job) -> None:
        """포기(G42): next_state가 queued면 claimed_by를 비우고 attempts는 그대로, failed면 lease_abandoned.
        failed가 됐으면 같은 세션의 저장점에서 결과를 정리한다(_clean_up_isolated: 정리가 실패해도 포기는 커밋된다)."""
        assert job.job_id is not None
        state = job_recovery.next_state(job.attempt, self.settings.max_attempts)
        values: dict[str, Any] = {"status": state, "updated_at": iso(self.wall())}
        values |= {"claimed_by": None} if state == "queued" else {"error": LEASE_ABANDONED}
        with self.ops.write_session() as s:
            stmt = (update(JobRow).where(_held_by(job.job_id, self.claimed_by, job.attempt)).values(**values)
                    .returning(*_COLUMNS))
            row = s.execute(stmt).mappings().first()
            if row is not None and state == "failed":
                _clean_up_isolated(s, _record(row))
        if row is None:
            log.warning("포기한 작업을 돌려놓지 않음(다른 쪽이 이미 가져감): %s %s", job.kind, job.job_id)
            return
        log.warning("임대를 잃어 작업을 포기했다(%s): %s %s 꺼냄 %d회", state, job.kind, job.review_id, job.attempt)

    def close(self) -> None:
        """새 자리를 받지 않고 기다리는 take를 깨워 None을 돌려준다. 남은 queued는 비우지 않는다(다음 시작이 잇는다, G26).
        하트비트는 쥔 작업이 모두 끝날 때까지 돈다(도는 작업은 실행기가 끝까지 마친다)."""
        with self._cond:
            self._closed = True
            self._generation += 1
            self._cond.notify_all()
            if not self._held:
                self._stop.set()

    @property
    def held(self) -> frozenset[str]:
        """이 인스턴스가 쥔 job_id(Protocol 밖, 테스트·로그용)."""
        with self._cond:
            return frozenset(self._held)


# ---------------------------------------------------------------- 감사(읽기 전용, G26·G27)


@dataclass(frozen=True)
class Orphans:
    """살아 있는 작업 행이 없는 진행 중 제안·api_action(넣기 틈 G22, 서버가 꺼진 동안의 요청)."""

    proposal_ids: tuple[str, ...] = ()
    action_ids: tuple[str, ...] = ()

    @property
    def count(self) -> int:
        return len(self.proposal_ids) + len(self.action_ids)


@dataclass(frozen=True)
class JobFindings:
    """검사 13(작업 큐, 보고만). expired_running·uncleaned·orphans는 어긋남이고 queued·exhausted_total은 정보다.
    expired_running: 임대가 끝난 running(서버가 꺼져 있었거나 자기 인스턴스가 멈춤).
    uncleaned: 상한으로 failed된 작업(lease_expired·lease_abandoned)인데 정리가 안 된 것(검토 건이 아직 processing이고 살아 있는
    작업이 없음, api_action·제안이 아직 진행 중)."""

    expired_running: list[dict[str, Any]] = field(default_factory=list)
    uncleaned: list[dict[str, Any]] = field(default_factory=list)
    orphans: Orphans = field(default_factory=Orphans)
    queued: int = 0
    exhausted_total: int = 0

    @property
    def count(self) -> int:
        return len(self.expired_running) + len(self.uncleaned) + self.orphans.count


class JobAudit(Protocol):
    """작업 큐 상태(읽기 전용, CR-009 G26·G27). reconcile 검사 12·13과 앱 시작 정리가 쓴다."""

    def live_reviews(self, review_ids: Sequence[str]) -> set[str]:
        """살아 있는 파이프라인 작업 행(queued, 또는 running)이 있는 review_id(검사 12)."""
        ...

    def orphans(self) -> Orphans:
        """살아 있는 작업 행이 없는 queued·running 제안 id와 api_action id(시작 정리·검사 13, G26)."""
        ...

    def findings(self) -> JobFindings:
        """검사 13: 임대가 끝난 running, attempts 초과 failed와 그 정리 실패, 고아 제안·작업, queued 수."""
        ...


def _job_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("job_id", "kind", "review_id", "action_id", "proposal_id", "status", "attempts",
                                "claimed_by", "heartbeat_at", "error")}


class SqlJobAudit:
    """JobAudit 구현. 읽기 세션만 쓴다."""

    def __init__(self, ops: SqlOpsRepo, settings: JobSettings, *, wall: Callable[[], datetime] = _utc_now) -> None:
        self.ops = ops
        self.settings = settings
        self.wall = wall

    def live_reviews(self, review_ids: Sequence[str]) -> set[str]:
        if not review_ids:
            return set()
        stmt = (select(JobRow.review_id).distinct()
                .where(JobRow.review_id.in_(list(review_ids)), _live(), JobRow.kind.in_(sorted(PIPELINE_KINDS))))
        with self.ops.read_session() as s:
            return set(s.scalars(stmt))

    def orphans(self) -> Orphans:
        with self.ops.read_session() as s:
            return _orphans(s)

    def findings(self) -> JobFindings:
        cutoff = iso(self.wall() - timedelta(seconds=self.settings.lease_seconds))
        with self.ops.read_session() as s:  # 한 스냅샷(G8)
            expired = s.execute(select(*_COLUMNS).where(JobRow.status == "running", JobRow.heartbeat_at < cutoff)
                                .order_by(JobRow.created_at, JobRow.job_id)).mappings().all()
            exhausted = s.execute(select(*_COLUMNS).where(JobRow.status == "failed", JobRow.error.in_(EXHAUSTED_ERRORS))
                                  .order_by(JobRow.created_at, JobRow.job_id)).mappings().all()
            queued = int(s.scalar(select(func.count()).select_from(JobRow).where(JobRow.status == "queued")) or 0)
            return JobFindings(expired_running=[_job_row(r) for r in expired], uncleaned=_uncleaned(s, exhausted),
                               orphans=_orphans(s), queued=queued, exhausted_total=len(exhausted))


def _orphans(s: Session) -> Orphans:
    live_proposals = select(JobRow.proposal_id).where(_live(), JobRow.proposal_id.is_not(None))
    live_actions = select(JobRow.action_id).where(_live(), JobRow.action_id.is_not(None))
    proposals = s.scalars(select(OntologyProposalRow.proposal_id)
                          .where(OntologyProposalRow.status.in_(sorted(IN_FLIGHT_STATUSES)),
                                 OntologyProposalRow.proposal_id.not_in(live_proposals))
                          .order_by(OntologyProposalRow.proposal_id))
    actions = s.scalars(select(ApiActionRow.action_id)
                        .where(ApiActionRow.status.in_(ACTION_IN_FLIGHT), ApiActionRow.action_id.not_in(live_actions))
                        .order_by(ApiActionRow.action_id))
    return Orphans(proposal_ids=tuple(proposals), action_ids=tuple(actions))


def _uncleaned(s: Session, exhausted: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """상한 실패 작업 중 결과 정리가 빠진 것(G25 ③ '정리 실패는 검사 13이 보고')."""
    if not exhausted:
        return []
    review_ids = sorted({r["review_id"] for r in exhausted})
    processing = set(s.scalars(select(ReviewTaskRow.review_id)
                               .where(ReviewTaskRow.review_id.in_(review_ids), ReviewTaskRow.status == "processing")))
    live = set(s.scalars(select(JobRow.review_id).where(JobRow.review_id.in_(review_ids), _live(),
                                                         JobRow.kind.in_(sorted(PIPELINE_KINDS)))))
    action_ids = [r["action_id"] for r in exhausted if r["action_id"]]
    proposal_ids = [r["proposal_id"] for r in exhausted if r["proposal_id"]]
    actions = set(s.scalars(select(ApiActionRow.action_id).where(ApiActionRow.action_id.in_(action_ids),
                                                                 ApiActionRow.status.in_(ACTION_IN_FLIGHT))))
    proposals = set(s.scalars(select(OntologyProposalRow.proposal_id).where(
        OntologyProposalRow.proposal_id.in_(proposal_ids), OntologyProposalRow.status.in_(sorted(IN_FLIGHT_STATUSES)))))
    found: list[dict[str, Any]] = []
    for row in exhausted:
        if row["kind"] == "propose":
            stuck = row["proposal_id"] in proposals
        else:
            stuck = (row["review_id"] in processing and row["review_id"] not in live) or row["action_id"] in actions
        if stuck:
            found.append(_job_row(row))
    return found


# ---------------------------------------------------------------- 쓰기 도구(Protocol 밖, 조립 지점이 부른다)


def fail_orphans(ops: SqlOpsRepo) -> Orphans:
    """앱 시작 정리(G26, 영속 큐): 살아 있는 작업 행이 없는 queued·running 제안을 failed(server_restarted)로, 그런 api_action을
    failed로 바꾼다. 작업 행이 있는 것은 다음 꺼내기가 이어 간다. 쓰기 세션 하나에서 읽고 같은 조건으로 바꾼다. 바꾼 것을 돌려준다."""
    with ops.write_session() as s:
        found = _orphans(s)
        proposals = tuple(p for p in found.proposal_ids if _fail_proposal(s, p))
        actions = tuple(a for a in found.action_ids if _fail_action(s, a, "server_restarted"))
    return Orphans(proposal_ids=proposals, action_ids=actions)


BusyReason = Literal["running", "retaken", "alive"]


class ServerBusy(RuntimeError):
    """CLI가 그 검토 건에 들어가지 않는다(G27 ③ⓑ, B3-FIX-B). reason:
    - running: 임대가 살아 있는 running이 있다(서버가 돌리는 중). last_heartbeat_seconds_ago는 그 행의 마지막 하트비트
    - retaken: 넘겨받는 사이 작업 행이 바뀌었다(방금 서버가 다시 꺼냈다, 25 S2). last_heartbeat_seconds_ago는 None
    - alive: 그 행의 임대는 끝났지만 그 행을 쥔 서버 프로세스(claimed_by)가 다른 작업의 하트비트를 임대 안에 썼다(프로세스가
      살아 있고 이 건의 노드가 시간 한도를 넘겨 멈췄다. 걸린 노드가 돌아오면 체크포인트를 쓸 수 있다, 25 R2).
      last_heartbeat_seconds_ago는 그 프로세스의 마지막 하트비트"""

    def __init__(self, review_id: str, last_heartbeat_seconds_ago: float | None, *, reason: BusyReason = "running") -> None:
        shown = "알 수 없음" if last_heartbeat_seconds_ago is None else f"{last_heartbeat_seconds_ago:.0f}초 전"
        message = {
            "running": f"서버가 이 건을 처리 중(마지막 하트비트 {shown}): {review_id}",
            "retaken": f"방금 서버가 이 건을 다시 꺼냈다(넘겨받는 사이 작업 행이 바뀜): {review_id}",
            "alive": (f"이 건을 쥔 서버 프로세스가 살아 있다(그 프로세스의 마지막 하트비트 {shown}, 이 건의 노드가 시간 한도를 "
                      f"넘겨 멈춤): {review_id}"),
        }[reason]
        super().__init__(message)
        self.review_id = review_id
        self.last_heartbeat_seconds_ago = last_heartbeat_seconds_ago
        self.reason = reason


def _seconds_since(now: datetime, moment: str) -> float:
    return max((now - datetime.fromisoformat(moment)).total_seconds(), 0.0)


def supersede_for_cli(ops: SqlOpsRepo, review_id: str, *, from_: Collection[TaskStatus], settings: JobSettings,
                      wall: Callable[[], datetime] = _utc_now) -> int:
    """CLI의 파이프라인 진입(resume·retry·retry --from-processing, G27 ③, v2.1, B3-FIX-B). Protocol이 아니라 저장소 함수다(조립 지점
    cli.py가 영속 큐일 때 부른다). ops.write_session() 하나(G7 잠금)에서: ⓐ 그 검토 건의 살아 있는 파이프라인 작업 행 읽기 →
    ⓑ 임대가 살아 있는 running이 있으면 ServerBusy(running, 아무것도 쓰지 않음) → ⓑ' 만료 running을 쥔 서버 프로세스가 다른 작업의
    하트비트를 임대 안에 썼으면 ServerBusy(alive, 25 R2) → ⓒ ops_repo._claim(s, …)으로 claim(지면 ReviewBusy, 롤백) → ⓓ queued와
    만료 running만 attempts 펜스로 failed(superseded_by_cli). 그 행의 api_action이 아직 진행 중이면 같은 세션에서 failed(superseded_by_cli)
    (b3-fd). 펜스에 지면 ServerBusy(retaken)로 claim까지 롤백한다.
    넘겨받은 작업 수를 돌려준다. 그러면 CLI가 쥔 processing 아래에 회수될 작업 행이 남지 않는다(25 D1).
    시계: 신선/만료는 이 프로세스의 벽시계와 서버가 쓴 heartbeat_at의 비교다. 같은 호스트 전제(F6까지, db R6 (a)).
    남은 위험(25 R2): 노드가 멈춘 서버 프로세스가 그 작업 하나만 쥐고 있으면 살아 있다는 증거가 없어 넘겨받는다. 그 노드가 나중에
    돌아오면 체크포인트를 한 번 쓸 수 있다(G42 ③). CLI 안내가 '서버가 살아 있으면 서버를 끈 뒤'를 말한다."""
    now = wall()
    cutoff = iso(now - timedelta(seconds=settings.lease_seconds))
    with ops.write_session() as s:
        rows = s.execute(select(*_COLUMNS).where(JobRow.review_id == review_id, _live(),
                                                 JobRow.kind.in_(sorted(PIPELINE_KINDS)))).mappings().all()
        fresh = [r for r in rows if r["status"] == "running" and (r["heartbeat_at"] or "") >= cutoff]
        if fresh:
            raise ServerBusy(review_id, _seconds_since(now, max(r["heartbeat_at"] for r in fresh)))
        owners = sorted({r["claimed_by"] for r in rows if r["status"] == "running" and r["claimed_by"]})
        if owners:
            alive = s.scalar(select(func.max(JobRow.heartbeat_at)).where(
                JobRow.claimed_by.in_(owners), JobRow.status == "running", JobRow.heartbeat_at >= cutoff))
            if alive is not None:
                raise ServerBusy(review_id, _seconds_since(now, alive), reason="alive")
        _claim(s, review_id, from_)
        for row in rows:
            stmt = (update(JobRow)
                    .where(JobRow.job_id == row["job_id"], JobRow.attempts == row["attempts"], _live())
                    .values(status="failed", error=SUPERSEDED_BY_CLI, updated_at=iso(now)))
            if s.execute(stmt).rowcount != 1:  # type: ignore[attr-defined]
                raise ServerBusy(review_id, None, reason="retaken")
            if row["action_id"]:  # b3-fd: 넘겨받은 재개 작업의 api_action도 끝낸다(GET /actions가 끝나고 enter_recovered를 막지 않게)
                _fail_action(s, row["action_id"], SUPERSEDED_BY_CLI)
    return len(rows)


def list_jobs(ops: SqlOpsRepo, review_id: str | None = None) -> list[JobRecord]:
    """작업 행(만든 순서). 관찰·테스트용 읽기."""
    stmt = select(*_COLUMNS).order_by(JobRow.created_at, JobRow.job_id)
    if review_id is not None:
        stmt = stmt.where(JobRow.review_id == review_id)
    with ops.read_session() as s:
        return [_record(r) for r in s.execute(stmt).mappings().all()]
