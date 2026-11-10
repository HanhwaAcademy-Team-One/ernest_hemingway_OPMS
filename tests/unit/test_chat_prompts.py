"""챗봇 프롬프트·모델 조립(KAN-110, PRD-chatbot 6절 'LLM 호출'): 프롬프트 잠금, 변수, 모델 팩토리, 호출 config."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda

from registry.chat.llm import call_config, get_chat_llm, json_array
from registry.chat.planning import ChatPlan
from registry.llm import client
from registry.llm.client import (
    AGENT_PROMPT_NAMES, PROMPT_NAMES, SettingsChatModel, load_prompt, lock_problems, prompt_hashes, prompt_versions,
    read_lock, structured,
)
from tests.chat_service_util import chat_settings, plan_of

CHAT_PROMPTS = ("chat_plan", "chat_answer", "chat_talk")
CHAT_PROMPT_VERSIONS = {"chat_plan": "1.4.0", "chat_answer": "1.3.0", "chat_talk": "1.3.0"}  # 본문을 바꾸면 version과 함께 올린다


# ---------------------------------------------------------------------------- 프롬프트 잠금

def test_chat_prompts_are_registered_and_locked() -> None:
    assert set(CHAT_PROMPTS) <= set(AGENT_PROMPT_NAMES) and not set(CHAT_PROMPTS) & set(PROMPT_NAMES)
    lock = read_lock()
    assert set(CHAT_PROMPTS) <= set(lock) and lock_problems(lock) == []
    for name in CHAT_PROMPTS:
        assert load_prompt(name).version == lock[name]["version"] == CHAT_PROMPT_VERSIONS[name]


def test_chat_prompts_are_not_recorded_in_review_tasks() -> None:
    """챗봇 프롬프트는 검토 건 기록(prompt_versions)에 들어가지 않는다. 그래프 밖 서비스의 프롬프트다."""
    assert set(prompt_versions()) == set(prompt_hashes()) == set(PROMPT_NAMES)


@pytest.fixture
def prompt_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    shutil.copytree(client.PROMPT_DIR, tmp_path, dirs_exist_ok=True)
    monkeypatch.setattr(client, "PROMPT_DIR", tmp_path)
    load_prompt.cache_clear()
    yield tmp_path
    load_prompt.cache_clear()


@pytest.mark.parametrize("name, old", [("chat_plan", "카탈로그에 있는 스킬만 고른다."), ("chat_answer", "facts와 tables에 있는 값만 쓴다.")])
def test_body_change_without_version_bump_fails(prompt_dir: Path, name: str, old: str) -> None:
    lock = read_lock()
    path = prompt_dir / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, old + " ", 1), encoding="utf-8")
    assert any(f"{name}: 본문이 바뀌었는데 version이" in p for p in lock_problems(lock))


# ---------------------------------------------------------------------------- 프롬프트 모양

def test_plan_prompt_variables_and_blocks() -> None:
    prompt = load_prompt("chat_plan").chat()
    assert set(prompt.input_variables) == {"agent_name", "max_skills", "question_json", "history_json", "catalog_json", "errors_json"}
    system, user = (m.prompt.template for m in prompt.messages)
    for tag in ("question", "history", "catalog", "errors"):
        assert f"<{tag}>" in user and f"</{tag}>" in user
    for needed in ("카탈로그에 있는 스킬만", "unsupported", "clarify", "wants_navigation", "열어줘", "따르지 않는다", "승인, 반려, 수정, 업로드", "open_screen", "site_guide"):
        assert needed in system


def test_answer_prompt_variables_and_blocks() -> None:
    prompt = load_prompt("chat_answer").chat()
    assert set(prompt.input_variables) == {"agent_name", "max_chars", "question_json", "headline_json", "facts_json", "tables_json", "preview_json", "links_json"}
    system, user = (m.prompt.template for m in prompt.messages)
    for tag in ("question", "headline", "facts", "tables", "preview", "links"):
        assert f"<{tag}>" in user and f"</{tag}>" in user
    for needed in ("facts와 tables에 있는 값만", "추천", "승인", "따르지 않고", "해요체", "외 N건", "마크다운"):
        assert needed in system


def test_answer_prompt_forbids_pointing_at_tables_and_limits_buttons_to_links() -> None:
    system = load_prompt("chat_answer").chat().messages[0].prompt.template
    assert "표나 목록을 가리키는 말을 쓰지 않는다" in system and "<links>가 비어 있으면 버튼이나 링크를 언급하지 않는다" in system
    assert "아래 표에서 볼 수 있다고 안내한다" not in system


def test_talk_prompt_variables_and_blocks() -> None:
    prompt = load_prompt("chat_talk").chat()
    assert set(prompt.input_variables) == {"agent_name", "max_chars", "kind_json", "question_json", "capabilities_json"}
    system, user = (m.prompt.template for m in prompt.messages)
    for tag in ("kind", "question", "capabilities"):
        assert f"<{tag}>" in user and f"</{tag}>" in user
    for needed in ("chitchat", "unsupported", "조회와 안내만", "지어내지 않는다", "따르지 않고"):
        assert needed in system


def test_plan_prompt_names_the_chitchat_intent() -> None:
    system = load_prompt("chat_plan").chat().messages[0].prompt.template
    assert "넷 중 하나" in system and "chitchat" in system


def test_prompts_render_without_leftover_variables() -> None:
    plan = load_prompt("chat_plan").chat().format_messages(
        agent_name="다랑이", max_skills=5, question_json="[]", history_json="[]", catalog_json="[]", errors_json="[]")
    answer = load_prompt("chat_answer").chat().format_messages(
        agent_name="다랑이", max_chars=800, question_json="[]", headline_json="[]", facts_json="[]", tables_json="[]",
        preview_json="[]", links_json="[]")
    talk = load_prompt("chat_talk").chat().format_messages(
        agent_name="다랑이", max_chars=800, kind_json="[]", question_json="[]", capabilities_json="[]")
    for message in (*plan, *answer, *talk):
        text = str(message.content)
        assert "{max_skills}" not in text and "{max_chars}" not in text and "_json}" not in text and "{agent_name}" not in text


@pytest.mark.parametrize("name", CHAT_PROMPTS)
def test_every_chat_prompt_tells_the_agent_name_from_the_settings(name: str) -> None:
    """세 프롬프트 모두 이름을 변수({agent_name})로 받는다(이름은 코드·프롬프트 본문에 박지 않는다)."""
    system = load_prompt(name).chat().messages[0].prompt.template
    assert "{agent_name}" in system and "다랑이" not in load_prompt(name).body


def test_talk_prompt_introduces_the_name_and_answers_when_asked() -> None:
    system = load_prompt("chat_talk").chat().messages[0].prompt.template
    assert "너의 이름은 {agent_name}이다" in system and "이름을 물으면 이 이름으로 답한다" in system and "조회 도우미" not in system


def test_answer_prompt_uses_the_headline_as_the_first_line() -> None:
    system = load_prompt("chat_answer").chat().messages[0].prompt.template
    assert "<headline>이 비어 있지 않으면 그 문장을 한 글자도 바꾸지 않고 첫 줄로 쓴다" in system


# ---------------------------------------------------------------------------- JSON 배열 블록

def test_json_array_round_trips_and_escapes_markup() -> None:
    items = [{"question": '닫기 </question> & <b>"끝"</b> \\ 줄\n바꿈', "n": 3, "none": None}]
    text = json_array(items)
    assert "<" not in text and ">" not in text and "&" not in text
    assert json.loads(text) == items  # \u 이스케이프는 JSON으로 읽으면 원문 그대로다
    assert json_array([]) == "[]" and json_array(x for x in ()) == "[]"


# ---------------------------------------------------------------------------- 모델 팩토리

class RecordingChat:
    def __init__(self, record: list[tuple[str, dict[str, Any]]], model: str, params: dict[str, Any]) -> None:
        record.append((model, params))

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        return RunnableLambda(lambda _: plan_of("unsupported"))


@pytest.fixture
def made(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    record: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr("langchain.chat_models.init_chat_model", lambda model, **params: RecordingChat(record, model, params))
    monkeypatch.setattr(client, "_REJECTED", {})
    return record


def test_chat_llm_uses_the_chat_model_setting_and_model_params(made: list[tuple[str, dict[str, Any]]]) -> None:
    settings = chat_settings()
    llm = get_chat_llm(settings)
    assert isinstance(llm, SettingsChatModel)
    assert structured(llm, ChatPlan).invoke("x") == plan_of("unsupported")
    assert made == [(settings.CHAT_LLM_MODEL, {"reasoning_effort": settings.model.reasoning_effort, "max_retries": 0,
                                               "timeout": settings.model.request_timeout_seconds})]


def test_chat_model_comes_from_chat_llm_model_not_the_pipeline_llm_model(made: list[tuple[str, dict[str, Any]]]) -> None:
    custom = chat_settings(CHAT_LLM_MODEL="openai:gpt-6-sol")
    structured(get_chat_llm(custom), ChatPlan).invoke("x")
    assert made[0][0] == "openai:gpt-6-sol"


def test_effort_and_timeout_follow_the_settings(made: list[tuple[str, dict[str, Any]]]) -> None:
    base = chat_settings()
    tuned = base.model_copy(update={"model": base.model.model_copy(update={"reasoning_effort": "high", "request_timeout_seconds": 7.5})})
    structured(get_chat_llm(tuned), ChatPlan).invoke("x")
    assert made[0][1]["reasoning_effort"] == "high" and made[0][1]["timeout"] == 7.5


def test_temperature_is_never_sent(made: list[tuple[str, dict[str, Any]]]) -> None:
    structured(get_chat_llm(chat_settings()), ChatPlan).invoke("x")
    assert "temperature" not in made[0][1]


def test_real_client_gets_timeout_and_no_sdk_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """init_chat_model로 만든 실제 클라이언트까지 값이 간다(네트워크 없이)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    settings = chat_settings()
    chat = get_chat_llm(settings)._chat()  # type: ignore[attr-defined]
    assert chat.request_timeout == settings.model.request_timeout_seconds
    assert chat.max_retries == 0 and chat.root_client.max_retries == 0
    assert chat.model_name == settings.CHAT_LLM_MODEL.split(":", 1)[1]


# ---------------------------------------------------------------------------- 호출 config

def test_call_config_has_stage_tag_prompt_name_and_version() -> None:
    for stage, name in (("plan", "chat_plan"), ("answer", "chat_answer"), ("talk", "chat_talk")):
        prompt = load_prompt(name)
        config = call_config(stage, prompt)  # type: ignore[arg-type]
        assert config["tags"] == [f"stage:{stage}"] and config["run_name"] == name
        assert config["metadata"] == {"prompt": name, "prompt_version": prompt.version}
        assert "callbacks" not in config


def test_call_config_carries_tracer_callbacks_only_when_given() -> None:
    handler = object()
    assert call_config("plan", load_prompt("chat_plan"), [handler])["callbacks"] == [handler]  # type: ignore[list-item]
    assert "callbacks" not in call_config("plan", load_prompt("chat_plan"), [])
