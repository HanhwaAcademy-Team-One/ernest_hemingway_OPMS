"""기다리지 않는 동시 처리 게이트(CR-006 H36·H45). 원본 내려받기(A-24·A-25·A-28)와 묶음 업로드(A-26)가 쓴다.

프로세스 하나 전제다(app.py). 자리가 없으면 GateBusy를 던지고 라우트 쪽에서 429로 바꾼다. try_enter가 돌려준 함수로 자리를 놓고,
그 함수는 여러 번 불러도 한 번만 놓는다(스트림 종료·연결 끊김·앞쪽 오류 경로가 겹쳐도 자리가 늘지 않는다).
"""

from __future__ import annotations

import threading
from collections.abc import Callable


class GateBusy(Exception):
    """자리가 없다. max_concurrent는 오류 details에 쓴다."""

    def __init__(self, max_concurrent: int) -> None:
        super().__init__(f"동시 처리 상한 {max_concurrent}에 걸렸다")
        self.max_concurrent = max_concurrent


class ConcurrencyGate:
    def __init__(self, max_concurrent: int) -> None:
        if max_concurrent <= 0:
            raise ValueError("max_concurrent는 1 이상이다")
        self.max_concurrent = max_concurrent
        self._slots = threading.BoundedSemaphore(max_concurrent)

    def try_enter(self) -> Callable[[], None]:
        """자리를 잡고, 놓는 함수를 돌려준다(한 번만 놓인다). 자리가 없으면 기다리지 않고 GateBusy."""
        if not self._slots.acquire(blocking=False):
            raise GateBusy(self.max_concurrent)
        lock = threading.Lock()
        held = [True]

        def release() -> None:
            with lock:
                if not held[0]:
                    return
                held[0] = False
            self._slots.release()

        return release
