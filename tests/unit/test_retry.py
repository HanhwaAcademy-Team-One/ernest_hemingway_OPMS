"""노드 재시도 정책(PRD 11절): LLM·저장소 노드만, 일시 오류만."""

from __future__ import annotations

import httpx
import neo4j.exceptions
import openai
import pytest
import sqlalchemy.exc
from langchain_core.exceptions import OutputParserException
from langgraph.types import RetryPolicy

from registry.config import get_settings
from registry.graph import build_graph
from registry.llm.client import LLMCallLimitExceeded
from registry.parsing.base import ParseError
from registry.retry import RETRY_NODES, is_transient


def test_policy_is_on_llm_and_store_nodes_only() -> None:
    builder = build_graph()
    with_policy = {name for name, spec in builder.nodes.items() if spec.retry_policy}
    assert with_policy == set(RETRY_NODES)
    assert "review" not in with_policy  # interrupt를 품은 노드는 재시도하지 않는다
    policy = builder.nodes["register"].retry_policy
    assert isinstance(policy, RetryPolicy) and policy.max_attempts == get_settings().retry.max_attempts


@pytest.mark.parametrize("exc", [neo4j.exceptions.ServiceUnavailable("down"), neo4j.exceptions.TransientError("lock"),
                                 sqlalchemy.exc.OperationalError("SELECT 1", {}, Exception("locked"))])
def test_transient_errors_are_retried(exc: Exception) -> None:
    assert is_transient(exc)


_REQ = httpx.Request("POST", "https://api.openai.com/v1/responses")


def _status(cls: type[openai.APIStatusError], code: int) -> openai.APIStatusError:
    return cls(f"{code}", response=httpx.Response(code, request=_REQ), body=None)


@pytest.mark.parametrize("exc", [openai.APITimeoutError(request=_REQ), openai.APIConnectionError(request=_REQ),
                                 _status(openai.RateLimitError, 429), _status(openai.InternalServerError, 500),
                                 _status(openai.InternalServerError, 503)],
                         ids=["timeout", "connection", "429", "500", "503"])
def test_llm_transient_errors_are_retried(exc: Exception) -> None:
    """LLM 쪽 재시도 대상은 타임아웃·연결·429·5xx뿐이다(T10)."""
    assert is_transient(exc)


@pytest.mark.parametrize("exc", [LLMCallLimitExceeded("4번째"), ParseError("too big"), KeyError("x"), ValueError("y"),
                                 _status(openai.BadRequestError, 400), _status(openai.AuthenticationError, 401),
                                 _status(openai.UnprocessableEntityError, 422),
                                 OutputParserException("스키마 불일치")])
def test_other_errors_are_not_retried(exc: Exception) -> None:
    """요청 오류(4xx)와 응답 내용 문제(스키마 불일치)는 '다시 물어보기'라 재시도하지 않고 호출 상한에 센다."""
    assert not is_transient(exc)
