"""05 validate. Step 1 스텁: 이슈와 재추출 대상이 없다. 실제 검증은 Step 6."""

from __future__ import annotations

from typing import Any

from registry.state import PipelineState


def validate(state: PipelineState) -> dict[str, Any]:
    return {"retry_targets": [], "issues_by_stage": {"validate": []}}
