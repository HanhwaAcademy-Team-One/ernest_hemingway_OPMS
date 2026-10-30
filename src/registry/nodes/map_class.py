"""02 map_class. Step 1 스텁: 스냅샷의 첫 리프 클래스를 고정 점수로 고른다. 실제 매핑은 Step 5."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.state import PipelineState

STUB_CONFIDENCE = 0.9


def map_class(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    snapshot = require(resolve_context(runtime).ontology, "ontology").load(state["ontology_version"])
    leaves = snapshot.leaf_classes()
    chosen = leaves[0]["class_code"]
    return {
        "class_candidates": [{"class_code": c["class_code"], "label": c["label"],
                              "rank_score": 1.0 if c["class_code"] == chosen else 0.0} for c in leaves],
        "class_code": chosen,
        "class_confidence": STUB_CONFIDENCE,
        "class_signals": {"direct_term": True, "distinguishing_ok": True, "competing": [], "sibling_evidence": []},
        "class_reason": "스텁 매핑",
        "issues_by_stage": {"map_class": []},
    }
