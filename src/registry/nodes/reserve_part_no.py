"""09 reserve_part_no. Step 1 스텁: link_to면 그 품번, 아니면 고정 예약 품번. 실제 검사·예약은 Step 8."""

from __future__ import annotations

from typing import Any

from registry.state import PipelineState

STUB_PART_NO = "P-000000"


def reserve_part_no(state: PipelineState) -> dict[str, Any]:
    link_to = (state.get("decision") or {}).get("link_to")
    return {"part_no": link_to or STUB_PART_NO, "issues_by_stage": {"reserve": []}}
