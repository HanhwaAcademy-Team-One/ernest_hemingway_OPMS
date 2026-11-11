"""챗봇 설정(KAN-110, PRD-chatbot 4절): 기본 로드, 범위·교차 검증, 알 수 없는 키, 추론 강도, CHAT_LLM_MODEL, .env.example."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from dotenv import dotenv_values
from pydantic import ValidationError

from registry.chat.settings import (
    ANSWER_DETAIL_MAX_CHARS, ANSWER_DETAIL_MIN_CHARS, CHAT_SETTINGS_PATH, COMPARE_PARTS_SCHEMA_MAX, DEFAULT_CHAT_LLM_MODEL, EXTREME_LIMIT_SCHEMA_MAX, MATES_LIMIT_SCHEMA_MAX,
    MATES_SCAN_SCHEMA_MAX, ChatSettings, load_chat_settings,
)
from registry.config import PROJECT_ROOT, load_settings
from registry.contracts import CHAT_HISTORY_TURNS_MAX, CHAT_QUESTION_MAX, CHAT_SKILLS_MAX
from registry.chat.skills.base import SkillContext
from tests.conftest import TEST_ENV

RAW = yaml.safe_load(CHAT_SETTINGS_PATH.read_text(encoding="utf-8"))


def raw(**changes: Any) -> dict[str, Any]:
    """chat_settings.yaml 내용을 복사해 'a.b' 키 경로로 값을 바꾼다."""
    out = copy.deepcopy(RAW)
    for path, value in changes.items():
        *head, last = path.split("__")
        node = out
        for key in head:
            node = node[key]
        node[last] = value
    return out


def test_default_load_reads_the_repo_file() -> None:
    s = load_chat_settings(environ={})
    assert s.enabled is True and s.environment == "development"
    assert s.model.reasoning_effort == "low" and s.model.request_timeout_seconds == 20
    assert (s.call.max_skills_per_question, s.call.plan_retries, s.call.answer_max_chars) == (5, 1, 800)
    assert (s.call.answer_preview_rows, s.call.answer_preview_facts, s.call.suggestion_count) == (5, 4, 3)
    assert (s.executor.max_concurrency, s.executor.queue_size, s.executor.question_timeout_seconds) == (4, 8, 30)
    assert (s.input.question_max_chars, s.input.history_turns) == (300, 3)
    assert (s.skills.default_max_rows, s.skills.default_timeout_seconds, s.skills.default_cache_ttl_seconds) == (20, 5, 0)
    assert s.skills.filter_scan_rows == 400 and s.skills.history_scan_reviews == 1000
    assert (s.skills.relation_max_depth, s.skills.relation_max_nodes) == (5, 500)
    assert (s.skills.compare_max_parts, s.skills.batch_max_parts) == (6, 20)  # KAN-130
    assert s.skills.extreme_max_limit == 10  # KAN-130 S5: part_extreme이 한 번에 찾는 부품 수 상한
    assert (s.skills.mates_scan_parts, s.skills.mates_max_shown) == (100, 10)  # KAN-130 S7: part_mates가 판정하려고 읽는 후보 수·분류마다 보이는 부품 수 상한
    assert (s.skills.mates_overview_specs, s.skills.mates_overview_items) == (3, 3)  # KAN-130 S9: part_mates 개관 모드가 살펴보는 규격 수·규격마다 분류별 보이는 부품 수
    assert s.call.answer_detail_max_chars == 1800  # KAN-130 S9: 코드가 조립하는 상세 양식의 글자 수 상한
    assert s.skills.supplier_names is False  # KAN-130: supplier_stats가 협력사 이름을 보이지 않는다(기본 꺼짐, 코드만)
    assert s.skills.quote_max_chars == 200  # KAN-130: review_outcome이 사람이 적은 글을 사실에 싣는 글자 수 상한
    assert s.timezone == "Asia/Seoul" and str(s.zone) == "Asia/Seoul"
    assert s.tracing.enabled is True and s.tracing.project == "parts-registry-chat"
    assert s.tracing.masked_keys == ("supplier_part_no", "source_text", "raw_text", "document_text")


def test_values_stay_within_contract_constants() -> None:
    s = load_chat_settings(environ={})
    assert s.call.max_skills_per_question <= CHAT_SKILLS_MAX
    assert s.input.question_max_chars <= CHAT_QUESTION_MAX
    assert s.input.history_turns <= CHAT_HISTORY_TURNS_MAX


def test_settings_are_frozen() -> None:
    s = load_chat_settings(environ={})
    with pytest.raises(ValidationError):
        s.enabled = False  # type: ignore[misc]


def test_loading_does_not_touch_config_settings() -> None:
    """config.Settings와 합치지 않는다: 기존 load_settings는 chat_settings.yaml 없이 같은 값을 낸다."""
    before = load_settings(environ=TEST_ENV, dotenv_path=None)
    load_chat_settings(environ={"CHAT_LLM_MODEL": "openai:other"})
    assert load_settings(environ=TEST_ENV, dotenv_path=None) == before
    assert "chat" not in type(before).model_fields


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh"])
def test_reasoning_effort_accepts_the_allowed_values(effort: str) -> None:
    assert ChatSettings.model_validate(raw(model__reasoning_effort=effort)).model.reasoning_effort == effort


@pytest.mark.parametrize("effort", ["none", "minimal", "max", "LOW", ""])
def test_reasoning_effort_rejects_other_values(effort: str) -> None:
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(raw(model__reasoning_effort=effort))


@pytest.mark.parametrize("changes", [
    {"call__max_skills_per_question": 0}, {"call__max_skills_per_question": 1.5}, {"call__plan_retries": -1},
    {"call__answer_max_chars": 0}, {"call__answer_preview_rows": 0}, {"call__answer_preview_facts": 0},
    {"call__suggestion_count": 0}, {"call__suggestion_count": 1.5}, {"call__suggestion_count": True},
    {"call__answer_preview_rows": -1}, {"call__answer_preview_facts": 2.5}, {"call__answer_preview_rows": True},
    {"executor__max_concurrency": 0}, {"executor__queue_size": -1},
    {"executor__question_timeout_seconds": 0}, {"model__request_timeout_seconds": 0},
    {"model__request_timeout_seconds": -1}, {"input__question_max_chars": 0}, {"input__history_turns": -1},
    {"skills__default_max_rows": 0}, {"skills__default_timeout_seconds": 0}, {"skills__default_cache_ttl_seconds": -1},
    {"skills__history_scan_reviews": 0}, {"skills__history_scan_reviews": -1}, {"skills__history_scan_reviews": 1.5},
    {"skills__history_scan_reviews": True}, {"timezone": ""}, {"timezone": 9}, {"timezone": "Asia/Nowhere"}, {"timezone": "../etc/passwd"},
    {"skills__filter_scan_rows": 0}, {"skills__filter_scan_rows": -1}, {"skills__filter_scan_rows": 1.5}, {"skills__filter_scan_rows": True},
    {"skills__relation_max_depth": 0}, {"skills__relation_max_depth": -1}, {"skills__relation_max_depth": 1.5}, {"skills__relation_max_depth": True},
    {"skills__relation_max_nodes": 0}, {"skills__relation_max_nodes": -1}, {"skills__relation_max_nodes": 1.5}, {"skills__relation_max_nodes": True},
    {"skills__compare_max_parts": 1}, {"skills__compare_max_parts": 0}, {"skills__compare_max_parts": 2.5}, {"skills__compare_max_parts": True},
    {"skills__compare_max_parts": COMPARE_PARTS_SCHEMA_MAX + 1}, {"skills__batch_max_parts": 1}, {"skills__batch_max_parts": 0},
    {"skills__batch_max_parts": 20.5}, {"skills__batch_max_parts": True},
    {"skills__compare_max_parts": 6, "skills__batch_max_parts": 5},  # 일괄 읽기 상한이 비교 상한보다 작다
    {"skills__extreme_max_limit": 0}, {"skills__extreme_max_limit": -1}, {"skills__extreme_max_limit": 2.5}, {"skills__extreme_max_limit": True},
    {"skills__extreme_max_limit": EXTREME_LIMIT_SCHEMA_MAX + 1},
    {"skills__mates_scan_parts": 0}, {"skills__mates_scan_parts": -1}, {"skills__mates_scan_parts": 2.5}, {"skills__mates_scan_parts": True},
    {"skills__mates_scan_parts": MATES_SCAN_SCHEMA_MAX + 1}, {"skills__mates_max_shown": 0}, {"skills__mates_max_shown": -1},
    {"skills__mates_max_shown": 2.5}, {"skills__mates_max_shown": True}, {"skills__mates_max_shown": MATES_LIMIT_SCHEMA_MAX + 1},
    {"call__answer_detail_max_chars": ANSWER_DETAIL_MIN_CHARS - 1}, {"call__answer_detail_max_chars": ANSWER_DETAIL_MAX_CHARS + 1},
    {"call__answer_detail_max_chars": 0}, {"call__answer_detail_max_chars": 1800.5}, {"call__answer_detail_max_chars": True},
    {"skills__mates_overview_specs": 0}, {"skills__mates_overview_specs": -1}, {"skills__mates_overview_specs": 2.5}, {"skills__mates_overview_specs": True},
    {"skills__mates_overview_items": 0}, {"skills__mates_overview_items": -1}, {"skills__mates_overview_items": 2.5}, {"skills__mates_overview_items": True},
    {"skills__mates_overview_specs": MATES_LIMIT_SCHEMA_MAX + 1}, {"skills__mates_overview_items": MATES_LIMIT_SCHEMA_MAX + 1},
    {"skills__mates_max_shown": 2, "skills__mates_overview_specs": 3},  # 개관 모드의 표시 한도는 일반 모드 상한(mates_max_shown)을 넘지 못한다
    {"skills__mates_max_shown": 2, "skills__mates_overview_items": 3},
    {"skills__quote_max_chars": 0}, {"skills__quote_max_chars": -1}, {"skills__quote_max_chars": 1.5}, {"skills__quote_max_chars": True},
    {"tracing__project": ""}, {"enabled": "yes"}, {"enabled": 1}, {"tracing__enabled": "true"},
    {"environment": "staging"}, {"call__plan_retries": True},
], ids=lambda ch: next(iter(ch)))
def test_out_of_range_or_wrong_type_is_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(raw(**changes))


def test_zero_queue_zero_retries_and_zero_ttl_are_allowed() -> None:
    s = ChatSettings.model_validate(raw(executor__queue_size=0, call__plan_retries=0, skills__default_cache_ttl_seconds=0))
    assert s.executor.queue_size == 0 and s.call.plan_retries == 0


@pytest.mark.parametrize("changes", [
    {"call__max_skills_per_question": CHAT_SKILLS_MAX + 1},
    {"input__question_max_chars": CHAT_QUESTION_MAX + 1},
    {"input__history_turns": CHAT_HISTORY_TURNS_MAX + 1},
], ids=lambda ch: next(iter(ch)))
def test_cross_check_against_contract_constants(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="계약 상수"):
        ChatSettings.model_validate(raw(**changes))


def test_contract_bound_values_themselves_are_allowed() -> None:
    ChatSettings.model_validate(raw(call__max_skills_per_question=CHAT_SKILLS_MAX, input__question_max_chars=CHAT_QUESTION_MAX,
                                    input__history_turns=CHAT_HISTORY_TURNS_MAX))


def test_question_timeout_must_cover_the_model_request_timeout() -> None:
    with pytest.raises(ValidationError, match="question_timeout_seconds"):
        ChatSettings.model_validate(raw(executor__question_timeout_seconds=19, model__request_timeout_seconds=20))
    ChatSettings.model_validate(raw(executor__question_timeout_seconds=20, model__request_timeout_seconds=20))  # 같으면 된다


def test_unknown_keys_are_rejected_at_every_level() -> None:
    for path in ("surprise", "model__surprise", "call__surprise", "executor__surprise", "input__surprise",
                 "skills__surprise", "tracing__surprise"):
        with pytest.raises(ValidationError):
            ChatSettings.model_validate(raw(**{path: 1}))


def test_missing_section_is_rejected() -> None:
    data = raw()
    del data["executor"]
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(data)


@pytest.mark.parametrize("key", ["relation_max_depth", "relation_max_nodes", "compare_max_parts", "batch_max_parts", "extreme_max_limit", "quote_max_chars", "mates_scan_parts", "mates_max_shown", "mates_overview_specs", "mates_overview_items"])
def test_relation_limits_are_required_and_not_defaulted_in_code(key: str) -> None:
    data = raw()
    del data["skills"][key]
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(data)


def test_answer_detail_max_chars_is_required_and_bounded() -> None:
    """KAN-130 S9: 상세 양식 상한은 코드에 기본값이 없고, 하한(첫 블록 하나는 실려야 한다)과 상한(웹 대화 기록의 답 길이 4000자에 머리말·안내 줄이 들어갈 여유) 안이다."""
    data = raw()
    del data["call"]["answer_detail_max_chars"]
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(data)
    for ok in (ANSWER_DETAIL_MIN_CHARS, ANSWER_DETAIL_MAX_CHARS):
        assert ChatSettings.model_validate(raw(call__answer_detail_max_chars=ok)).call.answer_detail_max_chars == ok
    assert ANSWER_DETAIL_MAX_CHARS + 400 <= 4000  # web/src/lib/chatHistory.ts의 CHAT_STORE_MAX_TEXT 안에 머리말·안내 줄이 들어간다


def test_overview_limits_may_equal_but_not_exceed_the_shown_cap() -> None:
    s = ChatSettings.model_validate(raw(skills__mates_max_shown=3, skills__mates_overview_specs=3, skills__mates_overview_items=3))
    assert (s.skills.mates_overview_specs, s.skills.mates_overview_items) == (3, 3)


def test_error_message_does_not_echo_the_input() -> None:
    with pytest.raises(ValidationError) as exc:
        ChatSettings.model_validate(raw(model__reasoning_effort="SECRET-VALUE"))
    assert "SECRET-VALUE" not in str(exc.value)


# ---------------------------------------------------------------- agent_name(챗봇 에이전트 이름)

WEB_BRAND = PROJECT_ROOT / "web" / "src" / "components" / "chat" / "chatBrand.ts"
AGENT_NAME_MAX = 20


def test_agent_name_is_read_from_the_yaml() -> None:
    assert RAW["agent_name"] == "마놀리" and load_chat_settings(environ={}).agent_name == "마놀리"


@pytest.mark.parametrize("name", ["마놀리", "가", "가" * AGENT_NAME_MAX, "Bot 2", "달 봉이"])
def test_agent_name_accepts_one_to_twenty_printable_chars(name: str) -> None:
    assert ChatSettings.model_validate(raw(agent_name=name)).agent_name == name


@pytest.mark.parametrize("name", ["", "가" * (AGENT_NAME_MAX + 1), "다랑\n이", "다랑\r이", "다랑\t이", "다랑\x00이", "다랑\x1b[0m이",
                                  " 마놀리", "마놀리 ", "\n", 3, None, ["마놀리"]], ids=repr)
def test_agent_name_rejects_empty_long_multiline_control_chars_and_non_strings(name: Any) -> None:
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(raw(agent_name=name))


def test_agent_name_is_required() -> None:
    data = raw()
    del data["agent_name"]
    with pytest.raises(ValidationError):
        ChatSettings.model_validate(data)


def test_web_brand_constant_equals_the_server_agent_name() -> None:
    """웹의 CHAT_AGENT_NAME(창 제목·런처·입력창 안내문·환영 메시지)과 서버 설정의 agent_name은 같은 값이다."""
    match = re.search(r"export const CHAT_AGENT_NAME = '([^']+)';", WEB_BRAND.read_text(encoding="utf-8"))
    assert match is not None, "chatBrand.ts에서 CHAT_AGENT_NAME 상수를 찾지 못했다"
    assert match.group(1) == load_chat_settings(environ={}).agent_name


def test_agent_name_is_not_hard_coded_in_server_code_or_prompts() -> None:
    """이름은 설정에서만 읽는다: 서버 코드·프롬프트·데모 계획표에 이름 문자열이 박혀 있지 않다(자리표시자만 쓴다)."""
    name = load_chat_settings(environ={}).agent_name
    files = [*(PROJECT_ROOT / "src" / "registry").rglob("*.py"), *(PROJECT_ROOT / "src" / "registry" / "llm" / "prompts").glob("*.md"),
             PROJECT_ROOT / "data" / "chat" / "demo_plan.yaml"]
    assert files and not [str(p.relative_to(PROJECT_ROOT)) for p in files if name in p.read_text(encoding="utf-8")]


# ---------------------------------------------------------------- CHAT_LLM_MODEL


def test_chat_llm_model_defaults_to_luna() -> None:
    assert DEFAULT_CHAT_LLM_MODEL == "openai:gpt-6-luna"
    assert load_chat_settings(environ={}).CHAT_LLM_MODEL == "openai:gpt-6-luna"


def test_chat_llm_model_is_injected_from_environ() -> None:
    assert load_chat_settings(environ={"CHAT_LLM_MODEL": "openai:gpt-6.1-sol"}).CHAT_LLM_MODEL == "openai:gpt-6.1-sol"


def test_empty_chat_llm_model_is_ignored() -> None:
    assert load_chat_settings(environ={"CHAT_LLM_MODEL": ""}).CHAT_LLM_MODEL == DEFAULT_CHAT_LLM_MODEL


def test_chat_llm_model_does_not_use_the_pipeline_llm_model() -> None:
    s = load_chat_settings(environ={"LLM_MODEL": "openai:gpt-6.1-terra"})
    assert s.CHAT_LLM_MODEL == DEFAULT_CHAT_LLM_MODEL


def test_environ_none_reads_dotenv_but_os_environ_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """environ을 주지 않으면 .env를 환경에 올린(load_dotenv, override=False) 뒤 os.environ을 쓴다. 환경 변수가 .env보다 우선한다."""
    dotenv = tmp_path / ".env"
    dotenv.write_text("CHAT_LLM_MODEL=openai:from-dotenv\n", encoding="utf-8")
    monkeypatch.setattr("registry.chat.settings.DOTENV_PATH", dotenv)
    monkeypatch.setenv("CHAT_LLM_MODEL", "placeholder")  # 시험 뒤 원래 상태(없음)로 되돌리려고 먼저 기록해 둔다
    monkeypatch.delenv("CHAT_LLM_MODEL")
    assert load_chat_settings().CHAT_LLM_MODEL == "openai:from-dotenv"
    monkeypatch.setenv("CHAT_LLM_MODEL", "openai:from-os")
    assert load_chat_settings().CHAT_LLM_MODEL == "openai:from-os"


def test_custom_path_is_read(tmp_path: Path) -> None:
    path = tmp_path / "chat.yaml"
    path.write_text(yaml.safe_dump(raw(enabled=False)), encoding="utf-8")
    assert load_chat_settings(environ={}, path=path).enabled is False
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="매핑"):
        load_chat_settings(environ={}, path=path)


def test_env_example_lists_chat_llm_model() -> None:
    values = dotenv_values(PROJECT_ROOT / ".env.example")
    assert values.get("CHAT_LLM_MODEL") == DEFAULT_CHAT_LLM_MODEL
    text = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    index = text.index("CHAT_LLM_MODEL=openai:gpt-6-luna")
    assert text[index - 1].startswith("#"), "CHAT_LLM_MODEL 앞에 설명 주석 한 줄이 있어야 한다"


def test_timezone_is_validated_as_an_iana_zone_and_exposed_as_zoneinfo() -> None:
    from zoneinfo import ZoneInfo

    assert ChatSettings.model_validate(raw(timezone="America/New_York")).zone == ZoneInfo("America/New_York")
    assert ChatSettings.model_validate(raw(timezone="UTC")).zone == ZoneInfo("UTC")
    with pytest.raises(ValidationError) as caught:
        ChatSettings.model_validate(raw(timezone="Asia/Nowhere"))
    assert "Nowhere" not in str(caught.value)  # 오류 메시지에 입력 값을 싣지 않는다


def test_skill_context_fakes_match_the_settings_values() -> None:
    """시험용 SkillContext(tests/chat_fakes.skill_ctx)의 시간대·미리 보기 수·이력 상한은 chat_settings.yaml과 같다."""
    from tests.chat_fakes import skill_ctx

    s = load_chat_settings(environ={})
    ctx = skill_ctx()
    assert ctx.timezone == s.zone and ctx.preview_rows == s.call.answer_preview_rows and ctx.preview_facts == s.call.answer_preview_facts
    assert ctx.history_scan_reviews == s.skills.history_scan_reviews
    assert (ctx.compare_max_parts, ctx.batch_max_parts) == (s.skills.compare_max_parts, s.skills.batch_max_parts)
    assert ctx.extreme_max_limit == s.skills.extreme_max_limit
    assert SkillContext(source=None, environment="development", max_rows=20, now=lambda: None).supplier_names is False  # 안전한 기본: 협력사 이름 숨김
    assert (ctx.mates_scan_parts, ctx.mates_max_shown) == (s.skills.mates_scan_parts, s.skills.mates_max_shown)
    assert (ctx.mates_overview_specs, ctx.mates_overview_items) == (s.skills.mates_overview_specs, s.skills.mates_overview_items)
