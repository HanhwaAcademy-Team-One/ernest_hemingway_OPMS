from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from registry import context as context_module
from registry.config import Settings
from registry.context import RegistryContext, resolve_context
from registry.graph import NODES, build_graph, graph


def test_registered_graph_has_ten_nodes() -> None:
    assert set(NODES) <= set(graph.get_graph().nodes)
    assert len(NODES) == 10


def test_resolve_context_uses_injected_context(settings: Settings) -> None:
    ctx = RegistryContext(settings=settings, register_mode="dry_run")
    assert resolve_context(SimpleNamespace(context=ctx)) is ctx  # type: ignore[arg-type]


@pytest.mark.parametrize("given", [None, RegistryContext()])  # RegistryContext()는 langgraph dev의 context={}
def test_empty_context_falls_back_to_default(settings: Settings, monkeypatch: pytest.MonkeyPatch, given: Any) -> None:
    fallback = RegistryContext(settings=settings, review_mode="auto")
    monkeypatch.setattr(context_module, "_default_context", lambda: fallback)
    assert resolve_context(SimpleNamespace(context=given)) is fallback  # type: ignore[arg-type]


def test_node_overrides_replace_node() -> None:
    builder = build_graph(node_overrides={"dedupe": lambda state: {"duplicates": []}})
    assert builder.nodes["dedupe"].runnable is not None


def test_node_overrides_reject_unknown_node() -> None:
    with pytest.raises(KeyError):
        build_graph(node_overrides={"nope": lambda state: {}})
