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
CATALOG_MAX_CHARS = 31_000  # 스킬 26개 카탈로그 JSON 문자 수의 상한(11/10 실측 26,829, S5 뒤 29,995, 11/11 S7 part_mates 추가와 자동 title 제거 뒤 28,841(그 뒤 29,534). KAN-supplier-price supplier_prices 추가(+683) 뒤 30,217이라 의식적으로 30,000에서 올렸다). 넘으면 설명·스키마를 줄이거나 상한을 의식적으로 올린다
PLAN_PROMPT_MAX_CHARS = 44_500  # 카탈로그를 실은 계획 프롬프트 전체의 상한(11/10 실측 32,183, 11/11 S5 part_extreme 추가 뒤 41,3xx. 의식적으로 40,000에서 올렸다. S7 part_mates 규칙 21·자동 title 제거 뒤 41,186, KAN-130 S9 개관 호출 두 문장 뒤 41,282. 카탈로그는 그대로 28,841; KAN-supplier-price 규칙 22(supplier_prices)와 카탈로그 한 줄 뒤 43,523이라 의식적으로 42,000에서 올렸다)
CHAT_PROMPT_VERSIONS = {"chat_plan": "1.14.0", "chat_answer": "1.4.0", "chat_talk": "1.3.0"}  # 본문을 바꾸면 version과 함께 올린다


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
    assert set(prompt.input_variables) == {"agent_name", "max_skills", "question_json", "today_json", "history_json", "context_json", "catalog_json", "errors_json"}
    system, user = (m.prompt.template for m in prompt.messages)
    for tag in ("question", "today", "history", "context", "catalog", "errors"):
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
        agent_name="마놀리", max_skills=5, question_json="[]", today_json="[]", history_json="[]", context_json="[]", catalog_json="[]", errors_json="[]")
    answer = load_prompt("chat_answer").chat().format_messages(
        agent_name="마놀리", max_chars=800, question_json="[]", headline_json="[]", facts_json="[]", tables_json="[]",
        preview_json="[]", links_json="[]")
    talk = load_prompt("chat_talk").chat().format_messages(
        agent_name="마놀리", max_chars=800, kind_json="[]", question_json="[]", capabilities_json="[]")
    for message in (*plan, *answer, *talk):
        text = str(message.content)
        assert "{max_skills}" not in text and "{max_chars}" not in text and "_json}" not in text and "{agent_name}" not in text


@pytest.mark.parametrize("name", CHAT_PROMPTS)
def test_every_chat_prompt_tells_the_agent_name_from_the_settings(name: str) -> None:
    """세 프롬프트 모두 이름을 변수({agent_name})로 받는다(이름은 코드·프롬프트 본문에 박지 않는다)."""
    system = load_prompt(name).chat().messages[0].prompt.template
    assert "{agent_name}" in system and "마놀리" not in load_prompt(name).body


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


def test_plan_prompt_teaches_date_questions() -> None:
    """어제·승인된 건·검토자 질문의 대응(documents·review_activity의 period·action·outcome·reviewer)과 <today> 사용법."""
    system = load_prompt("chat_plan").chat().messages[0].prompt.template
    for needed in ("<today>", "날짜를 직접 계산하지 않는다", "period", "date_from", "연도 없는 날짜",
                   "어제 업로드한 내용 알려줘", '"period": "yesterday"', "documents", "review_activity",
                   "action approve + outcome applied", "reviewer X", '"action": "approve", "outcome": "applied"', '"reviewer": "홍길동"'):
        assert needed in system, needed


def test_plan_prompt_treats_today_block_as_data() -> None:
    system = load_prompt("chat_plan").chat().messages[0].prompt.template
    assert "<today>" in system.split("7.")[1].split("8.")[0]  # 데이터로 읽는 블록 목록(규칙 7)에 들어 있다


def test_plan_prompt_separates_lookup_from_navigation() -> None:
    """KAN-130: '알려줘'는 조회, '보여줘'는 이동. 조건 있는 이동은 조회 스킬에 조건을 넣고, 이동을 막는 말이 있으면 조회, 주소·쿼리는 서버가 만든다."""
    system = load_prompt("chat_plan").chat().messages[0].prompt.template.replace("{{", "{").replace("}}", "}")  # 템플릿의 이스케이프된 중괄호
    for needed in ('"알려줘"는 조회, "보여줘"는 이동', "데이터 조회", "이동 요청이라 wants_navigation이 true", '"이동하지 말고"·"조회만"·"답만"',
                   "조건 없이 화면 이름만 말하는 이동 요청", "조건이 있는 이동 요청은 open_screen이 아니라 조회 스킬", "이동 주소와 쿼리는 직접 만들지 않는다", "서버가 만든다",
                   "화면이 거는 조건은 검토 대기(탭·묶음·클래스·정렬 order), 처리 현황(문서 상태 status), 등록 부품 목록(클래스·품번/규격 검색어 q), 온톨로지 제안(상태 status)",
                   '"오류 해결 필요 건 알려줘" -> review_queue 한 번, args_json {"groups": ["blocked"]}, wants_navigation false',
                   '"오류 해결 필요 건 보여줘" -> 같은 호출 review_queue {"groups": ["blocked"]}, wants_navigation true',
                   '"최근에 올린 검토 대기 건 보여줘" -> review_queue 한 번, args_json {"order": "newest"}, wants_navigation true',
                   '"육각볼트 부품 목록 보여줘" -> parts_list', '"처리 중인 문서 보여줘" -> documents', '"판단 대기 제안 보여줘" -> ontology_proposals',
                   '"검토 대기 조회만 하고 이동하지 말아줘" -> review_queue 한 번, args_json {}, wants_navigation false',
                   '"검토 대기 화면 열어줘" -> open_screen', '"클래스 지정 필요한 HexBolt 건 화면으로 이동해줘" -> review_queue'):
        assert needed in system, needed
    assert "화면이 필터로 걸 수 있는 조건은 탭" in system  # 규칙 9: 화면이 표현하지 못하는 조건이 섞이면 '화면에서 보여줘'라도 조회(서버도 이동하지 않는다)


def test_plan_prompt_teaches_work_summary_and_how_it_differs() -> None:
    system = load_prompt("chat_plan").chat().messages[0].prompt.template.replace("{{", "{").replace("}}", "}")
    for needed in ("work_summary", "내용 정리해줘", "작업 정리해줘", "현황 알려줘", "처리 현황", "요약해줘", "상황 알려줘",
                   '{"term": "○○"}', "클래스 말만", "되묻지 않는다", "검토 대기 건수, 등록 부품 수, 문서 처리 상태별 건수", "review_queue", "class_tree", "part_stats",
                   '"볼트 내용 정리해줘" -> work_summary 한 번, args_json {"term": "볼트"}',
                   '"너트 작업 정리해줘" -> work_summary 한 번, args_json {"term": "너트"}'):
        assert needed in system, needed


def test_plan_prompt_teaches_ontology_relations_and_how_it_differs() -> None:
    """여러 단계 연결 질문은 ontology_relations, 용어 뜻·규칙·개요는 기존 스킬. 용어 수로 경로·이웃 모드를 가르고 못 찾았다는 답을 단정하지 않는다."""
    system = load_prompt("chat_plan").chat().messages[0].prompt.template.replace("{{", "{").replace("}}", "}")
    for needed in ("ontology_relations", "어떻게 연결돼?", "어떻게 이어져?", "관계를 따라가 줘", "어디에 쓰여?", "무엇과 이어져?",
                   "ontology_search", "ontology_rules", "ontology_schema", "start·end", "end 없이 start만",
                   'direction "out"', "큰 depth", "서버 상한으로 줄어든다", "start_kind·end_kind", "깊이 N단계 안에서 못 찾았다"):
        assert needed in system, needed


def test_plan_prompt_with_the_real_catalog_stays_within_a_reasonable_size() -> None:
    """스킬 26개 카탈로그를 실은 계획 프롬프트의 크기. 카탈로그는 JSON 배열로 들어간다(원칙 16)."""
    from registry.chat.skills import build_default_registry

    registry = build_default_registry()
    catalog_json = json.dumps(registry.catalog(), ensure_ascii=False)
    assert len(registry.ids()) == 26 and "work_summary" in catalog_json
    messages = load_prompt("chat_plan").chat().format_messages(
        agent_name="마놀리", max_skills=5, question_json="[]", today_json="[]", history_json="[]", context_json="[]", catalog_json=catalog_json, errors_json="[]")
    assert len(catalog_json) <= CATALOG_MAX_CHARS and sum(len(str(m.content)) for m in messages) <= PLAN_PROMPT_MAX_CHARS


def test_plan_prompt_teaches_the_mate_overview_call() -> None:
    """KAN-130 S9: 기준 부품 없이 짝이 있는지만 물으면 part_mates에 term과 partner_term만 넣고 criteria는 뺀다(서버가 규격별 개관으로 답한다)."""
    system = load_prompt("chat_plan").chat().messages[0].prompt.template.replace("{{", "{").replace("}}", "}")
    for needed in ("짝을 이루는 와셔와 볼트가 있을까?", "term과 partner_term만 넣고 criteria는 뺀다"):
        assert needed in system, needed
