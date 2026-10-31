"""검토 interrupt 계약(PRD 9절)과 웹 API 모델(PRD 9.2절). 계약의 원본이다.

- contracts/registry_api.schema.json과 contracts/examples/*.json은 `registry contracts export`가 이 파일에서 만든다.
- 웹의 web/src/contract.gen.ts는 그 JSON Schema에서 생성한다. 생성물은 직접 고치지 않는다.
- 생략 가능한 필드는 기본값을 주고, 값으로 null을 받는 필드만 `X | None`으로 둔다(9.1절).
  생략은 되지만 null이 뜻이 없는 필드는 `X | SkipJsonSchema[None] = None`으로 스키마에서 null을 뺀다.
- 응답 모델은 serialization 스키마(기본값 있는 필드도 필수), 요청 모델은 validation 스키마로 내보낸다.
- 필드를 바꾸면 CONTRACT_VERSION을 올린다. 올리지 않은 변경은 하위 호환이어야 한다(이전 examples가 통과해야 한다).
"""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

CONTRACT_VERSION = "2"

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
ActionKind = Literal["apply", "approve", "reject", "class"]
ActionStatus = Literal["queued", "running", "done", "failed"]
SupplierPartSource = Literal["input", "document", "seed"]
PartOrigin = Literal["review", "seed", "import"]  # :Part.record_origin. origin.ORIGINS와 같다(테스트로 고정, CR-002 D10)
Scalar = str | float | None

PIPELINE_STAGES: tuple[PipelineStage, ...] = (
    "upload", "parse", "map_class", "extract", "validate", "dedupe", "review", "register",
)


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
    via: Literal["supplier_part_no", "key_props"]
    supplier_part_source: Literal["input", "document"] | None
    key_values: dict[str, KeyValuePair]
    matched: dict[str, bool | None]
    conflicts: dict[str, KeyValuePair]


class ReviewPayload(ContractModel):
    """review 노드가 interrupt(payload)로 내보내는 값."""

    contract_version: Literal["2"] = CONTRACT_VERSION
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


class ReviewDecisionIn(ContractModel):
    """Command(resume=...)로 받는 값. state.ReviewDecision과 필드가 같다(auto_hold는 계약에 없다)."""

    action: ReviewAction
    reviewer: str
    class_code: str | SkipJsonSchema[None] = None
    edits: dict[str, Scalar] = Field(default_factory=dict)
    reject_reason: RejectReason | SkipJsonSchema[None] = None
    link_to: str | None = None
    accept_conflicts: bool = False
    confirm_doc_supplier_part_no: bool = False
    review_round: int | SkipJsonSchema[None] = None
    comment: str = ""

    @model_validator(mode="after")
    def _required_by_action(self) -> ReviewDecisionIn:
        if self.action == "set_class" and not self.class_code:
            raise ValueError("set_class에는 class_code가 필요하다")
        if self.action == "reject" and self.reject_reason is None:
            raise ValueError("reject에는 reject_reason이 필요하다")
        if self.action == "edit" and not self.edits:
            raise ValueError("edit에는 edits가 필요하다")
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


class DocumentRef(ContractModel):
    doc_id: str
    doc_no: str
    filename: str
    uploaded_at: str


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
    uploaded_at: str
    updated_at: str


class DraftView(ReviewPayload):
    """A-04. 현재 라운드의 검토 payload + 문서 정보 + 저장된(반영 전) 수정."""

    document: DocumentView
    pending_edits: dict[str, Scalar]
    pending_edits_stale: bool


class DraftEditsIn(ContractModel):
    """A-05. 속성 키 단위로 덮어쓴다. 값 ""는 저장 취소, null은 '값 없음으로 확정'."""

    edits: dict[str, Scalar]
    reviewer: str
    review_round: int


class ApplyIn(ContractModel):
    reviewer: str
    review_round: int


class ApproveIn(ContractModel):
    reviewer: str
    review_round: int
    link_to: str | None = None
    accept_conflicts: bool = False
    confirm_doc_supplier_part_no: bool = False
    comment: str = ""


class RejectIn(ContractModel):
    reviewer: str
    review_round: int
    reject_reason: RejectReason
    comment: str = ""


class SetClassIn(ContractModel):
    reviewer: str
    review_round: int
    class_code: str
    comment: str = ""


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


class PartSummary(ContractModel):
    part_no: str
    label: str
    class_code: str
    class_label: str
    path_labels: list[str]
    created_at: str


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


class Page(ContractModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    size: int


class DocumentPage(Page[DocumentView]):
    pass


class PartPage(Page[PartSummary]):
    pass


class ErrorBody(ContractModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ApiError(ContractModel):
    error: ErrorBody


class Health(ContractModel):
    status: Literal["ok"] = "ok"
    contract_version: Literal["2"] = CONTRACT_VERSION


# 요청(validation 스키마)과 응답(serialization 스키마). export와 테스트가 이 목록을 쓴다
REQUEST_MODELS: tuple[type[ContractModel], ...] = (
    ReviewDecisionIn, DraftEditsIn, ApplyIn, ApproveIn, RejectIn, SetClassIn,
)
RESPONSE_MODELS: tuple[type[ContractModel], ...] = (
    ReviewPayload, DraftView, DocumentView, DocumentPage, ActionView, PartSummary, PartPage, PartView,
    PartExport, SupplierView, ClassNode, ApiError, Health,
)
