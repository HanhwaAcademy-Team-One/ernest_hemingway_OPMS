"""노드 재시도 정책(PRD 11절): LLM·저장소 노드만, 일시 오류만."""

from __future__ import annotations

import neo4j.exceptions
import pytest
import sqlalchemy.exc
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


@pytest.mark.parametrize("exc", [LLMCallLimitExceeded("4번째"), ParseError("too big"), KeyError("x"), ValueError("y")])
def test_other_errors_are_not_retried(exc: Exception) -> None:
    assert not is_transient(exc)
