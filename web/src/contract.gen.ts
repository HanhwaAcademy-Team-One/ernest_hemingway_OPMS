/* 생성물: pnpm gen:types (원본 src/registry/contracts.py → contracts/registry_api.schema.json). 직접 고치지 않는다. */

export interface RegistryApi {
  ReviewDecisionIn?: ReviewDecisionIn;
  DraftEditsIn?: DraftEditsIn;
  ApplyIn?: ApplyIn;
  ApproveIn?: ApproveIn;
  RejectIn?: RejectIn;
  SetClassIn?: SetClassIn;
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
}
/**
 * Command(resume=...)로 받는 값. state.ReviewDecision과 필드가 같다(auto_hold는 계약에 없다).
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewDecisionIn".
 */
export interface ReviewDecisionIn {
  action: "approve" | "edit" | "set_class" | "reject";
  reviewer: string;
  class_code?: string;
  edits?: {
    [k: string]: string | number | null;
  };
  reject_reason?: "KEY_PROPERTY_GAP" | "LOW_QUALITY" | "NOT_PART" | "DUPLICATE_DOC" | "OTHER";
  link_to?: string | null;
  accept_conflicts?: boolean;
  confirm_doc_supplier_part_no?: boolean;
  review_round?: number;
  comment?: string;
}
/**
 * A-05. 속성 키 단위로 덮어쓴다. 값 ""는 저장 취소, null은 '값 없음으로 확정'.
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
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ApplyIn".
 */
export interface ApplyIn {
  reviewer: string;
  review_round: number;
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
 * review 노드가 interrupt(payload)로 내보내는 값.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "ReviewPayload".
 */
export interface ReviewPayload {
  contract_version: "1";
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
 * A-04. 현재 라운드의 검토 payload + 문서 정보 + 저장된(반영 전) 수정.
 *
 * This interface was referenced by `RegistryApi`'s JSON-Schema
 * via the `definition` "DraftView".
 */
export interface DraftView {
  contract_version: "1";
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
  document: DocumentView;
  pending_edits: {
    [k: string]: string | number | null;
  };
  pending_edits_stale: boolean;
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
  uploaded_at: string;
  updated_at: string;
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
  kind: "apply" | "approve" | "reject" | "class";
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
  contract_version: "1";
}
