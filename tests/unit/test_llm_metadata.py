"""LLM 호출 metadata(Step 9 단계별 지연): prompt·prompt_version, 추출은 retry_count(첫 추출 0, 재추출 1). State는 그대로."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import GoldLLM
from tests.unit.test_llm_retry_budget import STEM, make_ctx, run_spec01

GOLD = PROJECT_ROOT / "data" / "gold" / f"{STEM}.llm.json"


class RecordingLLM:
    """GoldLLM을 감싸 호출마다 config의 metadata를 남긴다."""

    def __init__(self, inner: GoldLLM) -> None:
        self.inner = inner
        self.calls: list[dict[str, Any]] = []

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        runnable = self.inner.with_structured_output(schema, **kwargs)

        def call(messages: Any, config: RunnableConfig) -> Any:
            meta = dict(config.get("metadata") or {})
            self.calls.append({k: meta.get(k) for k in ("prompt", "prompt_version", "retry_count") if k in meta})
            return runnable.invoke(messages)

        return RunnableLambda(call)


def test_extract_calls_carry_retry_count(tmp_path: Path) -> None:
    llm = RecordingLLM(GoldLLM.from_file(GOLD))
    result = run_spec01(make_ctx(llm, tmp_path))
    assert [c["prompt"] for c in llm.calls] == ["class_mapping", "extract", "extract"]
    assert "retry_count" not in llm.calls[0]  # 매핑에는 시도 번호가 없다
    assert [c["retry_count"] for c in llm.calls[1:]] == [0, 1]  # 첫 추출 0, 재추출 1
    assert all(c["prompt_version"] for c in llm.calls)
    # State의 시도 기록은 그대로(첫 시도 0, 재추출 1)
    assert [a["retry_count"] for a in result.state["extraction_attempts"]] == [0, 1]
    assert result.state["retry_count"] == 1
