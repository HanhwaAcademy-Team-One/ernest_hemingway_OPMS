"""온톨로지 제안의 레코드 형식과 접점(CR-003 3절 Protocol, E19·E20·E22·E37·E42).

상태 값(ProposalStatus)과 오류 코드(ProposalErrorCode)는 이 파일 한 곳에서 정의한다. contracts.py의 같은 Literal은
get_args 비교 테스트로 이 정의에 묶는다. 상태 전이는 TRANSITIONS 표 밖으로 나갈 수 없다(ProposalStore.transition이 거부).
U3b(서비스)·U4(웹·실행기)·U5(CLI)는 이 파일을 읽기만 한다.
"""

from __future__ import annotations

import builtins
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol, get_args

if TYPE_CHECKING:
    from registry.ontology.diff import CodeHistory

ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "approved", "applied", "rejected", "superseded"]
ProposalErrorCode = Literal["round_changed", "llm_error", "budget_exceeded", "no_prepared_response",
                            "server_restarted", "reset", "internal"]

STATUSES: tuple[ProposalStatus, ...] = get_args(ProposalStatus)
ERROR_CODES: tuple[ProposalErrorCode, ...] = get_args(ProposalErrorCode)

# 화면·CLI에 보이는 실패 문장(E42). 예외 원문(문서 텍스트·경로가 섞일 수 있다)은 로그에만 남긴다
ERROR_MESSAGES: Mapping[ProposalErrorCode, str] = {
    "round_changed": "검토 라운드가 바뀌어 제안을 만들지 않았습니다. 화면을 새로 고친 뒤 다시 요청하세요.",
    "llm_error": "모델 호출이 실패했습니다. 잠시 뒤 다시 요청하세요.",
    "budget_exceeded": "모델 호출 상한을 넘어 제안을 만들지 못했습니다.",
    "no_prepared_response": "이 문서에 준비된 응답이 없어 제안을 만들지 못했습니다(가짜 모델).",
    "server_restarted": "서버가 다시 시작돼 작업이 중단됐습니다. 다시 요청하세요.",
    "reset": "관리자가 작업을 초기화했습니다. 다시 요청하세요.",
    "internal": "제안을 만드는 중 내부 오류가 났습니다. 관리자에게 문의하세요.",
}

# 상태 군 넷(서로소, 합치면 모든 상태). 진행 중 → 생성 결과 → 사람 승인 → 종결
STATUS_GROUPS: Mapping[str, frozenset[ProposalStatus]] = {
    "in_flight": frozenset({"queued", "running"}),            # 실행기가 맡은 작업. 시작 정리·reset의 대상(E36)
    "generated": frozenset({"failed", "draft", "invalid"}),   # 생성 결과. failed만 다시 요청할 수 있다(E2)
    "approved": frozenset({"approved"}),                      # 원본에 덧붙였고 sync를 기다린다
    "closed": frozenset({"applied", "rejected", "superseded"}),  # 종결. 나가는 전이가 없다
}
IN_FLIGHT_STATUSES = STATUS_GROUPS["in_flight"]
TERMINAL_STATUSES = STATUS_GROUPS["closed"]
# class_suggestion 후보를 고르는 첫 거름(E23, draft는 아니다). 이 상태라고 모두 사람이 승인한 것은 아니다.
# approved·applied는 늘 승인에서 오지만, superseded는 draft·invalid에서도 오므로 decided_by가 공백 아닌 것(승인에서 온 것)만
# 대상이다. 그 조건까지 합친 판정은 proposals/followup.human_approved 한 곳이다(U5 db U4 F1, U7 이름 변경). decided_by는
# approve·reject 때만 기록되고(revert가 비운다) rejected는 superseded가 될 수 없으므로, decided_by가 있는 superseded는 승인에서
# 온 것뿐이다
SUGGESTION_BASE_STATUSES: frozenset[ProposalStatus] = frozenset({"approved", "applied", "superseded"})

# 전이 표(3절 '상태 전이'). (없음) → queued는 ProposalStore.request만 한다. 이 표 밖의 전이는 transition이 거부한다
TRANSITIONS: Mapping[ProposalStatus, frozenset[ProposalStatus]] = {
    "queued": frozenset({"running", "failed"}),               # 실행기 / 시작 정리·reset
    "running": frozenset({"draft", "invalid", "failed"}),     # 실행기(검사 결과·생성 실패) / 시작 정리·reset
    "failed": frozenset({"queued"}),                          # A-17 같은 키 재요청
    "draft": frozenset({"approved", "rejected", "superseded"}),  # apply / reject / mark-synced
    "invalid": frozenset({"rejected", "superseded"}),         # reject / mark-synced
    "approved": frozenset({"draft", "applied", "superseded"}),   # apply --revert / mark-synced·reconcile / mark-synced
    "applied": frozenset(),
    "rejected": frozenset(),
    "superseded": frozenset(),
}


def can_transition(from_: ProposalStatus, to: ProposalStatus) -> bool:
    return to in TRANSITIONS.get(from_, frozenset())


def proposal_key(review_id: str, review_round: int, base_version: str, prompt_version: str) -> str:
    """멱등 키(E22). base_version은 요청 시점의 OntologySource.current_version()이다."""
    return f"{review_id}|r{review_round}|{base_version}|{prompt_version}"


@dataclass(frozen=True)
class ProposalRecord:
    """운영 DB ontology_proposal 행 하나(stores/ops_repo.py OntologyProposalRow)."""

    proposal_id: str            # ULID
    proposal_key: str
    review_id: str
    doc_id: str
    review_round: int
    base_version: str
    prompt_version: str
    status: ProposalStatus
    requested_by: str           # 처음 요청자. 재요청해도 바꾸지 않는다
    requested_at: str
    request_count: int
    last_requested_by: str
    last_requested_at: str
    draft: dict[str, Any] | None         # 정규형 제안(ProposalDraft.model_dump)
    edited: dict[str, Any] | None        # 관리자 수정본
    check_result: dict[str, Any] | None  # ProposalCheck.model_dump
    llm_output: dict[str, Any] | None    # LLM 출력 원본(감사용, 상한 있음, 화면에 그대로 보이지 않는다)
    new_codes: tuple[str, ...]           # "Class:HexNut", "Property:nutHeight" …(정렬)
    target_class: str | None
    error_code: ProposalErrorCode | None
    error: str | None                    # ERROR_MESSAGES의 고정 문장
    decided_by: str | None
    decided_at: str | None
    decision_reason: str | None
    target_version: str | None
    applied_version: str | None
    superseded_by: str | None
    trace_id: str | None
    updated_at: str


@dataclass(frozen=True)
class GenerateResult:
    """생성 함수의 결과. 실행기가 running → status 전이 한 번에 모두 쓴다."""

    status: Literal["draft", "invalid"]
    draft: dict[str, Any] | None
    check_result: dict[str, Any]
    llm_output: dict[str, Any] | None
    new_codes: tuple[str, ...]
    target_class: str | None
    trace_id: str | None


class GenerateFailed(Exception):
    """생성 실패. code는 ProposalErrorCode, 원문(detail)은 로그에만 남긴다. 화면에는 ERROR_MESSAGES[code]만 보인다."""

    code: ProposalErrorCode

    def __init__(self, code: ProposalErrorCode, detail: str = "") -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"닫힌 오류 코드가 아니다: {code!r}")
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


class ProposalGenerator(Protocol):
    """E37. 구현은 U3b의 ProposalService, 조립은 U5. 실패는 GenerateFailed로 알린다."""

    def __call__(self, proposal: ProposalRecord) -> GenerateResult: ...


class ProposalStore(Protocol):
    """제안 저장(E20). OpsRepo와 따로 둔다. 구현은 같은 엔진을 쓰는 stores/proposal_store.SqlProposalStore."""

    def request(self, *, proposal_id: str, proposal_key: str, review_id: str, doc_id: str, review_round: int,
                base_version: str, prompt_version: str, requested_by: str) -> tuple[ProposalRecord, bool]:
        """insert-or-get. (행, 새 작업이 필요한가). 같은 키가 failed면 조건부 UPDATE로 queued로 되돌리고
        결과·오류를 비우고 request_count를 올린다(rowcount == 1일 때만 True, E22)."""
        ...

    def get(self, proposal_id: str) -> ProposalRecord | None: ...

    def for_review(self, review_id: str) -> builtins.list[ProposalRecord]:
        """최신 먼저."""
        ...

    def for_reviews(self, review_ids: builtins.list[str]) -> dict[str, builtins.list[ProposalRecord]]:
        """A-11 목록용. 요청한 review_id마다 키가 있다(제안이 없으면 빈 목록). 각 목록은 최신 먼저."""
        ...

    def with_codes(self, codes: builtins.list[str]) -> builtins.list[ProposalRecord]:
        """new_codes가 codes와 겹치는 제안. 최신 먼저."""
        ...

    def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                   **fields: Any) -> bool:
        """조건부 UPDATE(WHERE status IN from_). rowcount == 1이면 True. TRANSITIONS 밖이면 ValueError.
        decided_by는 approved·rejected로 갈 때만 쓰고, approved → draft(revert)는 decided_by·decided_at·target_version을
        저장소가 비운다(그 셋에 값을 넘기면 ValueError, U7 R1)."""
        ...

    def fail_stale(self, *, error_code: ProposalErrorCode) -> int:
        """queued·running을 모두 failed로(시작 정리, E36). 바꾼 수."""
        ...

    def list(self, statuses: set[ProposalStatus] | None = None) -> builtins.list[ProposalRecord]:
        """statuses가 None이면 전부. 최신 먼저."""
        ...


class OntologyHistory(Protocol):
    """반영된 적 있는 모든 코드(E19). 노드가 보는 OntologySource는 넓히지 않는다. 제안 서비스·CLI만 주입받는다."""

    def codes_ever(self) -> CodeHistory: ...


@dataclass(frozen=True)
class ProposalDeps:
    """제안 서비스·실행기·API·CLI가 쓰는 묶음. RegistryContext에는 넣지 않는다(노드가 쓰지 않는다)."""

    store: ProposalStore
    history: OntologyHistory
    generate: ProposalGenerator  # 운영·데모는 proposals.service.ProposalService(context.py 조립), 테스트는 가짜 구현
