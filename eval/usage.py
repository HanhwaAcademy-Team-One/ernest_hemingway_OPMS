"""KAN-113: 실행마다 LLM 호출 수·토큰·비용을 로컬 결과에 남긴다(LangSmith 없이도 처리 시간·토큰·비용을 비교할 수 있게).

토큰은 LangChain 콜백(on_llm_end)이 받은 응답의 usage_metadata에서 모은다. 그래프 실행 config의 callbacks로 넣으면
노드 안의 구조화 출력 호출까지 전해진다(같은 실행의 자식 runnable). 가짜 모델(테스트)은 응답에 사용량이 없어 0으로 남는다.

비용은 아래 단가표(100만 토큰당 USD, docs/DECISIONS.md '단가' 2026-11-02 가격표)로 계산한다. LangSmith 화면의 비용은 LangSmith의
단가표로 계산하므로 소수점 아래가 다를 수 있다. 단가표에 없는 모델은 비용을 None으로 둔다.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

# 모델 → (입력, 캐시 입력, 출력) 100만 토큰당 USD. 출처: docs/DECISIONS.md '단가'(2026-11-02 OpenAI 가격표, Standard)
PRICES_PER_MILLION: dict[str, tuple[float, float, float]] = {
    "gpt-6.1-sol": (2.00, 0.10, 10.00),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
}
TOKEN_KEYS = ("input_tokens", "output_tokens", "total_tokens", "cached_tokens", "reasoning_tokens")
MILLION = 1_000_000


class UsageRecorder(BaseCallbackHandler):
    """한 실행(사양서 1건)의 LLM 응답 수와 토큰 합계. evaluate가 여러 스레드에서 돌려도 실행마다 새로 만든다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls = 0
        self.tokens = dict.fromkeys(TOKEN_KEYS, 0)

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        usage = [getattr(g, "message", None) for gens in response.generations for g in gens]
        found = [u.usage_metadata for u in usage if u is not None and getattr(u, "usage_metadata", None)]
        with self._lock:
            self.calls += 1
            for meta in found:
                self.tokens["input_tokens"] += int(meta.get("input_tokens") or 0)
                self.tokens["output_tokens"] += int(meta.get("output_tokens") or 0)
                self.tokens["total_tokens"] += int(meta.get("total_tokens") or 0)
                self.tokens["cached_tokens"] += int((meta.get("input_token_details") or {}).get("cache_read") or 0)
                self.tokens["reasoning_tokens"] += int((meta.get("output_token_details") or {}).get("reasoning") or 0)

    def summary(self) -> dict[str, int]:
        with self._lock:
            return {"llm_calls": self.calls, **self.tokens}


def model_key(model: str) -> str:
    """'openai:gpt-6-luna' → 'gpt-6-luna'."""
    return model.split(":", 1)[-1]


def cost_usd(model: str, usage: Mapping[str, Any]) -> float | None:
    """단가표로 계산한 비용. 캐시 입력은 입력 토큰에 포함돼 있으므로 빼고 캐시 단가로 계산한다. 추론 토큰은 출력 토큰에 포함된다."""
    price = PRICES_PER_MILLION.get(model_key(model))
    if price is None:
        return None
    fresh = int(usage.get("input_tokens") or 0) - int(usage.get("cached_tokens") or 0)
    cached = int(usage.get("cached_tokens") or 0)
    out = int(usage.get("output_tokens") or 0)
    return (fresh * price[0] + cached * price[1] + out * price[2]) / MILLION
