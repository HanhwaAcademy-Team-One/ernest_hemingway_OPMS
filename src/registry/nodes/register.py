"""10 register. Step 1 스텁: register_mode에 맞게 결과만 채운다. 실제 등록은 Step 8."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, resolve_context
from registry.state import PipelineState


def register(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    if resolve_context(runtime).register_mode == "dry_run":
        return {"register_outcome": "dry_run", "issues_by_stage": {"register": []}}
    return {"register_outcome": "committed", "status": "registered", "issues_by_stage": {"register": []}}
