"""챗봇 서비스 조립(PRD-chatbot 6·9절). 앱 조립부(api/app.py)가 부르는 한 곳이다.

- registry를 주지 않으면 기본 스킬 21개(registry.chat.skills.build_default_registry)를 쓴다. 그 함수는 스킬 구현 쪽이 채운다.
- tracer를 주지 않으면 설정(tracing.enabled)과 환경변수(LANGSMITH_TRACING)가 모두 켜졌을 때만 LangSmith로 기록한다.
- LLM은 호출하는 쪽이 만든다(운영: llm.get_chat_llm, 데모: demo_llm.DemoChatLLM).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from datetime import datetime

from registry.chat.service import ChatService
from registry.chat.settings import ChatSettings
from registry.chat.skills.registry import SkillRegistry
from registry.chat.source import ChatReadSource
from registry.chat.tracing import ChatTracer, build_tracer
from registry.llm.client import LLM


def default_registry() -> SkillRegistry:
    """기본 스킬 21개 등록부. 스킬 구현 모듈은 필요할 때 읽는다(이 파일을 import하는 것만으로 스킬 구현에 묶이지 않게)."""
    from registry.chat.skills import build_default_registry

    return build_default_registry()


def build_chat_service(*, source: ChatReadSource, llm: LLM, settings: ChatSettings,
                       registry: SkillRegistry | None = None, clock: Callable[[], datetime] | None = None,
                       tracer: ChatTracer | None = None, environ: Mapping[str, str] | None = None) -> ChatService:
    """ChatService를 조립한다. environ은 추적 켜짐 판단에 쓰는 환경변수(기본 os.environ, 테스트가 넘긴다)."""
    if tracer is None:
        tracer = build_tracer(settings.tracing, os.environ if environ is None else environ)
    return ChatService(registry if registry is not None else default_registry(), settings, llm, source,
                       clock=clock, tracer=tracer)
