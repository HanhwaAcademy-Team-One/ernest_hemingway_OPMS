"""테스트용 가짜 모델. with_structured_output(schema)가 미리 정한 Pydantic 객체를 돌려준다(PRD Step 5의 '가짜 모델').

GoldLLM(준비한 만큼만, 넘치면 실패)과 달리 응답 목록을 다 쓰면 마지막 응답을 계속 준다. 그래프 경로 테스트처럼
같은 문서를 여러 라운드 돌리는 테스트가 쓴다. 넘겨받은 프롬프트(messages)를 기록해 직렬화를 검사할 수 있다.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import RESPONSE_KEYS
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput


class FakeLLM:
    def __init__(self, responses: dict[type[BaseModel], list[BaseModel]]) -> None:
        self.responses = {schema: list(items) for schema, items in responses.items()}
        self.calls: dict[type[BaseModel], int] = {schema: 0 for schema in self.responses}
        self.prompts: list[Any] = []

    @classmethod
    def from_gold(cls, stem: str) -> FakeLLM:
        data = json.loads((PROJECT_ROOT / "data" / "gold" / f"{stem}.llm.json").read_text(encoding="utf-8"))
        return cls({ClassMappingOutput: [ClassMappingOutput.model_validate(data["class_mapping"])],
                    ExtractionOutput: [ExtractionOutput.model_validate(x) for x in data["extract"]]})

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        assert schema in RESPONSE_KEYS, schema
        assert kwargs.get("method") == "json_schema" and kwargs.get("strict") is True, kwargs

        def respond(messages: Any) -> BaseModel:
            items = self.responses[schema]
            index = min(self.calls[schema], len(items) - 1)
            self.calls[schema] += 1
            self.prompts.append(messages)
            return items[index]

        return RunnableLambda(respond)
