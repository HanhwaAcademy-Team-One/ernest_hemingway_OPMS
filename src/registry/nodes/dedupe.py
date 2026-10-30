"""06 dedupe. Step 1 스텁: 중복 후보가 없다. 실제 판정과 후보의 part_values(기존 품번 값) 조회는 Step 7."""

from __future__ import annotations

from typing import Any

from registry.state import PipelineState


def dedupe(state: PipelineState) -> dict[str, Any]:
    return {"duplicates": [], "issues_by_stage": {"dedupe": []}}
