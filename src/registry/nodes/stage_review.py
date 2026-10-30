"""07 stage_review. Step 1 스텁: 상태만 바꾼다. 운영 DB 기록(evidence·이벤트)은 Step 8."""

from __future__ import annotations

from typing import Any

from registry.state import PipelineState


def stage_review(state: PipelineState) -> dict[str, Any]:
    return {"status": "in_review"}
