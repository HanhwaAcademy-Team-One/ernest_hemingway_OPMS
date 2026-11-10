"""챗봇 전용 모델 조립과 호출 보조(PRD-chatbot 6절 'LLM 호출').

- get_chat_llm(settings): 모델은 ChatSettings.CHAT_LLM_MODEL, 추론 강도·요청 제한은 settings.model. 기존 Settings.LLM_MODEL은 쓰지 않는다.
  SDK 재시도는 끈다(max_retries=0): 챗봇의 재시도는 계획 검증 재시도(settings.call.plan_retries) 한 층뿐이다.
- call_config(stage, prompt): LangSmith에서 단계를 가르는 tags와 프롬프트 이름·version metadata.
- json_array(items): 프롬프트 변수 블록은 JSON 배열 문자열로만 넣는다(원칙 16). 질문·대화·표 값은 신뢰할 수 없는 데이터다.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableConfig

from registry.chat.settings import ChatSettings
from registry.llm.client import LLM, Prompt, SettingsChatModel

Stage = Literal["plan", "answer", "talk"]
HTML_SAFE = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026"}  # 구획 태그(</question> 등)와 같은 글자가 되지 않게 한다


def get_chat_llm(settings: ChatSettings) -> LLM:
    """챗봇 모델. max_retries=0과 timeout은 파이프라인 모델과 같은 이유다(D17·D18)."""
    params: dict[str, Any] = {"reasoning_effort": settings.model.reasoning_effort, "max_retries": 0,
                              "timeout": settings.model.request_timeout_seconds}
    return SettingsChatModel(settings.CHAT_LLM_MODEL, params)


def json_array(items: Iterable[Any]) -> str:
    """JSON 배열 문자열. <, >, &는 \\u 이스케이프한다(JSON으로 다시 읽으면 원문 그대로다)."""
    text = json.dumps(list(items), ensure_ascii=False)
    for char, escaped in HTML_SAFE.items():
        text = text.replace(char, escaped)
    return text


def call_config(stage: Stage, prompt: Prompt, callbacks: Sequence[BaseCallbackHandler] = ()) -> RunnableConfig:
    """호출 config: tags=["stage:<단계>"], metadata에 프롬프트 이름·version. callbacks는 추적기(tracing.py)가 준다."""
    config: RunnableConfig = {"run_name": prompt.name, "tags": [f"stage:{stage}"],
                              "metadata": {"prompt": prompt.name, "prompt_version": prompt.version}}
    if callbacks:
        config["callbacks"] = list(callbacks)
    return config
