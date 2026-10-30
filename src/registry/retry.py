"""노드 재시도 정책(PRD 11절). LLM 노드와 Neo4j·운영 DB를 쓰는 노드에 건다. 일시 오류만 재시도한다.

횟수·간격은 settings.retry. 재시도하는 예외는 여기 목록 하나다(일시 오류의 종류는 라이브러리가 정하므로 코드에 둔다).
재시도하지 않는 오류(ParseError, LLMCallLimitExceeded, 계약·규칙 오류 등)는 곧바로 그래프를 멈추고 failed로 기록된다.
"""

from __future__ import annotations

import neo4j.exceptions
import openai
import sqlalchemy.exc
from langgraph.types import RetryPolicy

from registry.config import RetrySettings

RETRY_NODES = frozenset({"map_class", "extract", "dedupe", "stage_review", "reserve_part_no", "register"})

TRANSIENT_ERRORS: tuple[type[Exception], ...] = (
    neo4j.exceptions.TransientError, neo4j.exceptions.ServiceUnavailable, neo4j.exceptions.SessionExpired,
    sqlalchemy.exc.OperationalError,
    openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError,
)


def is_transient(exc: Exception) -> bool:
    return isinstance(exc, TRANSIENT_ERRORS)


def node_retry_policy(cfg: RetrySettings) -> RetryPolicy:
    return RetryPolicy(initial_interval=cfg.initial_interval, backoff_factor=cfg.backoff, max_attempts=cfg.max_attempts,
                       retry_on=is_transient)
