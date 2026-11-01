"""실행기 작업 대기열(CR-008 P3·P4, MemoryJobQueue). 순서는 테스트가 정한다. 스레드를 쓰는 테스트는 Event로 순서를 맞추고
join의 시간 제한은 실패 판정용이다(sleep에 기대지 않는다)."""

from __future__ import annotations

import threading
from collections.abc import Callable

import pytest

from registry.api.job_queue import Job, MemoryJobQueue, QueueClosed, QueueFull

FAIL_AFTER = 10.0  # 초. 기다림이 끝나지 않으면 실패로 본다(정상 경로는 Event로 곧바로 끝난다)


def put(queue: MemoryJobQueue, *jobs: Job) -> None:
    for job in jobs:
        with queue.slot() as submit:
            submit(job)


def test_fifo_across_reviews() -> None:
    queue = MemoryJobQueue(5)
    a, b, c = Job("A", "start"), Job("B", "start"), Job("C", "start")
    put(queue, a, b, c)
    assert [queue.take(block=False) for _ in range(3)] == [a, b, c]
    assert queue.take(block=False) is None


def test_same_review_is_skipped_until_done() -> None:
    """A1·A2·B1 → take A1 → take B1(A2 건너뜀) → 꺼낼 것 없음 → done(A1) → take A2."""
    queue = MemoryJobQueue(5)
    a1, a2, b1 = Job("A", "start"), Job("A", "propose", proposal_id="p"), Job("B", "start")
    put(queue, a1, a2, b1)
    assert queue.take(block=False) is a1
    assert queue.take(block=False) is b1
    assert queue.take(block=False) is None
    assert queue.running == {"A", "B"} and queue.pending == 1
    queue.done(a1)
    assert queue.take(block=False) is a2
    assert queue.running == {"A", "B"}


def test_pending_counts_reserved_slots_but_not_running_jobs() -> None:
    queue = MemoryJobQueue(5)
    put(queue, Job("A", "start"), Job("B", "start"))
    with queue.slot():
        assert queue.pending == 3  # 자리만 잡은 것도 센다
        job = queue.take(block=False)
        assert job is not None and queue.pending == 2  # 꺼내 간 것은 빠진다
    assert queue.pending == 1  # 넣지 않고 나간 자리는 돌아온다


def test_full_queue_raises_and_running_jobs_free_room() -> None:
    queue = MemoryJobQueue(2)
    put(queue, Job("A", "start"), Job("B", "start"))
    with pytest.raises(QueueFull):
        with queue.slot():
            pass
    job = queue.take(block=False)
    assert job is not None
    put(queue, Job("C", "start"))  # 도는 작업은 max_queue에 들지 않는다
    assert queue.pending == 2


def test_slot_is_returned_when_leaving_with_exception() -> None:
    queue = MemoryJobQueue(1)
    with pytest.raises(ValueError):
        with queue.slot():
            raise ValueError("운영 DB 쓰기 실패")
    assert queue.pending == 0
    put(queue, Job("A", "start"))
    assert queue.pending == 1


def test_one_job_per_slot() -> None:
    queue = MemoryJobQueue(5)
    with queue.slot() as submit:
        submit(Job("A", "start"))
        with pytest.raises(RuntimeError, match="자리 하나에 작업 하나"):
            submit(Job("B", "start"))
    assert queue.pending == 1


def test_closed_queue_refuses_slots_but_drains_remaining_jobs() -> None:
    queue = MemoryJobQueue(5)
    a = Job("A", "start")
    put(queue, a)
    queue.close()
    with pytest.raises(QueueClosed):
        with queue.slot():
            pass
    assert issubclass(QueueClosed, RuntimeError)  # 이전 실행기와 같은 예외 계열(라우트·테스트 호환)
    assert queue.take(block=True) is a  # 닫혀도 남은 작업은 꺼낸다
    queue.done(a)
    assert queue.take(block=True) is None  # 닫히고 비면 기다리지 않는다


def test_done_for_job_not_taken_is_an_error() -> None:
    queue = MemoryJobQueue(5)
    a = Job("A", "start")
    with pytest.raises(RuntimeError):
        queue.done(a)
    put(queue, a)
    with pytest.raises(RuntimeError):
        queue.done(a)  # 넣었지만 꺼내지 않았다
    twin = Job("A", "start")  # 값이 같아도 꺼낸 그 작업이 아니면 오류
    assert queue.take(block=False) is a and twin == a
    with pytest.raises(RuntimeError):
        queue.done(twin)
    queue.done(a)
    with pytest.raises(RuntimeError):
        queue.done(a)  # 두 번


def test_enqueued_at_is_monotonic_and_ignored_in_equality() -> None:
    first, second = Job("A", "start"), Job("A", "start")
    assert first == second and second.enqueued_at >= first.enqueued_at


def blocked_take(queue: MemoryJobQueue) -> tuple[threading.Thread, list[Job | None], threading.Event]:
    """다른 스레드에서 take(block=True). 들어가기 직전에 Event를 켠다."""
    out: list[Job | None] = []
    entering = threading.Event()

    def run() -> None:
        entering.set()
        out.append(queue.take(block=True))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert entering.wait(FAIL_AFTER)
    return thread, out, entering


@pytest.mark.parametrize("wake", ["submit", "done", "close"])
def test_blocking_take_wakes_on_submit_done_and_close(wake: str) -> None:
    queue = MemoryJobQueue(5)
    a1, a2 = Job("A", "start"), Job("A", "retry")
    actions: dict[str, Callable[[], None]] = {
        "submit": lambda: put(queue, Job("B", "start")),
        "done": lambda: queue.done(a1),
        "close": queue.close,
    }
    if wake == "done":
        put(queue, a1, a2)
        assert queue.take(block=False) is a1  # A2는 A1이 끝날 때까지 꺼낼 수 없다
    thread, out, _ = blocked_take(queue)
    actions[wake]()
    thread.join(FAIL_AFTER)
    assert not thread.is_alive()
    expected = {"submit": "B", "done": "A", "close": None}[wake]
    got = out[0]
    assert (got.review_id if got else None) == expected
    if wake == "done":
        assert got is a2


def test_blocking_take_after_close_waits_for_reserved_slot() -> None:
    """닫기 전에 잡은 자리의 작업은 닫힌 뒤에 넣어도 실행기가 꺼낸다(작업이 버려지지 않는다)."""
    queue = MemoryJobQueue(5)
    with queue.slot() as submit:
        queue.close()
        thread, out, _ = blocked_take(queue)
        assert thread.is_alive()
        submit(Job("A", "start"))
    thread.join(FAIL_AFTER)
    assert not thread.is_alive() and out[0] is not None and out[0].review_id == "A"
