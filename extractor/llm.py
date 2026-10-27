"""LLM 호출 (설계안 12절): ChatOpenAI + Structured Outputs(JSON Schema, strict).

API 키는 환경변수 OPENAI_API_KEY(.env 가능)로만 읽는다.

[처음 보는 사람을 위한 설명]
- LangChain: 여러 LLM 회사의 API를 같은 방식으로 부르게 해 주는 라이브러리.
  ChatOpenAI는 그중 OpenAI용 클래스이고, invoke(메시지 목록)로 한 번 호출한다.
- SystemMessage / HumanMessage: 채팅 API의 역할 구분. System은 "너는 이런 규칙을 따른다"는 지시,
  Human은 실제 입력(여기서는 문서와 후보 목록을 JSON 문자열로 넣음)이다.
- Structured Outputs: 답의 JSON Schema(Pydantic 클래스에서 자동 생성)를 API에 함께 보내서,
  모델이 반드시 그 모양의 JSON만 내도록 강제하는 OpenAI 기능. strict=True면 스키마를 엄격히 지킨다.
- reasoning_effort: 추론 모델이 답하기 전에 얼마나 "생각"할지(none/low/medium/high).
  높을수록 느리고 비싸지만 어려운 문제에 나을 수 있다.
- 토큰: LLM이 글을 세는 단위(한글은 대략 1~2글자당 1토큰). 요금은 입력·출력 토큰 수로 매겨진다.
- 콜백(CallbackHandler): LangChain이 모델 호출 시작·끝에 자동으로 불러 주는 함수 모음.
  에이전트처럼 안에서 모델을 여러 번 부를 때, 호출마다 토큰과 시간을 기록하는 데 쓴다.
- .env: 비밀값(API 키 등)을 코드 밖 파일에 두는 관례. load_dotenv()가 읽어 환경변수로 올린다.
  .env는 Git에 올리지 않는다(.gitignore).
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from .schemas import ModelExecutionInfo

load_dotenv()

# 모델별 100만 토큰당 가격(USD). 가격이 바뀌면 이 JSON만 고치면 된다.
PRICING_FILE = Path(__file__).resolve().parent.parent / "data" / "pricing.json"


def load_pricing() -> dict[str, dict]:
    return json.loads(PRICING_FILE.read_text(encoding="utf-8"))["models"]


# LLM 설정 묶음. @dataclass는 필드만 적으면 생성자(__init__) 등을 자동으로 만들어 준다.
# 기본값은 .env/환경변수에서 읽으며, 이 모듈을 처음 import할 때 한 번 정해진다.
@dataclass
class LLMConfig:
    model: str = os.getenv("LLM_MODEL", "gpt-6-luna")
    class_effort: str | None = os.getenv("CLASS_MAPPING_EFFORT", "low")
    extract_effort: str | None = os.getenv("EXTRACTION_EFFORT", "low")
    max_extraction_retries: int = int(os.getenv("MAX_EXTRACTION_RETRIES", "2"))
    timeout: float = 120.0


# 호출 1회 비용 계산. 캐시된 입력 토큰(같은 앞부분을 반복해 보낸 경우 OpenAI가 할인)은 따로 계산한다.
# 가격 정보가 없는 모델이면 None.
def cost_usd(model: str, inp: int | None, out: int | None, cached: int | None = None) -> float | None:
    price = load_pricing().get(model)
    if price is None or inp is None or out is None:
        return None
    cached = cached or 0
    cached_price = price.get("cached_input", price["input"])
    total = (inp - cached) / 1e6 * price["input"] + cached / 1e6 * cached_price + out / 1e6 * price["output"]
    return round(total, 6)


# LangChain 응답의 usage_metadata(토큰 사용량 dict)를 우리 기록 형식으로 바꾼다.
def usage_info(node: str, model: str, effort: str | None, usage: dict | None, latency_ms: int,
               error: str | None = None) -> ModelExecutionInfo:
    usage = usage or {}
    inp, out = usage.get("input_tokens"), usage.get("output_tokens")
    cached = (usage.get("input_token_details") or {}).get("cache_read")
    return ModelExecutionInfo(
        node=node, model=model, reasoning_effort=effort,
        input_tokens=inp, output_tokens=out,
        reasoning_tokens=(usage.get("output_token_details") or {}).get("reasoning"),
        latency_ms=latency_ms, cost_usd=cost_usd(model, inp, out, cached), error=error,
    )


class UsageRecorder(BaseCallbackHandler):
    """에이전트 내부의 모델 호출마다 토큰·지연을 기록한다."""

    # run_id: LangChain이 호출마다 붙이는 고유 ID. 시작 시각을 run_id로 저장해 두었다가 끝날 때 꺼내
    # 지연 시간을 잰다. 도구를 병렬로 부르면 여러 호출이 동시에 끝날 수 있어서 Lock으로 목록 추가를 보호한다.
    def __init__(self, node: str, model: str, effort: str | None):
        self.node, self.model, self.effort = node, model, effort
        self.calls: list[ModelExecutionInfo] = []
        self._start: dict = {}
        self._lock = threading.Lock()

    def on_chat_model_start(self, serialized, messages, *, run_id, **kw):
        self._start[run_id] = time.perf_counter()

    def on_llm_end(self, response, *, run_id, **kw):
        t0 = self._start.pop(run_id, time.perf_counter())
        msg = response.generations[0][0].message if response.generations else None
        info = usage_info(self.node, self.model, self.effort, getattr(msg, "usage_metadata", None),
                          int((time.perf_counter() - t0) * 1000))
        with self._lock:
            self.calls.append(info)

    def on_llm_error(self, error, *, run_id, **kw):
        t0 = self._start.pop(run_id, time.perf_counter())
        with self._lock:
            self.calls.append(usage_info(self.node, self.model, self.effort, None,
                                         int((time.perf_counter() - t0) * 1000), f"{type(error).__name__}: {error}"))


# max_retries=2: 네트워크 오류·일시적 서버 오류 때 LangChain이 자동으로 2번까지 다시 보낸다.
def chat_model(model: str, effort: str | None, timeout: float = 120.0) -> ChatOpenAI:
    return ChatOpenAI(model=model, reasoning_effort=effort, timeout=timeout, max_retries=2)


def call_structured(
    *,
    node: str,
    schema: type[BaseModel],
    system: str,
    payload: dict,
    model: str,
    effort: str | None,
    timeout: float = 120.0,
) -> tuple[BaseModel | None, ModelExecutionInfo]:
    # 02·03에서 쓰는 LLM 호출 함수. 답을 schema(Pydantic 클래스) 객체로 돌려주고, 실패하면 None을 돌려준다.
    # 예외를 밖으로 던지지 않고 기록(info.error)으로 남겨서, 그래프가 멈추지 않고 07 검토로 넘어가게 한다.
    llm = chat_model(model, effort, timeout)
    # with_structured_output: 응답을 schema 모양으로 강제하고 Pydantic 객체로 바꿔 주는 래퍼.
    # include_raw=True면 {"raw": 원본 메시지, "parsed": 변환된 객체, "parsing_error": 오류}를 함께 받는다.
    # raw가 있어야 토큰 사용량(usage_metadata)을 읽을 수 있다.
    runnable = llm.with_structured_output(schema, method="json_schema", strict=True, include_raw=True)
    messages = [
        SystemMessage(system),
        # ensure_ascii=False: 한글을 \uXXXX로 바꾸지 않고 그대로 보낸다(토큰 수가 훨씬 적다).
        HumanMessage(json.dumps(payload, ensure_ascii=False, indent=1)),
    ]
    t0 = time.perf_counter()
    try:
        out = runnable.invoke(messages)
    except Exception as e:
        return None, usage_info(node, model, effort, None, int((time.perf_counter() - t0) * 1000),
                                f"{type(e).__name__}: {e}")
    info = usage_info(node, model, effort, getattr(out["raw"], "usage_metadata", None),
                      int((time.perf_counter() - t0) * 1000),
                      str(out["parsing_error"]) if out.get("parsing_error") else None)
    return out.get("parsed"), info
