"""챗봇 실행기 부하 확인(KAN-110, PRD-chatbot 8절). 기본 실행에서 빠진다: `uv run pytest -q -m load tests/load`.
LLM·Docker·네트워크 없이 돈다(데모 백엔드: GoldLibrary, 파일 SQLite 운영 DB, 실제 스레드 모드 실행기, 실제 스레드 풀 챗봇 실행기).

실제 스레드 경합이라 순서를 단언하지 않는다(순서는 tests/unit/test_chat_executor.py의 Event 시험이 맡는다). 순서와 무관한 결과만 본다:
- 입장 폭주: 일이 풀리기 전에 40개가 동시에 들어오면 입장은 정확히 max_concurrency + queue_size개, 나머지는 ChatBusy다.
  동시에 도는 일은 max_concurrency를 넘지 않고, 모두 끝나면 입장 카운터가 0이다
- 읽기 공존: 파이프라인 실행기 작업 스레드(2·4)가 사양서 8건을 처리하는 동안 챗봇 풀 스레드가 같은 운영 DB·제품 저장소를 읽는다.
  모든 읽기가 오류 없이 끝나고, 값은 어느 시점에 읽어도 성립하는 불변식(부품 수 3, 문서 수 <= 올린 수)을 지킨다.
  끝난 뒤(실행기 close 후) 읽은 값은 처리 결과와 같다(문서 8건, 실패 0)
"""

from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

import pytest

from registry.api.chat_source import ApiChatReadSource
from registry.chat.errors import ChatBusy
from registry.chat.executor import ChatExecutor
from registry.chat.settings import ChatExecutorSettings
from registry.context import build_backend
from registry.contract_examples import chat_out_found
from registry.contracts import ChatAskIn, ChatAskOut, ReviewQueueQuery
from tests.gold.conftest import REVIEW_SPECS
from tests.load.test_runner_concurrency import demo_settings, fan_out, serving, upload_and_process

pytestmark = pytest.mark.load

WAIT = 30.0  # Event·join 안전 시한(초). 정상 경로에서는 곧바로 풀린다
CLIENTS = 40  # 동시에 입장을 시도하는 요청 스레드 수
ASKS = 80  # 읽기 공존 시험에서 던지는 질문 수
CLIENT_THREADS = 12
SEED_PARTS = 3  # data/seed/parts.yaml
EXECUTOR = ChatExecutorSettings(max_concurrency=4, queue_size=8, question_timeout_seconds=30.0)
QUESTION = ChatAskIn(question="검토 대기 중인 건이 몇 건이야?")


@dataclass
class Gauge:
    """동시에 도는 일의 수와 최댓값."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    running: int = 0
    peak: int = 0

    def enter(self) -> None:
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)

    def leave(self) -> None:
        with self.lock:
            self.running -= 1


def test_admission_storm_admits_exactly_the_limit_and_never_exceeds_the_pool() -> None:
    executor = ChatExecutor(EXECUTOR)
    limit = EXECUTOR.max_concurrency + EXECUTOR.queue_size
    gauge, release = Gauge(), threading.Event()
    start = threading.Barrier(CLIENTS)
    futures: list[Future[str]] = []
    busy: list[ChatBusy] = []
    guard = threading.Lock()

    def job() -> str:
        gauge.enter()
        try:
            assert release.wait(WAIT)  # 모든 입장 시도가 끝난 뒤에야 풀린다: 입장 수는 순서와 무관하게 정해진다
            return "done"
        finally:
            gauge.leave()

    def client() -> None:
        start.wait(WAIT)
        try:
            future = executor.submit(job)
        except ChatBusy as exc:
            with guard:
                busy.append(exc)
            return
        with guard:
            futures.append(future)

    threads = [threading.Thread(target=client) for _ in range(CLIENTS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    try:
        assert len(futures) == limit and len(busy) == CLIENTS - limit
        assert executor.in_flight == limit
    finally:
        release.set()
    assert [f.result(WAIT) for f in futures] == ["done"] * limit
    executor.close()
    assert executor.in_flight == 0
    assert gauge.peak <= EXECUTOR.max_concurrency and gauge.running == 0


class ReadingChat:
    """ChatService 대신 읽기 통로를 실제로 읽는 duck-typed 서비스. 불변식 위반을 모아 둔다."""

    def __init__(self, source: ApiChatReadSource, total_docs: int, gauge: Gauge) -> None:
        self.source, self.total_docs, self.gauge = source, total_docs, gauge
        self.violations: list[str] = []
        self.out = ChatAskOut.model_validate(chat_out_found())

    def ask(self, body: ChatAskIn) -> ChatAskOut:
        self.gauge.enter()
        try:
            parts = self.source.parts(q=None, class_code=None, page=1, size=20)
            queue = self.source.review_queue(ReviewQueueQuery())
            docs = self.source.documents(status=None, plan_state=None, page=1, size=20)
            tree = self.source.classes()
            if parts.total != SEED_PARTS or tree[0].part_count != SEED_PARTS:
                self.violations.append(f"부품 수 {parts.total}/{tree[0].part_count}")
            if docs.total > self.total_docs or queue.total > docs.total:
                self.violations.append(f"문서 {docs.total}, 검토 대기 {queue.total}")
            return self.out
        finally:
            self.gauge.leave()


@pytest.mark.parametrize("workers", [2, 4])
def test_chat_reads_coexist_with_the_running_pipeline(workers: int) -> None:
    settings = demo_settings(workers)
    backend = build_backend(settings)
    total = len(REVIEW_SPECS)
    chat_executor = ChatExecutor(EXECUTOR)
    gauge = Gauge()
    results: list[ChatAskOut | ChatBusy] = []
    try:
        with serving(backend, settings, max_queue=total, sync=False) as api:
            chat = ReadingChat(ApiChatReadSource(api.services), total, gauge)
            docs = fan_out(workers, list(REVIEW_SPECS), lambda stem: upload_and_process(api, stem))  # 작업 스레드가 돌기 시작한다

            def ask(_: int) -> ChatAskOut | ChatBusy:
                try:
                    return chat_executor.run(lambda: chat.ask(QUESTION))
                except ChatBusy as exc:
                    return exc

            with ThreadPoolExecutor(max_workers=CLIENT_THREADS, thread_name_prefix="load-chat-client") as pool:
                results = list(pool.map(ask, range(ASKS)))
        # serving을 나오면 실행기가 남은 작업을 모두 돌리고 닫혔다. 이제부터는 처리가 끝난 값이다
        chat_executor.close()
        assert len(results) == ASKS
        answered = [r for r in results if isinstance(r, ChatAskOut)]
        assert answered and len(answered) + sum(isinstance(r, ChatBusy) for r in results) == ASKS
        assert chat.violations == []  # 읽기 중 값이 어긋나거나 읽기가 실패하면 여기 또는 위 map에서 예외로 드러난다
        assert gauge.peak <= EXECUTOR.max_concurrency and chat_executor.in_flight == 0
        with serving(backend, settings, max_queue=1, sync=True) as api:
            after = ApiChatReadSource(api.services)
            assert after.documents(status=None, plan_state=None, page=1, size=20).total == total
            assert after.documents(status="failed", plan_state=None, page=1, size=20).total == 0
            assert {d.review_id for d in docs} == {
                d.review_id for d in after.documents(status=None, plan_state=None, page=1, size=20).items}
    finally:
        chat_executor.close(wait=False)
        backend.close()

