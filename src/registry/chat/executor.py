"""챗봇 실행기(PRD-chatbot 8절). 질문 처리를 전용 스레드 풀에서 돌려 요청 스레드와 파이프라인 실행기를 붙잡지 않는다.

- 전용 ThreadPoolExecutor(max_workers=max_concurrency, thread_name_prefix="registry-chat"). 파이프라인 Runner 스레드·작업 큐와 공유하지 않는다
- 입장 제한: 실행 중 + 대기 수가 max_concurrency + queue_size이면 기다리지 않고 ChatBusy. 입장 카운터는 락 하나로 지킨다.
  자리는 일이 끝났을 때(또는 시작 전에 취소됐을 때) done 콜백이 정확히 한 번 놓는다. 시간 초과로 호출자가 포기한 일도
  스레드에서 도는 동안에는 자리를 차지한다(스레드는 실제로 쓰이고 있다)
- 제한 시간(question_timeout_seconds)은 입장 때부터 센다(대기열에서 기다린 시간 포함). 넘으면 ChatTimeout이고, 아직 시작하지 않은 일은 취소한다
- run_async는 이벤트 루프를 막지 않는다(wrap_future로 풀의 일을 기다린다). inline=True(테스트·동기 모드)면 호출 스레드에서 즉시 실행하고
  입장 제한·제한 시간을 적용하지 않는다
- close()는 lifespan 종료 때 Runner.close()보다 먼저 부른다. 닫힌 뒤의 입장은 ChatDisabled(API 503 CHAT_DISABLED)다
규칙(어떤 질문을 받는지, 무엇을 답하는지)은 모른다. 일(fn)은 호출자가 넘긴다.
"""

from __future__ import annotations

import asyncio
import math
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait

from registry.chat.errors import ChatBusy, ChatDisabled, ChatTimeout
from registry.chat.settings import ChatExecutorSettings

THREAD_NAME_PREFIX = "registry-chat"


class ChatExecutor:
    def __init__(self, settings: ChatExecutorSettings, *, inline: bool = False) -> None:
        self._settings = settings
        self._inline = inline
        self._limit = settings.max_concurrency + settings.queue_size  # 실행 중 + 대기 수의 상한
        self._lock = threading.Lock()  # _admitted·_closed를 지킨다
        self._admitted = 0  # 실행 중 + 대기 중인 일의 수
        self._closed = False
        self._pool: ThreadPoolExecutor | None = None if inline else ThreadPoolExecutor(
            max_workers=settings.max_concurrency, thread_name_prefix=THREAD_NAME_PREFIX)

    @property
    def in_flight(self) -> int:
        """지금 실행 중이거나 기다리는 일의 수(입장 카운터)."""
        with self._lock:
            return self._admitted

    @property
    def retry_after_seconds(self) -> int:
        """429 Retry-After 값. 자리는 늦어도 질문 제한 시간 안에 빈다(올림)."""
        return math.ceil(self._settings.question_timeout_seconds)

    def submit[T](self, fn: Callable[[], T]) -> Future[T]:
        """풀에 일을 넣는다(비동기 입장). 자리가 없으면 ChatBusy, 닫혔으면 ChatDisabled. 인라인이면 지금 실행한 결과를 담아 돌려준다."""
        if self._inline:
            return self._submit_inline(fn)
        with self._lock:
            if self._closed or self._pool is None:
                raise ChatDisabled("챗봇 실행기가 닫혔다")
            if self._admitted >= self._limit:
                raise ChatBusy(f"챗봇 동시 처리 상한({self._limit})에 걸렸다")
            self._admitted += 1
            try:
                future = self._pool.submit(fn)
            except RuntimeError as exc:  # 풀이 이미 shutdown 중이다(close와의 경합)
                self._admitted -= 1
                raise ChatDisabled("챗봇 실행기가 닫혔다") from exc
        future.add_done_callback(self._release)  # 락 밖에서 건다: 이미 끝났으면 콜백이 바로 락을 잡는다
        return future

    def run[T](self, fn: Callable[[], T]) -> T:
        """동기 실행(스레드 풀 + 제한 시간). 일이 던진 예외는 그대로 올리고, 제한 시간 초과만 ChatTimeout이다."""
        future = self.submit(fn)
        if self._inline:
            return future.result()
        done, _ = wait({future}, timeout=self._settings.question_timeout_seconds)
        if not done:
            future.cancel()  # 아직 시작하지 않았으면 대기열에서 뺀다. 이미 도는 일은 끝날 때 자리를 놓는다
            raise ChatTimeout("챗봇 질문이 제한 시간을 넘었다")
        return future.result()  # 일이 던진 TimeoutError도 ChatTimeout과 섞이지 않고 그대로 올라간다

    async def run_async[T](self, fn: Callable[[], T]) -> T:
        """요청 스레드(이벤트 루프)를 붙잡지 않고 기다린다. 호출자가 취소되면 시작 전의 일도 취소한다."""
        future = self.submit(fn)
        if self._inline:
            return future.result()
        waiting = asyncio.wrap_future(future)
        try:
            done, _ = await asyncio.wait({waiting}, timeout=self._settings.question_timeout_seconds)
        except BaseException:  # 호출자 취소(클라이언트 끊김)
            waiting.cancel()
            raise
        if not done:
            waiting.cancel()  # 아직 시작하지 않은 일은 취소된다(concurrent Future로 전파)
            raise ChatTimeout("챗봇 질문이 제한 시간을 넘었다")
        return waiting.result()  # 일이 던진 TimeoutError도 ChatTimeout과 섞이지 않고 그대로 올라간다

    def close(self, *, wait: bool = True) -> None:
        """새 입장을 막고 풀을 닫는다. 시작하지 않은 일은 취소하고, wait면 도는 일이 끝나기를 기다린다. 여러 번 불러도 된다."""
        with self._lock:
            self._closed = True
            pool = self._pool
        if pool is not None:
            pool.shutdown(wait=wait, cancel_futures=True)

    def _release(self, _future: Future[object]) -> None:
        with self._lock:
            self._admitted -= 1

    def _submit_inline[T](self, fn: Callable[[], T]) -> Future[T]:
        with self._lock:
            if self._closed:
                raise ChatDisabled("챗봇 실행기가 닫혔다")
        future: Future[T] = Future()
        try:
            future.set_result(fn())
        except Exception as exc:  # 호출자가 result()에서 같은 예외를 받는다
            future.set_exception(exc)
        return future
