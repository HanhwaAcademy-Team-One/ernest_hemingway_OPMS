"""실행기 작업 대기열의 계약(CR-008 P3·P4, CR-009 G20). 같은 review_id의 작업은 동시에 꺼내지 않는다(검토 건별 직렬, 불변식 I1).

이 모듈은 중립 위치다(CR-009 G20): api/(실행기)와 stores/(영속 구현 SqlJobQueue)가 함께 import하고, 어느 쪽도 거꾸로
import하지 않는다. api/job_queue.py는 예전 import 경로를 지키려고 여기의 이름을 다시 내보내기만 한다.

구현은 둘이다. 조립 지점(context.build_backend)이 운영 DB 방언으로 고른다(G21).
- MemoryJobQueue(이 파일): 프로세스 안. SQLite 운영 DB·데모·단위 테스트
- SqlJobQueue(stores/job_store.py): 운영 DB job 표(임대·하트비트·자기 펜싱). PostgreSQL 운영 DB

규칙(P3):
- 꺼낼 때는 '돌고 있지 않은 review_id의 작업 중 가장 먼저 넣은 것'을 고른다. 같은 review_id끼리는 넣은 순서다
- 꺼낸 작업의 review_id는 done(job)까지 '도는 중'이다. 실행기는 done을 finally에서 부른다(실패해도 그 검토 건이 막히지 않게)
- 작업 종류(propose 포함)와 상관없이 같은 review_id면 직렬이다. 새 종류는 JobKind에 더한다(CR-008 8.4절 규칙 5)
- 영속 구현의 꺼낸 작업은 임대다(G24). 실행기는 쓰기 앞마다 assert_held(job)로 임대를 확인하고, LeaseLost면 아무것도 쓰지 않고
  done(job, abandoned=True)로 포기한다(G42)
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

JobKind = Literal["start", "retry", "apply", "approve", "reject", "class", "recheck", "propose"]

# 파이프라인 작업(그래프를 돌리고 review_task를 processing으로 바꾼다). propose는 여기 없다(CR-003 E21).
# recheck(A-19, CR-004)는 다른 재개와 같이 service.resume_run으로 돈다. api/runner.py가 같은 이름으로 다시 내보낸다
PIPELINE_KINDS: frozenset[JobKind] = frozenset({"start", "retry", "apply", "approve", "reject", "class", "recheck"})
# 재개 작업(service.resume_run으로 돈다. api_action이 있다)
RESUME_KINDS: frozenset[JobKind] = PIPELINE_KINDS - {"start", "retry"}


@dataclass(frozen=True)
class Job:
    review_id: str
    kind: JobKind
    action_id: str | None = None  # 재개 작업(api_action)의 키. 처리 시작·다시 처리는 None
    decision: dict[str, Any] = field(default_factory=dict)  # 재개 값(ReviewDecisionIn 형식)
    proposal_id: str | None = None  # propose 작업의 제안 행. 이때 review_id는 로그용이다
    enqueued_at: float = field(default_factory=time.monotonic, compare=False)  # 단조 시계. 대기 시간 로그(P12)
    job_id: str | None = None  # 영속 큐의 작업 행 키(ULID). 꺼낸 쪽(take)이 채운다. 메모리 큐는 None(CR-009 G20)
    attempt: int = 0  # 몇 번째 꺼냄인가(영속 큐의 take가 채운다, 1부터). 2 이상이면 회수된 작업(G25). 메모리 큐는 0


class QueueFull(RuntimeError):
    """대기열이 가득 찼다(settings.api.max_queue). 라우트는 429 QUEUE_FULL."""


class QueueClosed(RuntimeError):
    """닫힌 대기열에 자리를 청했다(앱 종료 중)."""


class LeaseLost(RuntimeError):
    """이 작업의 임대를 잃었다(CR-009 G24). 실패가 아니라 포기다(G42): 실행기·service는 아무것도 쓰지 않고
    (검토 건 failed, api_action failed, 제안 전이 모두 하지 않음) queue.done(job, abandoned=True)만 부른다."""


class JobQueue(Protocol):
    @property
    def durable(self) -> bool:
        """작업이 프로세스를 넘어 남는가. True면 앱 시작 정리(fail_stale)를 하지 않는다(CR-009 G26)."""
        ...

    @property
    def pending(self) -> int:
        """기다리는 작업 수. 꺼내 간(도는) 작업은 빼고, 자리만 잡은 작업은 넣는다. max_queue와 비교하는 값."""
        ...

    def slot(self) -> AbstractContextManager[Callable[[Job], None]]:
        """자리를 먼저 잡는다(가득 차면 QueueFull, 닫혔으면 QueueClosed). 안에서 submit(job)으로 넣는다.
        넣지 않고 나가면(예외 포함) 자리를 돌려준다. 자리 하나에 작업 하나(두 번째 submit은 RuntimeError).
        영속 구현의 submit은 작업 행을 쓴다(넣기의 두 번째 트랜잭션, G22). 실패하면 예외를 올리고 넣지 않은 것이다."""
        ...

    def take(self, *, block: bool) -> Job | None:
        """돌고 있지 않은 review_id의 작업 중 가장 먼저 넣은 것을 꺼낸다. 꺼낸 review_id는 done까지 '도는 중'이다.
        block=True: 꺼낼 것이 생길 때까지 기다린다. 닫혔고 기다리는 작업(자리만 잡은 것 포함)이 없으면 None.
        block=False: 지금 꺼낼 것이 없으면 None(동기 모드)."""
        ...

    def assert_held(self, job: Job) -> None:
        """take로 꺼낸 job의 임대를 아직 쥐고 있는가. 아니면 LeaseLost(CR-009 G24). 메모리 큐는 아무것도 하지 않는다.
        실행기·service가 쓰기 앞(노드 시작, payload·결과 기록, 실패 기록)마다 부른다(G42 펜스 지점)."""
        ...

    def enter_recovered(self, job: Job, from_: Collection[str]) -> bool:
        """다시 꺼낸 파이프라인 작업(attempt ≥ 2)의 '처리 중' 진입(G25 ④, B3-FIX-B). 쓰기 세션 하나에서 ① 펜스(이 작업 행이 아직 이
        인스턴스·이 회차의 running, 아니면 LeaseLost) ② 같은 검토 건에 이 작업보다 **나중에 넣은** 살아 있는 파이프라인 작업이 있으면
        진입하지 않음(그 작업이 다음 단계를 쥔다: 웹 재개·다시 처리가 이미 processing을 잡았다) ②' 이 작업 것이 아닌 진행 중
        api_action이 있으면 진입하지 않음(웹 재개가 진입을 커밋했고 작업 행은 아직 없다, 넣기 틈 G22, b3-fc) ③ 검토 건 from_ →
        processing 조건부 전이를 한다. 들어갔으면 True. 메모리 큐는 작업을 다시 꺼내지 않으므로 RuntimeError."""
        ...

    def done(self, job: Job, *, abandoned: bool = False) -> None:
        """take로 꺼낸 작업이 끝났다(성공·실패 모두). 그 review_id의 다음 작업을 꺼낼 수 있게 깨운다.
        꺼내지 않은 작업이면 RuntimeError. abandoned=True면 LeaseLost로 포기했거나(G42) 결과도 실패도 운영 DB에 쓰지 못했다
        (runner.UNRECORDED, maint-1): 영속 큐는 펜스 조건으로
        running → queued(attempts 유지)로 돌리고(상한이면 failed), 다른 인스턴스가 이미 가져갔으면 아무것도 하지 않는다.
        영속 큐는 그 쓰기가 DB 오류로 실패해도 예외를 올리지 않고, 행을 '끝내는 중'으로 쥔 채 하트비트 회차마다 다시 쓴다
        (B3-FIX-B). 메모리 큐는 abandoned와 상관없이 보통 done과 같다."""
        ...

    def close(self) -> None:
        """새 자리를 받지 않는다. 기다리는 take를 깨운다. 메모리 구현은 남은 작업을 계속 꺼낼 수 있고(실행기가 마저 돌린다),
        영속 구현은 남은 작업을 다음 시작으로 넘긴다(take가 None을 돌려준다. 도는 작업은 실행기가 끝까지 마친다, G26)."""
        ...


class MemoryJobQueue:
    """프로세스 안의 대기열. threading.Condition 하나로 대기 작업(deque), 자리 수, 도는 review_id를 지킨다.
    take는 deque를 앞에서부터 훑어 도는 중이 아닌 첫 작업을 뺀다(길이 ≤ max_queue라 훑기 비용은 작다)."""

    durable = False  # 재시작하면 사라진다(시작 정리 fail_stale, G26)

    def __init__(self, max_queue: int) -> None:
        self.max_queue = max_queue
        self._cond = threading.Condition()
        self._jobs: deque[Job] = deque()
        self._reserved = 0  # 자리를 잡았지만 아직 넣지 않은 작업
        self._running: dict[str, Job] = {}  # review_id → 꺼내 간 작업(done까지)
        self._closed = False

    @property
    def pending(self) -> int:
        with self._cond:
            return len(self._jobs) + self._reserved

    @property
    def running(self) -> frozenset[str]:
        """지금 '도는 중'인 review_id(Protocol 밖, 테스트·로그용)."""
        with self._cond:
            return frozenset(self._running)

    @contextmanager
    def slot(self) -> Iterator[Callable[[Job], None]]:
        with self._cond:
            if self._closed:
                raise QueueClosed("실행기가 닫혔다")
            if len(self._jobs) + self._reserved >= self.max_queue:
                raise QueueFull(f"대기열이 가득 찼다({self.max_queue}건)")
            self._reserved += 1
        submitted = False

        def submit(job: Job) -> None:
            nonlocal submitted
            with self._cond:
                if submitted:
                    raise RuntimeError("자리 하나에 작업 하나")
                self._reserved -= 1
                self._jobs.append(job)
                submitted = True
                self._cond.notify_all()

        try:
            yield submit
        finally:
            if not submitted:
                with self._cond:
                    self._reserved -= 1
                    self._cond.notify_all()  # 닫힌 뒤 마지막 자리가 돌아오면 기다리는 take가 끝난다

    def take(self, *, block: bool) -> Job | None:
        with self._cond:
            while True:
                job = self._pop_ready()
                if job is not None:
                    self._running[job.review_id] = job
                    return job
                if not block or (self._closed and not self._jobs and not self._reserved):
                    return None
                self._cond.wait()

    def _pop_ready(self) -> Job | None:
        for index, job in enumerate(self._jobs):
            if job.review_id not in self._running:
                del self._jobs[index]
                return job
        return None

    def assert_held(self, job: Job) -> None:
        """메모리 큐에는 임대가 없다(프로세스가 곧 소유자다)."""

    def enter_recovered(self, job: Job, from_: Collection[str]) -> bool:
        raise RuntimeError(f"메모리 큐는 작업을 다시 꺼내지 않는다: {job.kind} {job.review_id}")

    def done(self, job: Job, *, abandoned: bool = False) -> None:
        with self._cond:
            if self._running.get(job.review_id) is not job:
                raise RuntimeError(f"꺼내지 않은 작업이다: {job.kind} {job.review_id}")
            del self._running[job.review_id]
            self._cond.notify_all()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
