"""챗봇 실행기(PRD-chatbot 8절). 동시 수·대기열·입장 제한·제한 시간·인라인·닫힘을 본다.

스레드 타이밍(sleep)에 기대지 않는다: 일(fn)은 threading.Event로 시작·종료를 알리고, 테스트가 Event로 순서를 정한다.
제한 시간 시험의 일은 풀어 주기 전에는 끝나지 않으므로(제한 시간이 먼저 지나는 것이 결정적이다) 결과가 시간 흐름에 좌우되지 않는다.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import pytest

from registry.chat.errors import ChatBusy, ChatDisabled, ChatTimeout
from registry.chat.executor import THREAD_NAME_PREFIX, ChatExecutor
from registry.chat.settings import ChatExecutorSettings

WAIT = 10.0  # Event를 기다리는 안전 시한(초). 정상 경로에서는 곧바로 풀린다


def conf(*, concurrency: int = 2, queue: int = 1, timeout: float = 30.0) -> ChatExecutorSettings:
    return ChatExecutorSettings(max_concurrency=concurrency, queue_size=queue, question_timeout_seconds=timeout)


@dataclass
class Job:
    """시작을 알리고 풀어 줄 때까지 기다리는 일. 어느 스레드에서 돌았는지 기록한다."""

    started: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)
    thread: str | None = None

    def __call__(self) -> str:
        self.thread = threading.current_thread().name
        self.started.set()
        assert self.release.wait(WAIT)
        return "done"


@pytest.fixture
def make() -> Iterator[Callable[..., ChatExecutor]]:
    opened: list[ChatExecutor] = []

    def build(settings: ChatExecutorSettings | None = None, *, inline: bool = False) -> ChatExecutor:
        executor = ChatExecutor(settings or conf(), inline=inline)
        opened.append(executor)
        return executor

    yield build
    for executor in opened:  # 풀리지 않은 일이 남아 테스트가 걸리지 않게
        executor.close(wait=False)


def test_runs_on_a_dedicated_pool_thread(make: Callable[..., ChatExecutor]) -> None:
    executor = make()
    job = Job()
    job.release.set()
    assert executor.run(job) == "done"
    assert job.thread is not None and job.thread.startswith(THREAD_NAME_PREFIX)
    assert threading.current_thread().name != job.thread


def test_at_most_max_concurrency_run_at_once_and_the_rest_wait(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=2, queue=1))
    jobs = [Job(), Job(), Job()]
    futures = [executor.submit(job) for job in jobs]
    assert jobs[0].started.wait(WAIT) and jobs[1].started.wait(WAIT)
    assert not jobs[2].started.is_set()  # 두 스레드가 모두 막혀 있어 셋째는 기다린다
    assert executor.in_flight == 3
    jobs[0].release.set()
    assert jobs[2].started.wait(WAIT)  # 자리가 나면 대기 중이던 일이 이어서 돈다
    jobs[1].release.set()
    jobs[2].release.set()
    assert [f.result(WAIT) for f in futures] == ["done"] * 3


def test_busy_when_running_plus_waiting_reaches_the_limit(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=1))
    first, second = Job(), Job()
    executor.submit(first)
    assert first.started.wait(WAIT)
    executor.submit(second)  # 대기 1
    with pytest.raises(ChatBusy):
        executor.submit(Job())
    with pytest.raises(ChatBusy):
        executor.run(Job())
    assert executor.in_flight == 2  # 거절된 입장은 자리를 잡지 않는다
    first.release.set()
    second.release.set()


def test_queue_size_zero_rejects_when_all_threads_are_busy(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=0))
    job = Job()
    executor.submit(job)
    assert job.started.wait(WAIT)
    with pytest.raises(ChatBusy):
        executor.submit(Job())
    job.release.set()


def test_slot_is_released_when_the_job_finishes_even_with_an_error(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=0))

    def boom() -> str:
        raise RuntimeError("실패")

    with pytest.raises(RuntimeError, match="실패"):
        executor.run(boom)  # 일이 던진 예외는 그대로 올라가고
    executor.close()  # 풀을 비운 뒤(모든 done 콜백이 끝난 뒤) 자리가 남아 있지 않다
    assert executor.in_flight == 0


def test_timeout_raises_chat_timeout_and_the_running_job_keeps_its_slot(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=0, timeout=0.05))
    job = Job()
    with pytest.raises(ChatTimeout):
        executor.run(job)  # 풀어 주기 전에는 끝나지 않으므로 제한 시간이 반드시 먼저 지난다
    assert job.started.is_set()
    assert executor.in_flight == 1  # 스레드가 아직 쓰이고 있으므로 자리를 놓지 않는다
    with pytest.raises(ChatBusy):
        executor.submit(Job())
    job.release.set()


def test_timeout_cancels_a_job_that_has_not_started(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=1, timeout=0.05))
    running = Job()
    executor.submit(running)
    assert running.started.wait(WAIT)
    waiting = Job()
    with pytest.raises(ChatTimeout):
        executor.run(waiting)  # 대기열에서 제한 시간이 지났다
    assert not waiting.started.is_set()
    assert executor.in_flight == 1  # 시작 전 취소는 곧바로 자리를 놓는다
    running.release.set()
    executor.close()
    assert not waiting.started.is_set()  # 취소된 일은 끝내 돌지 않는다


def test_a_job_raising_timeout_error_is_not_mistaken_for_chat_timeout(make: Callable[..., ChatExecutor]) -> None:
    executor = make()

    def slow_model() -> str:
        raise TimeoutError("모델 요청 시한")

    with pytest.raises(TimeoutError) as caught:
        executor.run(slow_model)
    assert not isinstance(caught.value, ChatTimeout)


def test_close_rejects_new_work_and_is_idempotent(make: Callable[..., ChatExecutor]) -> None:
    executor = make()
    job = Job()
    job.release.set()
    assert executor.run(job) == "done"
    executor.close()
    executor.close()
    with pytest.raises(ChatDisabled):
        executor.submit(Job())
    with pytest.raises(ChatDisabled):
        executor.run(Job())


def test_close_waits_for_a_running_job_and_cancels_waiting_ones(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=1))
    running, waiting = Job(), Job()
    done = executor.submit(running)
    queued = executor.submit(waiting)
    assert running.started.wait(WAIT)
    closer = threading.Thread(target=executor.close)  # wait=True라 도는 일이 끝나기를 기다린다
    closer.start()
    running.release.set()
    closer.join(WAIT)
    assert not closer.is_alive()
    assert done.result(WAIT) == "done"
    assert queued.cancelled() and not waiting.started.is_set()


# ---------------------------------------------------------------- run_async


def test_run_async_returns_the_result_and_frees_the_event_loop(make: Callable[..., ChatExecutor]) -> None:
    executor = make()
    job = Job()

    async def scenario() -> tuple[str, bool]:
        task = asyncio.ensure_future(executor.run_async(job))
        while not job.started.is_set():  # 이벤트 루프가 일을 기다리며 막히지 않고 돈다(양보만 한다)
            await asyncio.sleep(0)
        ticked = not task.done()
        job.release.set()
        return await task, ticked

    result, loop_was_free = asyncio.run(scenario())
    assert result == "done" and loop_was_free
    assert job.thread is not None and job.thread.startswith(THREAD_NAME_PREFIX)


def test_run_async_timeout_and_busy(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=0, timeout=0.05))
    job = Job()

    async def scenario() -> None:
        with pytest.raises(ChatTimeout):
            await executor.run_async(job)
        with pytest.raises(ChatBusy):  # 시간 초과로 포기한 일도 도는 동안은 자리를 차지한다
            await executor.run_async(Job())

    asyncio.run(scenario())
    job.release.set()


def test_run_async_propagates_job_errors(make: Callable[..., ChatExecutor]) -> None:
    executor = make()

    def boom() -> str:
        raise ValueError("나쁜 질문")

    async def scenario() -> None:
        with pytest.raises(ValueError, match="나쁜 질문"):
            await executor.run_async(boom)

    asyncio.run(scenario())


def test_run_async_cancelled_caller_cancels_a_waiting_job(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=1))
    running = Job()
    executor.submit(running)
    assert running.started.wait(WAIT)
    waiting = Job()

    async def scenario() -> None:
        task = asyncio.ensure_future(executor.run_async(waiting))
        await asyncio.sleep(0)  # 입장까지 한 번 양보
        assert executor.in_flight == 2
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert executor.in_flight == 1  # 클라이언트가 끊으면 시작 전의 일은 대기열에서 빠진다
    running.release.set()


# ---------------------------------------------------------------- 인라인


def test_inline_runs_on_the_calling_thread_without_admission_limits(make: Callable[..., ChatExecutor]) -> None:
    executor = make(conf(concurrency=1, queue=0, timeout=0.05), inline=True)
    seen: list[str] = []

    def work() -> str:
        seen.append(threading.current_thread().name)
        return "inline"

    assert executor.run(work) == "inline"
    assert asyncio.run(executor.run_async(work)) == "inline"
    assert executor.submit(work).result() == "inline"
    assert set(seen) == {threading.current_thread().name}
    assert executor.in_flight == 0


def test_inline_propagates_errors_and_rejects_after_close(make: Callable[..., ChatExecutor]) -> None:
    executor = make(inline=True)

    def boom() -> str:
        raise RuntimeError("inline 실패")

    with pytest.raises(RuntimeError, match="inline 실패"):
        executor.run(boom)
    executor.close()
    with pytest.raises(ChatDisabled):
        executor.run(boom)


def test_retry_after_is_the_question_timeout_rounded_up(make: Callable[..., ChatExecutor]) -> None:
    assert make(conf(timeout=30.0)).retry_after_seconds == 30
    assert make(conf(timeout=2.2)).retry_after_seconds == 3
