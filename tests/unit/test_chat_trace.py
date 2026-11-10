"""챗봇 추적(KAN-110, PRD-chatbot 7절): 마스킹 순수 함수, 켜짐 조건, 꺼짐 경로. 네트워크 없이."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from langchain_core.tracers.langchain import LangChainTracer
from langsmith import utils as ls_utils

from registry.chat.settings import ChatTracingSettings
from registry.chat.tracing import MASK, LangSmithTracer, NullTracer, build_tracer, mask_payload, tracing_requested
from tests.chat_service_util import chat_settings

KEYS = ("supplier_part_no", "source_text", "raw_text", "document_text")
CFG = chat_settings().tracing


def tracing_cfg(**changes: Any) -> ChatTracingSettings:
    return CFG.model_copy(update=changes)


# ---------------------------------------------------------------------------- mask_payload

def test_masked_keys_values_are_replaced_at_any_depth() -> None:
    payload = {"question": "검토 대기?", "supplier_part_no": "ABC-123",
               "inputs": {"source_text": "원문 전체", "rows": [{"raw_text": "x", "ok": 1}, {"nested": [{"document_text": "y"}]}]}}
    assert mask_payload(payload, KEYS) == {
        "question": "검토 대기?", "supplier_part_no": MASK,
        "inputs": {"source_text": MASK, "rows": [{"raw_text": MASK, "ok": 1}, {"nested": [{"document_text": MASK}]}]}}


def test_input_is_not_modified() -> None:
    payload = {"supplier_part_no": "ABC", "list": [{"raw_text": "x"}]}
    before = copy.deepcopy(payload)
    mask_payload(payload, KEYS)
    assert payload == before


def test_masks_whole_subtrees_under_a_masked_key() -> None:
    assert mask_payload({"source_text": {"a": [1, 2], "b": "c"}}, KEYS) == {"source_text": MASK}


def test_key_match_ignores_case_and_leaves_other_keys_alone() -> None:
    assert mask_payload({"Supplier_Part_No": "A", "supplier_part_number": "B"}, KEYS) == {
        "Supplier_Part_No": MASK, "supplier_part_number": "B"}


def test_scalars_lists_and_none_pass_through() -> None:
    assert mask_payload(None, KEYS) is None
    assert mask_payload(3, KEYS) == 3
    assert mask_payload([1, "a", None, (2, 3)], KEYS) == [1, "a", None, [2, 3]]
    assert mask_payload({}, KEYS) == {}


def test_no_keys_means_no_masking() -> None:
    payload = {"supplier_part_no": "A"}
    assert mask_payload(payload, ()) == payload


def test_json_text_inside_prompt_strings_is_masked_too() -> None:
    """프롬프트 본문(문자열) 안에 JSON 조각으로 든 값도 가린다."""
    text = '<facts>\n[{"label": "x", "supplier_part_no": "ABC-123", "n": 1}, {"source_text": "긴 원문, 쉼표 포함", "k": 2}]\n</facts>'
    out = mask_payload({"messages": [{"kwargs": {"content": text}}]}, KEYS)
    content = out["messages"][0]["kwargs"]["content"]
    assert "ABC-123" not in content and "긴 원문" not in content
    assert f'"supplier_part_no": "{MASK}"' in content and '"n": 1' in content and '"k": 2' in content


def test_default_settings_mask_the_documented_keys() -> None:
    assert set(CFG.masked_keys) == set(KEYS)


# ---------------------------------------------------------------------------- 켜짐 조건

@pytest.mark.parametrize("env, expected", [
    ({"LANGSMITH_TRACING": "true"}, True), ({"LANGSMITH_TRACING": "TRUE"}, True), ({"LANGSMITH_TRACING": "1"}, True),
    ({"LANGSMITH_TRACING": "false"}, False), ({"LANGSMITH_TRACING": ""}, False), ({"LANGSMITH_TRACING": "0"}, False),
    ({}, False), ({"LANGCHAIN_TRACING_V2": "true"}, False),
])
def test_tracing_needs_both_the_setting_and_the_environment(env: dict[str, str], expected: bool) -> None:
    assert tracing_requested(tracing_cfg(enabled=True), env) is expected
    assert tracing_requested(tracing_cfg(enabled=False), env) is False


def test_build_tracer_picks_the_implementation() -> None:
    assert isinstance(build_tracer(tracing_cfg(enabled=True), {"LANGSMITH_TRACING": "true"}), LangSmithTracer)
    assert isinstance(build_tracer(tracing_cfg(enabled=False), {"LANGSMITH_TRACING": "true"}), NullTracer)
    assert isinstance(build_tracer(tracing_cfg(enabled=True), {}), NullTracer)


# ---------------------------------------------------------------------------- 꺼짐 경로

def test_null_tracer_adds_no_callbacks() -> None:
    assert NullTracer().callbacks() == []


def test_null_tracer_scope_turns_tracing_off_even_when_the_environment_has_it_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from langsmith.run_helpers import tracing_context

    with tracing_context(enabled=True), NullTracer().scope():
        assert ls_utils.tracing_is_enabled() is False
    with tracing_context(enabled=True):
        assert ls_utils.tracing_is_enabled() is True  # 바깥 설정은 scope가 끝나면 그대로다


# ---------------------------------------------------------------------------- 켜짐 경로(가짜 클라이언트)

class FakeClient:
    """LangSmith 클라이언트 대신 hide 함수만 받아 두는 가짜. 네트워크를 쓰지 않는다."""

    def __init__(self, hide_inputs: Any, hide_outputs: Any) -> None:
        self.hide_inputs, self.hide_outputs = hide_inputs, hide_outputs


def tracer_with_fake() -> tuple[LangSmithTracer, list[FakeClient]]:
    made: list[FakeClient] = []

    def factory(hide_inputs: Any, hide_outputs: Any) -> FakeClient:
        made.append(FakeClient(hide_inputs, hide_outputs))
        return made[-1]

    return LangSmithTracer(CFG, client_factory=factory), made


def test_client_is_created_lazily_once_with_masking_for_inputs_and_outputs() -> None:
    tracer, made = tracer_with_fake()
    assert made == []  # 만들기만 해서는 클라이언트를 만들지 않는다
    client = tracer.client()
    assert tracer.client() is client and len(made) == 1
    secret = {"supplier_part_no": "ABC-123", "question": "q"}
    assert client.hide_inputs(secret) == {"supplier_part_no": MASK, "question": "q"}
    assert client.hide_outputs(secret) == {"supplier_part_no": MASK, "question": "q"}


def test_callbacks_is_a_langchain_tracer_on_the_chat_project() -> None:
    tracer, made = tracer_with_fake()
    (handler,) = tracer.callbacks()
    assert isinstance(handler, LangChainTracer) and handler.project_name == CFG.project == "parts-registry-chat"
    assert handler.client is made[0]


def test_scope_turns_tracing_on_for_the_chat_project() -> None:
    tracer, _ = tracer_with_fake()
    with tracer.scope():
        assert ls_utils.tracing_is_enabled() is True
