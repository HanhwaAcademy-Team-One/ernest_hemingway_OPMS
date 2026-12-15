"""llm/client.py: 거부된 설정 빼기, 구조화 출력 설정, 호출 상한, 프롬프트 읽기, tracing."""

from __future__ import annotations

import logging
import uuid
from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.llm import client
from registry.llm.client import (
    CallBudget,
    LLMCallLimitExceeded,
    SettingsChatModel,
    escape_braces,
    get_chat_model,
    load_prompt,
    structured,
)
from registry.llm.schemas import ClassMappingOutput
from registry.tracing import current_trace_id
from tests.conftest import SAMPLE_SPEC
from tests.fakes import FakeLLM

MAPPING = ClassMappingOutput(evidence=[], value_evidence=[], reason="", states_part_values=True, class_code="HexBolt",
                         distinguishing_found=[], competing=[])


class _RejectingChat:
    """temperature를 보내면 OpenAI처럼 400을 내는 가짜 채팅 모델."""

    def __init__(self, params: dict[str, Any]) -> None:
        self.params = params

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        def invoke(_: Any) -> Any:
            if "temperature" in self.params:
                raise ValueError("Error code: 400 - Unsupported value: 'temperature' does not support 0.0 with this model.")
            return MAPPING
        return RunnableLambda(invoke)


def test_settings_are_passed_to_the_model(settings: Settings) -> None:
    model = get_chat_model(settings)
    assert model.model == settings.LLM_MODEL
    assert settings.llm.temperature is None  # settings.yaml은 null(D19)
    assert model.params == {"reasoning_effort": settings.llm.reasoning_effort,
                            "max_retries": 0, "timeout": settings.llm.request_timeout}


def test_null_temperature_is_not_sent(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """temperature가 null이면 params에도, init_chat_model로 만든 실제 클라이언트에도 없다(네트워크 없이)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    model = get_chat_model(settings)
    assert "temperature" not in model.params
    chat = model._chat()
    assert chat.temperature is None and "temperature" not in chat._default_params


def test_numeric_temperature_is_sent(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """비교 실험용으로 숫자를 넣으면 그대로 전달된다."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    warm = settings.model_copy(update={"llm": settings.llm.model_copy(update={"temperature": 0.3})})
    model = get_chat_model(warm)
    assert model.params["temperature"] == 0.3
    chat = model._chat()
    assert chat.temperature == 0.3 and chat._default_params["temperature"] == 0.3


def test_request_timeout_reaches_the_client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """settings.llm.request_timeout(60초)이 init_chat_model로 만든 실제 클라이언트까지 간다(D18, 네트워크 없이)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    assert settings.llm.request_timeout == 60
    model = get_chat_model(settings)
    assert model.params["timeout"] == 60
    chat = model._chat()
    assert chat.request_timeout == 60 and chat.root_client.timeout == 60


def test_sdk_retries_are_off(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """재시도는 노드 재시도 정책 한 층으로만(D17). openai SDK 기본 2회 재시도가 꺼진 채로 클라이언트가 만들어진다(네트워크 없이)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    model = get_chat_model(settings)
    assert model.params["max_retries"] == 0
    chat = model._chat()
    assert chat.max_retries == 0 and chat.root_client.max_retries == 0


@pytest.fixture(autouse=True)
def _fresh_rejections(monkeypatch: pytest.MonkeyPatch) -> None:
    """모델별 거부 기억은 프로세스 전역이다. 테스트끼리 섞이지 않게 비운다."""
    monkeypatch.setattr(client, "_REJECTED", {})


def test_rejected_setting_is_dropped_and_logged(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    model = SettingsChatModel("openai:test", {"temperature": 0.0, "reasoning_effort": "low"})
    monkeypatch.setattr(model, "_chat", lambda: _RejectingChat(model.params))
    with caplog.at_level(logging.WARNING):
        assert structured(model, ClassMappingOutput).invoke("x") == MAPPING
    assert model.params == {"reasoning_effort": "low"} and model.dropped == ["temperature"]
    assert "temperature" in caplog.text


def test_rejection_is_remembered_per_model_across_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []

    def chat_for(model: SettingsChatModel) -> _RejectingChat:
        sent.append(dict(model.params))
        return _RejectingChat(model.params)

    first = SettingsChatModel("openai:test", {"temperature": 0.0, "reasoning_effort": "low"})
    monkeypatch.setattr(first, "_chat", lambda: chat_for(first))
    structured(first, ClassMappingOutput).invoke("x")
    second = SettingsChatModel("openai:test", {"temperature": 0.0, "reasoning_effort": "low"})
    monkeypatch.setattr(second, "_chat", lambda: chat_for(second))
    structured(second, ClassMappingOutput).invoke("x")
    other = SettingsChatModel("openai:other", {"temperature": 0.0})
    assert sent == [{"temperature": 0.0, "reasoning_effort": "low"}, {"reasoning_effort": "low"}, {"reasoning_effort": "low"}]
    assert other.params == {"temperature": 0.0}  # 다른 모델에는 옮기지 않는다


def test_other_errors_are_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    model = SettingsChatModel("openai:test", {"reasoning_effort": "low"})

    class _Broken:
        def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
            return RunnableLambda(lambda _: (_ for _ in ()).throw(ValueError("Error code: 401 - invalid api key")))

    monkeypatch.setattr(model, "_chat", lambda: _Broken())
    with pytest.raises(ValueError, match="401"):
        structured(model, ClassMappingOutput).invoke("x")


def test_call_budget_counts_per_run() -> None:
    budget = CallBudget(3)
    run_a, run_b = str(uuid.uuid4()), str(uuid.uuid4())
    assert [budget.charge(run_a, "t") for _ in range(3)] == [1, 2, 3]
    assert budget.charge(run_b, "t") == 1  # 재개는 새 실행
    with pytest.raises(LLMCallLimitExceeded):
        budget.charge(run_a, "t")


def test_call_budget_check_does_not_count() -> None:
    """호출 전 검사는 세지 않는다. 상한만큼 응답을 받은 뒤의 검사는 모델을 부르기 전에 멈춘다(T10)."""
    budget = CallBudget(3)
    run = str(uuid.uuid4())
    for _ in range(5):
        budget.check(run, "t")
    assert [budget.charge(run, "t") for _ in range(3)] == [1, 2, 3]
    with pytest.raises(LLMCallLimitExceeded, match="4번째"):
        budget.check(run, "t")


def test_four_llm_calls_in_one_run_fail_the_review(ctx: RegistryContext) -> None:
    """validate가 계속 재추출을 요구하면 매핑 1 + 추출 3 = 4번째 호출에서 멈추고 failed가 된다."""
    def always_retry(state: Any) -> dict[str, Any]:
        return {"retry_targets": ["strengthGrade"], "issues_by_stage": {"validate": []}}

    graph = build_graph({"validate": always_retry}).compile(checkpointer=InMemorySaver())
    review_id = "01JTESTCALLLIMIT0000000000"
    with pytest.raises(LLMCallLimitExceeded):
        service.start_run(graph, ctx, SAMPLE_SPEC, review_id=review_id)
    task = require(ctx.ops, "ops").get_review_task(review_id)
    assert task is not None and task["status"] == "failed"
    assert task["failed_reason"].startswith("LLMCallLimitExceeded")
    assert isinstance(ctx.llm, FakeLLM) and sum(ctx.llm.calls.values()) == 3  # 4번째는 모델까지 가지 않는다


def test_run_config_carries_prompt_versions_and_a_fresh_run_id(ctx: RegistryContext) -> None:
    task: Any = {"review_id": "r", "review_no": "rv-1", "doc_id": "d", "doc_no": "doc-1"}
    first, second = (service.run_config(ctx, task, None, "0.3.0") for _ in range(2))
    assert first["run_id"] != second["run_id"]
    meta = first["metadata"]
    assert meta["prompt_versions"] == {"class_mapping": "0.4.0", "extract": "0.4.0", "extract_retry": "0.2.0"}
    assert set(meta["prompt_hashes"]) == set(meta["prompt_versions"])


def test_escape_braces_keeps_only_variables() -> None:
    assert escape_braces('{"block_id": 블록 id} {blocks_json} {x}') == '{{"block_id": 블록 id}} {blocks_json} {x}'


def test_prompts_have_sections_and_variables() -> None:
    assert set(load_prompt("class_mapping").chat().input_variables) == {"candidates", "blocks_json"}
    assert set(load_prompt("extract").chat().input_variables) == {
        "class_label", "class_code", "class_path", "property_specs", "blocks_json", "retry_section"}
    assert set(load_prompt("extract_retry").fragment().input_variables) == {"targets", "previous"}


def test_trace_id_is_none_without_tracing() -> None:
    assert current_trace_id() is None
