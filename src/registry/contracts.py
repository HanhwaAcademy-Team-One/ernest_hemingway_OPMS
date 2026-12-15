"""검토 interrupt 계약(PRD 9절)과 웹 API 모델(PRD 9.2절). 계약의 원본이다.

- contracts/registry_api.schema.json과 contracts/examples/*.json은 `registry contracts export`가 이 파일에서 만든다.
- 웹의 web/src/contract.gen.ts는 그 JSON Schema에서 생성한다. 생성물은 직접 고치지 않는다.
- 생략 가능한 필드는 기본값을 주고, 값으로 null을 받는 필드만 `X | None`으로 둔다(9.1절).
  생략은 되지만 null이 뜻이 없는 필드는 `X | SkipJsonSchema[None] = None`으로 스키마에서 null을 뺀다.
- 응답 모델은 serialization 스키마(기본값 있는 필드도 필수), 요청 모델은 validation 스키마로 내보낸다.
- 필드를 바꾸면 CONTRACT_VERSION을 올린다. 올리지 않은 변경은 하위 호환이어야 한다(이전 examples가 통과해야 한다).
  CR-013(에이전트 판정)는 기본값 있는 필드와 Literal 값만 더한 하위 호환 변경이라 "5"를 유지한다.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Generic, Literal, TypeVar, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from registry import text_safety  # 표준 라이브러리만 쓰는 모듈이라 순환 import가 없다

CONTRACT_VERSION = "5"

Level = Literal["error", "warning"]
Method = Literal["llm", "code", "human"]
IssueStage = Literal["map_class", "extract", "normalize", "validate", "dedupe", "review", "reserve", "register"]
Presence = Literal["stated", "stated_none", "not_found"]
Datatype = Literal["string", "decimal", "concept"]
PropStatus = Literal["ok", "warning", "error"]
ReviewAction = Literal["approve", "edit", "set_class", "reject"]
ReviewKind = Literal["register", "change"]
RejectReason = Literal["KEY_PROPERTY_GAP", "LOW_QUALITY", "NOT_PART", "DUPLICATE_DOC", "OTHER"]
Verdict = Literal["confirmed", "suspected"]
DocStatus = Literal["uploaded", "processing", "in_review", "needs_review", "registered", "rejected", "failed"]
PipelineStage = Literal["upload", "parse", "map_class", "extract", "validate", "dedupe", "review", "register"]
StageState = Literal["waiting", "running", "done", "failed"]
ActionKind = Literal["apply", "approve", "reject", "class", "recheck"]  # recheck: A-19 중복 다시 확인(CR-004)
ActionStatus = Literal["queued", "running", "done", "failed"]
SupplierPartSource = Literal["input", "document", "seed"]
PartOrigin = Literal["review", "seed", "import"]  # :Part.record_origin. origin.ORIGINS와 같다(테스트로 고정, CR-002 D10)
# 온톨로지 제안(CR-003). 상태·오류 코드는 proposals/records.py의 정의와 같다(get_args 비교 테스트로 고정, E20)
# CR-010: accepted(웹 등록 승인, 관리자 반영 대기)·declined(웹 반려)를 더했다(records.STATUSES와 같은 순서)
ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "accepted", "declined",
                         "approved", "applied", "rejected", "superseded"]
ProposalState = Literal["requested", "ready", "invalid", "failed", "accepted", "declined",
                        "approved", "applied", "rejected"]  # 목록 요약(followup.proposal_state)
ProposalErrorCode = Literal["round_changed", "llm_error", "budget_exceeded", "no_prepared_response",
                            "server_restarted", "reset", "internal"]
Scalar = str | float | None

PIPELINE_STAGES: tuple[PipelineStage, ...] = (
    "upload", "parse", "map_class", "extract", "validate", "dedupe", "review", "register",
)

# ---------------------------------------------------------------- CR-004 검토 흐름(재확인·이력·사유·대기 목록)

ResumeAction = Literal["approve", "edit", "set_class", "reject", "recheck"]  # 재개 값. allowed_actions(ReviewAction)에는 recheck가 없다(D7)
HistoryAction = Literal["approve", "edit", "set_class", "reject", "recheck", "auto_hold"]  # review_action.action
HistoryOutcome = Literal["applied", "returned", "not_applied", "pending", "failed"]  # returned: 예약·등록에서 되돌아옴(D17)
# agent_approved: 에이전트 승인(CR-013). 값을 더한 것이라 하위 호환이고 contract_version은 그대로다
QueueGroup = Literal["class_pending", "blocked", "pending_edits", "agent_approved", "link_required", "approvable"]
QueueTab = Literal["all", "approvable", "needs_action"]
QueueOrder = Literal["oldest", "newest"]

REVIEWER_MAX_LEN = 200  # 운영 DB requested_by String(200)·CR-003 ProposalRequestIn과 같은 상한(D20)
COMMENT_MAX_LEN = 1000  # 승인·반려·클래스 지정·재확인 메모(D20). 화면 textarea maxLength도 이 값이다
# 금지 문자의 정본은 Python 검증기다(D19): text_safety.unsafe_chars = CR-003 escape_text(keep_printable=True)와 같은 정의
# (str.isprintable() 거짓 = Cc·Cf·Zl·Zp·공백 밖의 Zs·Cn·Co·Cs, 그리고 HIDDEN_CHARS). JSON Schema pattern은 화면이 미리 거르는
# 보조로 그 부분집합만 적는다. 패턴에는 \s·전후방 탐색·유니코드 속성 이스케이프를 쓰지 않는다(Rust regex와 ECMAScript가 다르게 읽는다).
# 패턴 문자열은 백슬래시-u 표기만 쓴다(소스에 보이지 않는 문자를 넣지 않는다. tests/unit/test_source_chars.py가 지킨다)
_PATTERN_BAD = r"\u0000-\u001F\u007F-\u009F\u200B-\u200F\u2028-\u202E\u2060-\u2069\uFEFF"
_PATTERN_TEXT_BAD = r"\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u200B-\u200F\u2028-\u202E\u2060-\u2069\uFEFF"
# 메모에만 허용하는 문자: 탭·줄바꿈(LF·CR), 그리고 한국어 IME·붙여넣기에서 흔한 U+3000(전각 공백)·U+00A0(줄바꿈 없는 공백).
# 이 둘은 isprintable 거짓(공백 밖의 Zs)이라 검증기 기준으로는 금지 문자지만 메모에서는 허용한다(슈퍼바이저 결정).
# Reviewer는 허용하지 않는다(엄격). 패턴(_PATTERN_TEXT_BAD)에는 원래 둘이 없다
_TEXT_ALLOW = frozenset({"\t", "\n", "\r", "\u3000", "\u00A0"})


def _visible_name(value: str) -> str:
    bad = text_safety.unsafe_chars(value)
    if bad:
        raise ValueError(f"쓸 수 없는 문자가 있습니다: {', '.join(bad)}")  # 표기만 싣고 원문은 싣지 않는다
    if not value.strip():
        raise ValueError("공백만으로 된 이름은 쓸 수 없습니다")
    return value


def _visible_text(value: str) -> str:
    bad = text_safety.unsafe_chars(value, allow=_TEXT_ALLOW)
    if bad:
        raise ValueError(f"쓸 수 없는 문자가 있습니다: {', '.join(bad)}")
    return value


# 웹 요청의 검토자 이름(1~200자, 공백만·금지 문자 불가)과 메모(0~1000자). D19
Reviewer = Annotated[str, Field(min_length=1, max_length=REVIEWER_MAX_LEN, pattern=rf"^[^{_PATTERN_BAD}]+$"),
                     AfterValidator(_visible_name)]

# CR-013: 자동 판정의 승인자 이름(decision.AUTO_REVIEWER·AGENT_REVIEWER)은 사람이 쓰지 못한다. 일치율 보고(agent_report)와
# 라우팅(routing.back_to_human)이 승인자 이름으로 자동 승인을 가리므로, 사람이 같은 이름을 쓰면 섞인다(PR 리뷰 요청).
# 앞뒤 공백을 빼고 대소문자를 무시해 비교한다. 형식·스키마는 그대로고 값 검사만 더한다(웹 요청·CLI --reviewer가 같은 타입)
RESERVED_REVIEWERS = frozenset({"auto", "agent"})


def _not_reserved(value: str) -> str:
    if value.strip().casefold() in RESERVED_REVIEWERS:
        raise ValueError("자동 판정용으로 예약된 이름(agent·auto)은 검토자 이름으로 쓸 수 없습니다")  # 원문은 싣지 않는다
    return value


Reviewer = Annotated[Reviewer, AfterValidator(_not_reserved)]  # type: ignore[misc]  # 위 정의에 예약어 검사를 더한다
Comment = Annotated[str, Field(max_length=COMMENT_MAX_LEN, pattern=rf"^[^{_PATTERN_TEXT_BAD}]*$"),
                    AfterValidator(_visible_text)]

# ---------------------------------------------------------------- CR-006 원본 보관·묶음 업로드(Literal)

SourceKind = Literal["text", "spreadsheet", "pdf"]  # sources.media.SOURCE_KINDS와 같다(get_args 비교 테스트, CR-006 U1)
UploadBatchKind = Literal["archive", "folder"]  # uploads.batch.BATCH_KINDS와 같다
UploadBatchStatus = Literal["registering", "complete"]  # uploads.batch.BATCH_STATUSES와 같다
BatchSkipReason = Literal[
    "unsafe_path", "system_file", "symlink", "encrypted", "unsupported_compression", "nested_archive",
    "unsupported_type", "name_too_long", "too_large", "empty", "not_xlsx", "duplicate_path",
]  # uploads.batch.SKIP_REASONS와 같다(get_args 비교 테스트)
TextEncoding = Literal["utf-8-sig", "cp949"]  # parsing.text.ENCODINGS와 같다(get_args 비교 테스트)


class ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_serialization_defaults_required=True,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


# ---------------------------------------------------------------- 9절 그래프 계약


class ClassSignals(ContractModel):
    direct_term: bool
    distinguishing_ok: bool
    competing: list[str]
    sibling_evidence: list[str]


class ClassCandidate(ContractModel):
    code: str
    label: str
    rank_score: float


class ClassInfo(ContractModel):
    """매핑 결과. 클래스가 없으면(부품이 아닌 문서 등) code·label은 null, path는 빈 목록, confidence는 0."""

    code: str | None
    label: str | None
    confidence: float
    signals: ClassSignals
    reason: str
    path: list[str]
    path_labels: list[str]
    candidates: list[ClassCandidate]


class BlockView(ContractModel):
    block_id: str
    kind: Literal["text", "kv", "table_row"]
    text: str
    page: int | None
    sheet: str | None
    cell: str | None


class AllowedConcept(ContractModel):
    code: str
    label: str


class PropertyView(ContractModel):
    prop_key: str
    label: str
    value: Scalar
    unit: str | None
    raw_value: str | None
    candidates: list[str] | None
    raw_text: str | None
    block_id: str | None
    presence: Presence
    methods: list[Method]
    confidence: float
    required: bool
    datatype: Datatype
    canonical_unit: str | None
    allowed: list[AllowedConcept]
    source: Literal["extracted", "override"]
    status: PropStatus


class IssueView(ContractModel):
    stage: IssueStage
    level: Level
    prop_key: str | None
    code: str
    message: str
    data: dict[str, Any] | None = None


class KeyValuePair(ContractModel):
    doc: Scalar
    part: Scalar


class DuplicateView(ContractModel):
    part_no: str
    label: str
    class_code: str
    score: float
    verdict: Verdict
    capped: bool
    # 후보 클래스가 문서 클래스와 달라 최대 suspected(KAN-115). 기본값이 있어 하위 호환이고 contract_version은 그대로다
    class_capped: bool = False
    via: Literal["supplier_part_no", "key_props"]
    supplier_part_source: Literal["input", "document"] | None
    key_values: dict[str, KeyValuePair]
    matched: dict[str, bool | None]
    conflicts: dict[str, KeyValuePair]


# ---------------------------------------------------------------- CR-013 검토 에이전트(에이전트 승인 표시)

AgentVerdict = Literal["agent_approved", "needs_human"]


class AgentReason(ContractModel):
    """사람 검토로 넘기는 사유 하나. issue면 code는 issues.py 등록부 코드, agent면 agent_review.AGENT_REASONS 코드다."""

    code: str
    label: str  # 등록부·사유 표의 짧은 이름(예: 필수값 누락)
    kind: Literal["issue", "agent"]


class AgentAssessment(ContractModel):
    """에이전트 판정(CR-013). 저장된 검토 payload만 보는 결정적 규칙 판정이고 LLM을 부르지 않는다. 등록하지 않고 표시만 한다.
    저장되는 ReviewPayload는 그대로 두고(E24) 읽을 때 계산해 응답에만 싣는다. 화면은 판단하지 않고 그리기만 한다."""

    verdict: AgentVerdict
    link_to: str | None  # 에이전트 승인이고 기존 품번에 연결하면 그 품번. 신규 등록이거나 needs_human이면 null
    basis: list[str]  # 판정 근거 문장(서버가 만든다). 화면은 텍스트로만 그린다
    reasons: list[AgentReason]  # needs_human이면 하나 이상, agent_approved면 빈 목록
    rule_version: str  # 판정 규칙 버전(agent_review.RULE_VERSION). 같은 payload와 이 버전이면 같은 판정이 다시 나온다


# ---------------------------------------------------------------- 협력사·단가(KAN-supplier-price 8절)
# 아래 모델과 ReviewPayload·PartView의 새 필드는 모두 기본값이 있어 옛 payload·응답·예시가 그대로 통과한다(contract_version "5" 유지).
# 값은 서버가 만든 문자열이고 화면은 합산·환산·검증·비교를 하지 않는다(통화가 다르면 따로 그린다)

QuoteKey = Literal["unit_price", "currency", "quantity", "amount"]  # quote_rules.QUOTE_KEYS와 같다(get_args 비교 테스트)
SupplySource = Literal["input", "document"]  # SUPPLIES.source. stores.product_repo.SUPPLY_SOURCES와 같은 값(get_args 비교 테스트)


class QuoteValueView(ContractModel):
    """견적 값 하나(단가·통화·수량·금액). PropertyView의 견적용이다: 가격은 부품 속성이 아니라 속성 표에 넣지 않는다."""

    quote_key: QuoteKey
    label: str
    datatype: Datatype  # 통화는 concept, 나머지는 decimal
    value: str | None  # 단가·수량·금액은 정규형 십진 문자열, 통화는 개념 코드. 못 읽었으면 null
    raw_value: str | None
    candidates: list[str] | None
    raw_text: str | None
    block_id: str | None
    presence: Presence
    methods: list[Method]
    confidence: float
    source: Literal["extracted", "override"]  # override = 검토자가 고친 값
    status: PropStatus
    allowed: list[AllowedConcept]  # 개념형(통화)이면 선택 가능한 개념, 아니면 빈 목록


class QuoteSupplierView(ContractModel):
    """단가를 저장할 협력사. 일치 여부·확인 필요 여부는 서버가 정한 값이다(마스터는 서버만 읽는다)."""

    code: str | None  # 저장 대상 협력사 코드: 업로드에서 지정했거나 문서의 협력사가 마스터와 하나로 일치할 때. 없으면 null
    name: str | None  # 마스터의 협력사 이름
    source: Literal["input", "document"] | None  # input = 업로드에서 지정, document = 문서에서 읽음, null = 협력사 미정
    doc_name: str | None  # 문서에서 읽은 이름(신뢰할 수 없는 입력, 텍스트로만 그린다)
    raw_text: str | None
    block_id: str | None
    confidence: float
    matched: bool  # 문서의 협력사가 마스터와 하나로 일치(doc_name이 없으면 false)


class PriceConflictView(ContractModel):
    """직전 등록이 되돌아온 사유 price_conflict의 값. 기존 단가와 새 단가는 각자 통화로 따로 보인다."""

    supplier: str
    part_no: str
    existing_unit_price: str
    existing_currency: str
    unit_price: str
    currency: str


class QuoteView(ContractModel):
    """검토 화면의 '협력사·단가' 패널. 문서에 협력사·견적이 없으면 payload의 quote는 null이다."""

    supplier: QuoteSupplierView | None
    values: list[QuoteValueView]  # quote_rules.QUOTE_KEYS 순서. 문서에 없는 값은 presence=not_found인 빈 칸(검토자가 채운다)
    can_confirm_supplier: bool  # 문서의 협력사를 확인해야 단가를 저장하고 확인할 수 있다(approve의 confirm_doc_supplier)
    price_conflict: PriceConflictView | None
    can_accept_price_change: bool  # 단가 변경을 허용할 수 있다(approve의 accept_price_change)


class ReviewPayload(ContractModel):
    """review 노드가 interrupt(payload)로 내보내는 값."""

    contract_version: Literal["5"] = CONTRACT_VERSION
    review_kind: ReviewKind = "register"
    review_id: str
    review_no: str
    doc_id: str
    doc_no: str
    ontology_version: str
    review_round: int
    class_info: ClassInfo = Field(alias="class")
    blocks: list[BlockView]
    properties: list[PropertyView]
    issues: list[IssueView]
    duplicates: list[DuplicateView]
    allowed_actions: list[ReviewAction]
    approve_blockers: list[str]
    # 협력사·단가. 기본값이 있어 이 필드가 없는 옛 payload도 통과한다(옛 payload에는 협력사 확인이 필요한 건이 없다)
    supplier_unconfirmed: bool = False  # 단가를 저장할 협력사가 문서에서 읽은 것뿐이라 사람 확인이 필요하다. agent 모드는 이 건을 보류한다
    quote: QuoteView | None = None


class ReviewDecisionIn(ContractModel):
    """Command(resume=...)로 받는 값. state.ReviewDecision과 필드가 같다(auto_hold는 계약에 없다).
    입력 상한(Reviewer·Comment)은 두지 않는다: 체크포인트에 든 옛 재개 값이 재실행 때 새 규칙에 걸리지 않게(CR-004 D19)."""

    action: ResumeAction  # recheck는 추가 필드가 없다(값은 그대로 두고 dedupe만 다시 돈다, CR-004 D6)
    reviewer: str
    class_code: str | SkipJsonSchema[None] = None
    edits: dict[str, Scalar] = Field(default_factory=dict)
    reject_reason: RejectReason | SkipJsonSchema[None] = None
    link_to: str | None = None
    accept_conflicts: bool = False
    confirm_doc_supplier_part_no: bool = False
    confirm_doc_supplier: bool = False  # 문서에서 읽은 협력사를 확인했고 그 협력사의 단가를 저장해도 됨(협력사·단가)
    accept_price_change: bool = False  # 같은 (협력사, 부품)의 다른 단가를 알고 바꿔도 됨
    quote_edits: dict[str, Scalar] = Field(default_factory=dict)  # 견적 값(unit_price·currency·quantity·amount) 수정. edit에서 edits 대신 올 수 있다
    review_round: int | SkipJsonSchema[None] = None
    comment: str = ""

    @model_validator(mode="after")
    def _required_by_action(self) -> ReviewDecisionIn:
        if self.action == "set_class" and not self.class_code:
            raise ValueError("set_class에는 class_code가 필요하다")
        if self.action == "reject" and self.reject_reason is None:
            raise ValueError("reject에는 reject_reason이 필요하다")
        if self.action == "edit" and not self.edits and not self.quote_edits:
            raise ValueError("edit에는 edits나 quote_edits가 필요하다")
        return self


# ---------------------------------------------------------------- 9.2절 웹 API


class StageView(ContractModel):
    name: PipelineStage
    state: StageState


class ActionResult(ContractModel):
    review_status: DocStatus
    review_round: int
    part_no: str | None
    returned_issues: list[IssueView]


class ActionView(ContractModel):
    action_id: str
    review_id: str
    kind: ActionKind
    status: ActionStatus
    result: ActionResult | None
    error: str | None


class ProposalQuote(ContractModel):
    """근거 인용(원문 대조를 통과한 것만)."""

    block_id: str
    quote: str


class ProposedKeyProperty(ContractModel):
    prop: str
    blocking: bool
    weight: float | None  # None = KeyPropertySpec 기본값
    tolerance: float | None
    tolerance_type: Literal["absolute", "relative"] | None


class ProposedClassView(ContractModel):
    code: str
    parent: str
    label_ko: str
    label_en: str | None
    definition: str
    terms: list[str]
    key_properties: list[ProposedKeyProperty]  # 새 계열 루트만
    distinguishing: list[str]
    quote: ProposalQuote


class ProposedPropertyView(ContractModel):
    key: str
    label_ko: str
    label_en: str | None
    datatype: Datatype
    canonical_unit: str | None
    scheme: str | None
    quote: ProposalQuote


class ProposedConstraintView(ContractModel):
    class_code: str
    prop: str
    required: bool  # 코드가 정한 값(E32)
    suggested_required: bool  # LLM이 낸 값(표시만)
    reused: bool  # 기존 속성 재사용 여부


class ProposedConceptView(ContractModel):
    scheme: str
    code: str
    pref_label: str
    broader: str | None
    quote: ProposalQuote


class ProposalCheckItem(ContractModel):
    code: str  # 제안 검사 코드(limit, text_rejected, lint:L1 …)
    target: str | None  # "Class:HexNut" 등
    message: str


class ProposalCheckView(ContractModel):
    errors: list[ProposalCheckItem]
    warnings: list[ProposalCheckItem]
    impacts: list[str]  # 형제 sibling_markers 변화, 표기 순위 영향


# ---------------------------------------------------------------- CR-010 웹 판단(계약 v5)

ProposalDecision = Literal["accept", "decline"]  # records.DECISIONS와 같다(get_args 비교 테스트)
ProposalDecisionBlocker = Literal[
    "web_decisions_disabled",   # settings.proposal_review.web_decisions = false
    "invalid_proposal",         # 상태 invalid: 관리자가 CLI로 reject한다(25 S4)
    "status_not_decidable",     # 그 밖에 이 판단의 출발 상태가 아니다
    "basis_check_failed",       # 현재 기준 check_proposal 오류(accept만 막는다, 25 D1)
]
DecidableStatus = Literal["draft", "accepted", "declined"]  # A-35 expected_status. WEB_DECISIONS 출발 상태의 합
# 판 표지 + sha256(proposals/digest.py, G13·db v2 사소 2). 어기면 422
ContentDigest = Annotated[str, Field(pattern=r"^v1:[0-9a-f]{64}$")]


class ProposalDecisionView(ContractModel):
    """판단 기록 한 줄(운영 DB ontology_proposal_decision). 이름·메모는 본인 확인 안 된 입력이다. 텍스트로만 그린다."""

    decision_id: str  # ULID
    seq: int  # 제안별 순번(1부터). 순서의 정본(J4)
    decision: ProposalDecision
    from_status: ProposalStatus
    to_status: ProposalStatus
    reviewer: str  # 본인 확인 안 됨(J9)
    comment: str
    content_digest: str  # 판단 때 본 내용 지문(G13)
    basis_version: str | None  # 판단 때의 현재 버전(decline에서 모르면 null)
    decided_at: str  # UTC 초 단위 ISO(표시용. 순서는 seq)
    current: bool  # to_status == 지금 상태이고 지문이 지금 지문과 같다(J15). 거짓이면 '이전 판단'


class OntologyProposalView(ContractModel):
    """A-17·A-18. 온톨로지 변경 제안 한 건(운영 DB ontology_proposal). 화면은 문자열을 텍스트로만 그린다(E42)."""

    proposal_id: str
    review_id: str
    review_round: int
    status: ProposalStatus
    base_version: str
    requested_by: str
    requested_at: str
    request_count: int
    target_class: str | None
    classes: list[ProposedClassView]
    properties: list[ProposedPropertyView]
    constraints: list[ProposedConstraintView]
    concepts: list[ProposedConceptView]
    reason: str | None  # 정규화·상한을 거친 LLM 이유(표시만)
    check: ProposalCheckView | None
    decided_by: str | None
    decision_reason: str | None  # 반려 사유
    applied_version: str | None
    superseded_by: str | None
    error_code: ProposalErrorCode | None
    error: str | None  # 오류 코드별 고정 문장(E42)
    # CR-010: 마지막 웹 판단(J15의 current 포함). 기본값은 C10-0만 머지돼도 기존 뷰 함수가 돌게 하려는 것이고(D24와 같은
    # 방식), 스키마에서는 필수다(serialization). 채우는 것은 C10-2(api/views.py)
    last_decision: ProposalDecisionView | None = None


class ClassSuggestion(ContractModel):
    """사람이 승인한 제안이 현재 스냅샷에 반영돼 이 검토 건에 권하는 클래스(E23). 진행은 A-13 set_class."""

    class_code: str
    label: str  # 현재 스냅샷의 라벨
    ontology_version: str
    proposal_id: str


class ClassAssignment(ContractModel):
    """사람이 지정한 분류(E33). 결정 이력(review_action)에서 유도한다."""

    class_code: str
    reviewer: str
    review_round: int


class ProposalRequestIn(ContractModel):
    """A-17 요청. reviewer는 Reviewer 타입(1~200자, 공백만·금지 문자 불가. CR-004 D19로 다른 요청과 맞춘다)."""

    reviewer: Reviewer
    review_round: int


class DocumentRef(ContractModel):
    doc_id: str
    doc_no: str
    filename: str
    uploaded_at: str


class RecheckHint(ContractModel):
    """이 검토 건의 마지막 중복 판정 뒤, 같은 조회 범위(블로킹 키, 없으면 같은 계열)로 다른 검토 건이 신규 등록한 품번(CR-004 D1·D2).
    화면은 '재확인 필요' 배지와 A-19를 보인다. 품번만 있고 라벨은 재확인 뒤 payload의 후보로 본다(D9)."""

    part_nos: list[str]  # 등록 순, 앞에서 settings.review_queue.recheck_part_nos_max개
    total: int  # 전체 사건 수(part_nos보다 클 수 있다)


class ReasonItem(ContractModel):
    """검토 사유의 대표 이슈 하나. 코드는 issues.py 등록부 그대로다(새 코드 체계가 아니다, CR-004 D14)."""

    code: str
    label: str  # 등록부의 짧은 이름(IssueCode.label). 등록부에 없는 옛 코드면 code 그대로
    level: Level
    kind: Literal["state", "feedback"]
    count: int  # payload active 이슈 중 이 코드의 수(속성마다 하나씩)


class DuplicatePreview(ContractModel):
    """payload duplicates[0](점수 내림차순)의 요약(CR-004 D15)."""

    part_no: str
    label: str
    score: float
    verdict: Verdict
    via: Literal["supplier_part_no", "key_props"]


class ReviewReasons(ContractModel):
    """검토 대기 건이 멈춘 이유. 읽을 때 운영 DB의 현재 라운드 payload와 저장분 수로 계산한다(CR-004 D10·D11).
    화면은 판단하지 않고 group·approvable로 묶고 reasons를 칩으로 그린다."""

    group: QueueGroup
    approvable: bool  # group ∈ {agent_approved, link_required, approvable}: approve 허용 + 차단 오류 없음 + 저장분 없음
    blocker_count: int  # len(payload.approve_blockers)
    pending_edit_count: int
    reasons: list[ReasonItem]  # D14 순서
    returned: bool  # feedback 이슈가 있다(직전 요청이 반영되지 않았거나 되돌아왔다)
    duplicate_count: int
    top_duplicate: DuplicatePreview | None
    agent_assessment: AgentAssessment | None = None  # CR-013. DraftView와 같은 값(읽을 때 계산). 기본값은 하위 호환용


class UploadBatchRef(ContractModel):
    """문서를 올린 묶음 업로드(CR-006, A-26)."""

    batch_id: str  # ULID
    kind: UploadBatchKind
    filename: str  # 압축 파일의 표시 이름 또는 폴더 이름(표시용)


CandidateSplitMethod = Literal["table_rows", "sections"]  # CR-012 v1.3. 계약에는 single이 나오지 않는다(후보가 하나면 candidate가 null)


class CandidateInfo(ContractModel):
    """한 문서에서 나온 여러 후보 중 이 검토 건의 자리(CR-012). 후보가 2개 이상인 문서만 채운다."""

    candidate_no: int
    candidate_count: int  # 2 이상
    label: str | None  # 문서 텍스트에서 만든 표시 이름. 화면은 텍스트로만 그린다
    split_method: CandidateSplitMethod
    common_block_ids: list[str]  # 검토 화면이 공통 블록을 흐리게 그린다(판단 아님)
    supplier_part_no_withheld: bool  # 여러 부품 문서라 협력사 품번(입력값·문서값)을 쓰지 않았다(M9)


class CandidateSummary(ContractModel):
    """A-03에서 같은 문서의 후보를 한 줄로 보인다(CR-012)."""

    review_id: str
    review_no: str
    candidate_no: int
    label: str | None
    status: DocStatus
    current_stage: PipelineStage | None
    class_code: str | None
    part_no: str | None


class DocumentView(ContractModel):
    doc_id: str
    doc_no: str
    review_id: str
    review_no: str
    filename: str
    supplier: str | None
    supplier_part_no: str | None
    status: DocStatus
    current_stage: PipelineStage | None
    stages: list[StageView]
    review_round: int
    part_no: str | None
    failed_reason: str | None
    last_action: ActionView | None
    duplicate_of: DocumentRef | None
    proposal_state: ProposalState | None  # 이 검토 건의 온톨로지 제안 요약(목록 배지). 제안이 없으면 null
    uploaded_at: str
    updated_at: str
    # 아래 새 필드의 기본값은 계약 단위(C0)만 머지된 상태에서도 기존 뷰 함수가 돌게 하려는 것이다(CR-004 D24).
    # 응답 모델은 serialization 스키마라 생성 타입에서는 필수이고, 값은 각 CR의 구현 단위가 채운다
    review_reasons: ReviewReasons | None = None  # in_review이고 payload가 있을 때만(CR-004 D10)
    recheck: RecheckHint | None = None  # in_review이고 재확인할 새 품번이 있을 때만(CR-004 D1)
    source_kind: SourceKind | None = None  # 보관된 원본의 종류. null이면 보관되지 않았다(A-24·A-25는 404 SOURCE_NOT_STORED, CR-006)
    batch: UploadBatchRef | None = None  # 묶음 업로드(A-26)로 올린 문서면 그 묶음. 단건 업로드(A-01)·CLI는 null
    relative_path: str | None = None  # 묶음 안의 정규화한 상대 경로(표시용, '/' 구분). 묶음이 아니면 null
    # CR-012(다중 후보). 값은 api/views.py·split_views.py가 채운다
    candidate: CandidateInfo | None = None  # 후보가 2개 이상인 문서만. 계획 전·이전 문서·single은 null
    candidates: list[CandidateSummary] = Field(default_factory=list)  # A-03에서만, 후보가 2개 이상일 때만(목록 A-11은 빈 목록)
    plan_state: Literal["proposed", "confirmed"] | None = None  # 문서의 분할 계획 상태. proposed면 화면이 '분할 확인 필요'(v1.4)


# CR-012 v1.4 분할 확인(A-36·A-37)
SPLIT_EXCLUDE_MAX = 50  # settings split.max_candidates와 같다(테스트가 비교한다)
SplitReasonCode = Literal[
    "multiple_candidates", "multiple_part_tables", "table_and_sections", "hidden_headings",
    "no_shared_property", "class_rows_without_item_column", "unclassified_table_rows",
]  # split.SplitReason(U2c)과 같다(get_args 비교 테스트)
SplitAllowed = Literal["split_proposal", "split_alternative", "no_split"]


class SplitReason(ContractModel):
    code: SplitReasonCode
    message: str  # 서버가 만든 문구(화면은 그리기만)


class SplitCandidateView(ContractModel):
    candidate_no: int
    label: str | None  # 문서 텍스트다. 화면은 텍스트로만 그린다
    block_ids: list[str]


class SplitOptionView(ContractModel):
    method: CandidateSplitMethod
    candidates: list[SplitCandidateView]
    common_block_ids: list[str]


class SplitDecisionRecord(ContractModel):
    """확인된 분할안에서 무엇을 골랐는지·누가·언제."""

    action: Literal["split", "no_split"]
    use: Literal["proposal", "alternative"]
    exclude: list[int]
    reviewer: str
    decided_at: str  # UTC 초 단위 ISO(표시용)


class SplitProposalView(ContractModel):
    """A-36. 여러 부품일 수 있는 문서의 분할안(운영 DB plan_proposal)."""

    doc_id: str
    doc_no: str
    filename: str
    plan_state: Literal["proposed", "confirmed"]
    recommended: Literal["table_rows", "sections", "single"]
    proposal: SplitOptionView | None
    alternative: SplitOptionView | None
    reasons: list[SplitReason]
    blocks: list[BlockView]  # 기존 BlockView 재사용(payload 모양은 그대로)
    allowed: list[SplitAllowed]  # 서버가 정한 허용 동작
    decision: SplitDecisionRecord | None  # 확인됐으면 그 기록


class SplitDecisionIn(ContractModel):
    """A-37 요청."""

    action: Literal["split", "no_split"]
    use: Literal["proposal", "alternative"] = "proposal"
    exclude: list[int] = Field(default_factory=list, max_length=SPLIT_EXCLUDE_MAX)  # 분할안 후보 번호
    reviewer: Reviewer  # A-06 등과 같은 타입·검사


class DraftView(ReviewPayload):
    """A-04. 현재 라운드의 검토 payload + 문서 정보 + 저장된(반영 전) 수정.

    온톨로지 제안 필드 넷은 읽을 때 운영 DB와 현재 스냅샷으로 만든다(저장되는 ReviewPayload는 그대로, E24)."""

    document: DocumentView
    pending_edits: dict[str, Scalar]
    pending_edits_stale: bool
    ontology_proposal: OntologyProposalView | None  # 이 검토 건의 최신 제안
    class_suggestion: ClassSuggestion | None
    can_request_proposal: bool  # 누르면 새 작업이 생긴다(E2)
    class_assignment: ClassAssignment | None
    # 재개로 받는 전체 조치(CR-004 D7): in_review면 lifecycle.resume_actions_for(allowed_actions), 아니면 []. 저장하지 않는다.
    # allowed_actions(payload에 저장)는 승인 흐름의 주 조치이고 gold가 고정한다. 화면은 'recheck' in resume_actions만 본다
    resume_actions: list[ResumeAction] = Field(default_factory=list)
    # 에이전트 판정(CR-013): in_review면 읽을 때 저장된 payload로 계산하고(저장하지 않는다, E24) 아니면 null.
    # 기본값은 이전 예시가 통과하게(하위 호환) 둔 것이다(views.agent_assessment)
    agent_assessment: AgentAssessment | None = None


class DraftEditsIn(ContractModel):
    """A-05. 속성 키 단위로 덮어쓴다. 값 ""는 저장 취소, null은 '근거 부족으로 값 없음'(not_found)."""

    edits: dict[str, Scalar]
    reviewer: Reviewer
    review_round: int


class ApplyIn(ContractModel):
    """A-12. 저장분(A-05)이 있으면 함께 반영한다. 견적 값(quote_edits)은 저장 없이 이 요청에 실어 보낸다(견적 값은 속성이 아니라 저장분 표가 없다).
    저장분이 없어도 quote_edits가 있으면 반영한다. 기본값이 있어 옛 요청이 통과한다."""

    reviewer: Reviewer
    review_round: int
    quote_edits: dict[str, Scalar] = Field(default_factory=dict)  # ReviewDecisionIn.quote_edits와 같다. 값 검증은 서버가 한다


class ApproveIn(ContractModel):
    reviewer: Reviewer
    review_round: int
    link_to: str | None = None
    accept_conflicts: bool = False
    confirm_doc_supplier_part_no: bool = False
    confirm_doc_supplier: bool = False  # ReviewDecisionIn과 같은 이름·기본값(협력사·단가). 화면은 서버 값 quote.can_confirm_supplier일 때만 보낸다
    accept_price_change: bool = False  # 화면은 서버 값 quote.can_accept_price_change일 때만 보낸다
    comment: Comment = ""


class RejectIn(ContractModel):
    reviewer: Reviewer
    review_round: int
    reject_reason: RejectReason
    comment: Comment = ""


class SetClassIn(ContractModel):
    reviewer: Reviewer
    review_round: int
    class_code: str
    comment: Comment = ""


class RecheckIn(ContractModel):
    """A-19 중복 다시 확인(recheck). 값은 그대로 두고 dedupe만 다시 돈다(CR-004 D6)."""

    reviewer: Reviewer
    review_round: int
    comment: Comment = ""


class SupplierView(ContractModel):
    code: str
    name: str


class PartSupplierRef(ContractModel):
    supplier: str
    supplier_name: str
    supplier_part_no: str
    source: SupplierPartSource


class PartValueView(ContractModel):
    prop_key: str
    label: str
    datatype: Datatype
    value: Scalar
    unit: str | None
    display: str


class PartDocumentRef(ContractModel):
    doc_id: str
    doc_no: str
    filename: str
    review_id: str
    review_no: str
    linked_at: str
    source_kind: SourceKind | None = None  # A-09 연결 문서의 원본 내려받기 표시용. DocumentView.source_kind와 같은 뜻(CR-006)


class PartSummary(ContractModel):
    part_no: str
    label: str
    class_code: str
    class_label: str
    path_labels: list[str]
    created_at: str


class PartSupplyRow(ContractModel):
    supplier: str
    supplier_name: str
    unit_price: str  # 저장된 정규형 십진 문자열 그대로(서버가 환산·합산하지 않는다)
    source: SupplySource
    review_id: str | None  # 이 단가를 처음 등록한 검토 건(ULID)


class PartSupplyGroup(ContractModel):
    """같은 통화의 협력사별 단가. 통화가 다르면 그룹을 나눈다(합산·환산 없음)."""

    currency: str  # 통화 개념 코드
    currency_label: str
    rows: list[PartSupplyRow]  # 협력사 코드순


class PartView(ContractModel):
    part_no: str
    label: str
    class_code: str
    class_label: str
    path: list[str]
    path_labels: list[str]
    values: list[PartValueView]
    supplier_parts: list[PartSupplierRef]
    documents: list[PartDocumentRef]
    created_at: str
    created_by_review: str | None  # 신규 등록한 검토 건(ULID). 시드·들여온 품목은 None(CR-002 D3)
    origin: PartOrigin  # 출처. 이전 전 품목은 A-09가 409 PROVENANCE_MISSING이라 null이 오지 않는다(D10)
    # 협력사 단가(KAN-supplier-price). 기본값이 있어 옛 응답·예시와 호환이다. 통화별 그룹(통화 코드순), 단가가 없으면 빈 목록
    supplies: list[PartSupplyGroup] = Field(default_factory=list)
    supplies_total: int = 0  # 저장된 (협력사, 부품) 단가 전체 수. supplies의 행 수보다 크면 일부만 보인 것이다


class SupplierPartExport(ContractModel):
    supplier: str
    supplier_part_no: str


class PartExport(ContractModel):
    """A-10 표준 JSON. 라벨 없이 코드·값만."""

    part_no: str
    class_code: str
    values: dict[str, Scalar]
    supplier_parts: list[SupplierPartExport]
    doc_ids: list[str]


class ClassNode(ContractModel):
    code: str
    label: str
    leaf: bool
    part_count: int
    children: list[ClassNode]


T = TypeVar("T")

# 목록 API 쪽 번호 상한(B2-FIX-B). page는 1~PAGE_MAX이고 넘으면 422 INVALID_REQUEST다(A-08·A-11·A-21·A-22·A-29).
# 오프셋 (PAGE_MAX-1) × 가장 큰 쪽 크기(SEARCH_SCHEMA_MAX_PAGE_SIZE 1000)가 약 1억이라 SQLite OFFSET·Neo4j SKIP(int64)과
# Neo4j 목록 조각 인덱스(32비트, 2^31-1)보다 한참 아래다(tests/unit/test_contracts.py가 고정). 쪽 크기 200 × 10만 쪽 = 2천만 건이라
# 운영 목록에는 닿지 않는다. 운영 임계값이 아니라 입력 경계라 settings에 두지 않는다
PAGE_MAX = 100_000
PageNumber = Annotated[int, Field(ge=1, le=PAGE_MAX)]


class Page(ContractModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    size: int


class DocumentPage(Page[DocumentView]):
    pass


class PartPage(Page[PartSummary]):
    pass


# ---------------------------------------------------------------- CR-004 검토 대기 목록(A-21)·결정 이력(A-20)


class ReviewQueueQuery(ContractModel):
    """A-21 쿼리(FastAPI 쿼리 매개변수 모델). 모르는 매개변수는 422(extra=forbid)."""

    tab: QueueTab = "all"
    group: QueueGroup | SkipJsonSchema[None] = None  # 주면 tab 안의 묶음이어야 한다(아니면 422)
    class_code: str | SkipJsonSchema[None] = Field(default=None, alias="class", max_length=64)  # 리프 또는 상위(하위 전부)
    supplier: str | SkipJsonSchema[None] = Field(default=None, max_length=64)  # 협력사 코드(A-14)
    order: QueueOrder = "oldest"  # 업로드 시각 기준(D13)
    page: PageNumber = 1  # 1~PAGE_MAX(B2-FIX-B)
    size: int = Field(default=50, ge=1, le=200)  # A-11과 같은 상한

    @model_validator(mode="after")
    def _group_in_tab(self) -> ReviewQueueQuery:
        if self.group is not None and self.group not in QUEUE_TAB_GROUPS[self.tab]:
            raise ValueError(f"{self.group}은(는) {self.tab} 탭의 묶음이 아니다")
        return self


# 탭 → 묶음. review_queue.py와 ops 쿼리가 이 표를 쓴다. 검증기는 호출 때 이 이름을 읽으므로 클래스 정의 뒤에 둬도 된다
QUEUE_TAB_GROUPS: dict[str, frozenset[str]] = {
    "all": frozenset(get_args(QueueGroup)),
    "approvable": frozenset({"agent_approved", "link_required", "approvable"}),
    "needs_action": frozenset({"class_pending", "blocked", "pending_edits"}),
}


class ReviewQueueCounts(ContractModel):
    """탭·묶음 필터 적용 전, 클래스·협력사 필터 적용 후의 in_review 건수(CR-004 D13)."""

    total: int  # = approvable_total + needs_action_total + unsummarized
    approvable_total: int  # agent_approved + link_required + approvable ('승인 가능' 탭)
    needs_action_total: int  # class_pending + blocked + pending_edits ('조치 필요' 탭. unsummarized는 '전체' 탭에만)
    class_pending: int
    blocked: int
    pending_edits: int
    link_required: int
    approvable: int
    unsummarized: int  # queue_group이 비어 있는 건(registry migrate review-queue 전, D12). '전체' 탭에만 나온다
    recheck: int  # 재확인 표시가 있는 건
    agent_approved: int = 0  # 에이전트 승인(CR-013). 기본값은 이전 예시가 통과하게(하위 호환) 둔 것이다


class ReviewQueuePage(Page[DocumentView]):
    """A-21. 쪽은 in_review 검토 건의 DocumentView(review_reasons·recheck를 채운 것)."""

    counts: ReviewQueueCounts


class ReviewHistoryEntry(ContractModel):
    """review_action 한 행(CR-004 D16~D18). 사람 입력 문자열은 화면이 텍스트로만 그린다(D21)."""

    action_id: str
    review_round: int  # 결정할 때 본 라운드
    action: HistoryAction
    reviewer: str
    decided_at: str  # review_action.created_at
    comment: str  # "" = 메모 없음. COMMENT_MAX_LEN자로 자른 값
    comment_truncated: bool
    reject_reason: RejectReason | None
    class_code: str | None  # set_class
    link_to: str | None  # approve(연결)
    accept_conflicts: bool
    confirm_doc_supplier_part_no: bool
    confirm_doc_supplier: bool = False  # 협력사·단가. 기본값은 옛 응답·예시와 호환
    accept_price_change: bool = False
    edits: dict[str, Scalar]  # edit(서버에 반영한 값)
    quote_edits: dict[str, Scalar] = Field(default_factory=dict)  # edit(서버에 반영한 견적 값)
    discarded_edits: dict[str, Scalar]  # reject·set_class 때 버린 저장분
    outcome: HistoryOutcome  # D17
    returned_issues: list[IssueView]  # 다음 라운드 payload의 feedback 이슈


class ReviewHistoryView(ContractModel):
    """A-20. 상태와 무관하게 읽는다."""

    review_id: str
    review_no: str
    status: DocStatus
    part_no: str | None  # registered일 때
    entries: list[ReviewHistoryEntry]  # 라운드순
    omitted: int  # 계약에 맞지 않아 뺀 기록 수(D18)


# ---------------------------------------------------------------- 부품 속성 검색(CR-005, A-22·A-23)
# 요청 스키마 경계(PS22). 운영 상한은 settings(part_search.max_criteria·max_page_size, normalize.max_value_length)이고
# config.py가 settings 값 ≤ 이 경계를 시작할 때 검사한다
SEARCH_SCHEMA_MAX_CRITERIA = 64
SEARCH_SCHEMA_MAX_TEXT = 256
SEARCH_SCHEMA_MAX_PAGE_SIZE = 1000

SearchText = Annotated[str, Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT)]
SearchMode = Literal["all", "similar"]
CriterionKind = Literal["equals", "range"]
# ↓ part_search.CRITERION_ERRORS와 같음을 get_args 비교 테스트로 고정한다(tests/unit/test_contracts.py, CR-005 U2 뒤)
CriterionErrorReason = Literal[
    "too_many_criteria",     # 조건 수가 part_search.max_criteria 초과(index=None, 다른 검사 전)
    "unknown_property",      # 그 분류 범위의 검색 칸 정의(A-23)에 없는 속성
    "duplicate_property",    # 같은 속성 조건이 두 번(두 번째 것에)
    "range_not_allowed",     # decimal이 아닌 속성에 kind=range
    "value_too_long",        # settings.normalize.max_value_length 초과(정규화보다 먼저, 자르지 않는다)
    "empty_value",           # 공백뿐이거나 null 표기(settings.normalize.null_tokens). concept 코드 정확 일치가 먼저다
    "not_a_number",          # decimal인데 숫자로 읽을 수 없음(정수부 자릿수 상한 초과 포함, BUG-003)
    "unit_unconvertible",    # units.csv로 기준 단위로 바꿀 수 없는 단위
    "unresolved_concept",    # 개념 코드·표기를 찾을 수 없음
    "min_greater_than_max",  # 정규화 뒤 min > max
]


class EqualsCriterionIn(ContractModel):
    """같음 조건. value는 원문 한 문자열(단위 포함 가능: "30 mm", 개념은 코드나 표기). 정규화는 서버가 추출과 같은 규칙으로."""

    kind: Literal["equals"]
    prop_key: SearchText
    value: SearchText


class RangeCriterionIn(ContractModel):
    """범위 조건(decimal만, 경계 포함, 허용오차 미적용). min·max 중 하나 이상. 각 끝은 원문(단위 포함 가능)."""

    model_config = ConfigDict(json_schema_extra={"minProperties": 3})  # kind·prop_key + min·max 중 하나 이상

    kind: Literal["range"]
    prop_key: SearchText
    min: SearchText | SkipJsonSchema[None] = None
    max: SearchText | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def _one_end(self) -> RangeCriterionIn:
        if self.min is None and self.max is None:
            raise ValueError("min·max 중 하나 이상을 준다")
        return self


PartSearchCriterionIn = Annotated[EqualsCriterionIn | RangeCriterionIn, Field(discriminator="kind")]


class PartSearchIn(ContractModel):
    """A-22 요청. class_code는 리프 또는 상위 클래스(하위 전부)."""

    class_code: SearchText
    criteria: list[PartSearchCriterionIn] = Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_CRITERIA)
    mode: SearchMode = "all"
    page: PageNumber = 1  # 1~PAGE_MAX(B2-FIX-B)
    # 생략하면 part_search.page_size. settings 상한(max_page_size) 초과는 422 INVALID_REQUEST
    # 제약을 Annotated 안에 둔다(유니온 바깥 Field의 ge·le는 JSON Schema에 표준 키워드로 나가지 않는다)
    size: Annotated[int, Field(ge=1, le=SEARCH_SCHEMA_MAX_PAGE_SIZE)] | SkipJsonSchema[None] = None


class SearchOption(ContractModel):
    code: str
    label: str  # 개념의 pref_label(현재 스냅샷)
    expands_to: list[str]  # 이 선택지로 찾는 선택 가능한 개념 코드. 선택 가능한 개념이면 [code], 상위 개념이면 그 아래 전부


class SearchPropertyView(ContractModel):
    """A-23 검색 칸 하나. 화면은 이 값으로만 칸을 그린다."""

    prop_key: str
    label: str
    datatype: Datatype
    canonical_unit: str | None
    kinds: list[CriterionKind]  # decimal은 ["equals", "range"], 그 외 ["equals"]
    key: bool  # 범위 안 어느 리프에서든 핵심 속성
    blocking: bool  # 범위 안 어느 리프에서든 블로킹 속성(그 리프의 품목은 정규형 정확 일치·similar에서도 반드시 일치)
    partial: bool  # 범위의 일부 리프에만 있는 속성
    options: list[SearchOption]  # concept만(상위 개념 그룹 먼저, 이어서 선택 가능한 개념, 각각 코드순). 그 외 []


class PartSearchCriterionView(ContractModel):
    """서버가 해석한 조건. 화면은 display·notes를 그대로 보인다."""

    prop_key: str
    label: str
    datatype: Datatype
    kind: CriterionKind
    values: list[Scalar]  # equals의 정규형 값(개념은 펼친 코드 전부, 코드순). range면 []
    min: float | None  # range의 기준 단위 경계(경계 포함). 없으면 열린 끝
    max: float | None
    unit: str | None  # decimal의 기준 단위
    display: str  # 예: "재질 = SUS304·SUS316", "길이 25~35 mm", "길이 ≥ 25 mm"
    notes: list[str]  # 해석 메모(PS15)
    inferred: bool  # value_patterns의 추정 변환을 거쳤다
    blocking: bool  # SearchPropertyView.blocking과 같다


class PartSearchMatchView(ContractModel):
    prop_key: str
    hit: bool | None  # None: 그 부품에 값이 없다(점수에서는 불일치로 센다)
    display: str | None  # 그 부품의 값 표시. 값이 없으면 None


class PartSearchHit(PartSummary):
    score: float  # 0~1, part_search.round_digits 자리. mode=all이면 1.0
    matched: list[PartSearchMatchView]  # criteria 순서


class PartSearchPage(Page[PartSearchHit]):
    """A-22 응답."""

    class_code: str
    mode: SearchMode
    criteria: list[PartSearchCriterionView]  # 요청 순서
    scanned: int  # 중복을 지운 뒤 읽은 후보 품목 수(진단용. 블로킹 키로 좁혀지면 작다)


class CriterionError(ContractModel):
    """422 INVALID_CRITERIA의 details.errors 원소. ErrorBody.details 안에 오지만 TS 타입을 만들려고 응답 목록에 둔다."""

    index: int | None  # criteria의 위치. 요청 전체 오류(too_many_criteria)면 None
    prop_key: str | None
    reason: CriterionErrorReason
    message: str  # 서버 고정 문장(사유 코드별 틀 + 라벨·원문). 화면은 텍스트 노드로만 그린다


# ---------------------------------------------------------------- 원본 보관·묶음 업로드(CR-006, A-24~A-28)
# 새 모델은 새 경로에서만 쓰여 기본값이 필요 없다. DocumentView·PartDocumentRef의 새 필드는 위에 있다


class SourceLineRange(ContractModel):
    line_start: int = Field(ge=1)  # 1부터, 포함
    line_end: int = Field(ge=1)  # 포함. line_start 이상


class SourceTextView(ContractModel):
    """A-25. 보관된 텍스트 원본(md·txt)을 파서와 같은 디코딩으로 줄 단위로 준다. 렌더링하지 않은 글자 그대로다."""

    doc_id: str
    filename: str
    encoding: TextEncoding  # 디코딩에 쓴 인코딩(파서와 같은 순서로 처음 성공한 것)
    lines: list[str]  # CRLF·CR을 LF로 맞춘 뒤 나눈 줄. lines[0]이 1번 줄
    # split_spans 투영이 split_blocks와 같을 때, 현재 검토 payload의 블록 중 block_id·kind·text가 같은 블록만.
    # payload가 없거나 투영이 다르면 빈 dict
    locations: dict[str, SourceLineRange]


class BatchSkipView(ContractModel):
    path: str  # 정규화한 상대 경로. 정규화할 수 없었으면(unsafe_path) 원래 이름의 범주 C 문자를 '?'로 바꾸고 max_path_chars로 자른 값
    reason: BatchSkipReason


class UploadBatchView(ContractModel):
    """A-26·A-27. 묶음 하나와 그 묶음으로 등록한 문서."""

    batch_id: str
    kind: UploadBatchKind
    filename: str
    supplier: str | None
    status: UploadBatchStatus  # registering은 등록 중이거나 등록 도중 멈춘 묶음(reconcile 검사 10e)
    archive_stored: bool  # 압축 원본을 A-28로 내려받을 수 있다(archive만 true). 파일이 사라졌으면 A-28이 404 SOURCE_MISSING
    documents: list[DocumentView]  # relative_path 순(casefold)
    skipped: list[BatchSkipView]  # 원래 목록 순
    uploaded_at: str


# ---------------------------------------------------------------- 온톨로지 버전 열람(CR-007, A-29~A-32)
# 올림 수준. diff.BumpLevel과 같다(get_args 비교 테스트)
OntologyBump = Literal["none", "patch", "minor", "major"]
OntologyBumpActual = Literal["none", "patch", "minor", "major", "lower"]  # diff.bump_of의 반환값
OntologyChangeLevel = Literal["patch", "minor", "major"]  # 변경 한 건의 수준(none은 없다)
OntologyChangeKind = Literal["added", "removed", "changed"]
# diff.DiffSection + 비교 서비스의 표기 절 "term"(get_args 비교 테스트: diff.DiffSection의 값 + ("term",), CR-007 U1 뒤)
OntologyDiffSection = Literal["class", "property", "concept", "unit", "rule", "relation", "entity", "severity_defaults",
                              "version", "term"]
# compiled.RelationKind와 같다(get_args 비교 테스트). 계산형은 조회할 때 판정하고, 저장형은 개체와 부품 사이에 선을 저장한다
SchemaRelationKind = Literal["computed", "stored"]
# catalog.UnreadableReason과 같다(get_args 비교 테스트, CR-007 U1 뒤)
SnapshotProblem = Literal["parse_failed", "hash_mismatch"]
TermTargetType = Literal["class", "concept", "property"]  # compiled.TermTarget.type과 같다(get_args 비교 테스트)


class OntologyVersionSummary(ContractModel):
    """A-29 목록 한 줄, A-30·A-32의 버전 머리. :OntologyVersion의 메타데이터만이다(스냅샷을 읽지 않는다)."""

    version: str
    hash: str  # "sha256:…" 컴파일 결과의 정규 해시
    current: bool  # 지금 파이프라인이 새 검토 건에 고정하는 버전
    applied_at: str | None  # sync 시각. UTC 초 단위 ISO 8601("2026-11-01T10:00:00+00:00"). 데모는 null
    applied_by: str | None  # sync한 사람(OS 사용자). 데모는 null
    git_commit: str | None  # sync할 때의 원본 커밋. 데모는 null
    git_dirty: bool | None  # --allow-dirty sync면 true(dev 전용). 데모는 null
    compiler_version: str | None  # 스냅샷을 만든 컴파일러 형식. 데모는 현재 COMPILER_VERSION
    previous_version: str | None  # semver로 바로 아래에 기록된 버전. 가장 낮은 버전이면 null


class OntologyVersionPage(Page[OntologyVersionSummary]):
    """A-29. semver 내림차순(동률은 버전 문자열 내림차순)."""


class OntologyCounts(ContractModel):
    classes: int
    leaf_classes: int
    properties: int
    concepts: int
    schemes: int  # diff.codes_of(snapshot).schemes
    units: int
    rules: int
    terms: int  # 정규화한 표기 수(CompiledOntology.terms)


class VersionProposalRef(ContractModel):
    """그 버전(또는 비교 구간)에 연결된 CR-003 제안(운영 DB ontology_proposal, status=applied). V13."""

    proposal_id: str
    review_id: str
    review_no: str | None  # 운영 DB에 문서·검토 건이 없으면 null
    target_class: str | None
    new_codes: list[str]  # "Class:HexNut" 형식(ProposalRecord.new_codes)
    decided_by: str | None
    applied_version: str  # 운영 DB 기록값(mark-synced가 표시할 때의 현재 버전)
    introduced: bool | None  # 이 버전(구간)에서 new_codes가 처음 생겼는가. 스냅샷을 읽을 수 없으면 null


class OntologyVersionView(ContractModel):
    """A-30. 버전 하나의 요약. 스냅샷을 읽을 수 없으면 counts=null이고 snapshot_problem에 이유가 있다(V7)."""

    summary: OntologyVersionSummary
    counts: OntologyCounts | None
    snapshot_problem: SnapshotProblem | None
    current_compiler_version: str  # 이 서버의 COMPILER_VERSION
    proposals: list[VersionProposalRef]  # V13 조건. proposal_id순


class SchemaEffectivePropertyView(ContractModel):
    """클래스의 유효 속성 하나(조상 경로를 따라 병합한 제약, CompiledClass.properties)."""

    prop_key: str
    required: bool
    min: float | None
    max: float | None
    severity: dict[str, Level]  # 이슈 코드 → 등급


class SchemaKeyPropertyView(ContractModel):
    """상속된 핵심 식별 속성(CompiledClass.key_properties, part_label 순서)."""

    prop: str
    blocking: bool
    weight: float
    tolerance: float | None
    tolerance_type: Literal["absolute", "relative"] | None


class SchemaClassView(ContractModel):
    code: str
    label: str  # 라벨 ko, 없으면 코드(CompiledOntology.class_info와 같은 규칙)
    label_en: str | None
    parent: str | None
    depth: int  # 루트 0. 화면은 이 값으로 들여쓴다
    leaf: bool
    family_root: str | None
    definition: str
    properties: list[SchemaEffectivePropertyView]  # 키순
    key_properties: list[SchemaKeyPropertyView]
    distinguishing: list[str]  # 조상 경로의 구분 속성 합
    own_distinguishing: list[str]  # 이 클래스에 적힌 구분 속성
    sibling_markers: list[str]
    rules: list[str]
    terms: list[str]  # 정규화한 표기
    declared_json: str  # 원본에 적힌 제약 그대로(CompiledClass.declared)의 정규 JSON


class SchemaPropertyView(ContractModel):
    key: str
    label: str  # 라벨 ko, 없으면 키
    label_en: str | None
    datatype: Datatype
    canonical_unit: str | None
    assume_unit: bool
    scheme: str | None
    pattern: str | None
    value_patterns_json: str  # 값 형식 변환(CompiledProperty.value_patterns)의 정규 JSON
    terms: list[str]


class SchemaConceptView(ContractModel):
    code: str
    scheme: str
    pref_label: str
    broader: str | None
    selectable: bool
    is_none: bool
    terms: list[str]


class SchemaRuleView(ContractModel):
    rule_id: str
    type: str
    applies_to: str
    severity: Level
    message: str
    spec_json: str  # 유형별 필드(CompiledRule.spec)의 정규 JSON


class SchemaUnitView(ContractModel):
    key: str  # normalize_term(unit). 비교의 code와 같다
    unit: str  # 원래 표기
    dimension: str
    canonical_unit: str
    factor: float


class SchemaTermTargetView(ContractModel):
    type: TermTargetType
    code: str


class SchemaTermView(ContractModel):
    norm: str  # normalize_term(표기). 비교 표기 절의 code와 같다
    text: str  # 대표 원문 표기
    targets: list[SchemaTermTargetView]


class SchemaRelationPairView(ContractModel):
    """관계 한 쌍. 저장형의 from_class는 개체(SchemaEntityView.code), 그 밖은 클래스 코드다. to_class의 하위 클래스가 물려받는다."""
    from_class: str
    to_class: str
    match: list[str]  # 성립 조건(계산형). 저장형은 빈 목록
    prefer: list[str]


class SchemaRelationAttributeView(ContractModel):
    """저장형 관계가 가진 속성(예: SUPPLIES의 unitPrice·currency). 자료형·체계는 properties[prop]를 본다."""
    prop: str
    required: bool
    min: float | None
    min_exclusive: float | None  # 이 값보다 커야 한다(양수 = 0)
    max: float | None


class SchemaRelationView(ContractModel):
    code: str
    label: str  # 라벨 ko, 없으면 코드
    label_en: str | None
    definition: str
    kind: SchemaRelationKind
    symmetric: bool
    terms: list[str]  # 정규화한 표기
    pairs: list[SchemaRelationPairView]
    attributes: list[SchemaRelationAttributeView]  # 속성 키순. 계산형은 빈 목록


class SchemaEntityView(ContractModel):
    """부품이 아닌 개체의 종류(협력사). 클래스가 아니라 클래스 목록에 없다."""
    code: str
    label: str
    label_en: str | None
    definition: str


class OntologySchemaView(ContractModel):
    """A-31. 버전 하나의 스키마 전체(읽기 전용). 순서는 서버가 정한다(V14)."""

    version: str
    hash: str
    severity_defaults: dict[str, Level]
    classes: list[SchemaClassView]  # 루트부터 깊이 우선, 형제는 코드순
    properties: list[SchemaPropertyView]  # 키순
    concepts: list[SchemaConceptView]  # (scheme, code)순
    rules: list[SchemaRuleView]  # id순
    units: list[SchemaUnitView]  # 키순
    terms: list[SchemaTermView]  # norm순
    # 저장형 관계(협력사 단가)에서 더한 필드. 기본값이 있어 옛 응답·예시와 호환이라 contract_version은 그대로다
    relations: list[SchemaRelationView] = []  # 코드순. 계산형·저장형 모두
    entities: list[SchemaEntityView] = []  # 코드순


class OntologyChangeView(ContractModel):
    """비교 결과 한 건. diff.diff_compiled + compare.term_changes + diff.expand_nested(V8·V9·V23)."""

    section: OntologyDiffSection
    code: str | None  # 클래스·속성·개념 코드, 단위 키, 규칙 id, 표기 norm. severity_defaults는 null
    # 바뀐 필드 경로("label", "properties.length.max", "leaf_to_branch", "blocking_set"). 최상위 추가·삭제는 null
    field: str | None
    kind: OntologyChangeKind
    level: OntologyChangeLevel
    target: str  # diff.Change.target 원문. CLI 출력과 같은 꼴
    before_json: str | None  # 정규 JSON. None은 '그쪽에 없음', "null"은 JSON null(V10)
    after_json: str | None


class OntologyDiffSectionCount(ContractModel):
    """절별 개수. 상한 전 전체에서 엔티티(코드) 단위로 센다(V11)."""

    section: OntologyDiffSection
    added: int
    removed: int
    changed: int


class OntologyDiffView(ContractModel):
    """A-32. base → target 비교. 방향은 자유이고 같은 버전이면 변경이 없다(V12)."""

    base: OntologyVersionSummary
    target: OntologyVersionSummary
    content_equal: bool  # 두 해시가 같다
    required_bump: OntologyBump  # Diff.level(sync 기준, 표기 절 제외)
    actual_bump: OntologyBumpActual  # diff.bump_of(base, target)
    bump_sufficient: bool  # diff.bump_sufficient(required, actual, same_hash=content_equal)
    compiler_mismatch: bool  # 두 스냅샷의 compiler_version이 다르다
    total_changes: int  # 펼친 뒤 전체 변경 수(표기 절 포함)
    truncated: bool  # total_changes > settings.ontology_versions.max_diff_changes
    sections: list[OntologyDiffSectionCount]  # 변경이 있는 절만, OntologyDiffSection 순서
    changes: list[OntologyChangeView]  # diff_compiled 순서 뒤 표기 절, 상한까지
    proposals: list[VersionProposalRef]  # V13 조건(구간 (아래, 위]). proposal_id순


# ---------------------------------------------------------------- CR-010 판단 요청·결과(A-35)


class ProposalDecisionIn(ContractModel):
    """A-35 요청. decline이면 comment가 공백이 아니어야 한다(422). expected_digest는 A-34가 준 content_digest 그대로다."""

    reviewer: Reviewer
    decision: ProposalDecision
    expected_status: DecidableStatus
    expected_digest: ContentDigest
    comment: Comment = ""

    @model_validator(mode="after")
    def _decline_needs_comment(self) -> ProposalDecisionIn:
        if self.decision == "decline" and not self.comment.strip():
            raise ValueError("반려(decline)에는 메모가 필요합니다")
        return self


class ProposalDecisionState(ContractModel):
    """판단 가능 여부(J7·J8). 화면은 이 값만 보고 단추를 그린다."""

    enabled: bool  # settings.proposal_review.web_decisions
    demo: bool  # 데모 백엔드(판단이 서버 종료와 함께 사라진다, X8)
    allowed: list[ProposalDecision]  # 순서 accept, decline
    blockers: list[ProposalDecisionBlocker]  # allowed에서 빠진 이유(Literal 순서)
    history: list[ProposalDecisionView]  # seq 내림차순, proposal_review.max_decisions_shown까지


class ProposalDecisionResult(ContractModel):
    """A-35 응답(X2). 그래프는 싣지 않는다. 화면은 A-34를 다시 읽는다."""

    proposal: OntologyProposalView
    decision: ProposalDecisionView  # 새로 쓴 행. replayed면 같은 내용의 기존 행
    replayed: bool
    content_digest: str


# ---------------------------------------------------------------- CR-010 그래프(A-34)

GraphNodeKind = Literal["class", "property", "scheme", "concept", "term", "more"]
GraphStatus = Literal["new", "changed", "existing"]
GraphLane = Literal["class", "property", "concept", "term"]
GraphEdgeKind = Literal[
    "subclass_of",       # 자식 → 부모
    "declares",          # 클래스 → 속성(그 클래스 원본에 제약이 있다)
    "key_property",      # 계열 루트 → 핵심 속성
    "distinguished_by",  # 클래스 → 구분 속성(own_distinguishing)
    "uses_scheme",       # 개념형 속성 → 체계
    "in_scheme",         # 개념 → 체계
    "broader",           # 개념 → 상위 개념
    "labels",            # 표기 → 대상
    "collides_with",     # 표기 → 같은 정규화 표기를 이미 가진 다른 대상
]
GraphNodeFlag = Literal[
    "target", "family_root", "leaf", "ancestor", "sibling", "key", "blocking", "distinguishing",
    "sibling_marker", "required", "reused", "already_present", "selectable", "none_concept", "collision",
]
GraphFindingSource = Literal["check_basis", "check_base"]  # G8: 현재 기준 검사 / 저장된 생성 때 검사 중 남은 것
GraphFindingSeverity = Literal["error", "warning"]


class GraphFinding(ContractModel):
    source: GraphFindingSource
    severity: GraphFindingSeverity
    code: str  # 제안 검사 코드("not_additive", "compile", "lint:W4" …)
    target: str | None  # 노드 id 꼴(이스케이프됨)
    message: str  # 이스케이프된 문장


class GraphEffectiveProperty(ContractModel):
    prop: str
    label: str
    required: bool
    min: float | None
    max: float | None
    declared_at: str  # 이 제약을 적은 가장 가까운 클래스(자신 포함)
    key: bool
    blocking: bool
    distinguishing: bool
    status: GraphStatus


class GraphNodeView(ContractModel):
    id: str  # "Class:HexNut" 꼴(G6). more 노드는 "More:<부모 id>:<종류>"
    kind: GraphNodeKind
    code: str
    label: str  # 라벨 ko → en → 코드. 새 요소는 LLM 문자열(텍스트로만)
    status: GraphStatus
    lane: GraphLane
    layer: int | None  # class 차선만
    slot: float | None  # class 차선만. 정수 또는 이진 분수(.5·.25·.75 …: 부모는 첫·끝 자식 slot의 가운데)
    order: int  # 차선 안 순서(class 차선은 깊이 우선 전위 순서)
    flags: list[GraphNodeFlag]  # Literal 순서
    definition: str | None
    datatype: Datatype | None
    canonical_unit: str | None
    scheme: str | None
    quote: ProposalQuote | None  # 새 요소의 근거 인용
    hidden_count: int | None  # kind == "more"
    effective: list[GraphEffectiveProperty] | None  # 새 클래스·목표 클래스만(G12)
    effective_partial: bool  # 덮어 그리기 모드(G10)
    findings: list[GraphFinding]


class GraphEdgeView(ContractModel):
    id: str  # "{kind}:{source}->{target}"
    kind: GraphEdgeKind
    source: str
    target: str
    status: GraphStatus
    required: bool | None  # declares
    blocking: bool | None  # key_property


class ProposalGraphBasis(ContractModel):
    base_version: str
    basis_version: str  # 그래프를 계산한 Neo4j 현재 버전
    stale: bool  # basis_version != base_version
    virtual_compiled: bool
    check_ok: bool  # 현재 기준 check_proposal 오류 0(J7)
    required_bump: OntologyBump | None


class ProposalGraphView(ContractModel):
    """A-34. 화면은 이 값만 그린다(노드·간선·상태·배치 칸·판단 가능 여부)."""

    proposal: OntologyProposalView
    review_no: str | None
    content_digest: str  # A-35 expected_digest로 그대로 돌려준다(G13)
    basis: ProposalGraphBasis
    nodes: list[GraphNodeView]  # 차선 순서(class, property, concept, term), 차선 안 order
    edges: list[GraphEdgeView]  # id순
    truncated: bool  # 등급 A만으로도 상한을 넘었다(G5)
    findings: list[GraphFinding]  # 노드에 붙지 않은 검사 결과
    changes: list[OntologyChangeView]  # CR-007 모델 그대로(G9)
    total_changes: int
    changes_truncated: bool
    decision: ProposalDecisionState


# ---------------------------------------------------------------- CR-010 목록(A-33)


class ProposalSummaryCounts(ContractModel):
    classes: int
    properties: int
    concepts: int
    terms: int
    check_errors: int
    check_warnings: int


class OntologyProposalSummary(ContractModel):
    """A-33 목록 한 줄. target_label은 제안 본문의 라벨(LLM 문자열, 텍스트로만)."""

    proposal_id: str
    review_id: str
    review_no: str | None
    status: ProposalStatus
    base_version: str
    target_class: str | None
    target_label: str | None
    requested_by: str
    requested_at: str
    updated_at: str
    counts: ProposalSummaryCounts
    last_decision: ProposalDecisionView | None


class OntologyProposalPage(Page[OntologyProposalSummary]):
    pass


# ---------------------------------------------------------------- KAN-128 대시보드 상태 비율(A-39)


class DocStatusCount(ContractModel):
    status: DocStatus
    count: int = Field(ge=0)


class DocStatusCounts(ContractModel):
    """검토 건 기준(A-11과 같은 행). items는 DocStatus 순서이고 0건인 상태도 있다. total = items의 합."""

    total: int = Field(ge=0)
    items: list[DocStatusCount]


class ProposalStatusCount(ContractModel):
    status: ProposalStatus
    count: int = Field(ge=0)


class ProposalStatusCounts(ContractModel):
    """A-33과 같은 행(자동 시도 실패는 빠진다, KAN-88). items는 ProposalStatus 순서이고 0건인 상태도 있다. total = items의 합."""

    total: int = Field(ge=0)
    items: list[ProposalStatusCount]


class StatusCountsView(ContractModel):
    """A-39. 대시보드의 문서·온톨로지 제안 상태별 건수. 화면은 이 값을 그대로 그린다(상태별 목록 total과 같은 셈)."""

    documents: DocStatusCounts
    proposals: ProposalStatusCounts
    counted_at: str  # 센 시각(ISO 8601, 서버 시계)


# ---------------------------------------------------------------- KAN-128 대시보드 2차(A-40·A-41)


class RejectReasonCount(ContractModel):
    reason: RejectReason
    count: int = Field(ge=0)


class RejectReasonStatsView(ContractModel):
    """A-40. 지금 rejected인 검토 건의 마지막 반려를 사유별로 센다. items는 RejectReason 순서이고 0건도 있다.
    total = items의 합 + unknown. recent는 반려 결정 시각이 최근 recent_days일 안인 건만이다."""

    period: Literal["all", "recent"]
    recent_days: int = Field(gt=0)  # settings.dashboard.reject_recent_days(화면 문구용)
    total: int = Field(ge=0)
    items: list[RejectReasonCount]
    unknown: int = Field(ge=0)  # 사유를 읽을 수 없는 옛 행. 추측해 넣지 않는다
    counted_at: str


class AgentCurrentStats(ContractModel):
    """A-41 전체 누적. `registry agent report`와 같은 셈(agent_report.compare, 첫 라운드 payload를 지금 규칙으로 다시 판정)."""

    judged_total: int = Field(ge=0)
    judged_new: int = Field(ge=0)
    judged_link: int = Field(ge=0)
    judged_human: int = Field(ge=0)
    auto_approval_rate: float | None = Field(ge=0, le=1)  # (신규+연결) / 판정. 판정이 없으면 null
    match: int = Field(ge=0)
    serious_mismatch: int = Field(ge=0)
    note: int = Field(ge=0)
    auto_registered: int = Field(ge=0)
    approved_pending: int = Field(ge=0)  # 에이전트 승인 판정인데 아직 결정 전
    match_rate: float | None = Field(ge=0, le=1)  # 일치 / (일치 + 심각한 불일치). 비교 대상이 없으면 null
    human_ok: int = Field(ge=0)
    missed: int = Field(ge=0)
    human_pending: int = Field(ge=0)  # 사람 검토 판정인데 아직 결정 전


class AgentTrendPoint(ContractModel):
    period_start: str  # 주(월요일)·달 첫날의 날짜(YYYY-MM-DD, settings.dashboard.utc_offset_minutes 기준)
    judged: int = Field(ge=0)
    agent_approved: int = Field(ge=0)
    auto_approval_rate: float | None = Field(ge=0, le=1)  # 판정이 0건인 기간은 null(화면은 선을 끊는다)


class AgentStatsView(ContractModel):
    """A-41. 현재 성능(전체 누적)과 시기별 자동 승인 비율. 기간은 첫 라운드 판정 시각(review_payload.created_at)으로 나눈다.
    판정은 저장하지 않고 지금 규칙(rule_version)으로 다시 계산하므로 규칙이 바뀌면 지난 기간 값도 바뀐다."""

    rule_version: str
    current: AgentCurrentStats
    weekly: list[AgentTrendPoint]  # 오래된 주부터
    monthly: list[AgentTrendPoint]  # 오래된 달부터
    counted_at: str


class ErrorBody(ContractModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ApiError(ContractModel):
    error: ErrorBody


class Health(ContractModel):
    status: Literal["ok"] = "ok"
    contract_version: Literal["5"] = CONTRACT_VERSION


# ---------------------------------------------------------------- 로그인(KAN-124, docs/changes/KAN-124-auth.md)
# 계약 버전 "5"를 유지한다: 새 모델만 더하는 하위 호환 추가다(챗봇 KAN-110과 같은 방식).
# 계정 이름은 검토자 이름(Reviewer)과 같은 타입이다: 로그인 이름이 곧 승인·반려 기록의 검토자 이름이 된다.
# 오류: 401 LOGIN_FAILED(이름·비밀번호가 틀렸거나 계정이 꺼짐. 어느 쪽인지 알리지 않는다), 429 LOGIN_THROTTLED(Retry-After),
# 401 UNAUTHENTICATED(/api/v1·me에 로그인 없이), 403 FORBIDDEN_ROLE(관리자 전용 경로)

AUTH_PASSWORD_MAX = 256
AuthRole = Literal["admin", "reviewer"]


class LoginIn(ContractModel):
    """POST /api/auth/login 본문."""

    username: Reviewer
    password: Annotated[str, Field(min_length=1, max_length=AUTH_PASSWORD_MAX)]


class MeView(ContractModel):
    """로그인 사용자(POST /api/auth/login, GET /api/auth/me 응답). 비밀번호 해시·세션 토큰은 싣지 않는다."""

    username: str
    role: AuthRole


# ---------------------------------------------------------------- 챗봇(KAN-110, D33)
# 계약 버전 "5"를 유지한다: 새 모델만 더하는 하위 호환 추가이고 기존 모델·예시는 바뀌지 않는다(CR-013과 같은 방식).
# 설정(chat_settings.yaml)의 상한은 이 상수 이하여야 한다(chat/settings.py가 교차 검증한다).

CHAT_QUESTION_MAX = 300
CHAT_HISTORY_TURNS_MAX = 3
CHAT_SKILLS_MAX = 5  # 한 질문에 부르는 스킬 수의 계약상 최댓값. 실제 값은 chat_settings.yaml
CHAT_REFERENCES_MAX = 50
# 스킬 id·참조값 한 개의 길이 상한. 서버가 발행한 값(스킬 id, ULID, 품번, 버전)만 오므로 넉넉하게 잡았다.
# 요청 본문 상한(settings.yaml api.body_limit)을 계산하려면 모든 문자열에 상한이 있어야 한다(PRD-chatbot 3절)
CHAT_ID_MAX = 64

ChatSourceKind = Literal[
    "registry_state",    # 검토·문서·작업 진행 상태
    "part_master",       # 등록 부품
    "ontology",          # 클래스·속성·개념·버전·제안
    "human_guide",       # 사람이 검토한 사용 안내
    "system_policy",     # 코드가 정한 문장(범위 밖·모호·오류·0건)
    "external_service",  # 나중의 협력사 가격 등. 이번에는 쓰지 않는다
]
ChatEnvironment = Literal["development", "evaluation", "production"]
ChatVerification = Literal["server_authoritative", "human_reviewed"]
ChatOutcome = Literal["found", "empty", "unsupported", "ambiguous", "error"]
ChatScreen = Literal[
    "upload",  # 메인(처음) 화면. 웹 경로 /upload가 처리 현황으로 보낸다
    "review_queue", "review", "documents", "document_split",
    "parts", "part", "ontology_versions", "ontology_version",
    "ontology_proposals", "ontology_proposal",
]
ChatReferenceKind = Literal["part", "review", "document", "proposal", "ontology_version"]
# NON_PRODUCTION_DATA는 예약(미사용)이다: 11/10 사용자 요구로 개발·평가 환경 경고를 더 이상 만들지 않는다(웹 생성 타입 호환으로 값만 남긴다)
ChatWarningCode = Literal["NON_PRODUCTION_DATA", "TRUNCATED_RESULT", "PARTIAL_FAILURE", "STALE_GUIDE"]
ChatScalar = str | int | float | bool | None
ChatId = Annotated[str, Field(min_length=1, max_length=CHAT_ID_MAX)]


class ChatSource(ContractModel):
    source_id: str  # 서버 코드가 만든다: f"{kind}:{reference}". LLM 문자열을 쓰지 않는다
    kind: ChatSourceKind
    environment: ChatEnvironment
    verification: ChatVerification
    label: str  # 화면 배지 문구. 예 "검토 대기(운영 DB)"
    observed_at: str | None  # ISO 8601. 정적 안내·정책이면 null
    reference: str | None  # 조회 종류·안내 항목 id 등 서버가 만든 식별자


class ChatCell(ContractModel):
    value: ChatScalar
    source_ids: list[str] = Field(min_length=1)


class ChatFact(ContractModel):
    label: str
    value: ChatCell


class ChatTable(ContractModel):
    title: str
    columns: list[str]
    rows: list[dict[str, ChatCell]]
    truncated: bool


class ChatReference(ContractModel):
    kind: ChatReferenceKind
    value: ChatId  # ULID(review_id·doc_id)·part_no·proposal_id·ontology version. 표시 번호 금지(원칙 13)


# 이동 대상에 싣는 화면 조건(주소 검색 매개변수). 키·값은 서버가 화면별 허용 목록(chat/skills/links.py)에서만 만든다.
# JSON Schema 패턴은 `\s`·유니코드 속성·전후방 탐색을 쓰지 않는다(Rust regex와 ECMAScript가 같게 읽는 문법만)
CHAT_QUERY_KEYS_MAX = 4
CHAT_QUERY_KEY_PATTERN = r"^[a-z_]{1,16}$"
CHAT_QUERY_VALUE_MAX = 64
CHAT_QUERY_VALUE_PATTERN = r"^[A-Za-z0-9_.-]*$"
ChatQueryKey = Annotated[str, Field(pattern=CHAT_QUERY_KEY_PATTERN)]
ChatQueryValue = Annotated[str, Field(max_length=CHAT_QUERY_VALUE_MAX, pattern=CHAT_QUERY_VALUE_PATTERN)]


class ChatLinkTarget(ContractModel):
    screen: ChatScreen
    id: str | None = None  # 목록 화면이면 null
    # 목록 화면에 걸 조건. 없으면 null. 화면이 읽는 값만 싣고 웹이 다시 검증한다(서버 URL 문자열은 쓰지 않는다)
    query: dict[ChatQueryKey, ChatQueryValue] | None = Field(default=None, max_length=CHAT_QUERY_KEYS_MAX)


class ChatLink(ContractModel):
    label: str
    target: ChatLinkTarget


class ChatWarning(ContractModel):
    code: ChatWarningCode
    message: str


class ChatTurnIn(ContractModel):
    question: str = Field(min_length=1, max_length=CHAT_QUESTION_MAX)
    skill_ids: list[ChatId] = Field(default_factory=list, max_length=CHAT_SKILLS_MAX)
    references: list[ChatReference] = Field(default_factory=list, max_length=CHAT_REFERENCES_MAX)


# 화면 컨텍스트(KAN-130, 하위 호환 추가. 계약 버전 "5" 유지). 웹이 현재 경로에서 뽑아 질문과 함께 보내는 '지금 보고 있는 것'이다.
# 서버는 id를 믿지 않고 읽기 통로로 존재를 확인하며, 사용자 입력과 같은 신뢰 수준의 데이터로만 다룬다(프롬프트에는 JSON 블록으로만).
# screen은 닫힌 목록이고 id는 화면 종류별 형식(ULID·표시 번호·품번·버전)과 길이를 검사한다.
# JSON Schema 패턴은 `\s`·유니코드 속성·전후방 탐색을 쓰지 않는다(ChatQueryValue와 같은 이유)
CHAT_CONTEXT_ID_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"
ChatContextScreen = Literal["review", "document", "document_split", "part", "ontology_version", "ontology_proposal"]
CHAT_CONTEXT_ULID_PATTERN = r"^[0-9A-HJKMNP-TV-Z]{26}$"  # python-ulid가 만드는 Crockford base32 26자
CHAT_CONTEXT_FORMATS: dict[str, str] = {
    "review": r"^(?:[0-9A-HJKMNP-TV-Z]{26}|rv-[0-9]{1,9})$",  # review_id(ULID) 또는 표시 번호
    "document": r"^(?:[0-9A-HJKMNP-TV-Z]{26}|doc-[0-9]{1,9})$",  # doc_id(ULID) 또는 표시 번호
    "document_split": r"^(?:[0-9A-HJKMNP-TV-Z]{26}|doc-[0-9]{1,9})$",
    "ontology_proposal": CHAT_CONTEXT_ULID_PATTERN,  # proposal_id
    "ontology_version": r"^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$",  # 온톨로지 버전(SEMVER)
    "part": CHAT_CONTEXT_ID_PATTERN,  # 품번은 원래 표기라 문자 종류만 거른다
}


class ChatContextIn(ContractModel):
    screen: ChatContextScreen
    id: str = Field(min_length=1, max_length=CHAT_ID_MAX, pattern=CHAT_CONTEXT_ID_PATTERN)

    @model_validator(mode="after")
    def _id_matches_screen(self) -> ChatContextIn:
        """화면 종류마다 id 형식이 다르다(검토 건은 ULID·rv-번호, 버전은 SEMVER …). 어긋나면 요청이 거절된다."""
        if re.fullmatch(CHAT_CONTEXT_FORMATS[self.screen], self.id) is None:
            raise ValueError("id가 화면 종류의 형식과 맞지 않습니다")
        return self


class ChatAskIn(ContractModel):
    question: str = Field(min_length=1, max_length=CHAT_QUESTION_MAX)
    history: list[ChatTurnIn] = Field(default_factory=list, max_length=CHAT_HISTORY_TURNS_MAX)
    context: ChatContextIn | None = None  # 지금 보고 있는 화면(선택). 없으면 null. 옛 요청이 그대로 통과한다


class ChatAskOut(ContractModel):
    answer: str
    answer_source_ids: list[str] = Field(min_length=1)
    outcome: ChatOutcome
    skill_ids: list[str]
    facts: list[ChatFact]
    tables: list[ChatTable]
    references: list[ChatReference]
    links: list[ChatLink]  # 이동 버튼 후보
    navigate: ChatLinkTarget | None  # 있으면 웹이 바로 이동. links 안의 target 하나여야 한다
    sources: list[ChatSource] = Field(min_length=1)
    warnings: list[ChatWarning]
    environment: ChatEnvironment

    @model_validator(mode="after")
    def _consistent(self) -> ChatAskOut:
        """(1) 모든 source_ids(답·사실·표 셀)가 sources에 있다 (2) 표 각 행의 키 집합 == columns
        (3) navigate가 있으면 links의 target 중 하나와 같다."""
        known = {s.source_id for s in self.sources}
        used: set[str] = set(self.answer_source_ids)
        used.update(i for f in self.facts for i in f.value.source_ids)
        for table in self.tables:
            columns = set(table.columns)
            for row in table.rows:
                if set(row) != columns:
                    raise ValueError(f"표 '{table.title}'의 행 키가 columns와 다릅니다")
                used.update(i for cell in row.values() for i in cell.source_ids)
        missing = sorted(used - known)
        if missing:
            raise ValueError(f"sources에 없는 source_id가 있습니다: {', '.join(missing)}")
        # query까지 포함해 같은 target이어야 한다(모델 비교는 dict 값까지 본다)
        if self.navigate is not None and self.navigate not in [link.target for link in self.links]:
            raise ValueError("navigate가 links의 target 중 하나가 아닙니다")
        return self


# 요청(validation 스키마)과 응답(serialization 스키마). export와 테스트가 이 목록을 쓴다
REQUEST_MODELS: tuple[type[ContractModel], ...] = (
    ReviewDecisionIn, DraftEditsIn, ApplyIn, ApproveIn, RejectIn, SetClassIn, ProposalRequestIn,
    RecheckIn, ReviewQueueQuery,  # CR-004
    PartSearchIn,  # CR-005
    ProposalDecisionIn,  # CR-010
    SplitDecisionIn,  # CR-012
    ChatAskIn,  # KAN-110
    LoginIn,  # KAN-124
)
RESPONSE_MODELS: tuple[type[ContractModel], ...] = (
    ReviewPayload, DraftView, DocumentView, DocumentPage, ActionView, PartSummary, PartPage, PartView,
    PartExport, SupplierView, ClassNode, ApiError, Health, OntologyProposalView,
    MeView,  # KAN-124
    ReviewQueuePage, ReviewHistoryView,  # CR-004
    SearchPropertyView, PartSearchPage, CriterionError,  # CR-005
    SourceTextView, UploadBatchView,  # CR-006
    OntologyVersionPage, OntologyVersionView, OntologySchemaView, OntologyDiffView,  # CR-007
    ProposalGraphView, ProposalDecisionResult, OntologyProposalPage,  # CR-010
    SplitProposalView,  # CR-012
    ChatAskOut,  # KAN-110
    StatusCountsView, RejectReasonStatsView, AgentStatsView,  # KAN-128
)
