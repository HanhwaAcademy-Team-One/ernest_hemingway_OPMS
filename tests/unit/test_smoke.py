from __future__ import annotations

import pytest

from registry import context as context_module
from registry.config import Settings
from registry.context import RegistryContext
from registry.graph import build_graph, graph


def test_registered_graph_compiles() -> None:
    assert "hello" in graph.get_graph().nodes


def test_hello_reads_injected_context(settings: Settings) -> None:
    ctx = RegistryContext(settings=settings, register_mode="dry_run")
    out = build_graph().compile().invoke({}, context=ctx)
    assert out["message"] == "hello"
    assert out["runtime"]["app_env"] == "test"
    assert out["runtime"]["register_mode"] == "dry_run"


def test_hello_falls_back_to_default_context(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    fallback = RegistryContext(settings=settings, review_mode="auto")
    monkeypatch.setattr(context_module, "_default_context", lambda: fallback)
    out = build_graph().compile().invoke({})
    assert out["runtime"]["review_mode"] == "auto"


def test_empty_context_from_studio_falls_back(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """langgraph dev는 context={}를 RegistryContext()로 만든다."""
    fallback = RegistryContext(settings=settings, register_mode="dry_run")
    monkeypatch.setattr(context_module, "_default_context", lambda: fallback)
    out = build_graph().compile().invoke({}, context=RegistryContext())
    assert out["runtime"]["register_mode"] == "dry_run"


def test_node_overrides_replace_hello() -> None:
    builder = build_graph(node_overrides={"hello": lambda state: {"message": "scenario"}})
    assert builder.compile().invoke({}) == {"message": "scenario"}


def test_node_overrides_reject_unknown_node() -> None:
    with pytest.raises(KeyError):
        build_graph(node_overrides={"nope": lambda state: {}})
