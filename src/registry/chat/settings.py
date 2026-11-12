"""챗봇 설정(PRD-chatbot 4절). 저장소 루트의 chat_settings.yaml과 환경변수 CHAT_LLM_MODEL을 읽는다.

- config.Settings와 합치지 않는다(기존 load_settings 호출에 영향이 없다).
- 모든 섹션은 frozen·extra="forbid"이고 숫자는 strict와 범위로 검증한다. 처음 정한 값이고 평가 결과로 조정한다.
- 계약 상수(registry.contracts.CHAT_*)는 상한이다. 설정은 그 이하여야 한다.
- 검증 오류 메시지에 입력 값을 넣지 않는다(hide_input_in_errors).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from registry.config import DOTENV_PATH, PROJECT_ROOT
from registry.contracts import (
    CHAT_HISTORY_TURNS_MAX, CHAT_QUESTION_MAX, CHAT_SKILLS_MAX, ChatEnvironment,
)

CHAT_SETTINGS_PATH = PROJECT_ROOT / "chat_settings.yaml"
DEFAULT_CHAT_LLM_MODEL = "openai:gpt-6-luna"
AGENT_NAME_MAX_CHARS = 20  # 에이전트 이름의 글자 수 상한(인사·프롬프트·창 제목에 그대로 쓴다)
EXTREME_LIMIT_SCHEMA_MAX = 100  # part_extreme 인자(limit)의 스키마 상한. 설정 extreme_max_limit는 이 값 이하다
MATES_SCAN_SCHEMA_MAX = 200  # part_mates가 상대 분류마다 판정하려고 읽는 후보 수의 상한. 검색 한 쪽의 크기 상한(skills.common.SOURCE_PAGE_SIZE_MAX)과 같다(시험이 맞춰 본다)
MATES_LIMIT_SCHEMA_MAX = 50  # part_mates 인자(limit)의 스키마 상한. 설정 mates_max_shown은 이 값 이하다
ANSWER_DETAIL_MIN_CHARS = 200  # 상세 양식 상한의 하한. 이보다 작으면 첫 블록 하나도 못 싣는다
ANSWER_DETAIL_MAX_CHARS = 3000  # 상세 양식 상한의 상한. 웹이 저장하는 답 한 건의 길이 상한(chatHistory의 CHAT_STORE_MAX_TEXT 4000)에 머리말·안내 줄이 들어갈 여유를 둔다
COMPARE_PARTS_SCHEMA_MAX = 20  # part_compare 인자(part_nos)의 스키마 상한. 설정 compare_max_parts는 이 값 이하다(스키마가 넘치는 인자를 먼저 거른다)


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class ChatModelSettings(_Section):
    # low~xhigh만 둔다(Sol이 none·minimal을 400으로 거부했다. config.LlmSettings와 같은 값)
    reasoning_effort: Literal["low", "medium", "high", "xhigh"]
    request_timeout_seconds: float = Field(gt=0)  # 모델 요청 한 번의 제한 시간(초)


class ChatCallSettings(_Section):
    max_skills_per_question: int = Field(ge=1, strict=True)  # 계약 CHAT_SKILLS_MAX 이하
    plan_retries: int = Field(ge=0, strict=True)  # 계획 검증 실패 시 오류를 붙여 다시 묻는 횟수
    answer_max_chars: int = Field(ge=1, strict=True)
    answer_preview_rows: int = Field(ge=1, strict=True)  # 코드 문장이 표에서 첫 열 값을 미리 보여 주는 행 수(나머지는 '외 N건')
    answer_preview_facts: int = Field(ge=1, strict=True)  # 코드 문장이 나열하는 사실의 수(나머지는 '외 N개 항목')
    navigate_preview_facts: int = Field(ge=1, strict=True)  # 바로 이동하는 답(KAN-130)이 나열하는 사실의 수(화면이 상세를 보이므로 짧게)
    navigate_preview_rows: int = Field(ge=1, strict=True)  # 바로 이동하는 답이 표에서 미리 보여 주는 첫 열 값의 수
    max_chain_parts: int = Field(ge=1, strict=True)  # 호출 잇기(from_call)에서 앞 호출이 찾은 부품 가운데 뒤 호출을 부를 품번의 수 상한(넘으면 앞쪽만 쓰고 알린다)
    suggestion_count: int = Field(ge=1, strict=True)  # 범위 밖·모호·인사 답이 보여 주는 예시 질문 수
    answer_detail_max_chars: int = Field(ge=ANSWER_DETAIL_MIN_CHARS, le=ANSWER_DETAIL_MAX_CHARS, strict=True)  # 코드가 조립하는 상세 양식(SkillResult.detail)의 글자 수 상한(넘으면 뒤쪽 블록을 통째로 뺀다, KAN-130 S9)


class ChatExecutorSettings(_Section):
    max_concurrency: int = Field(ge=1, strict=True)  # 동시에 처리하는 질문 수(전용 스레드 풀 크기)
    queue_size: int = Field(ge=0, strict=True)  # 기다리는 질문 수. 넘으면 CHAT_BUSY
    question_timeout_seconds: float = Field(gt=0)  # 질문 하나의 제한 시간


class ChatInputSettings(_Section):
    question_max_chars: int = Field(ge=1, strict=True)  # 계약 CHAT_QUESTION_MAX 이하
    history_turns: int = Field(ge=0, strict=True)  # 계약 CHAT_HISTORY_TURNS_MAX 이하


class ChatSkillsSettings(_Section):
    default_max_rows: int = Field(ge=1, strict=True)
    default_timeout_seconds: float = Field(gt=0)
    default_cache_ttl_seconds: int = Field(ge=0, strict=True)  # 0이면 캐시 없음
    filter_scan_rows: int = Field(ge=1, strict=True)  # 여러 조건으로 걸러 낼 때 검토 대기 목록에서 읽는 행 수 상한(넘으면 일부만 조회했다고 알린다)
    history_scan_reviews: int = Field(ge=1, strict=True)  # 작업 내역(review_activity)이 결과(outcome) 조건을 가리려고 따져 보는 결정 건수 상한(넘으면 최신 N건 안에서만 찾았다고 알린다)
    relation_max_depth: int = Field(ge=1, strict=True)  # 온톨로지 관계 추적(ontology_relations)이 따라가는 단계 수 상한
    relation_max_nodes: int = Field(ge=1, strict=True)  # 관계 추적이 한 번에 훑는 항목(노드) 수 상한(넘으면 탐색을 멈추고 한도에 닿았다고 알린다)
    compare_max_parts: int = Field(ge=2, le=COMPARE_PARTS_SCHEMA_MAX, strict=True)  # part_compare가 한 번에 견주는 품번 수 상한
    batch_max_parts: int = Field(ge=2, strict=True)  # 부품 일괄 읽기(parts_batch) 한 번에 읽는 품번 수 상한. compare_max_parts 이상

    @model_validator(mode="after")
    def _batch_covers_compare(self) -> ChatSkillsSettings:
        """비교할 부품을 한 번에 읽을 수 있어야 한다(일괄 읽기 상한이 비교 상한보다 작으면 비교가 쪼개져 읽힌다)."""
        if self.batch_max_parts < self.compare_max_parts:
            raise ValueError(f"skills.batch_max_parts({self.batch_max_parts})가 compare_max_parts({self.compare_max_parts})보다 작다")
        return self
    extreme_max_limit: int = Field(ge=1, le=EXTREME_LIMIT_SCHEMA_MAX, strict=True)  # part_extreme이 한 번에 찾는 부품 수(상위 N개) 상한
    supplier_names: bool = Field(strict=True)  # supplier_stats가 협력사 이름을 보여 줄지(false면 협력사 코드만, 협력사 품번 값은 켜도 싣지 않는다)
    quote_max_chars: int = Field(ge=1, strict=True)  # 사람이 적은 글(반려 메모 등)·문서에서 온 문장을 사실에 싣는 글자 수 상한(넘으면 자르고 …을 붙인다)
    mates_scan_parts: int = Field(ge=1, le=MATES_SCAN_SCHEMA_MAX, strict=True)  # part_mates가 상대 분류마다 짝인지 판정하려고 읽는 후보 부품 수 상한(넘으면 앞쪽만 판정했다고 알린다)
    mates_max_shown: int = Field(ge=1, le=MATES_LIMIT_SCHEMA_MAX, strict=True)  # part_mates가 상대 분류마다 보여 주는 맞는 부품 수 상한(인자 limit의 기본이자 최대)
    mates_overview_specs: int = Field(ge=1, le=MATES_LIMIT_SCHEMA_MAX, strict=True)  # part_mates 개관 모드(기준 부품 없이 짝을 물을 때)가 살펴보고 보여 주는 규격 수 상한. mates_max_shown 이하(KAN-130 S9)
    mates_overview_items: int = Field(ge=1, le=MATES_LIMIT_SCHEMA_MAX, strict=True)  # 개관 모드가 규격 하나에서 분류마다 보여 주는 부품 수 상한(나머지는 '외 N건'). mates_max_shown 이하

    @model_validator(mode="after")
    def _overview_within_shown(self) -> ChatSkillsSettings:
        """개관 모드의 표시 한도는 일반 모드의 분류별 표시 상한을 넘지 않는다(개관은 짧게 훑는 모드다)."""
        for name, value in (("mates_overview_specs", self.mates_overview_specs), ("mates_overview_items", self.mates_overview_items)):
            if value > self.mates_max_shown:
                raise ValueError(f"skills.{name}({value})가 mates_max_shown({self.mates_max_shown})보다 크다")
        return self


class ChatTracingSettings(_Section):
    enabled: bool = Field(strict=True)  # LANGSMITH_TRACING 환경변수가 꺼져 있으면 기록하지 않는다
    project: str = Field(min_length=1)
    masked_keys: tuple[str, ...]  # 이 키의 값은 추적 payload에서 "[masked]"로 바꾼다


class ChatSettings(_Section):
    """chat_settings.yaml(소문자 섹션) + 환경변수 CHAT_LLM_MODEL."""

    agent_name: str = Field(min_length=1, max_length=AGENT_NAME_MAX_CHARS, strict=True)  # 챗봇 에이전트 이름. 코드에 직접 쓰지 않고 여기서 읽는다
    timezone: str = Field(min_length=1, strict=True)  # 날짜 질문("어제")의 현지 날짜 경계를 정하는 IANA 시간대 이름(예 Asia/Seoul)
    enabled: bool = Field(strict=True)  # 끄는 스위치. 기본 켜짐
    environment: ChatEnvironment  # 운영 배포에서 production으로 바꾼다
    model: ChatModelSettings
    call: ChatCallSettings
    executor: ChatExecutorSettings
    input: ChatInputSettings
    skills: ChatSkillsSettings
    tracing: ChatTracingSettings

    CHAT_LLM_MODEL: str = Field(default=DEFAULT_CHAT_LLM_MODEL, min_length=1)  # .env의 CHAT_LLM_MODEL로만 바꾼다

    @field_validator("agent_name")
    @classmethod
    def _agent_name_is_one_printable_line(cls, name: str) -> str:
        """이름은 한 줄이어야 한다: 줄바꿈·탭 같은 제어 문자와 앞뒤 공백을 허용하지 않는다(프롬프트·문장에 그대로 들어간다)."""
        if not name.isprintable() or name != name.strip():
            raise ValueError("agent_name에는 줄바꿈·제어 문자·앞뒤 공백을 쓸 수 없다")
        return name

    @field_validator("timezone")
    @classmethod
    def _timezone_is_known(cls, name: str) -> str:
        """IANA 시간대 이름이어야 한다(날짜 경계를 이 시간대로 계산하므로 모르는 이름은 시작할 때 거절한다)."""
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("timezone이 알려진 IANA 시간대 이름이 아니다") from None
        return name

    @property
    def zone(self) -> ZoneInfo:
        """timezone을 ZoneInfo로(검증을 통과한 이름이다)."""
        return ZoneInfo(self.timezone)

    @model_validator(mode="after")
    def _within_contract_bounds(self) -> ChatSettings:
        """설정 상한은 계약 상수 이하다(계약 스키마가 이미 거르는 값을 설정이 넓히지 않는다)."""
        checks = (
            ("call.max_skills_per_question", self.call.max_skills_per_question, "CHAT_SKILLS_MAX", CHAT_SKILLS_MAX),
            ("input.question_max_chars", self.input.question_max_chars, "CHAT_QUESTION_MAX", CHAT_QUESTION_MAX),
            ("input.history_turns", self.input.history_turns, "CHAT_HISTORY_TURNS_MAX", CHAT_HISTORY_TURNS_MAX),
        )
        for name, value, bound_name, bound in checks:
            if value > bound:
                raise ValueError(f"{name}({value})가 계약 상수 {bound_name}({bound})를 넘는다")
        return self

    @model_validator(mode="after")
    def _question_timeout_covers_model(self) -> ChatSettings:
        """질문 제한 시간은 모델 요청 제한 시간 이상이어야 한다(모델 호출 한 번도 못 기다리는 설정을 막는다)."""
        if self.executor.question_timeout_seconds < self.model.request_timeout_seconds:
            raise ValueError(f"executor.question_timeout_seconds({self.executor.question_timeout_seconds:g})가 "
                             f"model.request_timeout_seconds({self.model.request_timeout_seconds:g})보다 작다")
        return self


def load_chat_settings(
    environ: Mapping[str, str] | None = None,
    path: Path = CHAT_SETTINGS_PATH,
) -> ChatSettings:
    """environ을 주면 그것만 쓴다(테스트). 주지 않으면 .env를 환경에 올린 뒤(load_dotenv, override=False) os.environ을 쓴다."""
    if environ is None:
        if DOTENV_PATH.exists():
            load_dotenv(DOTENV_PATH, override=False)
        environ = os.environ
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}가 비어 있거나 매핑이 아닙니다")
    model = environ.get("CHAT_LLM_MODEL", "")
    values = {**raw, "CHAT_LLM_MODEL": model} if model != "" else raw
    return ChatSettings.model_validate(values)
