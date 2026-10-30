"""04 normalize. Step 1 스텁: overrides > extracted를 병합만 한다. 실제 정규화는 Step 6."""

from __future__ import annotations

from typing import Any

from registry.state import PipelineState, PropValue


def _with_code(pv: PropValue) -> PropValue:
    evidence = pv["evidence"]
    methods = evidence["methods"] if "code" in evidence["methods"] else [*evidence["methods"], "code"]
    return {**pv, "evidence": {**evidence, "methods": methods}}


def normalize(state: PipelineState) -> dict[str, Any]:
    merged = {**(state.get("extracted") or {}), **(state.get("overrides") or {})}
    return {"normalized": {k: _with_code(v) for k, v in merged.items()}, "issues_by_stage": {"normalize": []}}
