"""LangSmith 추적 정보(PRD 12절). Evidence.trace_id는 값을 만든 LLM 호출이 속한 trace의 id다."""

from __future__ import annotations

from langsmith.run_helpers import get_current_run_tree


def current_trace_id() -> str | None:
    """지금 실행 중인 trace의 id. 추적이 꺼져 있으면 None."""
    run = get_current_run_tree()
    return str(run.trace_id) if run is not None else None
