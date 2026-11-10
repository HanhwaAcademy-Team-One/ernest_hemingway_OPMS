"""온톨로지 제안의 레코드 형식과 접점(CR-003 3절 Protocol, E19·E20·E22·E37·E42).

상태 값(ProposalStatus)과 오류 코드(ProposalErrorCode)는 이 파일 한 곳에서 정의한다. contracts.py의 같은 Literal은
get_args 비교 테스트로 이 정의에 묶는다. 상태 전이는 TRANSITIONS 표 밖으로 나갈 수 없다(ProposalStore.transition이 거부).
U3b(서비스)·U4(웹·실행기)·U5(CLI)는 이 파일을 읽기만 한다.

CR-010(웹 등록 판단, C10-0 접점): 상태 accepted·declined(군 judged)와 그리로 가는 전이 WEB_DECISIONS, 판단 기록 형식
DecisionRecord, 목록 요약 ProposalSummaryRecord, reconcile 검사 14의 집합 결과 DecisionAudit, ProposalStore의 판단 메서드 여섯.
accepted·declined로 가는 전이는 ProposalStore.decide 하나만 한다(transition은 거부, J3).
"""

from __future__ import annotations

import builtins
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol, get_args

if TYPE_CHECKING:
    from registry.ontology.diff import CodeHistory

ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "accepted", "declined",
                         "approved", "applied", "rejected", "superseded"]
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

# 상태 군 다섯(서로소, 합치면 모든 상태). 진행 중 → 생성 결과 → 웹 판단 → 사람 승인(원본에 덧붙임) → 종결
STATUS_GROUPS: Mapping[str, frozenset[ProposalStatus]] = {
    "in_flight": frozenset({"queued", "running"}),            # 실행기가 맡은 작업. 시작 정리·reset의 대상(E36)
    "generated": frozenset({"failed", "draft", "invalid"}),   # 생성 결과. failed·invalid는 다시 요청할 수 있다(E2, KAN-88)
    "judged": frozenset({"accepted", "declined"}),            # 웹 판단(CR-010 J1). 관리자 반영·확인 대기. 종결이 아니다
    "approved": frozenset({"approved"}),                      # 원본에 덧붙였고 sync를 기다린다
    "closed": frozenset({"applied", "rejected", "superseded"}),  # 종결. 나가는 전이가 없다
}
IN_FLIGHT_STATUSES = STATUS_GROUPS["in_flight"]
TERMINAL_STATUSES = STATUS_GROUPS["closed"]
JUDGED_STATUSES = STATUS_GROUPS["judged"]  # transition()이 도착 상태로 받지 않는다(decide만, CR-010 J3)
# class_suggestion 후보를 고르는 첫 거름(E23, draft는 아니다). 이 상태라고 모두 사람이 승인한 것은 아니다.
# approved·applied는 늘 승인에서 오지만, superseded는 draft·invalid에서도 오므로 decided_by가 공백 아닌 것(승인에서 온 것)만
# 대상이다. 그 조건까지 합친 판정은 proposals/followup.human_approved 한 곳이다(U5 db U4 F1, U7 이름 변경). decided_by는
# approve·reject 때만 기록되고(revert가 비운다) rejected는 superseded가 될 수 없으므로, decided_by가 있는 superseded는 승인에서
# 온 것뿐이다. 웹 판단(decide)은 decided_by를 쓰지 않으므로 accepted에서 온 superseded도 대상이 아니다(CR-010 J4·J13)
SUGGESTION_BASE_STATUSES: frozenset[ProposalStatus] = frozenset({"approved", "applied", "superseded"})
# 같은 키로 다시 요청할 수 있는 생성 결과(E2, KAN-88). 실패(failed)와 검사 탈락(invalid)이고, 다시 요청하면 결과를 비우고
# queued로 돌아간다. 처음엔 failed뿐이었지만, invalid에서 버튼이 꺼지면 검토자가 다시 시도할 길이 없어 KAN-88에서 넓혔다
REQUEUE_STATUSES: frozenset[ProposalStatus] = frozenset({"failed", "invalid"})
# 자동 요청(KAN-88)의 요청자 이름(requested_by·last_requested_by). 화면의 '요청 …' 자리에 그대로 보인다.
# 마지막 요청자가 이 값이고 결과가 REQUEUE_STATUSES인 제안은 '자동 시도 실패'다(followup.visible, 저장소 page가 숨긴다)
AUTO_REQUESTER = "자동"

# 전이 표(3절 '상태 전이', CR-010 4.5절). (없음) → queued는 ProposalStore.request만 한다. 이 표 밖의 전이는 transition이
# 거부한다. accepted·declined로 가는 전이(WEB_DECISIONS)는 표에 있지만 decide만 일으킨다
TRANSITIONS: Mapping[ProposalStatus, frozenset[ProposalStatus]] = {
    "queued": frozenset({"running", "failed"}),               # 실행기 / 시작 정리·reset
    "running": frozenset({"draft", "invalid", "failed"}),     # 실행기(검사 결과·생성 실패) / 시작 정리·reset
    "failed": frozenset({"queued"}),                          # A-17 같은 키 재요청
    "draft": frozenset({"accepted", "declined", "approved", "rejected", "superseded"}),  # 웹 / 웹 / apply / reject / mark-synced
    "invalid": frozenset({"queued", "rejected", "superseded"}),  # A-17 같은 키 재요청(KAN-88) / reject / mark-synced
    "accepted": frozenset({"declined", "approved", "rejected", "superseded"}),  # 웹 / apply / CLI reject / mark-synced
    "declined": frozenset({"accepted", "rejected", "superseded"}),              # 웹 / CLI reject / mark-synced
    "approved": frozenset({"draft", "applied", "superseded"}),   # apply --revert / mark-synced·reconcile / mark-synced
    "applied": frozenset(),
    "rejected": frozenset(),
    "superseded": frozenset(),
}


# 웹 판단(A-35) → (출발 상태, 도착 상태)(CR-010 J2). decide만 이 전이를 일으킨다
ProposalDecision = Literal["accept", "decline"]
DECISIONS: tuple[ProposalDecision, ...] = get_args(ProposalDecision)
WEB_DECISIONS: Mapping[ProposalDecision, tuple[frozenset[ProposalStatus], ProposalStatus]] = {
    "accept": (frozenset({"draft", "declined"}), "accepted"),
    "decline": (frozenset({"draft", "accepted"}), "declined"),
}
# 판단 기록의 경로(ontology_proposal_decision.channel). 지금은 웹뿐이다(CLI 기록은 후속 F3). CHECK 대신 reconcile 14가 본다
DecisionChannel = Literal["web"]
DECISION_CHANNELS: tuple[DecisionChannel, ...] = get_args(DecisionChannel)
WEB_CHANNEL: DecisionChannel = "web"


def can_transition(from_: ProposalStatus, to: ProposalStatus) -> bool:
    return to in TRANSITIONS.get(from_, frozenset())


def decision_target(decision: ProposalDecision) -> ProposalStatus:
    """판단의 도착 상태. 모르는 판단이면 ValueError."""
    if decision not in WEB_DECISIONS:
        raise ValueError(f"알 수 없는 판단: {decision!r}")
    return WEB_DECISIONS[decision][1]


def target_of(proposal: ProposalRecord) -> str | None:
    """제안의 목표 클래스. 관리자 수정본에 목표 클래스가 있으면 그것을 쓴다. 내용 지문(digest.py)의 입력이라 이 파일에 둔다
    (stores의 import 사슬을 짧게, C10-0 db 검토 R2). followup은 이 함수를 그대로 쓴다."""
    return target_from(proposal.edited, proposal.target_class)


def target_from(edited: Mapping[str, Any] | None, target_class: str | None) -> str | None:
    """target_of의 열 값 형태(행 전체를 읽지 않는 목록이 쓴다)."""
    if edited and edited.get("target_class"):
        return str(edited["target_class"])
    return target_class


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
class DecisionRecord:
    """운영 DB ontology_proposal_decision 행 하나(CR-010 J4). 덧붙이기만 한다. 순서의 정본은 seq다(시각·ULID가 아니다)."""

    decision_id: str                 # ULID(조건부 UPDATE가 이긴 뒤 만든다)
    proposal_id: str
    seq: int                         # 제안별 1부터. UNIQUE(proposal_id, seq)
    decision: ProposalDecision
    from_status: ProposalStatus
    to_status: ProposalStatus
    reviewer: str                    # 본인 확인 안 됨(J9)
    comment: str
    channel: str                     # DECISION_CHANNELS 밖의 값은 reconcile 14가 보고한다(CHECK 없음)
    content_digest: str              # 판단 때 본 내용 지문(proposals/digest.py, G13)
    basis_version: str | None        # 판단 때의 현재 버전(decline에서 모르면 None)
    decided_at: str                  # UTC 초 단위 ISO(표시용)


@dataclass(frozen=True)
class ProposalSummaryRecord:
    """목록(A-33) 한 줄. llm_output을 읽지 않는다(load_only, db R2). body는 수정본이 있으면 수정본, 없으면 정규형 제안이다.
    target_class는 target_of와 같은 규칙의 목표 클래스다(수정본의 target_class 먼저, 없으면 행의 값. C10-2가 바꿨다:
    body만으로는 그것이 수정본인지 알 수 없다).
    content_digest는 저장소가 행에서 계산한 내용 지문이다(목록의 마지막 판단이 지금 유효한지(J15) 보려고, C10-2)."""

    proposal_id: str
    review_id: str
    doc_id: str
    status: ProposalStatus
    base_version: str
    target_class: str | None
    requested_by: str
    requested_at: str
    updated_at: str
    body: dict[str, Any] | None
    check_result: dict[str, Any] | None
    content_digest: str


DecisionProblemKind = Literal[
    "no_decision",       # ① judged 상태인데 판단 행이 없다
    "status_mismatch",   # ① 마지막 판단의 to_status가 지금 상태와 다르다
    "bad_value",         # ② 판단 행의 decision·channel·from_status·to_status가 닫힌 값 밖이거나 짝이 틀렸다
    "digest_changed",    # ③ 판단 뒤 본문이 바뀐 accepted(마지막 판단 지문 ≠ 지금 지문)
    "orphan",            # ② 부모 제안 행이 없는 판단 행(SQLite는 외래 키를 강제하지 않는다, C10-0 db 검토 R1)
]


@dataclass(frozen=True)
class DecisionProblem:
    """reconcile 검사 14의 어긋남 한 건(①②③). 값은 DB 원문이다(출력할 때 이스케이프한다)."""

    kind: DecisionProblemKind
    proposal_id: str
    status: str | None               # 제안의 지금 상태(orphan이면 None)
    decision_id: str | None          # 관련 판단 행(no_decision이면 None)
    detail: str


@dataclass(frozen=True)
class DecisionAudit:
    """reconcile 검사 14(CR-010 X9)의 재료. problems(①②③)는 어긋남 수에 넣고 waiting(④)은 정보다."""

    problems: tuple[DecisionProblem, ...]
    waiting_total: int                       # accepted 대기 전체 수
    waiting: tuple[str, ...]                 # 앞 waiting_limit건의 proposal_id(처음 요청 시각순, 오래된 것 먼저)
    other_digest_version: int                # ③에서 판이 달라(v1: 아님) 비교하지 않은 accepted 수


class DigestMismatch(Exception):
    """decide가 조건부 UPDATE 뒤 다시 읽은 행의 지문이 expected_digest와 다르다(db v2 R1). 트랜잭션은 롤백됐다(행 0)."""

    def __init__(self, proposal_id: str, expected: str, current: str) -> None:
        self.proposal_id = proposal_id
        self.expected = expected
        self.current = current
        super().__init__(f"내용 지문이 바뀌었다: {proposal_id}")


def is_replay(status: ProposalStatus, last: DecisionRecord | None, *, decision: ProposalDecision, reviewer: str,
              comment: str, digest: str) -> bool:
    """같은 판단의 반복인가(CR-010 J10, 4.7절 3). 지금 상태가 이 판단의 도착 상태이고 마지막 판단 행의
    (판단, 이름, 메모, 지문)이 요청과 같으면 참이다. 참이면 쓰지 않고 그 행을 돌려준다(replayed)."""
    if last is None or status != decision_target(decision):
        return False
    return (last.decision, last.reviewer, last.comment, last.content_digest) == (decision, reviewer, comment, digest)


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
        """insert-or-get. (행, 새 작업이 필요한가). 같은 키가 REQUEUE_STATUSES(failed·invalid)면 조건부 UPDATE로 queued로
        되돌리고 결과·오류를 비우고 request_count를 올린다(rowcount == 1일 때만 True, E22·KAN-88)."""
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
        """조건부 UPDATE(WHERE status IN from_). rowcount == 1이면 True. TRANSITIONS 밖이거나 도착 상태가 accepted·declined
        (JUDGED_STATUSES, decide만 간다)면 ValueError.
        decided_by는 approved·rejected로 갈 때만 쓰고, approved → draft(revert)는 decided_by·decided_at·target_version을
        저장소가 비운다(그 셋에 값을 넘기면 ValueError, U7 R1)."""
        ...

    def fail_stale(self, *, error_code: ProposalErrorCode) -> int:
        """queued·running을 모두 failed로(시작 정리, E36). 바꾼 수."""
        ...

    def list(self, statuses: set[ProposalStatus] | None = None) -> builtins.list[ProposalRecord]:
        """statuses가 None이면 전부. 최신 먼저."""
        ...

    # ---- CR-010 웹 판단(4.6절). 읽기 메서드 하나 = 읽기 세션 하나, 쓰기 메서드 하나 = 쓰기 세션 하나

    def decide(self, proposal_id: str, *, decision: ProposalDecision, expected: ProposalStatus, reviewer: str,
               comment: str, expected_digest: str, basis_version: str | None) -> DecisionRecord | None:
        """웹 판단(J3·J4). WEB_DECISIONS[decision]의 출발 상태에 expected가 없으면 ValueError. 한 쓰기 트랜잭션에서
        ① 조건부 UPDATE(status = expected → 도착 상태, updated_at) ② 이겼으면 그 행을 다시 읽어 지문을 계산하고
        expected_digest와 다르면 DigestMismatch(롤백) ③ seq = max(seq) + 1(행 잠금 뒤라 직렬) ④ 판단 행 INSERT → 그 행.
        ①에서 지면(상태가 expected가 아니거나 행이 없음) 아무것도 쓰지 않고 None. 같은 판단의 반복 판정은 부르는 쪽이
        state()와 is_replay로 한다."""
        ...

    def state(self, proposal_id: str) -> tuple[ProposalRecord, DecisionRecord | None] | None:
        """(제안 행, 마지막 판단)을 한 읽기 세션에서. 없으면 None. 제안 행의 llm_output은 읽지 않는다(None)."""
        ...

    def decisions(self, proposal_id: str, limit: int) -> builtins.list[DecisionRecord]:
        """판단 이력. seq 내림차순, limit까지."""
        ...

    def last_decisions(self, proposal_ids: builtins.list[str]) -> dict[str, DecisionRecord]:
        """제안마다 마지막 판단(max(seq)). 판단이 없는 제안은 키가 없다. 쿼리 하나."""
        ...

    def page(self, statuses: set[ProposalStatus], offset: int, limit: int
             ) -> tuple[builtins.list[ProposalSummaryRecord], int, dict[str, DecisionRecord]]:
        """A-33(X10). (요약 행, 총수, 그 행들의 마지막 판단)을 한 읽기 세션에서. 정렬은 requested_at DESC, proposal_id DESC
        (list()와 같다). 요약 행은 llm_output을 읽지 않는다. 자동 시도 실패(마지막 요청자가 AUTO_REQUESTER이고 상태가
        REQUEUE_STATUSES)는 행과 총수에서 뺀다(KAN-88. 관리자 CLI의 list는 그대로 보인다)."""
        ...

    def count_by_status(self) -> dict[ProposalStatus, int]:
        """A-39(KAN-128). 상태 → 제안 수. page()의 총수와 같은 행(자동 시도 실패는 뺀다)을 한 문장(GROUP BY)으로 센다.
        0건인 상태는 키가 없다."""
        ...

    def decision_audit(self, waiting_limit: int) -> DecisionAudit:
        """reconcile 검사 14(X9)의 재료를 한 읽기 세션의 집합 질의로."""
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
