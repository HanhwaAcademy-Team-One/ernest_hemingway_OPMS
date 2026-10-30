"""LangGraph Runtime context. 구현체 조립은 build_context 한 곳에서만 한다(PRD 11절)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from langgraph.runtime import Runtime

from registry.config import RegisterMode, ReviewMode, Settings, get_settings
from registry.stores.neo4j_client import Neo4jClient


@dataclass(frozen=True, kw_only=True)
class RegistryContext:
    # 아직 구현되지 않은 의존성은 None이다. 각 Step에서 Protocol 타입과 구현체를 채운다
    ontology: Any = None  # OntologySource (Step 2b)
    products: Any = None  # ProductRepo (Step 7)
    ops: Any = None  # OpsRepo (Step 1)
    parsers: Any = None  # DocParser 레지스트리 (Step 4)
    llm: Any = None  # 채팅 모델 (Step 5)
    # langgraph dev는 context={}로 RegistryContext()를 만든다. 그래서 모든 필드에 기본값을 두고,
    # settings가 없는 context는 비어 있는 것으로 보고 resolve_context가 기본 context로 바꾼다
    settings: Settings | None = None
    review_mode: ReviewMode = "interrupt"
    register_mode: RegisterMode = "commit"
    # 저장소 구현체가 함께 쓰는 드라이버. 노드는 직접 쓰지 않는다(CLAUDE.md 원칙 9)
    neo4j: Neo4jClient | None = None


def build_context(settings: Settings) -> RegistryContext:
    return RegistryContext(
        settings=settings,
        review_mode=settings.REVIEW_MODE,
        register_mode=settings.REGISTER_MODE,
        neo4j=Neo4jClient.from_conn(settings.neo4j_conn("main")),
    )


@lru_cache(maxsize=1)
def _default_context() -> RegistryContext:
    return build_context(get_settings())


def resolve_context(runtime: Runtime[RegistryContext]) -> RegistryContext:
    """context가 비어 있으면(langgraph dev) 환경 변수로 만든 기본 context를 쓴다. 돌려준 context의 settings는 None이 아니다."""
    ctx = runtime.context
    return ctx if ctx is not None and ctx.settings is not None else _default_context()
