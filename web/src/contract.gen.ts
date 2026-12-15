/* 생성물: pnpm gen:types (원본 src/registry/contracts.py → contracts/registry_api.schema.json). 직접 고치지 않는다. */

export interface RegistryApi {
  ReviewDecisionIn?: ReviewDecisionIn;
  DraftEditsIn?: DraftEditsIn;
  ApplyIn?: ApplyIn;
  ApproveIn?: ApproveIn;
  RejectIn?: RejectIn;
  SetClassIn?: SetClassIn;
  ProposalRequestIn?: ProposalRequestIn;
  RecheckIn?: RecheckIn;
  ReviewQueueQuery?: ReviewQueueQuery;
  PartSearchIn?: PartSearchIn;
  ProposalDecisionIn?: ProposalDecisionIn;
  SplitDecisionIn?: SplitDecisionIn;
  ChatAskIn?: ChatAskIn;
  LoginIn?: LoginIn;
  ReviewPayload?: ReviewPayload;
  DraftView?: DraftView;
  DocumentView?: DocumentView;
  DocumentPage?: DocumentPage;
  ActionView?: ActionView;
  PartSummary?: PartSummary;
  PartPage?: PartPage;
  PartView?: PartView;
  PartExport?: PartExport;
  SupplierView?: SupplierView;
  ClassNode?: ClassNode;
  ApiError?: ApiError;
  Health?: Health;
  OntologyProposalView?: OntologyProposalView;
  MeView?: MeView;
  ReviewQueuePage?: ReviewQueuePage;
  ReviewHistoryView?: ReviewHistoryView;
  SearchPropertyView?: SearchPropertyView;
  PartSearchPage?: PartSearchPage;
  CriterionError?: CriterionError;
  SourceTextView?: SourceTextView;
  UploadBatchView?: UploadBatchView;
  OntologyVersionPage?: OntologyVersionPage;
  OntologyVersionView?: OntologyVersionView;
  OntologySchemaView?: OntologySchemaView;
  OntologyDiffView?: OntologyDiffView;
  ProposalGraphView?: ProposalGraphView;
  ProposalDecisionResult?: ProposalDecisionResult;
  OntologyProposalPage?: OntologyProposalPage;
  SplitProposalView?: SplitProposalView;
  ChatAskOut?: ChatAskOut;
  StatusCountsView?: StatusCountsView;
  RejectReasonStatsView?: RejectReasonStatsView;
  AgentStatsView?: AgentStatsView;
}
/**
 * Command(resume=...)로 받는 값. state.ReviewDecision과 필드가 같다(auto_hold는 계약에 없다).
 * 입력 상한(Reviewer·Comment)은 두지 않는다: 체크포인트에 든 옛 재개 값이 재실행 때 새 규칙에 걸리지 않게(CR-004 D19).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewDecisionIn".
 */
export interface ReviewDecisionIn {
  action: "approve" | "edit" | "set_class" | "reject" | "recheck";
  reviewer: string;
  class_code?: string;
  edits?: {
    [k: string]: string | number | null;
  };
  reject_reason?: "KEY_PROPERTY_GAP" | "LOW_QUALITY" | "NOT_PART" | "DUPLICATE_DOC" | "OTHER";
  link_to?: string | null;
  accept_conflicts?: boolean;
  confirm_doc_supplier_part_no?: boolean;
  confirm_doc_supplier?: boolean;
  accept_price_change?: boolean;
  quote_edits?: {
    [k: string]: string | number | null;
  };
  review_round?: number;
  comment?: string;
}
/**
 * A-05. 속성 키 단위로 덮어쓴다. 값 ""는 저장 취소, null은 '근거 부족으로 값 없음'(not_found).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DraftEditsIn".
 */
export interface DraftEditsIn {
  edits: {
    [k: string]: string | number | null;
  };
  reviewer: string;
  review_round: number;
}
/**
 * A-12. 저장분(A-05)이 있으면 함께 반영한다. 견적 값(quote_edits)은 저장 없이 이 요청에 실어 보낸다(견적 값은 속성이 아니라 저장분 표가 없다).
 * 저장분이 없어도 quote_edits가 있으면 반영한다. 기본값이 있어 옛 요청이 통과한다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ApplyIn".
 */
export interface ApplyIn {
  reviewer: string;
  review_round: number;
  quote_edits?: {
    [k: string]: string | number | null;
  };
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ApproveIn".
 */
export interface ApproveIn {
  reviewer: string;
  review_round: number;
  link_to?: string | null;
  accept_conflicts?: boolean;
  confirm_doc_supplier_part_no?: boolean;
  confirm_doc_supplier?: boolean;
  accept_price_change?: boolean;
  comment?: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "RejectIn".
 */
export interface RejectIn {
  reviewer: string;
  review_round: number;
  reject_reason: "KEY_PROPERTY_GAP" | "LOW_QUALITY" | "NOT_PART" | "DUPLICATE_DOC" | "OTHER";
  comment?: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SetClassIn".
 */
export interface SetClassIn {
  reviewer: string;
  review_round: number;
  class_code: string;
  comment?: string;
}
/**
 * A-17 요청. reviewer는 Reviewer 타입(1~200자, 공백만·금지 문자 불가. CR-004 D19로 다른 요청과 맞춘다).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalRequestIn".
 */
export interface ProposalRequestIn {
  reviewer: string;
  review_round: number;
}
/**
 * A-19 중복 다시 확인(recheck). 값은 그대로 두고 dedupe만 다시 돈다(CR-004 D6).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "RecheckIn".
 */
export interface RecheckIn {
  reviewer: string;
  review_round: number;
  comment?: string;
}
/**
 * A-21 쿼리(FastAPI 쿼리 매개변수 모델). 모르는 매개변수는 422(extra=forbid).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewQueueQuery".
 */
export interface ReviewQueueQuery {
  tab?: "all" | "approvable" | "needs_action";
  group?: "class_pending" | "blocked" | "pending_edits" | "agent_approved" | "link_required" | "approvable";
  class?: string;
  supplier?: string;
  order?: "oldest" | "newest";
  page?: number;
  size?: number;
}
/**
 * A-22 요청. class_code는 리프 또는 상위 클래스(하위 전부).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSearchIn".
 */
export interface PartSearchIn {
  class_code: string;
  /**
   * @minItems 1
   * @maxItems 64
   */
  criteria: [EqualsCriterionIn | RangeCriterionIn, ...(EqualsCriterionIn | RangeCriterionIn)[]];
  mode?: "all" | "similar";
  page?: number;
  size?: number;
}
/**
 * 같음 조건. value는 원문 한 문자열(단위 포함 가능: "30 mm", 개념은 코드나 표기). 정규화는 서버가 추출과 같은 규칙으로.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "EqualsCriterionIn".
 */
export interface EqualsCriterionIn {
  kind: "equals";
  prop_key: string;
  value: string;
}
/**
 * 범위 조건(decimal만, 경계 포함, 허용오차 미적용). min·max 중 하나 이상. 각 끝은 원문(단위 포함 가능).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "RangeCriterionIn".
 */
export interface RangeCriterionIn {
  kind: "range";
  prop_key: string;
  min?: string;
  max?: string;
}
/**
 * A-35 요청. decline이면 comment가 공백이 아니어야 한다(422). expected_digest는 A-34가 준 content_digest 그대로다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalDecisionIn".
 */
export interface ProposalDecisionIn {
  reviewer: string;
  decision: "accept" | "decline";
  expected_status: "draft" | "accepted" | "declined";
  expected_digest: string;
  comment?: string;
}
/**
 * A-37 요청.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SplitDecisionIn".
 */
export interface SplitDecisionIn {
  action: "split" | "no_split";
  use?: "proposal" | "alternative";
  /**
   * @maxItems 50
   */
  exclude?: number[];
  reviewer: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatAskIn".
 */
export interface ChatAskIn {
  question: string;
  /**
   * @maxItems 3
   */
  history?: [] | [ChatTurnIn] | [ChatTurnIn, ChatTurnIn] | [ChatTurnIn, ChatTurnIn, ChatTurnIn];
  context?: ChatContextIn | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatTurnIn".
 */
export interface ChatTurnIn {
  question: string;
  /**
   * @maxItems 5
   */
  skill_ids?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string];
  /**
   * @maxItems 50
   */
  references?: ChatReference[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatReference".
 */
export interface ChatReference {
  kind: "part" | "review" | "document" | "proposal" | "ontology_version";
  value: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatContextIn".
 */
export interface ChatContextIn {
  screen: "review" | "document" | "document_split" | "part" | "ontology_version" | "ontology_proposal";
  id: string;
}
/**
 * POST /api/auth/login 본문.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "LoginIn".
 */
export interface LoginIn {
  username: string;
  password: string;
}
/**
 * review 노드가 interrupt(payload)로 내보내는 값.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewPayload".
 */
export interface ReviewPayload {
  contract_version: "5";
  review_kind: "register" | "change";
  review_id: string;
  review_no: string;
  doc_id: string;
  doc_no: string;
  ontology_version: string;
  review_round: number;
  class: ClassInfo;
  blocks: BlockView[];
  properties: PropertyView[];
  issues: IssueView[];
  duplicates: DuplicateView[];
  allowed_actions: ("approve" | "edit" | "set_class" | "reject")[];
  approve_blockers: string[];
  supplier_unconfirmed: boolean;
  quote: QuoteView | null;
}
/**
 * 매핑 결과. 클래스가 없으면(부품이 아닌 문서 등) code·label은 null, path는 빈 목록, confidence는 0.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ClassInfo".
 */
export interface ClassInfo {
  code: string | null;
  label: string | null;
  confidence: number;
  signals: ClassSignals;
  reason: string;
  path: string[];
  path_labels: string[];
  candidates: ClassCandidate[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ClassSignals".
 */
export interface ClassSignals {
  direct_term: boolean;
  distinguishing_ok: boolean;
  competing: string[];
  sibling_evidence: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ClassCandidate".
 */
export interface ClassCandidate {
  code: string;
  label: string;
  rank_score: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "BlockView".
 */
export interface BlockView {
  block_id: string;
  kind: "text" | "kv" | "table_row";
  text: string;
  page: number | null;
  sheet: string | null;
  cell: string | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PropertyView".
 */
export interface PropertyView {
  prop_key: string;
  label: string;
  value: string | number | null;
  unit: string | null;
  raw_value: string | null;
  candidates: string[] | null;
  raw_text: string | null;
  block_id: string | null;
  presence: "stated" | "stated_none" | "not_found";
  methods: ("llm" | "code" | "human")[];
  confidence: number;
  required: boolean;
  datatype: "string" | "decimal" | "concept";
  canonical_unit: string | null;
  allowed: AllowedConcept[];
  source: "extracted" | "override";
  status: "ok" | "warning" | "error";
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "AllowedConcept".
 */
export interface AllowedConcept {
  code: string;
  label: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "IssueView".
 */
export interface IssueView {
  stage: "map_class" | "extract" | "normalize" | "validate" | "dedupe" | "review" | "reserve" | "register";
  level: "error" | "warning";
  prop_key: string | null;
  code: string;
  message: string;
  data: {
    [k: string]: unknown;
  } | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DuplicateView".
 */
export interface DuplicateView {
  part_no: string;
  label: string;
  class_code: string;
  score: number;
  verdict: "confirmed" | "suspected";
  capped: boolean;
  class_capped: boolean;
  via: "supplier_part_no" | "key_props";
  supplier_part_source: ("input" | "document") | null;
  key_values: {
    [k: string]: KeyValuePair;
  };
  matched: {
    [k: string]: boolean | null;
  };
  conflicts: {
    [k: string]: KeyValuePair;
  };
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "KeyValuePair".
 */
export interface KeyValuePair {
  doc: string | number | null;
  part: string | number | null;
}
/**
 * 검토 화면의 '협력사·단가' 패널. 문서에 협력사·견적이 없으면 payload의 quote는 null이다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "QuoteView".
 */
export interface QuoteView {
  supplier: QuoteSupplierView | null;
  values: QuoteValueView[];
  can_confirm_supplier: boolean;
  price_conflict: PriceConflictView | null;
  can_accept_price_change: boolean;
}
/**
 * 단가를 저장할 협력사. 일치 여부·확인 필요 여부는 서버가 정한 값이다(마스터는 서버만 읽는다).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "QuoteSupplierView".
 */
export interface QuoteSupplierView {
  code: string | null;
  name: string | null;
  source: ("input" | "document") | null;
  doc_name: string | null;
  raw_text: string | null;
  block_id: string | null;
  confidence: number;
  matched: boolean;
}
/**
 * 견적 값 하나(단가·통화·수량·금액). PropertyView의 견적용이다: 가격은 부품 속성이 아니라 속성 표에 넣지 않는다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "QuoteValueView".
 */
export interface QuoteValueView {
  quote_key: "unit_price" | "currency" | "quantity" | "amount";
  label: string;
  datatype: "string" | "decimal" | "concept";
  value: string | null;
  raw_value: string | null;
  candidates: string[] | null;
  raw_text: string | null;
  block_id: string | null;
  presence: "stated" | "stated_none" | "not_found";
  methods: ("llm" | "code" | "human")[];
  confidence: number;
  source: "extracted" | "override";
  status: "ok" | "warning" | "error";
  allowed: AllowedConcept[];
}
/**
 * 직전 등록이 되돌아온 사유 price_conflict의 값. 기존 단가와 새 단가는 각자 통화로 따로 보인다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PriceConflictView".
 */
export interface PriceConflictView {
  supplier: string;
  part_no: string;
  existing_unit_price: string;
  existing_currency: string;
  unit_price: string;
  currency: string;
}
/**
 * A-04. 현재 라운드의 검토 payload + 문서 정보 + 저장된(반영 전) 수정.
 *
 * 온톨로지 제안 필드 넷은 읽을 때 운영 DB와 현재 스냅샷으로 만든다(저장되는 ReviewPayload는 그대로, E24).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DraftView".
 */
export interface DraftView {
  contract_version: "5";
  review_kind: "register" | "change";
  review_id: string;
  review_no: string;
  doc_id: string;
  doc_no: string;
  ontology_version: string;
  review_round: number;
  class: ClassInfo;
  blocks: BlockView[];
  properties: PropertyView[];
  issues: IssueView[];
  duplicates: DuplicateView[];
  allowed_actions: ("approve" | "edit" | "set_class" | "reject")[];
  approve_blockers: string[];
  supplier_unconfirmed: boolean;
  quote: QuoteView | null;
  document: DocumentView;
  pending_edits: {
    [k: string]: string | number | null;
  };
  pending_edits_stale: boolean;
  ontology_proposal: OntologyProposalView | null;
  class_suggestion: ClassSuggestion | null;
  can_request_proposal: boolean;
  class_assignment: ClassAssignment | null;
  resume_actions: ("approve" | "edit" | "set_class" | "reject" | "recheck")[];
  agent_assessment: AgentAssessment | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DocumentView".
 */
export interface DocumentView {
  doc_id: string;
  doc_no: string;
  review_id: string;
  review_no: string;
  filename: string;
  supplier: string | null;
  supplier_part_no: string | null;
  status: "uploaded" | "processing" | "in_review" | "needs_review" | "registered" | "rejected" | "failed";
  current_stage: ("upload" | "parse" | "map_class" | "extract" | "validate" | "dedupe" | "review" | "register") | null;
  stages: StageView[];
  review_round: number;
  part_no: string | null;
  failed_reason: string | null;
  last_action: ActionView | null;
  duplicate_of: DocumentRef | null;
  proposal_state:
    | ("requested" | "ready" | "invalid" | "failed" | "accepted" | "declined" | "approved" | "applied" | "rejected")
    | null;
  uploaded_at: string;
  updated_at: string;
  review_reasons: ReviewReasons | null;
  recheck: RecheckHint | null;
  source_kind: ("text" | "spreadsheet" | "pdf") | null;
  batch: UploadBatchRef | null;
  relative_path: string | null;
  candidate: CandidateInfo | null;
  candidates: CandidateSummary[];
  plan_state: ("proposed" | "confirmed") | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "StageView".
 */
export interface StageView {
  name: "upload" | "parse" | "map_class" | "extract" | "validate" | "dedupe" | "review" | "register";
  state: "waiting" | "running" | "done" | "failed";
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ActionView".
 */
export interface ActionView {
  action_id: string;
  review_id: string;
  kind: "apply" | "approve" | "reject" | "class" | "recheck";
  status: "queued" | "running" | "done" | "failed";
  result: ActionResult | null;
  error: string | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ActionResult".
 */
export interface ActionResult {
  review_status: "uploaded" | "processing" | "in_review" | "needs_review" | "registered" | "rejected" | "failed";
  review_round: number;
  part_no: string | null;
  returned_issues: IssueView[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DocumentRef".
 */
export interface DocumentRef {
  doc_id: string;
  doc_no: string;
  filename: string;
  uploaded_at: string;
}
/**
 * 검토 대기 건이 멈춘 이유. 읽을 때 운영 DB의 현재 라운드 payload와 저장분 수로 계산한다(CR-004 D10·D11).
 * 화면은 판단하지 않고 group·approvable로 묶고 reasons를 칩으로 그린다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewReasons".
 */
export interface ReviewReasons {
  group: "class_pending" | "blocked" | "pending_edits" | "agent_approved" | "link_required" | "approvable";
  approvable: boolean;
  blocker_count: number;
  pending_edit_count: number;
  reasons: ReasonItem[];
  returned: boolean;
  duplicate_count: number;
  top_duplicate: DuplicatePreview | null;
  agent_assessment: AgentAssessment | null;
}
/**
 * 검토 사유의 대표 이슈 하나. 코드는 issues.py 등록부 그대로다(새 코드 체계가 아니다, CR-004 D14).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReasonItem".
 */
export interface ReasonItem {
  code: string;
  label: string;
  level: "error" | "warning";
  kind: "state" | "feedback";
  count: number;
}
/**
 * payload duplicates[0](점수 내림차순)의 요약(CR-004 D15).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DuplicatePreview".
 */
export interface DuplicatePreview {
  part_no: string;
  label: string;
  score: number;
  verdict: "confirmed" | "suspected";
  via: "supplier_part_no" | "key_props";
}
/**
 * 에이전트 판정(CR-013). 저장된 검토 payload만 보는 결정적 규칙 판정이고 LLM을 부르지 않는다. 등록하지 않고 표시만 한다.
 * 저장되는 ReviewPayload는 그대로 두고(E24) 읽을 때 계산해 응답에만 싣는다. 화면은 판단하지 않고 그리기만 한다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "AgentAssessment".
 */
export interface AgentAssessment {
  verdict: "agent_approved" | "needs_human";
  link_to: string | null;
  basis: string[];
  reasons: AgentReason[];
  rule_version: string;
}
/**
 * 사람 검토로 넘기는 사유 하나. issue면 code는 issues.py 등록부 코드, agent면 agent_review.AGENT_REASONS 코드다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "AgentReason".
 */
export interface AgentReason {
  code: string;
  label: string;
  kind: "issue" | "agent";
}
/**
 * 이 검토 건의 마지막 중복 판정 뒤, 같은 조회 범위(블로킹 키, 없으면 같은 계열)로 다른 검토 건이 신규 등록한 품번(CR-004 D1·D2).
 * 화면은 '재확인 필요' 배지와 A-19를 보인다. 품번만 있고 라벨은 재확인 뒤 payload의 후보로 본다(D9).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "RecheckHint".
 */
export interface RecheckHint {
  part_nos: string[];
  total: number;
}
/**
 * 문서를 올린 묶음 업로드(CR-006, A-26).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "UploadBatchRef".
 */
export interface UploadBatchRef {
  batch_id: string;
  kind: "archive" | "folder";
  filename: string;
}
/**
 * 한 문서에서 나온 여러 후보 중 이 검토 건의 자리(CR-012). 후보가 2개 이상인 문서만 채운다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "CandidateInfo".
 */
export interface CandidateInfo {
  candidate_no: number;
  candidate_count: number;
  label: string | null;
  split_method: "table_rows" | "sections";
  common_block_ids: string[];
  supplier_part_no_withheld: boolean;
}
/**
 * A-03에서 같은 문서의 후보를 한 줄로 보인다(CR-012).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "CandidateSummary".
 */
export interface CandidateSummary {
  review_id: string;
  review_no: string;
  candidate_no: number;
  label: string | null;
  status: "uploaded" | "processing" | "in_review" | "needs_review" | "registered" | "rejected" | "failed";
  current_stage: ("upload" | "parse" | "map_class" | "extract" | "validate" | "dedupe" | "review" | "register") | null;
  class_code: string | null;
  part_no: string | null;
}
/**
 * A-17·A-18. 온톨로지 변경 제안 한 건(운영 DB ontology_proposal). 화면은 문자열을 텍스트로만 그린다(E42).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyProposalView".
 */
export interface OntologyProposalView {
  proposal_id: string;
  review_id: string;
  review_round: number;
  status:
    | "queued"
    | "running"
    | "failed"
    | "draft"
    | "invalid"
    | "accepted"
    | "declined"
    | "approved"
    | "applied"
    | "rejected"
    | "superseded";
  base_version: string;
  requested_by: string;
  requested_at: string;
  request_count: number;
  target_class: string | null;
  classes: ProposedClassView[];
  properties: ProposedPropertyView[];
  constraints: ProposedConstraintView[];
  concepts: ProposedConceptView[];
  reason: string | null;
  check: ProposalCheckView | null;
  decided_by: string | null;
  decision_reason: string | null;
  applied_version: string | null;
  superseded_by: string | null;
  error_code:
    | (
        | "round_changed"
        | "llm_error"
        | "budget_exceeded"
        | "no_prepared_response"
        | "server_restarted"
        | "reset"
        | "internal"
      )
    | null;
  error: string | null;
  last_decision: ProposalDecisionView | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposedClassView".
 */
export interface ProposedClassView {
  code: string;
  parent: string;
  label_ko: string;
  label_en: string | null;
  definition: string;
  terms: string[];
  key_properties: ProposedKeyProperty[];
  distinguishing: string[];
  quote: ProposalQuote;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposedKeyProperty".
 */
export interface ProposedKeyProperty {
  prop: string;
  blocking: boolean;
  weight: number | null;
  tolerance: number | null;
  tolerance_type: ("absolute" | "relative") | null;
}
/**
 * 근거 인용(원문 대조를 통과한 것만).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalQuote".
 */
export interface ProposalQuote {
  block_id: string;
  quote: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposedPropertyView".
 */
export interface ProposedPropertyView {
  key: string;
  label_ko: string;
  label_en: string | null;
  datatype: "string" | "decimal" | "concept";
  canonical_unit: string | null;
  scheme: string | null;
  quote: ProposalQuote;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposedConstraintView".
 */
export interface ProposedConstraintView {
  class_code: string;
  prop: string;
  required: boolean;
  suggested_required: boolean;
  reused: boolean;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposedConceptView".
 */
export interface ProposedConceptView {
  scheme: string;
  code: string;
  pref_label: string;
  broader: string | null;
  quote: ProposalQuote;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalCheckView".
 */
export interface ProposalCheckView {
  errors: ProposalCheckItem[];
  warnings: ProposalCheckItem[];
  impacts: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalCheckItem".
 */
export interface ProposalCheckItem {
  code: string;
  target: string | null;
  message: string;
}
/**
 * 판단 기록 한 줄(운영 DB ontology_proposal_decision). 이름·메모는 본인 확인 안 된 입력이다. 텍스트로만 그린다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalDecisionView".
 */
export interface ProposalDecisionView {
  decision_id: string;
  seq: number;
  decision: "accept" | "decline";
  from_status:
    | "queued"
    | "running"
    | "failed"
    | "draft"
    | "invalid"
    | "accepted"
    | "declined"
    | "approved"
    | "applied"
    | "rejected"
    | "superseded";
  to_status:
    | "queued"
    | "running"
    | "failed"
    | "draft"
    | "invalid"
    | "accepted"
    | "declined"
    | "approved"
    | "applied"
    | "rejected"
    | "superseded";
  reviewer: string;
  comment: string;
  content_digest: string;
  basis_version: string | null;
  decided_at: string;
  current: boolean;
}
/**
 * 사람이 승인한 제안이 현재 스냅샷에 반영돼 이 검토 건에 권하는 클래스(E23). 진행은 A-13 set_class.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ClassSuggestion".
 */
export interface ClassSuggestion {
  class_code: string;
  label: string;
  ontology_version: string;
  proposal_id: string;
}
/**
 * 사람이 지정한 분류(E33). 결정 이력(review_action)에서 유도한다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ClassAssignment".
 */
export interface ClassAssignment {
  class_code: string;
  reviewer: string;
  review_round: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DocumentPage".
 */
export interface DocumentPage {
  items: DocumentView[];
  total: number;
  page: number;
  size: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSummary".
 */
export interface PartSummary {
  part_no: string;
  label: string;
  class_code: string;
  class_label: string;
  path_labels: string[];
  created_at: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartPage".
 */
export interface PartPage {
  items: PartSummary[];
  total: number;
  page: number;
  size: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartView".
 */
export interface PartView {
  part_no: string;
  label: string;
  class_code: string;
  class_label: string;
  path: string[];
  path_labels: string[];
  values: PartValueView[];
  supplier_parts: PartSupplierRef[];
  documents: PartDocumentRef[];
  created_at: string;
  created_by_review: string | null;
  origin: "review" | "seed" | "import";
  supplies: PartSupplyGroup[];
  supplies_total: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartValueView".
 */
export interface PartValueView {
  prop_key: string;
  label: string;
  datatype: "string" | "decimal" | "concept";
  value: string | number | null;
  unit: string | null;
  display: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSupplierRef".
 */
export interface PartSupplierRef {
  supplier: string;
  supplier_name: string;
  supplier_part_no: string;
  source: "input" | "document" | "seed";
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartDocumentRef".
 */
export interface PartDocumentRef {
  doc_id: string;
  doc_no: string;
  filename: string;
  review_id: string;
  review_no: string;
  linked_at: string;
  source_kind: ("text" | "spreadsheet" | "pdf") | null;
}
/**
 * 같은 통화의 협력사별 단가. 통화가 다르면 그룹을 나눈다(합산·환산 없음).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSupplyGroup".
 */
export interface PartSupplyGroup {
  currency: string;
  currency_label: string;
  rows: PartSupplyRow[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSupplyRow".
 */
export interface PartSupplyRow {
  supplier: string;
  supplier_name: string;
  unit_price: string;
  source: "input" | "document";
  review_id: string | null;
}
/**
 * A-10 표준 JSON. 라벨 없이 코드·값만.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartExport".
 */
export interface PartExport {
  part_no: string;
  class_code: string;
  values: {
    [k: string]: string | number | null;
  };
  supplier_parts: SupplierPartExport[];
  doc_ids: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SupplierPartExport".
 */
export interface SupplierPartExport {
  supplier: string;
  supplier_part_no: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SupplierView".
 */
export interface SupplierView {
  code: string;
  name: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ClassNode".
 */
export interface ClassNode {
  code: string;
  label: string;
  leaf: boolean;
  part_count: number;
  children: ClassNode[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ApiError".
 */
export interface ApiError {
  error: ErrorBody;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ErrorBody".
 */
export interface ErrorBody {
  code: string;
  message: string;
  details: {
    [k: string]: unknown;
  } | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "Health".
 */
export interface Health {
  status: "ok";
  contract_version: "5";
}
/**
 * 로그인 사용자(POST /api/auth/login, GET /api/auth/me 응답). 비밀번호 해시·세션 토큰은 싣지 않는다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "MeView".
 */
export interface MeView {
  username: string;
  role: "admin" | "reviewer";
}
/**
 * A-21. 쪽은 in_review 검토 건의 DocumentView(review_reasons·recheck를 채운 것).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewQueuePage".
 */
export interface ReviewQueuePage {
  items: DocumentView[];
  total: number;
  page: number;
  size: number;
  counts: ReviewQueueCounts;
}
/**
 * 탭·묶음 필터 적용 전, 클래스·협력사 필터 적용 후의 in_review 건수(CR-004 D13).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewQueueCounts".
 */
export interface ReviewQueueCounts {
  total: number;
  approvable_total: number;
  needs_action_total: number;
  class_pending: number;
  blocked: number;
  pending_edits: number;
  link_required: number;
  approvable: number;
  unsummarized: number;
  recheck: number;
  agent_approved: number;
}
/**
 * A-20. 상태와 무관하게 읽는다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewHistoryView".
 */
export interface ReviewHistoryView {
  review_id: string;
  review_no: string;
  status: "uploaded" | "processing" | "in_review" | "needs_review" | "registered" | "rejected" | "failed";
  part_no: string | null;
  entries: ReviewHistoryEntry[];
  omitted: number;
}
/**
 * review_action 한 행(CR-004 D16~D18). 사람 입력 문자열은 화면이 텍스트로만 그린다(D21).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewHistoryEntry".
 */
export interface ReviewHistoryEntry {
  action_id: string;
  review_round: number;
  action: "approve" | "edit" | "set_class" | "reject" | "recheck" | "auto_hold";
  reviewer: string;
  decided_at: string;
  comment: string;
  comment_truncated: boolean;
  reject_reason: ("KEY_PROPERTY_GAP" | "LOW_QUALITY" | "NOT_PART" | "DUPLICATE_DOC" | "OTHER") | null;
  class_code: string | null;
  link_to: string | null;
  accept_conflicts: boolean;
  confirm_doc_supplier_part_no: boolean;
  confirm_doc_supplier: boolean;
  accept_price_change: boolean;
  edits: {
    [k: string]: string | number | null;
  };
  quote_edits: {
    [k: string]: string | number | null;
  };
  discarded_edits: {
    [k: string]: string | number | null;
  };
  outcome: "applied" | "returned" | "not_applied" | "pending" | "failed";
  returned_issues: IssueView[];
}
/**
 * A-23 검색 칸 하나. 화면은 이 값으로만 칸을 그린다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SearchPropertyView".
 */
export interface SearchPropertyView {
  prop_key: string;
  label: string;
  datatype: "string" | "decimal" | "concept";
  canonical_unit: string | null;
  kinds: ("equals" | "range")[];
  key: boolean;
  blocking: boolean;
  partial: boolean;
  options: SearchOption[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SearchOption".
 */
export interface SearchOption {
  code: string;
  label: string;
  expands_to: string[];
}
/**
 * A-22 응답.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSearchPage".
 */
export interface PartSearchPage {
  items: PartSearchHit[];
  total: number;
  page: number;
  size: number;
  class_code: string;
  mode: "all" | "similar";
  criteria: PartSearchCriterionView[];
  scanned: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSearchHit".
 */
export interface PartSearchHit {
  part_no: string;
  label: string;
  class_code: string;
  class_label: string;
  path_labels: string[];
  created_at: string;
  score: number;
  matched: PartSearchMatchView[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSearchMatchView".
 */
export interface PartSearchMatchView {
  prop_key: string;
  hit: boolean | null;
  display: string | null;
}
/**
 * 서버가 해석한 조건. 화면은 display·notes를 그대로 보인다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "PartSearchCriterionView".
 */
export interface PartSearchCriterionView {
  prop_key: string;
  label: string;
  datatype: "string" | "decimal" | "concept";
  kind: "equals" | "range";
  values: (string | number | null)[];
  min: number | null;
  max: number | null;
  unit: string | null;
  display: string;
  notes: string[];
  inferred: boolean;
  blocking: boolean;
}
/**
 * 422 INVALID_CRITERIA의 details.errors 원소. ErrorBody.details 안에 오지만 TS 타입을 만들려고 응답 목록에 둔다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "CriterionError".
 */
export interface CriterionError {
  index: number | null;
  prop_key: string | null;
  reason:
    | "too_many_criteria"
    | "unknown_property"
    | "duplicate_property"
    | "range_not_allowed"
    | "value_too_long"
    | "empty_value"
    | "not_a_number"
    | "unit_unconvertible"
    | "unresolved_concept"
    | "min_greater_than_max";
  message: string;
}
/**
 * A-25. 보관된 텍스트 원본(md·txt)을 파서와 같은 디코딩으로 줄 단위로 준다. 렌더링하지 않은 글자 그대로다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SourceTextView".
 */
export interface SourceTextView {
  doc_id: string;
  filename: string;
  encoding: "utf-8-sig" | "cp949";
  lines: string[];
  locations: {
    [k: string]: SourceLineRange;
  };
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SourceLineRange".
 */
export interface SourceLineRange {
  line_start: number;
  line_end: number;
}
/**
 * A-26·A-27. 묶음 하나와 그 묶음으로 등록한 문서.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "UploadBatchView".
 */
export interface UploadBatchView {
  batch_id: string;
  kind: "archive" | "folder";
  filename: string;
  supplier: string | null;
  status: "registering" | "complete";
  archive_stored: boolean;
  documents: DocumentView[];
  skipped: BatchSkipView[];
  uploaded_at: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "BatchSkipView".
 */
export interface BatchSkipView {
  path: string;
  reason:
    | "unsafe_path"
    | "system_file"
    | "symlink"
    | "encrypted"
    | "unsupported_compression"
    | "nested_archive"
    | "unsupported_type"
    | "name_too_long"
    | "too_large"
    | "empty"
    | "not_xlsx"
    | "duplicate_path";
}
/**
 * A-29. semver 내림차순(동률은 버전 문자열 내림차순).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyVersionPage".
 */
export interface OntologyVersionPage {
  items: OntologyVersionSummary[];
  total: number;
  page: number;
  size: number;
}
/**
 * A-29 목록 한 줄, A-30·A-32의 버전 머리. :OntologyVersion의 메타데이터만이다(스냅샷을 읽지 않는다).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyVersionSummary".
 */
export interface OntologyVersionSummary {
  version: string;
  hash: string;
  current: boolean;
  applied_at: string | null;
  applied_by: string | null;
  git_commit: string | null;
  git_dirty: boolean | null;
  compiler_version: string | null;
  previous_version: string | null;
}
/**
 * A-30. 버전 하나의 요약. 스냅샷을 읽을 수 없으면 counts=null이고 snapshot_problem에 이유가 있다(V7).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyVersionView".
 */
export interface OntologyVersionView {
  summary: OntologyVersionSummary;
  counts: OntologyCounts | null;
  snapshot_problem: ("parse_failed" | "hash_mismatch") | null;
  current_compiler_version: string;
  proposals: VersionProposalRef[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyCounts".
 */
export interface OntologyCounts {
  classes: number;
  leaf_classes: number;
  properties: number;
  concepts: number;
  schemes: number;
  units: number;
  rules: number;
  terms: number;
}
/**
 * 그 버전(또는 비교 구간)에 연결된 CR-003 제안(운영 DB ontology_proposal, status=applied). V13.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "VersionProposalRef".
 */
export interface VersionProposalRef {
  proposal_id: string;
  review_id: string;
  review_no: string | null;
  target_class: string | null;
  new_codes: string[];
  decided_by: string | null;
  applied_version: string;
  introduced: boolean | null;
}
/**
 * A-31. 버전 하나의 스키마 전체(읽기 전용). 순서는 서버가 정한다(V14).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologySchemaView".
 */
export interface OntologySchemaView {
  version: string;
  hash: string;
  severity_defaults: {
    [k: string]: "error" | "warning";
  };
  classes: SchemaClassView[];
  properties: SchemaPropertyView[];
  concepts: SchemaConceptView[];
  rules: SchemaRuleView[];
  units: SchemaUnitView[];
  terms: SchemaTermView[];
  relations: SchemaRelationView[];
  entities: SchemaEntityView[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaClassView".
 */
export interface SchemaClassView {
  code: string;
  label: string;
  label_en: string | null;
  parent: string | null;
  depth: number;
  leaf: boolean;
  family_root: string | null;
  definition: string;
  properties: SchemaEffectivePropertyView[];
  key_properties: SchemaKeyPropertyView[];
  distinguishing: string[];
  own_distinguishing: string[];
  sibling_markers: string[];
  rules: string[];
  terms: string[];
  declared_json: string;
}
/**
 * 클래스의 유효 속성 하나(조상 경로를 따라 병합한 제약, CompiledClass.properties).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaEffectivePropertyView".
 */
export interface SchemaEffectivePropertyView {
  prop_key: string;
  required: boolean;
  min: number | null;
  max: number | null;
  severity: {
    [k: string]: "error" | "warning";
  };
}
/**
 * 상속된 핵심 식별 속성(CompiledClass.key_properties, part_label 순서).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaKeyPropertyView".
 */
export interface SchemaKeyPropertyView {
  prop: string;
  blocking: boolean;
  weight: number;
  tolerance: number | null;
  tolerance_type: ("absolute" | "relative") | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaPropertyView".
 */
export interface SchemaPropertyView {
  key: string;
  label: string;
  label_en: string | null;
  datatype: "string" | "decimal" | "concept";
  canonical_unit: string | null;
  assume_unit: boolean;
  scheme: string | null;
  pattern: string | null;
  value_patterns_json: string;
  terms: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaConceptView".
 */
export interface SchemaConceptView {
  code: string;
  scheme: string;
  pref_label: string;
  broader: string | null;
  selectable: boolean;
  is_none: boolean;
  terms: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaRuleView".
 */
export interface SchemaRuleView {
  rule_id: string;
  type: string;
  applies_to: string;
  severity: "error" | "warning";
  message: string;
  spec_json: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaUnitView".
 */
export interface SchemaUnitView {
  key: string;
  unit: string;
  dimension: string;
  canonical_unit: string;
  factor: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaTermView".
 */
export interface SchemaTermView {
  norm: string;
  text: string;
  targets: SchemaTermTargetView[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaTermTargetView".
 */
export interface SchemaTermTargetView {
  type: "class" | "concept" | "property";
  code: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaRelationView".
 */
export interface SchemaRelationView {
  code: string;
  label: string;
  label_en: string | null;
  definition: string;
  kind: "computed" | "stored";
  symmetric: boolean;
  terms: string[];
  pairs: SchemaRelationPairView[];
  attributes: SchemaRelationAttributeView[];
}
/**
 * 관계 한 쌍. 저장형의 from_class는 개체(SchemaEntityView.code), 그 밖은 클래스 코드다. to_class의 하위 클래스가 물려받는다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaRelationPairView".
 */
export interface SchemaRelationPairView {
  from_class: string;
  to_class: string;
  match: string[];
  prefer: string[];
}
/**
 * 저장형 관계가 가진 속성(예: SUPPLIES의 unitPrice·currency). 자료형·체계는 properties[prop]를 본다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaRelationAttributeView".
 */
export interface SchemaRelationAttributeView {
  prop: string;
  required: boolean;
  min: number | null;
  min_exclusive: number | null;
  max: number | null;
}
/**
 * 부품이 아닌 개체의 종류(협력사). 클래스가 아니라 클래스 목록에 없다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SchemaEntityView".
 */
export interface SchemaEntityView {
  code: string;
  label: string;
  label_en: string | null;
  definition: string;
}
/**
 * A-32. base → target 비교. 방향은 자유이고 같은 버전이면 변경이 없다(V12).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyDiffView".
 */
export interface OntologyDiffView {
  base: OntologyVersionSummary;
  target: OntologyVersionSummary;
  content_equal: boolean;
  required_bump: "none" | "patch" | "minor" | "major";
  actual_bump: "none" | "patch" | "minor" | "major" | "lower";
  bump_sufficient: boolean;
  compiler_mismatch: boolean;
  total_changes: number;
  truncated: boolean;
  sections: OntologyDiffSectionCount[];
  changes: OntologyChangeView[];
  proposals: VersionProposalRef[];
}
/**
 * 절별 개수. 상한 전 전체에서 엔티티(코드) 단위로 센다(V11).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyDiffSectionCount".
 */
export interface OntologyDiffSectionCount {
  section:
    | "class"
    | "property"
    | "concept"
    | "unit"
    | "rule"
    | "relation"
    | "entity"
    | "severity_defaults"
    | "version"
    | "term";
  added: number;
  removed: number;
  changed: number;
}
/**
 * 비교 결과 한 건. diff.diff_compiled + compare.term_changes + diff.expand_nested(V8·V9·V23).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyChangeView".
 */
export interface OntologyChangeView {
  section:
    | "class"
    | "property"
    | "concept"
    | "unit"
    | "rule"
    | "relation"
    | "entity"
    | "severity_defaults"
    | "version"
    | "term";
  code: string | null;
  field: string | null;
  kind: "added" | "removed" | "changed";
  level: "patch" | "minor" | "major";
  target: string;
  before_json: string | null;
  after_json: string | null;
}
/**
 * A-34. 화면은 이 값만 그린다(노드·간선·상태·배치 칸·판단 가능 여부).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalGraphView".
 */
export interface ProposalGraphView {
  proposal: OntologyProposalView;
  review_no: string | null;
  content_digest: string;
  basis: ProposalGraphBasis;
  nodes: GraphNodeView[];
  edges: GraphEdgeView[];
  truncated: boolean;
  findings: GraphFinding[];
  changes: OntologyChangeView[];
  total_changes: number;
  changes_truncated: boolean;
  decision: ProposalDecisionState;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalGraphBasis".
 */
export interface ProposalGraphBasis {
  base_version: string;
  basis_version: string;
  stale: boolean;
  virtual_compiled: boolean;
  check_ok: boolean;
  required_bump: ("none" | "patch" | "minor" | "major") | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "GraphNodeView".
 */
export interface GraphNodeView {
  id: string;
  kind: "class" | "property" | "scheme" | "concept" | "term" | "more";
  code: string;
  label: string;
  status: "new" | "changed" | "existing";
  lane: "class" | "property" | "concept" | "term";
  layer: number | null;
  slot: number | null;
  order: number;
  flags: (
    | "target"
    | "family_root"
    | "leaf"
    | "ancestor"
    | "sibling"
    | "key"
    | "blocking"
    | "distinguishing"
    | "sibling_marker"
    | "required"
    | "reused"
    | "already_present"
    | "selectable"
    | "none_concept"
    | "collision"
  )[];
  definition: string | null;
  datatype: ("string" | "decimal" | "concept") | null;
  canonical_unit: string | null;
  scheme: string | null;
  quote: ProposalQuote | null;
  hidden_count: number | null;
  effective: GraphEffectiveProperty[] | null;
  effective_partial: boolean;
  findings: GraphFinding[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "GraphEffectiveProperty".
 */
export interface GraphEffectiveProperty {
  prop: string;
  label: string;
  required: boolean;
  min: number | null;
  max: number | null;
  declared_at: string;
  key: boolean;
  blocking: boolean;
  distinguishing: boolean;
  status: "new" | "changed" | "existing";
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "GraphFinding".
 */
export interface GraphFinding {
  source: "check_basis" | "check_base";
  severity: "error" | "warning";
  code: string;
  target: string | null;
  message: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "GraphEdgeView".
 */
export interface GraphEdgeView {
  id: string;
  kind:
    | "subclass_of"
    | "declares"
    | "key_property"
    | "distinguished_by"
    | "uses_scheme"
    | "in_scheme"
    | "broader"
    | "labels"
    | "collides_with";
  source: string;
  target: string;
  status: "new" | "changed" | "existing";
  required: boolean | null;
  blocking: boolean | null;
}
/**
 * 판단 가능 여부(J7·J8). 화면은 이 값만 보고 단추를 그린다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalDecisionState".
 */
export interface ProposalDecisionState {
  enabled: boolean;
  demo: boolean;
  allowed: ("accept" | "decline")[];
  blockers: ("web_decisions_disabled" | "invalid_proposal" | "status_not_decidable" | "basis_check_failed")[];
  history: ProposalDecisionView[];
}
/**
 * A-35 응답(X2). 그래프는 싣지 않는다. 화면은 A-34를 다시 읽는다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalDecisionResult".
 */
export interface ProposalDecisionResult {
  proposal: OntologyProposalView;
  decision: ProposalDecisionView;
  replayed: boolean;
  content_digest: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyProposalPage".
 */
export interface OntologyProposalPage {
  items: OntologyProposalSummary[];
  total: number;
  page: number;
  size: number;
}
/**
 * A-33 목록 한 줄. target_label은 제안 본문의 라벨(LLM 문자열, 텍스트로만).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "OntologyProposalSummary".
 */
export interface OntologyProposalSummary {
  proposal_id: string;
  review_id: string;
  review_no: string | null;
  status:
    | "queued"
    | "running"
    | "failed"
    | "draft"
    | "invalid"
    | "accepted"
    | "declined"
    | "approved"
    | "applied"
    | "rejected"
    | "superseded";
  base_version: string;
  target_class: string | null;
  target_label: string | null;
  requested_by: string;
  requested_at: string;
  updated_at: string;
  counts: ProposalSummaryCounts;
  last_decision: ProposalDecisionView | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalSummaryCounts".
 */
export interface ProposalSummaryCounts {
  classes: number;
  properties: number;
  concepts: number;
  terms: number;
  check_errors: number;
  check_warnings: number;
}
/**
 * A-36. 여러 부품일 수 있는 문서의 분할안(운영 DB plan_proposal).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SplitProposalView".
 */
export interface SplitProposalView {
  doc_id: string;
  doc_no: string;
  filename: string;
  plan_state: "proposed" | "confirmed";
  recommended: "table_rows" | "sections" | "single";
  proposal: SplitOptionView | null;
  alternative: SplitOptionView | null;
  reasons: SplitReason[];
  blocks: BlockView[];
  allowed: ("split_proposal" | "split_alternative" | "no_split")[];
  decision: SplitDecisionRecord | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SplitOptionView".
 */
export interface SplitOptionView {
  method: "table_rows" | "sections";
  candidates: SplitCandidateView[];
  common_block_ids: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SplitCandidateView".
 */
export interface SplitCandidateView {
  candidate_no: number;
  label: string | null;
  block_ids: string[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SplitReason".
 */
export interface SplitReason {
  code:
    | "multiple_candidates"
    | "multiple_part_tables"
    | "table_and_sections"
    | "hidden_headings"
    | "no_shared_property"
    | "class_rows_without_item_column"
    | "unclassified_table_rows";
  message: string;
}
/**
 * 확인된 분할안에서 무엇을 골랐는지·누가·언제.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "SplitDecisionRecord".
 */
export interface SplitDecisionRecord {
  action: "split" | "no_split";
  use: "proposal" | "alternative";
  exclude: number[];
  reviewer: string;
  decided_at: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatAskOut".
 */
export interface ChatAskOut {
  answer: string;
  /**
   * @minItems 1
   */
  answer_source_ids: [string, ...string[]];
  outcome: "found" | "empty" | "unsupported" | "ambiguous" | "error";
  skill_ids: string[];
  facts: ChatFact[];
  tables: ChatTable[];
  references: ChatReference[];
  links: ChatLink[];
  navigate: ChatLinkTarget | null;
  /**
   * @minItems 1
   */
  sources: [ChatSource, ...ChatSource[]];
  warnings: ChatWarning[];
  environment: "development" | "evaluation" | "production";
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatFact".
 */
export interface ChatFact {
  label: string;
  value: ChatCell;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatCell".
 */
export interface ChatCell {
  value: string | number | boolean | null;
  /**
   * @minItems 1
   */
  source_ids: [string, ...string[]];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatTable".
 */
export interface ChatTable {
  title: string;
  columns: string[];
  rows: {
    [k: string]: ChatCell;
  }[];
  truncated: boolean;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatLink".
 */
export interface ChatLink {
  label: string;
  target: ChatLinkTarget;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatLinkTarget".
 */
export interface ChatLinkTarget {
  screen:
    | "upload"
    | "review_queue"
    | "review"
    | "documents"
    | "document_split"
    | "parts"
    | "part"
    | "ontology_versions"
    | "ontology_version"
    | "ontology_proposals"
    | "ontology_proposal";
  id: string | null;
  query: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[a-z_]{1,16}$".
     */
    [k: string]: string;
  } | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatSource".
 */
export interface ChatSource {
  source_id: string;
  kind: "registry_state" | "part_master" | "ontology" | "human_guide" | "system_policy" | "external_service";
  environment: "development" | "evaluation" | "production";
  verification: "server_authoritative" | "human_reviewed";
  label: string;
  observed_at: string | null;
  reference: string | null;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ChatWarning".
 */
export interface ChatWarning {
  code: "NON_PRODUCTION_DATA" | "TRUNCATED_RESULT" | "PARTIAL_FAILURE" | "STALE_GUIDE";
  message: string;
}
/**
 * A-39. 대시보드의 문서·온톨로지 제안 상태별 건수. 화면은 이 값을 그대로 그린다(상태별 목록 total과 같은 셈).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "StatusCountsView".
 */
export interface StatusCountsView {
  documents: DocStatusCounts;
  proposals: ProposalStatusCounts;
  counted_at: string;
}
/**
 * 검토 건 기준(A-11과 같은 행). items는 DocStatus 순서이고 0건인 상태도 있다. total = items의 합.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DocStatusCounts".
 */
export interface DocStatusCounts {
  total: number;
  items: DocStatusCount[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DocStatusCount".
 */
export interface DocStatusCount {
  status: "uploaded" | "processing" | "in_review" | "needs_review" | "registered" | "rejected" | "failed";
  count: number;
}
/**
 * A-33과 같은 행(자동 시도 실패는 빠진다, KAN-88). items는 ProposalStatus 순서이고 0건인 상태도 있다. total = items의 합.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalStatusCounts".
 */
export interface ProposalStatusCounts {
  total: number;
  items: ProposalStatusCount[];
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ProposalStatusCount".
 */
export interface ProposalStatusCount {
  status:
    | "queued"
    | "running"
    | "failed"
    | "draft"
    | "invalid"
    | "accepted"
    | "declined"
    | "approved"
    | "applied"
    | "rejected"
    | "superseded";
  count: number;
}
/**
 * A-40. 지금 rejected인 검토 건의 마지막 반려를 사유별로 센다. items는 RejectReason 순서이고 0건도 있다.
 * total = items의 합 + unknown. recent는 반려 결정 시각이 최근 recent_days일 안인 건만이다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "RejectReasonStatsView".
 */
export interface RejectReasonStatsView {
  period: "all" | "recent";
  recent_days: number;
  total: number;
  items: RejectReasonCount[];
  unknown: number;
  counted_at: string;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "RejectReasonCount".
 */
export interface RejectReasonCount {
  reason: "KEY_PROPERTY_GAP" | "LOW_QUALITY" | "NOT_PART" | "DUPLICATE_DOC" | "OTHER";
  count: number;
}
/**
 * A-41. 현재 성능(전체 누적)과 시기별 자동 승인 비율. 기간은 첫 라운드 판정 시각(review_payload.created_at)으로 나눈다.
 * 판정은 저장하지 않고 지금 규칙(rule_version)으로 다시 계산하므로 규칙이 바뀌면 지난 기간 값도 바뀐다.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "AgentStatsView".
 */
export interface AgentStatsView {
  rule_version: string;
  current: AgentCurrentStats;
  weekly: AgentTrendPoint[];
  monthly: AgentTrendPoint[];
  counted_at: string;
}
/**
 * A-41 전체 누적. `registry agent report`와 같은 셈(agent_report.compare, 첫 라운드 payload를 지금 규칙으로 다시 판정).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "AgentCurrentStats".
 */
export interface AgentCurrentStats {
  judged_total: number;
  judged_new: number;
  judged_link: number;
  judged_human: number;
  auto_approval_rate: number | null;
  match: number;
  serious_mismatch: number;
  note: number;
  auto_registered: number;
  approved_pending: number;
  match_rate: number | null;
  human_ok: number;
  missed: number;
  human_pending: number;
}
/**
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "AgentTrendPoint".
 */
export interface AgentTrendPoint {
  period_start: string;
  judged: number;
  agent_approved: number;
  auto_approval_rate: number | null;
}
