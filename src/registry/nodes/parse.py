"""01 parse. 문서를 블록으로 나누고 규칙 버전을 State에 고정한다(PRD 7절).

입력에 ontology_version이 있으면(여러 부품 문서의 후보, CR-012 M5) 그 버전을, 없으면 현재 버전을 고정한다.
입력에 candidate_block_ids가 있으면 파일 전체를 읽은 뒤 이 후보의 블록과 공통 블록만 원문 순서로 남긴다(M6).

파서는 context의 레지스트리(DocParser)로 고른다. 읽을 수 없거나 상한을 넘은 문서는 ParseError(재시도하지 않는 오류)로
그래프를 멈추고, 실행한 쪽(service.py)이 status=failed와 이유를 기록한다.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.parsing.base import ParseError
from registry.state import Block, PipelineState

log = logging.getLogger(__name__)


PLAN_MISMATCH = "문서 분할 기록과 원본이 맞지 않습니다"


def blocks_for_candidate(blocks: list[Block], state: PipelineState) -> list[Block]:
    """후보 자신의 블록과 공통 블록만 원문 순서로 남긴다. 기록한 id가 하나라도 원본에 없으면 ParseError."""
    wanted = set(state.get("candidate_block_ids") or []) | set(state.get("common_block_ids") or [])
    if not wanted <= {b["block_id"] for b in blocks}:
        raise ParseError(PLAN_MISMATCH)
    return [b for b in blocks if b["block_id"] in wanted]


def parse(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    blocks = require(ctx.parsers, "parsers").parse(Path(state["source_path"]))
    if state.get("candidate_block_ids"):
        blocks = blocks_for_candidate(blocks, state)
    ontology = require(ctx.ontology, "ontology")
    version = state.get("ontology_version") or ontology.current_version()
    ontology.load(version)  # 고정할 버전의 스냅샷이 실제로 있는지 확인한다(없으면 OntologyVersionNotFound)
    log.info("parse: 블록 %d개, 규칙 버전 %s", len(blocks), version)
    return {"blocks": blocks, "ontology_version": version}
