"""01 parse. Step 1 스텁: 고정 블록을 주고 현재 규칙 버전을 고정한다. 실제 파서는 Step 4."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.state import Block, PipelineState

STUB_BLOCKS: list[Block] = [
    {"block_id": "b1", "kind": "text", "text": "스텁 사양서", "page": None, "sheet": None, "cell": None},
    {"block_id": "b2", "kind": "text", "text": "BOLT, HEX M8-30 SUS304", "page": None, "sheet": None, "cell": None},
]


def parse(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ontology = require(resolve_context(runtime).ontology, "ontology")
    return {"blocks": [Block(**b) for b in STUB_BLOCKS], "ontology_version": ontology.current_version()}
