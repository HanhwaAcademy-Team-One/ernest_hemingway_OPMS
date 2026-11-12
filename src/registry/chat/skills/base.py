"""스킬 기반 타입(PRD-chatbot 5절). 스킬은 ChatReadSource로 읽고 SkillResult를 돌려주는 읽기 전용 조회다.

- SkillSpec: 계획 LLM이 보는 설명, 사용자에게 보이는 짧은 예시 질문(suggestion)과 입력 스키마(extra="forbid" 필수, 등록부가 검사한다)
- SkillContext: 실행에 필요한 읽기 통로·환경·행 수 상한·시계(테스트에서 고정한다)
- SkillResult: facts·tables·references·links·sources·warnings. 답에 쓸 모든 값은 여기로 나가고 모든 셀에 source_ids가 붙는다.
  headline(선택)은 found 답의 첫 줄이다: 서버 값을 옮긴 해요체 한 줄이라 값 대조의 허용 집합에도 들어간다.
  detail(선택)은 코드가 만든 상세 양식 블록이다(KAN-130 S9): 있으면 서비스가 LLM 없이 headline + 블록으로 답을 조립한다
- SkillGuard: 이후 보안 검토 확장 지점(before에서 거절, after에서 결과 가공)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from registry.chat.source import ChatReadSource
from registry.contracts import (
    ChatEnvironment, ChatFact, ChatLink, ChatReference, ChatSource, ChatSourceKind, ChatTable, ChatVerification,
    ChatWarning,
)

SKILL_ID_PATTERN = r"^[a-z][a-z0-9_]*$"
DESCRIPTION_MIN_CHARS = 10  # 계획 LLM이 읽는 설명의 길이 범위(사람이 검토한 문장)
DESCRIPTION_MAX_CHARS = 400
SUGGESTION_MIN_CHARS = 1  # 사용자에게 보이는 짧은 예시 질문의 길이 범위
SUGGESTION_MAX_CHARS = 28


class SkillSpec(BaseModel):
    """스킬 한 개의 명세. 불변."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    skill_id: str = Field(pattern=SKILL_ID_PATTERN)  # 등록부에서 유일
    description: str = Field(min_length=DESCRIPTION_MIN_CHARS, max_length=DESCRIPTION_MAX_CHARS)  # 계획 LLM이 보는 설명
    suggestion: str = Field(min_length=SUGGESTION_MIN_CHARS, max_length=SUGGESTION_MAX_CHARS)  # 사용자에게 보이는 짧은 예시 질문
    input_schema: type[BaseModel]  # model_config extra="forbid" 필수(등록부가 검사한다)
    data_kinds: tuple[ChatSourceKind, ...]
    max_rows: int | None = Field(default=None, ge=1)  # None이면 SkillContext.max_rows(settings.skills.default_max_rows)
    timeout_seconds: float | None = Field(default=None, gt=0)  # None이면 settings.skills.default_timeout_seconds
    cache_ttl_seconds: int | None = Field(default=None, ge=0)  # 0이면 캐시 없음, None이면 settings 기본값
    # 호출 잇기(앞 조회가 찾은 부품을 뒤 조회의 인자로 넘긴다). 이름이 아니라 명세의 데이터로 정한다(planning.chain_errors·service._run_calls)
    yields_parts: bool = False  # 결과의 part 참조가 곧 '찾은 부품'이라 뒤 호출의 기준 부품으로 쓸 수 있다
    chain_arg: str | None = None  # 앞 호출이 찾은 품번을 받을 수 있는 인자 이름(input_schema의 문자열 필드)


@dataclass(frozen=True)
class SkillContext:
    """스킬 실행 환경. 매직 넘버는 여기와 설정에서 받는다."""

    source: ChatReadSource
    environment: ChatEnvironment
    max_rows: int
    now: Callable[[], datetime]  # observed_at용. 테스트에서 고정한다
    filter_scan_rows: int | None = None  # 조건을 코드로 걸러 낼 때 읽는 행 수 상한(settings.skills.filter_scan_rows). None이면 한 쪽(max_rows)만 읽는다
    timezone: tzinfo = UTC  # 날짜 질문의 현지 날짜 경계·표시 시각의 시간대(settings.timezone). 서버 시각은 UTC다
    preview_rows: int | None = None  # 사실 한 줄이 미리 보여 주는 행 수(settings.call.answer_preview_rows). None이면 max_rows
    preview_facts: int | None = None  # 사실 한 줄이 미리 보여 주는 항목 수(settings.call.answer_preview_facts). None이면 max_rows
    history_scan_reviews: int | None = None  # 결과(outcome) 조건을 가리려고 따져 보는 결정 건수 상한(settings.skills.history_scan_reviews). None이면 filter_scan_rows 또는 max_rows
    relation_max_depth: int | None = None  # 온톨로지 관계 추적의 단계 수 상한(settings.skills.relation_max_depth). None이면 요청한 깊이 그대로
    relation_max_nodes: int | None = None  # 온톨로지 관계 추적이 훑는 항목 수 상한(settings.skills.relation_max_nodes). None이면 스키마 전체
    compare_max_parts: int | None = None  # part_compare가 한 번에 견주는 품번 수 상한(settings.skills.compare_max_parts). None이면 max_rows
    batch_max_parts: int | None = None  # 부품 일괄 읽기 한 번에 읽는 품번 수 상한(settings.skills.batch_max_parts). None이면 max_rows
    extreme_max_limit: int | None = None  # part_extreme이 한 번에 찾는 부품 수 상한(settings.skills.extreme_max_limit). None이면 max_rows
    mates_scan_parts: int | None = None  # part_mates가 상대 분류마다 판정하려고 읽는 후보 부품 수 상한(settings.skills.mates_scan_parts). None이면 filter_scan_rows 또는 max_rows
    mates_max_shown: int | None = None  # part_mates가 상대 분류마다 보여 주는 맞는 부품 수 상한(settings.skills.mates_max_shown). None이면 max_rows
    mates_overview_specs: int | None = None  # part_mates 개관 모드가 살펴보고 보여 주는 규격 수 상한(settings.skills.mates_overview_specs). None이면 mates_max_shown
    mates_overview_items: int | None = None  # 개관 모드가 규격 하나에서 분류마다 보여 주는 부품 수 상한(settings.skills.mates_overview_items). None이면 mates_max_shown
    supplier_names: bool = False  # supplier_stats가 협력사 이름을 싣는가(settings.skills.supplier_names). 기본은 협력사 코드만
    quote_max_chars: int | None = None  # 사람이 적은 글(검토 메모)·문서에서 온 문장을 사실에 싣는 글자 수 상한(settings.skills.quote_max_chars). None이면 자르지 않는다(서버가 이미 자른 길이)


@dataclass(frozen=True)
class SkillResult:
    """스킬 한 번의 결과. 0건은 empty, 저장소 장애는 error, 후보가 여럿이면 ambiguous다."""

    outcome: Literal["found", "empty", "ambiguous", "error"]
    facts: list[ChatFact] = field(default_factory=list)
    tables: list[ChatTable] = field(default_factory=list)
    references: list[ChatReference] = field(default_factory=list)
    links: list[ChatLink] = field(default_factory=list)  # 존재를 확인한 대상만
    sources: list[ChatSource] = field(default_factory=list)
    warnings: list[ChatWarning] = field(default_factory=list)
    reason: str | None = None  # 사람이 읽는 짧은 사유(코드가 정한 문장)
    headline: str | None = None  # found 코드 문장의 첫 줄(해요체 한 줄). 서버 값으로만 만들고 새로 판단하지 않는다. None이면 일반 문구를 쓴다
    # 코드가 만든 상세 양식(KAN-130 S9, docs/changes/KAN-130-S9-form.md). 원소 하나가 섹션(블록) 하나이고 줄바꿈이 들어 있다.
    # 값은 같은 결과의 facts·tables에서 코드가 옮긴 것뿐이다. found일 때만 쓴다. 비어 있으면 양식이 없는 결과라 LLM 문장 경로(answer_found)를 쓴다
    detail: list[str] = field(default_factory=list)
    # 링크가 물은 내역을 정확히 담는 화면인가(KAN-130). False면 링크는 버튼으로만 두고 바로 이동하지 않는다
    # (조건을 화면이 표현하지 못해 이동한 화면이 답보다 넓은 결과를 보이는 경우)
    exact_link: bool = True


class Skill(Protocol):
    """등록부에 넣는 스킬. spec과 run만 가진다."""

    spec: SkillSpec

    def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult: ...


class SkillGuard(Protocol):
    """이후 보안 검토 확장 지점."""

    def before(self, spec: SkillSpec, args: BaseModel) -> None: ...  # 거절하려면 예외

    def after(self, spec: SkillSpec, result: SkillResult) -> SkillResult: ...


def make_source(
    kind: ChatSourceKind,
    reference: str,
    label: str,
    environment: ChatEnvironment,
    verification: ChatVerification,
    observed_at: datetime | str | None = None,
) -> ChatSource:
    """출처 한 개를 서버 코드로 만든다. source_id는 f"{kind}:{reference}"이고 LLM 문자열을 쓰지 않는다.

    observed_at은 ISO 8601 문자열이거나 datetime이다(datetime이면 isoformat으로 바꾼다). 정적 안내·정책이면 None.
    """
    stamp = observed_at.isoformat() if isinstance(observed_at, datetime) else observed_at
    return ChatSource(source_id=f"{kind}:{reference}", kind=kind, environment=environment, verification=verification,
                      label=label, observed_at=stamp, reference=reference)
