"""시작 대기 문서 자동 시작(KAN-96, api/auto_start.py). 동기 실행기라 스레드를 띄우지 않고 feed_once()를 직접 부른다.

다른 쪽(A-02·CLI)이 먼저 이긴 순간은 운영 DB 메서드를 감싸 끼워 넣는다(sleep·스레드 타이밍 없음).
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import update

from registry.api.auto_start import AutoStarter
from registry.config import PROJECT_ROOT, AutoStartSettings
from registry.llm.gold_llm import GoldLLM
from registry.stores.ops_repo import SourceDocRow, TaskStatus
from tests.api_util import Api, ApiFactory, api_factory

GOLD = PROJECT_ROOT / "data" / "gold"
SPEC = "spec_01_hexbolt_clean"
DOC = b"# spec\n"
WAIT = 5.0  # 스레드 수명 주기 테스트가 신호를 기다리는 상한(초). 넘으면 실패다(타이밍에 기대는 단언이 아니다)


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def starter(api: Api, max_waiting: int = 2) -> AutoStarter:
    return AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=max_waiting, retry_seconds=30))


def upload(api: Api, name: str, *, at: str | None = None) -> str:
    """A-01로 올린다. at을 주면 업로드 시각을 그 값으로 바꾼다(초 단위라 같은 초에 올린 문서의 순서를 정한다)."""
    res = api.upload(name, data=DOC)
    assert res.status_code == 201, res.text
    review_id: str = res.json()["review_id"]
    if at is not None:
        task = api.ops.get_review_task(review_id)
        assert task is not None
        with api.ops.write_session() as s:
            s.execute(update(SourceDocRow).where(SourceDocRow.doc_id == task["doc_id"]).values(uploaded_at=at))
    return review_id


def status_of(api: Api, review_id: str) -> str:
    task = api.ops.get_review_task(review_id)
    assert task is not None
    return task["status"]


def set_status(api: Api, review_id: str, to: TaskStatus) -> None:
    assert api.ops.transition_review_task(review_id, from_={"uploaded"}, to=to, failed_reason="테스트")


# ---------------------------------------------------------------- feed_once


def test_starts_oldest_uploaded_first_up_to_max_waiting(api: Api) -> None:
    newest = upload(api, "c.md", at="2026-11-04T09:00:03")
    oldest = upload(api, "a.md", at="2026-11-04T09:00:01")
    middle = upload(api, "b.md", at="2026-11-04T09:00:02")
    assert starter(api, max_waiting=2).feed_once() == 2
    assert [status_of(api, r) for r in (oldest, middle, newest)] == ["processing", "processing", "uploaded"]
    assert api.services.runner.pending == 2


def test_waiting_jobs_at_max_waiting_start_nothing(api: Api) -> None:
    """기다리는 작업(사람 작업 포함)이 max_waiting이면 넣지 않는다(사람 작업 자리)."""
    first, second, third = (upload(api, n) for n in ("a.md", "b.md", "c.md"))
    for review_id in (first, second):  # 다른 요청(A-02)이 먼저 두 건을 넣었다
        task = api.ops.get_review_task(review_id)
        assert task is not None
        assert api.process(task["doc_id"]).status_code == 202
    assert starter(api, max_waiting=2).feed_once() == 0
    assert status_of(api, third) == "uploaded"


def test_only_uploaded_documents_are_started(api: Api) -> None:
    """실패한 문서는 다시 넣지 않는다(다시 처리는 사람이 A-02로 한다)."""
    failed = upload(api, "a.md")
    set_status(api, failed, "failed")
    waiting = upload(api, "b.md")
    assert starter(api).feed_once() == 1
    assert (status_of(api, failed), status_of(api, waiting)) == ("failed", "processing")
    assert api.services.runner.pending == 1


def test_document_another_side_started_first_is_skipped(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """목록을 읽은 뒤 진입 전에 다른 쪽(A-02·CLI)이 먼저 processing으로 바꿨으면 그 문서는 건너뛰고 다음 문서를 넣는다."""
    taken = upload(api, "a.md", at="2026-11-04T09:00:01")
    other = upload(api, "b.md", at="2026-11-04T09:00:02")
    real = api.ops.oldest_uploaded

    def read_then_lose(limit: int) -> list:  # type: ignore[type-arg]
        tasks = real(limit)
        set_status(api, taken, "processing")
        return tasks

    monkeypatch.setattr(api.ops, "oldest_uploaded", read_then_lose)
    assert starter(api).feed_once() == 1
    assert status_of(api, other) == "processing"
    assert api.services.runner.pending == 1  # 진 문서의 자리는 돌려줬다


def test_queue_full_stops_the_round_and_leaves_the_rest_uploaded(make: ApiFactory) -> None:
    api = make(max_queue=1)
    first = upload(api, "a.md", at="2026-11-04T09:00:01")
    second = upload(api, "b.md", at="2026-11-04T09:00:02")
    assert starter(api, max_waiting=2).feed_once() == 1
    assert (status_of(api, first), status_of(api, second)) == ("processing", "uploaded")


def test_nothing_to_start_reads_nothing_else(api: Api) -> None:
    assert starter(api).feed_once() == 0
    assert api.services.runner.pending == 0


def test_started_document_runs_like_a_02(make: ApiFactory) -> None:
    """자동 시작한 작업은 A-02와 같은 start 작업이다. 실행기가 돌리면 검토 대기까지 간다."""
    api = make(GoldLLM.from_file(GOLD / f"{SPEC}.llm.json"))
    res = api.upload(f"{SPEC}.md")
    assert res.status_code == 201, res.text
    review_id = res.json()["review_id"]
    assert starter(api).feed_once() == 1
    assert api.run() == 1
    assert status_of(api, review_id) == "in_review"


# ---------------------------------------------------------------- 깨우기(Runner.notify)


def test_uploads_notify_the_runner(api: Api) -> None:
    """A-01·A-26이 문서를 기록하면 실행기 알림을 보낸다(자동 시작이 깨어난다)."""
    calls: list[str] = []
    api.services.runner.subscribe(lambda: calls.append("wake"))
    upload(api, "a.md")
    folder = api.client.post("/api/v1/upload-batches", files=[("files", ("b.md", DOC, "application/octet-stream"))],
                             data={"paths": ["묶음/b.md"]})
    assert folder.status_code == 201, folder.text
    assert calls == ["wake", "wake"]


def test_rejected_upload_does_not_notify(api: Api) -> None:
    calls: list[str] = []
    api.services.runner.subscribe(lambda: calls.append("wake"))
    assert api.upload("a.pdf", data=b"%PDF-1.7").status_code == 415
    assert calls == []


def test_listener_failure_does_not_stop_the_others(api: Api) -> None:
    calls: list[str] = []

    def broken() -> None:
        raise RuntimeError("듣는 쪽 고장")

    api.services.runner.subscribe(broken)
    api.services.runner.subscribe(lambda: calls.append("wake"))
    api.services.runner.notify()  # 예외를 올리지 않는다
    assert calls == ["wake"]


# ---------------------------------------------------------------- 스레드 수명 주기


def test_start_runs_one_round_and_close_stops_the_thread(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """켤 때 한 번 돈다(서버가 꺼진 동안 남은 문서). close는 스레드를 끝낸다."""
    auto = starter(api)
    ran = threading.Event()
    monkeypatch.setattr(auto, "feed_once", lambda: ran.set() or 0)
    auto.start()
    assert ran.wait(WAIT)
    auto.close()
    assert not any(t.name == "registry-auto-start" and t.is_alive() for t in threading.enumerate())


def test_wake_runs_another_round(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    auto = starter(api)
    rounds: list[threading.Event] = [threading.Event(), threading.Event()]
    count = iter(rounds)
    monkeypatch.setattr(auto, "feed_once", lambda: next(count).set() or 0)
    auto.start()
    assert rounds[0].wait(WAIT)
    auto.wake()
    assert rounds[1].wait(WAIT)
    auto.close()


def test_failed_round_is_retried_without_a_signal(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """회차가 오류로 끝나면 신호가 없어도 retry_seconds 뒤에 다시 본다. 평소에는 신호만 기다린다."""
    auto = AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=2, retry_seconds=0.01))
    retried = threading.Event()
    calls: list[int] = []

    def flaky() -> int:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("운영 DB 오류")
        retried.set()
        return 0

    monkeypatch.setattr(auto, "feed_once", flaky)
    auto.start()
    assert retried.wait(WAIT)
    auto.close()
    assert len(calls) == 2  # 성공한 뒤에는 신호 없이 다시 돌지 않았다
