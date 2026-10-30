"""고정 LLM 출력을 차례로 돌려주는 가짜 채팅 모델(PRD 13.1절). gold test와 Step 10의 데모 백엔드가 쓴다.

data/gold/<spec>.llm.json의 class_mapping(ClassMappingOutput 1개)과 extract(ExtractionOutput 목록)를
with_structured_output(schema)의 스키마로 골라 앞에서부터 하나씩 준다. 준비된 응답보다 많이 부르면 실패한다
(재추출 횟수까지 검증된다). 남은 응답은 실패가 아니다(spec_06의 set_class 이후 추출 응답처럼 다음 라운드용일 수 있다).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from registry.llm.schemas import ClassMappingOutput, ExtractionOutput

# 구조화 출력 스키마 -> .llm.json의 키
RESPONSE_KEYS: dict[type[BaseModel], str] = {ClassMappingOutput: "class_mapping", ExtractionOutput: "extract"}


class GoldLLMExhausted(RuntimeError):
    """준비된 응답보다 많이 불렀다."""


class GoldLLM:
    def __init__(self, responses: Mapping[str, list[dict[str, Any]]], name: str = "gold") -> None:
        self.name = name
        self._responses = {key: list(items) for key, items in responses.items()}
        self.calls: dict[str, int] = {key: 0 for key in RESPONSE_KEYS.values()}
        self.kwargs: list[dict[str, Any]] = []  # with_structured_output에 넘어온 설정(method 등). 테스트가 확인한다

    @classmethod
    def from_file(cls, path: str | Path) -> GoldLLM:
        """class_mapping은 객체 1개(없으면 null), extract는 목록이다."""
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        mapping = data.get("class_mapping")
        return cls({"class_mapping": [mapping] if mapping is not None else [], "extract": list(data.get("extract") or [])},
                   name=path.name)

    def remaining(self, key: str) -> int:
        return len(self._responses.get(key, [])) - self.calls.get(key, 0)

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        if schema not in RESPONSE_KEYS:
            raise TypeError(f"GoldLLM은 {schema.__name__} 응답을 준비하지 않는다(가능: {[s.__name__ for s in RESPONSE_KEYS]})")
        key = RESPONSE_KEYS[schema]
        include_raw = bool(kwargs.get("include_raw"))
        self.kwargs.append(dict(kwargs))

        def respond(_input: Any) -> Any:
            parsed = schema.model_validate(self._next(key))
            return {"raw": None, "parsed": parsed, "parsing_error": None} if include_raw else parsed

        return RunnableLambda(respond, name=f"{self.name}:{key}")

    def _next(self, key: str) -> dict[str, Any]:
        items = self._responses.get(key, [])
        index = self.calls[key]
        if index >= len(items):
            raise GoldLLMExhausted(f"{self.name}: {key} 응답이 {len(items)}개뿐인데 {index + 1}번째 호출이 왔다")
        self.calls[key] = index + 1
        return items[index]
