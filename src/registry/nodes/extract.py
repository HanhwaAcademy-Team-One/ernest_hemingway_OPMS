"""03 extract. Step 1 스텁: 개념형은 첫 허용 개념, 그 외는 not_found로 채운다. 실제 추출은 Step 5."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.state import PipelineState, PropValue


def stub_value(spec: dict[str, Any]) -> PropValue:
    allowed = spec.get("allowed") or []
    value = allowed[0]["code"] if allowed else None
    return {
        "prop_key": spec["prop_key"], "value": value, "unit": None, "raw_value": value, "raw_unit": None,
        "candidates": None, "presence": "stated" if value is not None else "not_found",
        "evidence": {"raw_text": None, "block_id": None, "methods": ["llm"], "confidence": 0.0, "trace_id": None,
                     "note": "스텁 추출"},
    }


def extract(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    snapshot = require(resolve_context(runtime).ontology, "ontology").load(state["ontology_version"])
    specs = snapshot.property_specs(state.get("class_code") or "")
    targets = state.get("retry_targets") or []
    retry_count = int(state.get("retry_count") or 0) + (1 if targets else 0)
    props = {s["prop_key"]: stub_value(s) for s in specs if not targets or s["prop_key"] in targets}
    return {
        "property_specs": specs,
        "extracted": {**(state.get("extracted") or {}), **props} if targets else props,
        "extraction_attempts": [*(state.get("extraction_attempts") or []),
                                {"retry_count": retry_count, "props": props, "trace_id": None}],
        "doc_supplier_part_no": None,
        "retry_count": retry_count,
        "retry_targets": [],
        "issues_by_stage": {"extract": []},
    }
