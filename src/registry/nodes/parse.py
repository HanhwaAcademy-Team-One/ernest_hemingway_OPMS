"""01 parse. 문서를 블록으로 나누고 현재 규칙 버전을 State에 고정한다(PRD 7절).

파서는 context의 레지스트리(DocParser)로 고른다. 읽을 수 없거나 상한을 넘은 문서는 ParseError(재시도하지 않는 오류)로
그래프를 멈추고, 실행한 쪽(service.py)이 status=failed와 이유를 기록한다.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.state import PipelineState

log = logging.getLogger(__name__)


def parse(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    blocks = require(ctx.parsers, "parsers").parse(Path(state["source_path"]))
    ontology = require(ctx.ontology, "ontology")
    version = ontology.current_version()
    ontology.load(version)  # 고정할 버전의 스냅샷이 실제로 있는지 확인한다(없으면 OntologyVersionNotFound)
    log.info("parse: 블록 %d개, 규칙 버전 %s", len(blocks), version)
    return {"blocks": blocks, "ontology_version": version}
