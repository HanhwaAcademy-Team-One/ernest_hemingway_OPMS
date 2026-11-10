"""챗봇 LLM 호출 추적(PRD-chatbot 7절). 추적 코드는 이 파일 한 곳에 둔다(자체 로그로 바꿀 때 어댑터만 교체).

- 켜짐 조건: ChatSettings.tracing.enabled 이고 환경변수 LANGSMITH_TRACING이 참일 때만. 하나라도 꺼져 있으면 이 챗봇 호출은 기록하지 않는다
  (전역 LANGSMITH_TRACING이 켜져 있어도 scope()가 tracing_context(enabled=False)로 막는다).
- 켜지면 전용 프로젝트(tracing.project)로 질문·계획·답을 기록하되, masked_keys의 값은 "[masked]"로 바꾼다.
  LangSmith 클라이언트의 hide_inputs·hide_outputs에 mask_payload를 연결한다(입력·출력 payload 둘 다).
- 업로드 문서 원문과 문서에서 읽은 협력사 품번은 챗봇 경로에 들어오지 않고, 들어와도 masked_keys가 가린다.
- 네트워크는 켜진 뒤 첫 LLM 호출 때 LangSmith 클라이언트가 쓴다. 이 파일을 import하거나 꺼진 상태로 쓰는 것은 네트워크와 무관하다.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager
from typing import Any, Protocol

from langchain_core.callbacks import BaseCallbackHandler

from registry.chat.settings import ChatTracingSettings

MASK = "[masked]"
TRUTHY = frozenset({"true", "1", "yes", "on"})
TRACING_ENV = "LANGSMITH_TRACING"


def mask_payload(obj: Any, keys: Iterable[str]) -> Any:
    """중첩 dict·list를 재귀로 돌며 keys에 든 키(대소문자 무시)의 값을 "[masked]"로 바꾼 새 객체를 돌려준다. 원본은 바꾸지 않는다.

    문자열 안에 JSON 조각("key": "값")으로 들어간 경우(프롬프트 본문)도 같은 키면 값을 가린다.
    """
    names = [k for k in keys if k]
    if not names:
        return obj
    folded = {k.casefold() for k in names}
    pattern = re.compile(r'("(?:' + "|".join(re.escape(k) for k in names) + r')"\s*:\s*)("(?:[^"\\]|\\.)*"|[^\s,}\]]+)', re.I)
    return _mask(obj, folded, pattern)


def _mask(obj: Any, folded: set[str], pattern: re.Pattern[str]) -> Any:
    if isinstance(obj, Mapping):
        return {k: MASK if isinstance(k, str) and k.casefold() in folded else _mask(v, folded, pattern)
                for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_mask(v, folded, pattern) for v in obj]
    if isinstance(obj, str):
        return pattern.sub(lambda m: f'{m.group(1)}"{MASK}"', obj)
    return obj


def tracing_requested(cfg: ChatTracingSettings, environ: Mapping[str, str]) -> bool:
    """설정과 환경변수가 모두 켜졌는가."""
    return cfg.enabled and environ.get(TRACING_ENV, "").strip().casefold() in TRUTHY


class ChatTracer(Protocol):
    """서비스가 쓰는 추적 어댑터. 호출 config에 callbacks()를 넣고, 질문 하나의 처리를 scope() 안에서 한다."""

    def callbacks(self) -> list[BaseCallbackHandler]: ...

    def scope(self) -> AbstractContextManager[None]: ...


def _tracing_context(**kwargs: Any) -> AbstractContextManager[None]:
    from langsmith.run_helpers import tracing_context

    return tracing_context(**kwargs)


class NullTracer:
    """기록하지 않는다. 전역 LANGSMITH_TRACING이 켜져 있어도 이 호출은 기록하지 않게 막는다."""

    def callbacks(self) -> list[BaseCallbackHandler]:
        return []

    def scope(self) -> AbstractContextManager[None]:
        return _tracing_context(enabled=False)


class LangSmithTracer:
    """전용 프로젝트로 기록하고, masked_keys의 값을 가린다. 클라이언트는 처음 필요할 때 만든다(client_factory는 테스트용)."""

    def __init__(self, cfg: ChatTracingSettings,
                 client_factory: Callable[[Callable[[dict], dict], Callable[[dict], dict]], Any] | None = None) -> None:
        self.cfg = cfg
        self._factory = client_factory or _default_client
        self._client: Any = None
        self._lock = threading.Lock()  # 실행기 스레드 여럿이 처음 동시에 부를 때 클라이언트를 하나만 만든다

    def hide(self, payload: dict) -> dict:
        """LangSmith 클라이언트의 hide_inputs·hide_outputs에 연결하는 함수."""
        return mask_payload(payload, self.cfg.masked_keys)

    def client(self) -> Any:
        with self._lock:
            if self._client is None:
                self._client = self._factory(self.hide, self.hide)
            return self._client

    def callbacks(self) -> list[BaseCallbackHandler]:
        from langchain_core.tracers.langchain import LangChainTracer

        return [LangChainTracer(project_name=self.cfg.project, client=self.client())]

    def scope(self) -> AbstractContextManager[None]:
        return _tracing_context(enabled=True, project_name=self.cfg.project, client=self.client())


def _default_client(hide_inputs: Callable[[dict], dict], hide_outputs: Callable[[dict], dict]) -> Any:
    from langsmith import Client

    return Client(hide_inputs=hide_inputs, hide_outputs=hide_outputs)


def build_tracer(cfg: ChatTracingSettings, environ: Mapping[str, str]) -> ChatTracer:
    """설정과 환경변수가 모두 켜졌을 때만 LangSmithTracer, 아니면 NullTracer."""
    return LangSmithTracer(cfg) if tracing_requested(cfg, environ) else NullTracer()
