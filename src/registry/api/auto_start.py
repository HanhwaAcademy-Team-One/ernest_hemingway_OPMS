"""시작 대기 문서 자동 시작(KAN-96). uploaded 문서를 대기열에 자리가 날 때 A-02와 같은 경로(requests.submit_start)로 넣는다.

판단은 하지 않는다. 시작할 수 있는지는 A-02와 같은 조건부 전이(service.claim_review)가 정하고, 진 문서(A-02·CLI가 먼저 시작)는
건너뛴다. 사람 작업 자리: 기다리는 작업(runner.pending, 사람 작업 포함)이 settings.api.auto_start.max_waiting보다 적을 때만 넣는다.
그래서 사람 작업 앞에 쌓이는 자동 시작 작업은 많아야 max_waiting건이다.
깨우기: 작업 끝(Runner._loop)·업로드(A-01·A-26)·서버 시작. 평소에는 신호만 기다리고(할 일이 없으면 운영 DB를 읽지 않는다),
회차가 오류로 끝났을 때만 retry_seconds 뒤에 다시 본다. 자리가 없어 못 넣은 문서는 기다리는 작업이 끝날 때의 신호가 잇는다.
실패한 문서(failed)는 다시 넣지 않는다(다시 처리는 사람이 A-02로 한다).
테스트는 스레드를 띄우지 않고 feed_once()를 직접 부른다(동기 모드 실행기와 함께).
"""

from __future__ import annotations

import logging
import threading

from registry import service
from registry.api import requests
from registry.api.deps import ApiServices
from registry.api.runner import QueueClosed, QueueFull
from registry.config import AutoStartSettings
from registry.context import require

log = logging.getLogger(__name__)


class AutoStarter:
    def __init__(self, svc: ApiServices, settings: AutoStartSettings) -> None:
        self.svc = svc
        self.settings = settings
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def wake(self) -> None:
        self._wake.set()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._wake.set()  # 켤 때 한 번 본다(서버가 꺼진 동안 남은 시작 대기 문서)
        self._thread = threading.Thread(target=self._loop, name="registry-auto-start", daemon=True)
        self._thread.start()

    def close(self) -> None:
        """실행기를 닫기 전에 부른다(닫힌 대기열에 넣지 않게). 도는 회차가 끝날 때까지 기다린다."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def _loop(self) -> None:
        timeout: float | None = None  # None: 신호가 올 때까지 기다린다
        while not self._stop.is_set():
            self._wake.wait(timeout)
            self._wake.clear()  # 넣는 동안 온 신호는 다음 회차가 받는다
            if self._stop.is_set():
                return
            try:
                self.feed_once()
                timeout = None
            except Exception:  # 오류로 끝난 회차는 신호가 없어도 다시 본다(넣기 실패 뒤 되돌린 uploaded 포함)
                log.exception("자동 시작 회차 실패(%s초 뒤 다시 본다)", self.settings.retry_seconds)
                timeout = self.settings.retry_seconds

    def feed_once(self) -> int:
        """자리가 있는 만큼 먼저 올린 시작 대기 문서부터 넣는다. 넣은 수를 돌려준다."""
        runner = self.svc.runner
        room = self.settings.max_waiting - runner.pending
        if room <= 0:
            return 0
        started = 0
        for task in require(self.svc.ctx.ops, "ops").oldest_uploaded(room):
            if runner.pending >= self.settings.max_waiting:  # 그사이 사람 작업이 들어왔다
                break
            try:
                requests.submit_start(self.svc, task)
            except service.ReviewBusy:  # A-02·CLI가 먼저 시작했다
                continue
            except (QueueFull, QueueClosed):
                break
            started += 1
        if started:
            log.info("시작 대기 문서 %d건을 자동으로 시작했다", started)
        return started
