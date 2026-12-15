"""환경 변수(.env)와 settings.yaml을 읽어 하나의 불변 설정 객체로 제공한다.

- 환경 변수가 .env보다 우선한다(load_dotenv(override=False)). langgraph dev는 .env.studio를 먼저 환경에 올리므로
  Studio에서는 .env.studio 값이 이기고, 비밀 값만 .env나 사용자 환경 변수에서 온다.
- API 키(OPENAI_API_KEY, LANGSMITH_API_KEY)는 라이브러리가 환경에서 직접 읽으므로 이 객체에 담지 않는다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from registry import dburl
from registry.contracts import PAGE_MAX, SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_PAGE_SIZE, SEARCH_SCHEMA_MAX_TEXT
from registry.normalizing import MAX_DECIMAL_PLACES, fits_round_context
from registry.ontology.terms import MIN_TERM_LENGTH, normalize_term
from registry.part_no import MAX_DIGITS, MIN_DIGITS, PREFIX_PATTERN, PartNoFormat

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = PROJECT_ROOT / "settings.yaml"
DOTENV_PATH = PROJECT_ROOT / ".env"

Level = Literal["error", "warning"]
# interrupt: 모든 건을 사람이 결정한다. auto: 평가 전용(auto_decide). agent: 에이전트 승인(신규·기존 품번 연결)을 자동 등록하고
# 나머지는 interrupt와 같다(CR-013 8단계, decision.agent_decide)
ReviewMode = Literal["interrupt", "auto", "agent"]
RegisterMode = Literal["commit", "dry_run"]
Neo4jTarget = Literal["main", "eval"]


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MappingScore(_Section):
    base: float
    direct_term: float
    distinguishing: float
    competing_penalty: float
    distinguishing_missing_cap: float
    round_digits: int


class MappingSettings(_Section):
    threshold: float
    max_candidates: int
    score: MappingScore
    fail_non_spec: bool  # 사양·속성 값이 없는 문서를 map_class에서 실패로 끝낸다(KAN-119). 끄면 검토 대기로 보낸다
    non_spec_reason_max_chars: int  # 실패 이유에 싣는 LLM 판단 문장의 길이 상한(문서에서 온 데이터라 자른다)


class ExtractSettings(_Section):
    max_retry: int
    retryable_codes: tuple[str, ...]
    retry_missing_only_if_seen: bool
    evidence_mismatch_confidence_cap: float


class NormalizeSettings(_Section):
    null_tokens: tuple[str, ...]
    decimal_places: int
    max_value_length: int

    @model_validator(mode="after")
    def _decimal_places_fit_rounding(self) -> NormalizeSettings:
        """BUG-003: 정수부 상한 + decimal_places가 반올림 정밀도(normalizing.ROUND_CONTEXT) 안에 들어야 quantize가 실패하지 않는다."""
        if not fits_round_context(self.decimal_places):
            raise ValueError(f"normalize.decimal_places({self.decimal_places})가 상한 {MAX_DECIMAL_PLACES}을 넘는다")
        return self


class DedupeSettings(_Section):
    confirmed: float
    suspected: float
    top_k: int


class QuoteSettings(_Section):
    amount_tolerance_ratio: float = Field(ge=0, lt=1)  # amount_mismatch: |수량 × 단가 - 금액| ≤ 이 비율 × |금액|이면 맞다고 본다


class RetrySettings(_Section):
    max_attempts: int
    initial_interval: float
    backoff: float


class LlmSettings(_Section):
    temperature: float | None  # null이면 모델에 보내지 않는다(D19)
    # low~xhigh만 둔다. GPT-6.1 Sol이 none·minimal·max를 400으로 거부했다(10/30). Terra·Luna 모델 페이지는 none~max(11/02 확인)
    reasoning_effort: Literal["low", "medium", "high", "xhigh"]
    max_calls_per_invocation: int
    request_timeout: float = Field(gt=0)  # 초. 없으면 SDK가 무제한으로 기다린다(D18)


MULTIPART_MAX_FILES = 1000  # Starlette Request.form 기본 max_files. 폴더 파트 수가 이것을 넘으면 FastAPI가 먼저 400을 낸다(CR-006)


class UploadBatchSettings(_Section):
    """묶음 업로드(CR-006 A-26). 처음 정한 값이고 운영하며 조정한다. 범위는 스키마 검증 경계다."""

    max_archive_bytes: int = Field(gt=0, strict=True)  # 압축 파일 자체 크기
    max_members: int = Field(gt=0, strict=True)  # 문서로 등록하는 항목 수
    max_unpacked_bytes: int = Field(gt=0, strict=True)  # 등록할 항목의 해제 크기 합
    max_path_chars: int = Field(gt=0, strict=True)  # 정규화한 상대 경로 길이(EOCD 선검사의 중앙 디렉터리 바이트 상한에도 쓴다)
    max_concurrent: int = Field(gt=0, strict=True)  # 프로세스 안 동시 묶음 처리 수


class UploadSettings(_Section):
    max_bytes: int
    max_sheets: int
    max_rows_per_sheet: int
    max_merged_cells: int = Field(gt=0, strict=True)  # KAN-79. 파일 전체 병합 범위가 덮는 칸 합계(xlsx 열기 전 검사)
    max_blocks: int
    max_name_chars: int = Field(gt=0, strict=True)  # CR-006. 경로를 뗀 파일 이름 길이
    max_zip_entries: int = Field(gt=0, le=MULTIPART_MAX_FILES, strict=True)  # CR-006. ZIP 목록 항목 수(묶음·xlsx 공통)
    batch: UploadBatchSettings

    @model_validator(mode="after")
    def _members_within_entries(self) -> UploadSettings:
        if self.batch.max_members > self.max_zip_entries:
            raise ValueError("upload.batch.max_members가 upload.max_zip_entries보다 크다")
        return self


class BodyLimitRoute(_Section):
    """요청 본문 크기 상한 표의 한 행(CR-006 H44). path는 정확한 경로이거나 {name} 자리 표시가 있는 틀이다."""

    method: Literal["GET", "POST", "PATCH", "PUT", "DELETE"]
    path: str = Field(pattern=r"^/[A-Za-z0-9_\-/{}]*$")
    max_bytes: int = Field(gt=0, strict=True)


class BodyLimitSettings(_Section):
    default_bytes: int = Field(gt=0, strict=True)  # 표에 없는 경로의 상한
    routes: tuple[BodyLimitRoute, ...]


MAX_RUNNER_WORKERS = 4  # 스키마 검증 경계(CR-008 P2). 운영 값은 settings.yaml api.runner_workers

# BUG-006. 허용 호스트는 포트 없는 소문자 호스트 이름 또는 대괄호로 감싼 IPv6다(와일드카드 '*'는 받지 않는다).
# 허용 출처는 브라우저가 보내는 Origin 직렬화 그대로(소문자 scheme://host[:port], 경로·끝 '/' 없음). 'null'은 받지 않는다
_GUARD_HOST = r"(?:[a-z0-9](?:[a-z0-9.\-]*[a-z0-9])?|\[[0-9a-f:.]+\])"
GuardHost = Annotated[str, Field(pattern=rf"^{_GUARD_HOST}$")]
GuardOrigin = Annotated[str, Field(pattern=rf"^https?://{_GUARD_HOST}(?::[0-9]{{1,5}})?$")]
_DEV_PC_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})  # KAN-124. 로그인 끄기(AUTH_DISABLED)를 켤 수 있는 Host 허용 목록


class RequestGuardSettings(_Section):
    """요청 출처 검사(BUG-006, api/guards.py). Host 머리 허용 목록과 쓰기 요청의 Origin 허용 목록."""

    allowed_hosts: tuple[GuardHost, ...] = Field(min_length=1)
    # Host와 같은 출처(같은 host:port)의 Origin은 적지 않아도 받는다. 여기에는 다른 출처에서 API를 바로 부르는 화면만 적는다
    allowed_origins: tuple[GuardOrigin, ...]


class AutoStartSettings(_Section):
    """시작 대기 문서 자동 시작(KAN-96, api/auto_start.py)."""

    enabled: bool = Field(strict=True)
    max_waiting: int = Field(ge=1, strict=True)
    retry_seconds: float = Field(gt=0)  # 회차가 오류로 끝난 뒤 다시 볼 간격


class ApiSettings(_Section):
    max_queue: int
    max_concurrent_downloads: int = Field(gt=0, strict=True)  # CR-006. 원본 내려받기·원문 보기 동시 수
    body_limit: BodyLimitSettings  # CR-006. 요청 본문 크기 상한(api/body_limit.py)
    runner_workers: int = Field(ge=1, le=MAX_RUNNER_WORKERS, strict=True)  # 실행기 작업 스레드 수(CR-008)
    request_guard: RequestGuardSettings  # BUG-006. Host·Origin·Content-Type 검사(api/guards.py)
    auto_start: AutoStartSettings  # KAN-96. 시작 대기 문서 자동 시작

    @model_validator(mode="after")
    def _auto_start_leaves_room(self) -> ApiSettings:
        """자동 시작이 대기열을 다 채우면 사람 작업이 429를 받는다. 자리를 남기도록 max_queue보다 작아야 한다."""
        if self.auto_start.max_waiting >= self.max_queue:
            raise ValueError(f"api.auto_start.max_waiting({self.auto_start.max_waiting})은 "
                             f"api.max_queue({self.max_queue})보다 작아야 한다")
        return self


class PartNoSettings(_Section):
    """신규 품번 형식(CR-001). 범위는 스키마 검증 경계이고 운영 임계값이 아니다."""

    prefix: str = Field(pattern=PREFIX_PATTERN)
    digits: int = Field(ge=MIN_DIGITS, le=MAX_DIGITS, strict=True)

    def to_format(self) -> PartNoFormat:
        return PartNoFormat(prefix=self.prefix, digits=self.digits)


class ReconcileSettings(_Section):
    """registry reconcile의 보고 기준(CR-001 D-i). 보고 전용이라 예약 동작에는 영향이 없다."""

    stale_reservation_days: int = Field(ge=1, strict=True)  # 이보다 오래된 진행 중 검토 건의 active 예약을 보고한다


class SplitAutoConfirmSettings(_Section):
    """분할의 자동 확정(CR-012 3.4절, 사용자 결정 11/09). 어떤 분할이 '애매함 없음'인지는 코드 상수가 정한다
    (split.can_auto_confirm). 애매한 분할을 규칙의 추천대로 넘기는 것은 resolve_ambiguous가 켜고 끈다(split.auto_decision).
    이 설정은 코드가 정한 범위 안에서 조이기만 한다."""

    enabled: bool = Field(strict=True)  # false면 분할 확인이 필요한 문서는 항상 사람이 확인한다(M17 그대로)
    max_candidates: int = Field(ge=1, strict=True)  # 나누는 후보가 이 수를 넘으면 사람이 확인한다
    resolve_ambiguous: bool = Field(strict=True)  # false면 애매한 분할(애매함 없음이 아닌 것)은 사람이 확인한다(11/09 이전 단계 동작)


class SplitSettings(_Section):
    """한 문서 여러 부품(다중 후보) 분할(CR-012 4.10절). 처음 정한 값이고 운영하며 조정한다."""

    enabled: bool  # false면 새로 계획하는 문서를 single로 처리한다(M10). 엑셀 머리글 규칙은 이 값과 무관하다
    max_candidates: int = Field(gt=0, strict=True)  # 넘으면 그 문서는 failed(일부만 처리하지 않는다)
    min_header_property_terms: int = Field(gt=0, strict=True)  # 부품 목록형 표: 머리글 칸 중 속성 표기에 맞는 칸 수
    label_max_chars: int = Field(gt=0, strict=True)  # 후보 표시 이름 길이
    item_name_headers: tuple[str, ...]  # 품명 칸 머리글 단어(문서 양식의 단어라 온톨로지가 아닌 settings에 둔다)
    confirm_stale_days: int = Field(ge=1, strict=True)  # 확인 대기가 이 날수를 넘으면 reconcile 검사 15가 보고한다
    auto_confirm: SplitAutoConfirmSettings  # 분할 확인을 사람 대신 넘기는 범위(사용자 결정 11/09)

    @model_validator(mode="after")
    def _auto_confirm_within_limit(self) -> SplitSettings:
        if self.auto_confirm.max_candidates > self.max_candidates:
            raise ValueError(f"split.auto_confirm.max_candidates({self.auto_confirm.max_candidates})가 "
                             f"split.max_candidates({self.max_candidates})보다 크다")
        return self

    @model_validator(mode="after")
    def _item_name_headers(self) -> SplitSettings:
        if not self.item_name_headers:
            raise ValueError("split.item_name_headers가 비었다")
        short = [w for w in self.item_name_headers if len(normalize_term(w)) < MIN_TERM_LENGTH]
        if short:
            raise ValueError(f"split.item_name_headers의 단어가 정규화 뒤 {MIN_TERM_LENGTH}자 미만이다: {short}")
        return self


class OntologyProposalSettings(_Section):
    """온톨로지 제안(CR-003 E11·E35). 처음 정한 값이고 운영하며 조정한다. 범위는 스키마 검증 경계다."""

    max_calls: int = Field(gt=0, strict=True)  # 제안 1건의 LLM 호출 상한(일시 오류 재시도는 세지 않는다)
    max_blocks: int = Field(gt=0, strict=True)  # 프롬프트에 넣는 블록 수 상한
    max_chars: int = Field(gt=0, strict=True)  # 넣는 블록 텍스트 합계 상한
    max_new_classes: int = Field(gt=0, strict=True)
    max_new_properties: int = Field(gt=0, strict=True)
    max_new_concepts: int = Field(gt=0, strict=True)
    max_terms_per_target: int = Field(gt=0, strict=True)
    max_label_length: int = Field(gt=0, strict=True)  # 라벨·pref_label·표기
    max_definition_length: int = Field(gt=0, strict=True)
    max_reason_length: int = Field(gt=0, strict=True)
    min_quote_chars: int = Field(gt=0, strict=True)  # 인용 최소 길이(짧은 인용은 아무 데나 맞는다)
    max_quote_chars: int = Field(gt=0, strict=True)
    max_llm_output_bytes: int = Field(gt=0, strict=True)  # llm_output 저장 상한
    # 자동 요청(KAN-88, api/auto_propose.py). 참이면 파이프라인 작업이 검토 대기로 끝날 때 서버가 제안을 요청한다(버튼 조건과
    # 같고, 이 검토 건의 제안이 하나도 없을 때만). 생성까지만 자동이고 반영(apply·sync)은 그대로 관리자가 한다
    auto_request: bool = Field(strict=True)

    @model_validator(mode="after")
    def _quote_range(self) -> OntologyProposalSettings:
        if self.min_quote_chars > self.max_quote_chars:
            raise ValueError("ontology_proposal.min_quote_chars가 max_quote_chars보다 크다")
        return self


class OntologyVersionsSettings(_Section):
    """온톨로지 버전 열람(CR-007 V6·V11·V17·V24). 처음 정한 값이고 운영하며 조정한다. 범위는 스키마 검증 경계다."""

    snapshot_cache_size: int = Field(gt=0, strict=True)  # 역직렬화한 스냅샷을 웹 프로세스에 두는 개수(LRU)
    snapshot_failure_ttl_seconds: float = Field(gt=0)  # 읽을 수 없는 스냅샷의 실패를 다시 역직렬화하지 않고 돌려주는 시간
    snapshot_wait_seconds: float = Field(gt=0)  # 같은 스냅샷을 다른 요청이 적재 중일 때 기다리는 시한
    default_page_size: int = Field(gt=0, strict=True)  # 버전 목록 size를 생략했을 때
    max_page_size: int = Field(gt=0, strict=True)  # 버전 목록 size 상한
    max_diff_changes: int = Field(gt=0, strict=True)  # 비교 응답에 담는 변경 수 상한(펼친 뒤)
    diff_cache_size: int = Field(gt=0, strict=True)  # (base_hash, target_hash) 비교 결과 LRU
    max_concurrent_diffs: int = Field(gt=0, strict=True)  # 동시에 계산하는 비교 수
    diff_wait_seconds: float = Field(gt=0)  # 비교 차례를 기다리는 시한

    @model_validator(mode="after")
    def _page_range(self) -> OntologyVersionsSettings:
        if self.default_page_size > self.max_page_size:
            raise ValueError("ontology_versions.default_page_size가 max_page_size보다 크다")
        return self


class DashboardSettings(_Section):
    """대시보드 통계(KAN-128). 처음 정한 값이고 운영하며 조정한다. 범위는 스키마 검증 경계다."""

    utc_offset_minutes: int = Field(ge=-720, le=840, strict=True)  # 주·월 경계의 시차(zoneinfo는 Windows에서 tzdata가 필요해 고정 시차)
    trend_weeks: int = Field(gt=0, strict=True)  # 주별 점 개수(이번 주 포함)
    trend_months: int = Field(gt=0, strict=True)  # 월별 점 개수(이번 달 포함)
    reject_recent_days: int = Field(gt=0, strict=True)  # 반려 사유의 '최근' 기간(일)


class ProposalReviewSettings(_Section):
    """온톨로지 제안 그래프 보기·웹 판단(CR-010 4.4절). 처음 정한 값이고 운영하며 조정한다. 범위는 스키마 검증 경계다.
    변경 목록 상한은 ontology_versions.max_diff_changes를 그대로 쓴다."""

    web_decisions: bool = Field(strict=True)  # false면 A-35가 403 WEB_DECISION_DISABLED, 판단 단추 없음(J8)
    max_siblings: int = Field(gt=0, strict=True)  # 새 클래스의 부모 아래 기존 형제를 그리는 수(G5 등급 B)
    max_concepts_per_scheme: int = Field(gt=0, strict=True)  # 체계마다 그리는 기존 선택 가능 개념 수(G5 등급 B)
    max_nodes: int = Field(gt=0, strict=True)  # 그래프 노드 상한(G5)
    max_edges: int = Field(gt=0, strict=True)  # 그래프 간선 상한(G5)
    max_decisions_shown: int = Field(gt=0, strict=True)  # 판단 이력을 응답·CLI show에 싣는 수
    max_waiting_reported: int = Field(gt=0, strict=True)  # reconcile 검사 14 accepted 대기 목록 길이
    default_page_size: int = Field(gt=0, strict=True)  # A-33 size 생략 시
    max_page_size: int = Field(gt=0, le=PAGE_MAX, strict=True)  # A-33 size 상한(계약 경계 PAGE_MAX 이하)
    graph_cache_size: int = Field(gt=0, strict=True)  # (지문, base_version, 기준 버전, 기준 해시) 그래프 LRU(G14)
    max_concurrent_graphs: int = Field(gt=0, strict=True)  # 동시에 계산하는 그래프 수(G14)
    graph_wait_seconds: float = Field(gt=0)  # 계산 차례를 기다리는 시한. 넘으면 503(G14)

    @model_validator(mode="after")
    def _page_range(self) -> ProposalReviewSettings:
        if self.default_page_size > self.max_page_size:
            raise ValueError("proposal_review.default_page_size가 max_page_size보다 크다")
        return self


class ScryptSettings(_Section):
    """새로 만드는 비밀번호 해시의 scrypt 파라미터(KAN-124). 해시 문자열에 파라미터를 함께 적으므로 값을 바꿔도
    예전 해시는 그대로 검증된다. 운영 값은 OWASP Password Storage Cheat Sheet의 scrypt 권고(N=2^17, r=8, p=1)다."""

    n: int = Field(ge=2, strict=True)  # CPU·메모리 비용(2의 거듭제곱). 메모리 ≈ 128 × r × n 바이트
    r: int = Field(ge=1, strict=True)
    p: int = Field(ge=1, strict=True)

    @model_validator(mode="after")
    def _power_of_two(self) -> ScryptSettings:
        if self.n & (self.n - 1):
            raise ValueError("auth.scrypt.n은 2의 거듭제곱이어야 한다")
        return self


class AuthSettings(_Section):
    """로그인(KAN-124, docs/changes/KAN-124-auth.md). 처음 정한 값이고 운영하며 조정한다.
    세션은 서버 메모리에 있다(uvicorn workers 1 전제, app.py). 재시작하면 모두 다시 로그인한다."""

    cookie_name: str = Field(pattern=r"^__Host-[A-Za-z0-9_]+$")  # __Host-: Secure·Path=/·Domain 없음을 브라우저가 강제한다
    session_idle_minutes: int = Field(ge=1, strict=True)  # 마지막 요청 뒤 이만큼 지나면 만료
    session_absolute_hours: int = Field(ge=1, strict=True)  # 로그인 뒤 이만큼 지나면 요청이 있어도 만료
    max_sessions: int = Field(ge=1, strict=True)  # 메모리 세션 수 상한. 넘으면 가장 오래 쓰지 않은 세션부터 버린다
    # 로그인 시도 잠금을 켜는가(11/11 사용자 결정으로 기본 꺼짐: 누군가 일부러 틀려 발표 직전 새 로그인을 막는 일을 없앤다).
    # 끄면 실패를 세지도 않는다. 켜면 아래 세 상한으로 잠근다
    lockout_enabled: bool = Field(strict=True)
    max_failures_per_user: int = Field(ge=1, strict=True)  # (계정 이름, 주소) 하나의 실패 상한(구간 안). 넘으면 그 주소에서 그 이름이 잠긴다
    max_failures_per_account: int = Field(ge=1, strict=True)  # 계정 이름 하나의 모든 주소 합계 상한(여러 주소로 나눈 시도)
    max_failures_per_ip: int = Field(ge=1, strict=True)  # 주소 하나의 실패 상한. 회사망은 여럿이 한 주소라 크게
    failure_window_seconds: int = Field(ge=1, strict=True)  # 실패를 세는 구간이자 잠금 시간
    max_tracked_keys: int = Field(ge=1, strict=True)  # 실패를 세는 이름·주소 수 상한(메모리). 넘으면 오래된 것부터 버린다
    max_concurrent_logins: int = Field(ge=1, strict=True)  # 동시에 해시를 계산하는 로그인 수. 넘으면 429(기다리지 않는다)
    password_min_length: int = Field(ge=8, strict=True)  # CLI가 계정을 만들거나 비밀번호를 바꿀 때 검사
    scrypt: ScryptSettings

    @model_validator(mode="after")
    def _absolute_covers_idle(self) -> AuthSettings:
        if self.session_absolute_hours * 60 < self.session_idle_minutes:
            raise ValueError("auth.session_absolute_hours가 session_idle_minutes보다 짧다")
        return self


class PartSearchSettings(_Section):
    """부품 속성 검색(CR-005 4.4절). 처음 정한 값이고 운영하며 조정한다. 계약 경계(contracts.SEARCH_SCHEMA_*)를 넘지 않는다."""

    max_criteria: int = Field(ge=1, le=SEARCH_SCHEMA_MAX_CRITERIA, strict=True)  # 조건 수 상한
    page_size: int = Field(ge=1, strict=True)  # size를 생략했을 때
    max_page_size: int = Field(ge=1, le=SEARCH_SCHEMA_MAX_PAGE_SIZE, strict=True)  # 쪽 크기 상한
    max_scan: int = Field(ge=1, strict=True)  # 한 검색이 읽는 후보 품목 상한(넘으면 SEARCH_TOO_BROAD)
    max_blocking_keys: int = Field(ge=0, strict=True)  # 계열 하나에서 만드는 블로킹 키 수 상한. 0이면 항상 범위 전체
    similar_min_score: float = Field(gt=0, le=1)  # similar에서 남기는 최소 점수
    non_key_weight: float = Field(gt=0)  # 핵심 속성이 아닌 조건의 가중치
    round_digits: int = Field(ge=0, strict=True)  # 점수 반올림 자리
    max_concurrent: int = Field(gt=0, strict=True)  # B2-FIX-B. 동시 검색 수(api/gates.ConcurrencyGate, 넘으면 429)
    query_timeout_seconds: float = Field(gt=0)  # B2-FIX-B. 후보 읽기 트랜잭션 시한(Neo4j, 넘으면 503)

    @model_validator(mode="after")
    def _page_range(self) -> PartSearchSettings:
        if self.page_size > self.max_page_size:
            raise ValueError("part_search.page_size가 max_page_size보다 크다")
        return self


class ReviewQueueSettings(_Section):
    """검토 대기 목록(CR-004 D9). 처음 정한 값이고 운영하며 조정한다. 범위는 스키마 검증 경계다."""

    recheck_part_nos_max: int = Field(gt=0, strict=True)  # '재확인 필요'에 보일 새 품번 수. 나머지는 total로만 센다


class PostgresSettings(_Section):
    """운영 DB가 PostgreSQL일 때의 풀·연결 시한(CR-009 G9·G10). 처음 정한 값이고 운영하며 조정한다. SQLite면 쓰지 않는다."""

    pool_size: int = Field(gt=0, strict=True)  # SQLAlchemy QueuePool(서버 조립)
    max_overflow: int = Field(gt=0, strict=True)
    pool_timeout_seconds: int = Field(gt=0, strict=True)  # 풀에서 연결을 기다리는 시한. lock_timeout보다 조금 크게
    cli_pool_size: int = Field(gt=0, strict=True)  # CLI 조립(스레드 하나, max_overflow 0)
    checkpointer_pool_size: int = Field(gt=0, strict=True)  # PostgresSaver psycopg 풀 최대 크기(min 1)
    lock_timeout_ms: int = Field(gt=0, strict=True)  # 쓰기 잠금(advisory) 대기 한계. SQLite busy_timeout과 같은 뜻
    statement_timeout_ms: int = Field(gt=0, strict=True)
    idle_in_transaction_timeout_ms: int = Field(gt=0, strict=True)


class JobSettings(_Section):
    """영속 작업 큐(CR-009 G23~G25). 운영 DB가 PostgreSQL일 때만 쓴다. 임대 검증은 Settings가 한다(llm·retry가 필요하다)."""

    lease_seconds: int = Field(gt=0, strict=True)  # 하트비트가 이만큼 끊기면 다른 인스턴스가 회수한다
    safety_seconds: int = Field(gt=0, strict=True)  # 노드의 LLM 밖 시간(Neo4j, 운영 DB lock_timeout, 파서) 여유(G24 ⑤)
    heartbeat_seconds: int = Field(gt=0, strict=True)
    poll_seconds: int = Field(gt=0, strict=True)  # 회수·다른 프로세스의 넣기를 보는 폴링 간격
    max_attempts: int = Field(gt=0, strict=True)  # 회수 포함 꺼낸 횟수 상한. 넘으면 failed


class Neo4jConn(_Section):
    uri: str
    user: str
    password: SecretStr


class Settings(_Section):
    """settings.yaml(소문자 섹션) + 환경 변수(대문자 필드).

    검증 오류 메시지에 입력값을 넣지 않는다(hide_input_in_errors). 입력에는 비밀번호(NEO4J_*_PASSWORD, DB URL)가 있다(CR-009 G36).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    mapping: MappingSettings
    extract: ExtractSettings
    normalize: NormalizeSettings
    dedupe: DedupeSettings
    quote: QuoteSettings  # 견적(협력사·단가) 검증 허용오차
    issue_levels: dict[str, Level]
    retry: RetrySettings
    llm: LlmSettings
    upload: UploadSettings
    api: ApiSettings
    part_no: PartNoSettings
    reconcile: ReconcileSettings
    split: SplitSettings  # CR-012
    ontology_proposal: OntologyProposalSettings
    ontology_versions: OntologyVersionsSettings
    proposal_review: ProposalReviewSettings
    part_search: PartSearchSettings
    review_queue: ReviewQueueSettings
    dashboard: DashboardSettings  # KAN-128
    postgres: PostgresSettings  # CR-009 G9·G10
    job: JobSettings  # CR-009 G23~G25
    auth: AuthSettings  # KAN-124

    LANGSMITH_TRACING: bool = False
    LANGSMITH_PROJECT: str = "parts-registry-dev"
    LLM_MODEL: str = "openai:gpt-6.1-terra"
    DATABASE_URL: str = "sqlite:///data/ops.sqlite"  # sqlite 또는 postgresql+psycopg(CR-009 G3)
    EVAL_DATABASE_URL: str = ""  # CR-009 G32. 평가 PostgreSQL. 비면 평가 PostgreSQL을 쓰지 않는다
    ONTOLOGY_DIR: str = "ontology"
    APP_ENV: str = "dev"
    NEO4J_URI: str = "bolt://localhost:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: SecretStr = Field(default=SecretStr(""))
    NEO4J_EVAL_URI: str = "bolt://localhost:7688"
    NEO4J_EVAL_PASSWORD: SecretStr = Field(default=SecretStr(""))
    REVIEW_MODE: ReviewMode = "interrupt"
    REGISTER_MODE: RegisterMode = "commit"
    REGISTRY_BACKEND: str = ""
    SOURCE_STORE_DIR: str = "data/uploads"  # CR-006. 원본 보관 위치(상대면 PROJECT_ROOT 기준). 검증은 context.check_source_store_dir
    # KAN-124. 로그인 계정 파일(상대면 PROJECT_ROOT 기준). git 밖(.gitignore data/auth/)이고 `registry auth` 명령만 쓴다
    AUTH_USERS_FILE: str = "data/auth/users.json"
    # KAN-124. 배포 서버의 공개 호스트 이름(포트 없이, 예: opms.example.com). 비면 settings.yaml의 allowed_hosts만 받는다.
    # settings.yaml은 개발·배포가 같이 쓰므로 배포 주소는 환경 변수로 더한다(api/guards.py)
    PUBLIC_HOST: Annotated[str, Field(pattern=rf"^(?:{_GUARD_HOST})?$")] = ""
    # KAN-124. 개발 PC 전용: 켜면 이 PC에서 온 요청은 로그인 없이 /api/v1을 쓴다(api/auth_guard.DEV_USER). uvicorn --reload가
    # 다시 뜰 때마다 메모리 세션이 사라져 다시 로그인하는 불편을 없앤다. PUBLIC_HOST(배포 서버)나 이 PC 밖의 allowed_hosts와
    # 함께 켜면 시작하지 않는다. 다른 주소에서 온 요청은 켜져 있어도 로그인을 요구한다
    AUTH_DISABLED: bool = False

    def source_store_dir(self) -> Path:
        """원본 보관 위치. 절대 경로면 그대로, 상대 경로면 PROJECT_ROOT 기준(resolve하지 않는다)."""
        path = Path(self.SOURCE_STORE_DIR)
        return path if path.is_absolute() else PROJECT_ROOT / path

    def auth_users_file(self) -> Path:
        """로그인 계정 파일. 절대 경로면 그대로, 상대 경로면 PROJECT_ROOT 기준."""
        path = Path(self.AUTH_USERS_FILE)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @model_validator(mode="after")
    def _search_text_bound(self) -> Settings:
        """CR-005 PS22: 검색 값의 길이 상한(normalize.max_value_length)은 요청 스키마 경계 안이어야 뜻이 있다."""
        if self.normalize.max_value_length > SEARCH_SCHEMA_MAX_TEXT:
            raise ValueError(f"normalize.max_value_length({self.normalize.max_value_length})가 "
                             f"검색 요청 스키마 경계 {SEARCH_SCHEMA_MAX_TEXT}를 넘는다")
        return self

    @model_validator(mode="after")
    def _auth_disabled_only_on_dev_pc(self) -> Settings:
        """KAN-124: 로그인 끄기(AUTH_DISABLED)는 개발 PC 전용이다. 배포 서버는 PUBLIC_HOST가 있어야 열리므로 둘이 같이 있으면 거부한다.
        배포 주소를 PUBLIC_HOST 대신 settings.yaml의 allowed_hosts에 적어 넣은 서버도 같은 경우라 거부한다(보안 점검 11/11).
        요청 때는 이 PC에서 온 요청에만 끄기를 적용한다(api/auth_guard.resolve_user). Host 머리는 보내는 쪽이 정하므로 믿지 않는다."""
        if self.AUTH_DISABLED and self.PUBLIC_HOST:
            raise ValueError("AUTH_DISABLED는 개발 PC 전용이라 PUBLIC_HOST(배포 서버)와 함께 켤 수 없다")
        outside = sorted(set(self.api.request_guard.allowed_hosts) - _DEV_PC_HOSTS)
        if self.AUTH_DISABLED and outside:
            raise ValueError("AUTH_DISABLED는 개발 PC 전용이라 api.request_guard.allowed_hosts에 이 PC 밖의 이름"
                             f"({', '.join(outside)})이 있으면 켤 수 없다")
        return self

    @model_validator(mode="after")
    def _database_urls(self) -> Settings:
        """CR-009 G3: 운영·평가 DB URL의 드라이버는 sqlite 또는 postgresql+psycopg다. 메시지의 URL은 비밀번호를 가린다."""
        dburl.backend(self.DATABASE_URL)
        if self.EVAL_DATABASE_URL:
            dburl.backend(self.EVAL_DATABASE_URL)
        return self

    @model_validator(mode="after")
    def _lease_covers_node(self) -> Settings:
        """CR-009 G24 ⑤: 임대는 노드 하나(node_budget) + 여유 + 하트비트 두 번보다 길어야 자기 펜싱이 회수보다 먼저 멈춘다."""
        floor = node_budget_seconds(self) + self.job.safety_seconds + 2 * self.job.heartbeat_seconds
        if self.job.lease_seconds <= floor:
            raise ValueError(f"job.lease_seconds({self.job.lease_seconds})가 node_budget + safety_seconds + "
                             f"2 × heartbeat_seconds({floor:g}) 이하다")
        return self

    def neo4j_conn(self, target: Neo4jTarget = "main") -> Neo4jConn:
        """접속 정보. 운영 연결이 평가 URI를 가리키면(.env.studio) 평가 DB의 비밀번호를 쓴다."""
        if target == "eval" or self.NEO4J_URI == self.NEO4J_EVAL_URI:
            uri = self.NEO4J_EVAL_URI if target == "eval" else self.NEO4J_URI
            return Neo4jConn(uri=uri, user=self.NEO4J_USER, password=self.NEO4J_EVAL_PASSWORD)
        return Neo4jConn(uri=self.NEO4J_URI, user=self.NEO4J_USER, password=self.NEO4J_PASSWORD)


def node_budget_seconds(settings: Settings) -> float:
    """노드 실행 한 번이 LLM에 쓸 수 있는 최대 시간(CR-009 G24 ④): 요청 시한 × 시도 수 + 시도 사이 대기의 합.

    '노드 실행 한 번 = LLM 호출 최대 한 번'을 가정한다. 대기는 settings.retry의 initial_interval × backoff^i(i = 0..시도 수-2)이고,
    LangGraph RetryPolicy가 대기마다 더하는 지터(0~1초)와 max_interval 상한은 넣지 않는다(LLM 밖 시간과 함께 safety_seconds가 덮는다).
    """
    retry = settings.retry
    waits = sum(retry.initial_interval * retry.backoff ** i for i in range(max(retry.max_attempts - 1, 0)))
    return settings.llm.request_timeout * retry.max_attempts + waits


_ENV_FIELDS = tuple(name for name in Settings.model_fields if name.isupper())


def load_settings(
    environ: Mapping[str, str] | None = None,
    settings_path: Path = SETTINGS_PATH,
    dotenv_path: Path | None = DOTENV_PATH,
) -> Settings:
    """environ을 주면 그것만 쓴다(테스트). 주지 않으면 .env를 환경에 올린 뒤 os.environ을 쓴다."""
    if environ is None:
        if dotenv_path is not None and dotenv_path.exists():
            load_dotenv(dotenv_path, override=False)
        environ = os.environ
    raw = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{settings_path}가 비어 있거나 매핑이 아닙니다")
    env_values = {name: environ[name] for name in _ENV_FIELDS if environ.get(name, "") != ""}
    return Settings.model_validate({**raw, **env_values})


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
