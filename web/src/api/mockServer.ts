// 브라우저 안에서 도는 가짜 웹 API(PRD 9.2절 경로·본문). 개발 서버·테스트 전용이며 운영 빌드에는 들어가지 않는다.
// 서버 규칙의 두 번째 구현이므로 판단은 최소한만 흉내 낸다. Step 10에서 데모 백엔드(REGISTRY_BACKEND=gold)로 바꾸고 지운다.
import type {
  ActionView,
  ApplyIn,
  ApproveIn,
  ClassNode,
  DocumentRef,
  DocumentView,
  DraftEditsIn,
  DraftView,
  IssueView,
  PartSummary,
  PartView,
  PropertyView,
  RejectIn,
  ReviewPayload,
  SetClassIn,
  StageView
} from '../contract.gen';
import type { Method, MockResponse, RequestBody } from './client';
import { CLASS_TREE, SUPPLIERS, TEMPLATES, pickTemplate, seedParts, type TemplateName } from './fixtures';
import { handleProducts, resetProducts } from './productMock';

/** 운영 빌드에 가짜 API가 섞였는지 검사할 때 찾는 문자열 */
export const MOCK_MARKER = 'parts-registry-mock-server';

type DocStatus = DocumentView['status'];
type PipelineStage = StageView['name'];
type Scalar = string | number | null;
type ActionKind = ActionView['kind'];

const STAGES: PipelineStage[] = ['upload', 'parse', 'map_class', 'extract', 'validate', 'dedupe', 'review', 'register'];
const REVIEW = STAGES.indexOf('review');
const REGISTER = STAGES.indexOf('register');
const FULL_PATH = [1, 2, 3, 4, 5, REVIEW];
const LOW_CONFIDENCE_PATH = [1, 2, REVIEW]; // map_class → stage_review → review
const STAGE_MS = 700;
const MAX_BYTES = 5_000_000; // settings.upload.max_bytes
const ALLOWED_EXT = ['md', 'txt', 'xlsx'];
const FULL_ACTIONS: ReviewPayload['allowed_actions'] = ['approve', 'edit', 'set_class', 'reject'];
const CLASS_ONLY_ACTIONS: ReviewPayload['allowed_actions'] = ['set_class', 'reject'];
/** issues.py 등록부의 kind="feedback" 코드(직전 요청이 안 된 이유). payload.issues에는 보이지만 승인을 막지 않는다(DECISIONS D11) */
const FEEDBACK_CODES = new Set([
  'invalid_decision', 'link_not_found', 'link_conflict', 'duplicate_unresolved', 'supplier_part_taken',
  'part_no_collision', 'duplicate_appeared', 'revalidation_failed', 'ontology_changed'
]);
/** lifecycle.approve_blockers: level이 error이고 kind가 state인 이슈 */
const isBlocker = (i: IssueView) => i.level === 'error' && !FEEDBACK_CODES.has(i.code);
/** 재개 때 비워지는 단계: 무효화 표의 resume(reserve·register) + review가 자기 단계로 교체하는 review */
const CLEARED_ON_RESUME = new Set<IssueView['stage']>(['reserve', 'register', 'review']);
/** set_class가 비우는 단계 */
const CLEARED_ON_SET_CLASS = new Set<IssueView['stage']>(['map_class', 'extract', 'normalize', 'validate', 'dedupe']);
/** 부품 제목(part_label)에 쓰는 핵심 속성 순서. 실제 서버는 온톨로지 key_properties에서 읽는다 */
const KEY_PROPS = ['threadSize', 'length', 'material', 'surfaceTreatment'];

interface MockDoc {
  doc_id: string;
  doc_no: string;
  review_id: string;
  review_no: string;
  filename: string;
  supplier: string | null;
  supplier_part_no: string | null;
  sizeKey: string;
  template: TemplateName;
  status: DocStatus;
  startedAt: number | null;
  fromIndex: number;
  stageIndex: number;
  failAt: number | null;
  failed_reason: string | null;
  part_no: string | null;
  uploaded_at: string;
  updated_at: string;
  duplicate_of: DocumentRef | null;
  last_action_id: string | null;
  linkFailOnce: boolean;
}

interface PendingEdit {
  value: Scalar;
  round: number;
}

interface MockReview {
  payload: ReviewPayload;
  pending: Record<string, PendingEdit>;
}

interface MockAction {
  view: ActionView;
  request: Record<string, unknown>;
  executeAt: number;
}

interface LogEntry {
  method: Method;
  path: string;
  body: unknown;
}

interface Db {
  docSeq: number;
  partSeq: number;
  docs: MockDoc[];
  reviews: Map<string, MockReview>;
  actions: Map<string, MockAction>;
  parts: PartView[];
  log: LogEntry[];
}

let db: Db;
let latencyMs = 200;
let actionMs = 600;
let clockOffset = 0;

const now = () => Date.now() + clockOffset;
const iso = (t = now()) => new Date(t).toISOString();
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

export function reset(): void {
  db = { docSeq: 1, partSeq: 1, docs: [], reviews: new Map(), actions: new Map(), parts: seedParts(), log: [] };
  resetProducts();
}
reset();

/** 테스트용: 응답 지연(ms) */
export function setLatency(ms: number): void {
  latencyMs = ms;
}
/** 테스트용: 재개 작업이 끝나기까지의 시간(ms) */
export function setActionDelay(ms: number): void {
  actionMs = ms;
}
/** 테스트용: 가짜 시계를 앞으로 돌린다 */
export function advanceClock(ms: number): void {
  clockOffset += ms;
}
/** 테스트용: 요청 기록과 재개 작업 목록 */
export function mockState(): { log: LogEntry[]; actions: ActionView[] } {
  tick();
  return { log: db.log, actions: [...db.actions.values()].map((a) => clone(a.view)) };
}

const CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
function ulid(): string {
  let t = now();
  let time = '';
  for (let i = 0; i < 10; i++) {
    time = CROCKFORD.charAt(t % 32) + time;
    t = Math.floor(t / 32);
  }
  let rand = '';
  for (let i = 0; i < 16; i++) rand += CROCKFORD.charAt(Math.floor(Math.random() * 32));
  return time + rand;
}

const ok = (body: unknown, status = 200): MockResponse => ({ status, body: clone(body) });
const fail = (status: number, code: string, message: string, details?: Record<string, unknown>): MockResponse => ({
  status,
  body: { error: { code, message, details: details ?? null } }
});

/* ---------------- 문서 처리 시뮬레이션: 조회할 때마다 경과 시간으로 단계를 계산한다 ---------------- */

const isLowConfidence = (doc: MockDoc) => TEMPLATES[doc.template].round1.properties.length === 0;
const pathOf = (doc: MockDoc) => (isLowConfidence(doc) ? LOW_CONFIDENCE_PATH : FULL_PATH);

function advance(doc: MockDoc): void {
  if (doc.status !== 'processing' || doc.startedAt === null) return;
  const path = pathOf(doc);
  const start = Math.max(0, path.indexOf(doc.fromIndex));
  const pos = start + Math.floor((now() - doc.startedAt) / STAGE_MS);
  if (doc.failAt !== null) {
    const failPos = path.indexOf(doc.failAt);
    if (failPos >= start && pos >= failPos) {
      doc.status = 'failed';
      doc.stageIndex = doc.failAt;
      doc.failed_reason = 'LLM 응답이 구조화 출력 스키마에 맞지 않음(재시도 3회 실패)';
      doc.failAt = null; // 다시 처리하면 성공한다
      doc.startedAt = null;
      doc.updated_at = iso();
      return;
    }
  }
  if (pos >= path.length - 1) {
    doc.status = 'in_review';
    doc.stageIndex = REVIEW;
    doc.startedAt = null;
    doc.updated_at = iso();
    if (!db.reviews.has(doc.review_id)) db.reviews.set(doc.review_id, { payload: firstPayload(doc), pending: {} });
    return;
  }
  doc.stageIndex = path[pos] ?? REVIEW;
}

function firstPayload(doc: MockDoc): ReviewPayload {
  const p = clone(TEMPLATES[doc.template].round1);
  return finalize({ ...p, review_id: doc.review_id, review_no: doc.review_no, doc_id: doc.doc_id, doc_no: doc.doc_no, review_round: 1 });
}

function stagesOf(doc: MockDoc): StageView[] {
  const review = db.reviews.get(doc.review_id);
  const skipped = (i: number) => isLowConfidence(doc) && !review?.payload.properties.length && i > 2 && i < REVIEW;
  return STAGES.map((name, i) => {
    let state: StageView['state'] = 'waiting';
    if (doc.status === 'registered') state = 'done';
    else if (doc.status === 'uploaded') state = i === 0 ? 'done' : 'waiting';
    else if (doc.status === 'rejected') state = i <= REVIEW && !skipped(i) ? 'done' : 'waiting';
    else if (i < doc.stageIndex) state = skipped(i) ? 'waiting' : 'done';
    else if (i === doc.stageIndex) state = doc.status === 'failed' ? 'failed' : 'running';
    return { name, state };
  });
}

function docView(doc: MockDoc): DocumentView {
  const review = db.reviews.get(doc.review_id);
  const last = doc.last_action_id ? db.actions.get(doc.last_action_id) : undefined;
  return {
    doc_id: doc.doc_id, doc_no: doc.doc_no, review_id: doc.review_id, review_no: doc.review_no, filename: doc.filename,
    supplier: doc.supplier, supplier_part_no: doc.supplier_part_no, status: doc.status,
    current_stage: doc.status === 'uploaded' ? 'upload' : (STAGES[doc.stageIndex] ?? null), stages: stagesOf(doc),
    review_round: review?.payload.review_round ?? 0, part_no: doc.part_no, failed_reason: doc.failed_reason,
    last_action: last ? last.view : null, duplicate_of: doc.duplicate_of, uploaded_at: doc.uploaded_at, updated_at: doc.updated_at
  };
}

function draftView(doc: MockDoc, review: MockReview): DraftView {
  const round = review.payload.review_round;
  return {
    ...review.payload,
    document: docView(doc),
    pending_edits: Object.fromEntries(Object.entries(review.pending).map(([k, e]) => [k, e.value])),
    pending_edits_stale: Object.values(review.pending).some((e) => e.round !== round)
  };
}

/* ---------------- 검토 payload 계산(서버 규칙의 최소 흉내) ---------------- */

const LEVEL_RANK = { ok: 0, warning: 1, error: 2 } as const;

/** 속성별 status, approve_blockers, allowed_actions를 다시 계산한다(lifecycle.py의 흉내) */
function finalize(p: ReviewPayload): ReviewPayload {
  const properties = p.properties.map((prop) => {
    let status: PropertyView['status'] = 'ok';
    for (const i of p.issues) if (i.prop_key === prop.prop_key && LEVEL_RANK[i.level] > LEVEL_RANK[status]) status = i.level;
    return { ...prop, status };
  });
  return {
    ...p,
    properties,
    approve_blockers: p.issues
      .filter(isBlocker)
      .map((i) => `${i.code}:${i.prop_key ?? '-'}`),
    allowed_actions: p.class.code && properties.length ? FULL_ACTIONS : CLASS_ONLY_ACTIONS
  };
}

function issue(stage: IssueView['stage'], level: IssueView['level'], code: string, propKey: string | null, message: string,
  data: Record<string, unknown> | null = null): IssueView {
  return { stage, level, code, prop_key: propKey, message, data };
}

function editProperty(prop: PropertyView, raw: Scalar): { prop: PropertyView; issues: IssueView[] } {
  const human = { source: 'override' as const, methods: ['human', 'code'] as PropertyView['methods'], confidence: 1, candidates: null };
  if (raw === null) {
    const issues = prop.required ? [issue('validate', 'error', 'missing_required', prop.prop_key, `필수 속성 ${prop.label}의 값이 없다`)] : [];
    return { prop: { ...prop, ...human, value: null, unit: null, raw_value: null, presence: 'stated_none' }, issues };
  }
  const text = String(raw).trim();
  const base = { ...prop, ...human, raw_value: text, presence: 'stated' as const };
  if (prop.datatype === 'concept') {
    const hit = prop.allowed.find((a) => a.code.toLowerCase() === text.toLowerCase() || a.label === text);
    if (hit) return { prop: { ...base, value: hit.code, unit: null }, issues: [] };
    return {
      prop: { ...base, value: null, unit: null },
      issues: [issue('validate', 'error', 'unresolved_concept', prop.prop_key, `${prop.label}을 개념 코드로 정하지 못했다(입력 ${text})`)]
    };
  }
  if (prop.datatype === 'decimal') {
    const m = /^(-?\d+(?:\.\d+)?)\s*([^\d\s].*)?$/.exec(text);
    const unit = m?.[2]?.trim() || prop.canonical_unit;
    if (!m) return { prop: { ...base, value: null, unit: null }, issues: [issue('validate', 'error', 'format', prop.prop_key, `${prop.label}이 숫자가 아니다`)] };
    if (unit !== prop.canonical_unit) {
      return { prop: { ...base, value: null, unit: null }, issues: [issue('normalize', 'error', 'unit_unconvertible', prop.prop_key, `${unit}을 ${prop.canonical_unit}로 바꿀 수 없다`)] };
    }
    return { prop: { ...base, value: Number(m[1]), unit }, issues: [] };
  }
  return { prop: { ...base, value: text, unit: null }, issues: [] };
}

function applyEdits(p: ReviewPayload, edits: Record<string, Scalar>, template: TemplateName): ReviewPayload {
  const edited = new Set(Object.keys(edits));
  const newIssues: IssueView[] = [];
  const properties = p.properties.map((prop) => {
    if (!(prop.prop_key in edits)) return prop;
    const r = editProperty(prop, edits[prop.prop_key] ?? null);
    newIssues.push(...r.issues);
    return r.prop;
  });
  let issues = [
    ...p.issues.filter((i) => !(i.prop_key && edited.has(i.prop_key) && ['extract', 'normalize', 'validate'].includes(i.stage))),
    ...newIssues
  ];
  let duplicates = p.duplicates;
  const resolved = TEMPLATES[template].resolved;
  const errorsLeft = issues.some(isBlocker);
  if (resolved && !errorsLeft) {
    duplicates = clone(resolved.duplicates);
    issues = [...issues.filter((i) => i.stage !== 'dedupe'), ...clone(resolved.issues.filter((i) => i.stage === 'dedupe'))];
  }
  return { ...p, properties, issues, duplicates };
}

function findClass(code: string, node: ClassNode = CLASS_TREE, trail: ClassNode[] = []): ClassNode[] | null {
  const here = [...trail, node];
  if (node.code === code) return here;
  for (const child of node.children) {
    const found = findClass(code, child, here);
    if (found) return found;
  }
  return null;
}

function setClass(p: ReviewPayload, code: string, template: TemplateName): ReviewPayload {
  const trail = findClass(code) ?? [];
  const after = TEMPLATES[template].afterSetClass;
  const base = !p.properties.length && after ? clone(after) : p;
  let properties = base.properties;
  let issues = base.issues.filter((i) => !CLEARED_ON_SET_CLASS.has(i.stage));
  if (!properties.length) {
    // 추출할 내용이 없는 문서(spec_07 등): 속성은 모두 not_found
    properties = TEMPLATES.spec03.round1.properties.map((prop) => ({
      ...prop, value: null, unit: null, raw_value: null, candidates: null, raw_text: null, block_id: null,
      presence: 'not_found' as const, confidence: 0, source: 'extracted' as const
    }));
    issues = properties.filter((x) => x.required).map((x) => issue('validate', 'error', 'missing_required', x.prop_key, `필수 속성 ${x.label}의 값이 없다`));
  }
  const leaf = trail[trail.length - 1];
  return {
    ...base,
    class: {
      ...p.class, code, label: leaf?.label ?? code, path: trail.map((n) => n.code), path_labels: trail.map((n) => n.label),
      candidates: p.class.candidates.filter((c) => c.code !== code)
    },
    properties,
    issues,
    duplicates: base.duplicates
  };
}

/* ---------------- 부품 ---------------- */

function displayOf(prop: PropertyView): string {
  if (prop.value === null) return '';
  if (prop.datatype === 'concept') return prop.allowed.find((a) => a.code === prop.value)?.label ?? String(prop.value);
  return prop.unit ? `${prop.value} ${prop.unit}` : String(prop.value);
}

function docRef(doc: MockDoc): PartView['documents'][number] {
  return { doc_id: doc.doc_id, doc_no: doc.doc_no, filename: doc.filename, review_id: doc.review_id, review_no: doc.review_no, linked_at: iso() };
}

function createPart(doc: MockDoc, p: ReviewPayload): PartView {
  const props = p.properties.filter((x) => x.value !== null);
  const labelBits = KEY_PROPS.map((k) => props.find((x) => x.prop_key === k)).filter((x): x is PropertyView => !!x)
    .map((x) => (x.datatype === 'decimal' ? `${x.value}${x.unit ?? ''}` : displayOf(x)));
  const part: PartView = {
    part_no: `P-${String(db.partSeq++).padStart(6, '0')}`,
    label: [p.class.label ?? '', ...labelBits].join(' ').trim(),
    class_code: p.class.code ?? '', class_label: p.class.label ?? '', path: p.class.path, path_labels: p.class.path_labels,
    values: props.map((x) => ({ prop_key: x.prop_key, label: x.label, datatype: x.datatype, value: x.value, unit: x.unit, display: displayOf(x) })),
    supplier_parts: doc.supplier && doc.supplier_part_no
      ? [{ supplier: doc.supplier, supplier_name: SUPPLIERS.find((s) => s.code === doc.supplier)?.name ?? doc.supplier, supplier_part_no: doc.supplier_part_no, source: 'input' }]
      : [],
    documents: [docRef(doc)], created_at: iso(), created_by_review: doc.review_id
  };
  db.parts.unshift(part);
  return part;
}

function approve(doc: MockDoc, p: ReviewPayload, req: ApproveIn): { partNo: string } | { issues: IssueView[] } {
  if (!p.allowed_actions.includes('approve')) {
    return { issues: [issue('review', 'error', 'invalid_decision', null, '추출 전에는 승인할 수 없다. 클래스를 지정하거나 반려한다')] };
  }
  if (p.approve_blockers.length) return { issues: p.issues.filter(isBlocker) };
  if (req.link_to) {
    const part = db.parts.find((x) => x.part_no === req.link_to);
    if (!part || doc.linkFailOnce) {
      doc.linkFailOnce = false;
      return { issues: [issue('reserve', 'error', 'link_not_found', null, `연결할 품번 ${req.link_to}이 없다`, { link_to: req.link_to })] };
    }
    const dup = p.duplicates.find((d) => d.part_no === req.link_to);
    if (dup && Object.keys(dup.conflicts).length && !req.accept_conflicts) {
      return { issues: [issue('reserve', 'error', 'link_conflict', null, `${req.link_to}과 핵심 속성이 다르다: ${Object.keys(dup.conflicts).join(', ')}`, { conflicts: dup.conflicts })] };
    }
    part.documents.push(docRef(doc));
    return { partNo: part.part_no };
  }
  const confirmed = p.duplicates.find((d) => d.verdict === 'confirmed');
  if (confirmed) {
    return { issues: [issue('reserve', 'error', 'duplicate_unresolved', null, `confirmed 후보 ${confirmed.part_no}가 있어 신규 등록할 수 없다. ${confirmed.part_no}에 연결하거나 반려한다`)] };
  }
  return { partNo: createPart(doc, p).part_no };
}

/* ---------------- 재개 작업(A-12·A-06·A-07·A-13, A-16) ---------------- */

const RUNNING_STAGE: Record<ActionKind, number> = { apply: STAGES.indexOf('validate'), class: STAGES.indexOf('extract'), approve: REGISTER, reject: REVIEW };

function startAction(doc: MockDoc, review: MockReview, kind: ActionKind, round: number, request: Record<string, unknown>): MockResponse {
  const actionId = `${doc.review_id}-r${round}`;
  const existing = db.actions.get(actionId);
  // 이중 클릭은 같은 작업을 돌려준다(이미 끝나 라운드가 넘어갔어도)
  if (existing && existing.view.kind === kind) return ok(existing.view, 200);
  if (round !== review.payload.review_round) {
    return fail(409, 'STALE_ROUND', `화면이 본 라운드(${round})가 현재 라운드(${review.payload.review_round})와 다릅니다. 새로 고쳐 주세요`,
      { review_round: round, current_round: review.payload.review_round });
  }
  if (existing) return fail(409, 'ACTION_EXISTS', `이 라운드(${round})에는 이미 ${existing.view.kind} 요청이 있습니다`, { action_id: actionId });
  if (doc.status !== 'in_review') return fail(409, 'INVALID_STATE', '검토 대기 상태가 아닙니다');
  const action: MockAction = {
    view: { action_id: actionId, review_id: doc.review_id, kind, status: 'queued', result: null, error: null },
    request,
    executeAt: now() + actionMs
  };
  db.actions.set(actionId, action);
  doc.status = 'processing';
  doc.stageIndex = RUNNING_STAGE[kind];
  doc.last_action_id = actionId;
  doc.updated_at = iso();
  return ok(action.view, 202);
}

function execute(action: MockAction): void {
  const doc = db.docs.find((d) => d.review_id === action.view.review_id);
  const review = doc && db.reviews.get(doc.review_id);
  if (!doc || !review) return;
  // 재개 값을 받을 때마다 reserve·register(+review) 단계 이슈를 비운다(6절 무효화 표)
  const p: ReviewPayload = { ...review.payload, issues: review.payload.issues.filter((i) => !CLEARED_ON_RESUME.has(i.stage)) };
  let next: ReviewPayload | null = null;
  let status: DocStatus = 'in_review';
  let partNo: string | null = null;
  let returned: IssueView[] = [];
  const req = action.request;
  switch (action.view.kind) {
    case 'apply':
      next = applyEdits(p, req.edits as Record<string, Scalar>, doc.template);
      break;
    case 'class':
      next = setClass(p, (req as unknown as SetClassIn).class_code, doc.template);
      break;
    case 'reject':
      status = 'rejected';
      break;
    case 'approve': {
      const r = approve(doc, review.payload, req as unknown as ApproveIn);
      if ('partNo' in r) {
        status = 'registered';
        partNo = r.partNo;
      } else {
        returned = r.issues;
        const fresh = r.issues.filter((i) => !p.issues.some((x) => x.code === i.code && x.prop_key === i.prop_key));
        next = { ...p, issues: [...p.issues, ...fresh] };
      }
      break;
    }
  }
  if (next) review.payload = finalize({ ...next, review_round: review.payload.review_round + 1 });
  doc.status = status;
  doc.stageIndex = status === 'registered' ? REGISTER : REVIEW;
  doc.part_no = partNo;
  doc.updated_at = iso();
  action.view = {
    ...action.view, status: 'done',
    result: { review_status: status, review_round: review.payload.review_round, part_no: partNo, returned_issues: returned }
  };
}

function tick(): void {
  db.docs.forEach(advance);
  for (const a of db.actions.values()) {
    if (a.view.status === 'done' || a.view.status === 'failed') continue;
    if (now() >= a.executeAt) execute(a);
    else if (now() >= a.executeAt - actionMs / 2) a.view = { ...a.view, status: 'running' };
  }
}

/* ---------------- 라우터 ---------------- */

type Handler = (body: RequestBody, params: string[], query: URLSearchParams) => MockResponse;

const docOf = (id: string) => db.docs.find((d) => d.doc_id === id);
const docOfReview = (id: string) => db.docs.find((d) => d.review_id === id);
const notFoundDoc = () => fail(404, 'DOCUMENT_NOT_FOUND', '문서를 찾을 수 없습니다');
const notFoundDraft = () => fail(404, 'DRAFT_NOT_FOUND', '검토 초안을 찾을 수 없습니다');

function page<T>(items: T[], query: URLSearchParams) {
  const size = Number(query.get('size') || 20);
  const pageNo = Number(query.get('page') || 1);
  return { items: items.slice((pageNo - 1) * size, pageNo * size), total: items.length, page: pageNo, size };
}

function withReview(params: string[], fn: (doc: MockDoc, review: MockReview) => MockResponse): MockResponse {
  const doc = docOfReview(params[0] ?? '');
  const review = doc && db.reviews.get(doc.review_id);
  return doc && review ? fn(doc, review) : notFoundDraft();
}

function descendants(code: string): Set<string> {
  const trail = findClass(code);
  const out = new Set<string>();
  const walk = (n: ClassNode) => { out.add(n.code); n.children.forEach(walk); };
  if (trail) walk(trail[trail.length - 1] as ClassNode);
  return out;
}

function countTree(node: ClassNode): ClassNode {
  const children = node.children.map(countTree);
  const own = db.parts.filter((p) => p.class_code === node.code).length;
  return { ...node, children, part_count: own + children.reduce((s, c) => s + c.part_count, 0) };
}

const summary = (p: PartView): PartSummary => ({
  part_no: p.part_no, label: p.label, class_code: p.class_code, class_label: p.class_label, path_labels: p.path_labels, created_at: p.created_at
});

function createDocument(body: RequestBody, opts: { failOnce?: boolean } = {}): MockResponse {
  const form = body instanceof FormData ? body : null;
  const file = form?.get('file');
  if (!(file instanceof File)) return fail(400, 'FILE_REQUIRED', '파일을 선택하세요');
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  if (!ALLOWED_EXT.includes(ext)) {
    return fail(415, 'UNSUPPORTED_FILE_TYPE', '지원하지 않는 형식입니다. md, txt, xlsx 파일만 올릴 수 있어요.', { filename: file.name });
  }
  if (file.size > MAX_BYTES) return fail(413, 'FILE_TOO_LARGE', `파일이 ${MAX_BYTES / 1_000_000}MB를 넘습니다`, { size_bytes: file.size });
  const supplier = (form?.get('supplier') as string | null) || null;
  if (supplier && !SUPPLIERS.some((s) => s.code === supplier)) {
    return fail(422, 'UNKNOWN_SUPPLIER', `협력사 코드 ${supplier}가 목록에 없습니다`, { supplier });
  }
  // 실제 서버는 SHA-256으로 같은 파일을 찾는다. 가짜 API는 이름과 크기로 흉내 낸다
  const sizeKey = `${file.name}|${file.size}`;
  const prev = db.docs.find((d) => d.sizeKey === sizeKey);
  const n = db.docSeq++;
  const doc: MockDoc = {
    doc_id: ulid(), doc_no: `doc-${String(n).padStart(4, '0')}`, review_id: ulid(), review_no: `rv-${String(n).padStart(4, '0')}`,
    filename: file.name, supplier, supplier_part_no: (form?.get('supplier_part_no') as string | null) || null, sizeKey,
    template: pickTemplate(file.name), status: 'uploaded', startedAt: null, fromIndex: 1, stageIndex: 0,
    failAt: opts.failOnce || /(^|[^-])fail/i.test(file.name.replace(/link-fail/gi, '')) ? STAGES.indexOf('extract') : null,
    failed_reason: null, part_no: null, uploaded_at: iso(), updated_at: iso(),
    duplicate_of: prev ? { doc_id: prev.doc_id, doc_no: prev.doc_no, filename: prev.filename, uploaded_at: prev.uploaded_at } : null,
    last_action_id: null, linkFailOnce: /link-fail/i.test(file.name)
  };
  db.docs.unshift(doc);
  return ok(docView(doc), 201);
}

const routes: [Method, RegExp, Handler][] = [
  ['POST', /^\/documents$/, (body) => createDocument(body)],
  ['POST', /^\/documents\/([^/]+)\/process$/, (_, [id]) => {
    const doc = docOf(id ?? '');
    if (!doc) return notFoundDoc();
    if (doc.status !== 'uploaded' && doc.status !== 'failed') return fail(409, 'INVALID_STATE', '지금 상태에서는 처리할 수 없습니다');
    doc.fromIndex = doc.status === 'failed' ? doc.stageIndex : 1; // 실패한 노드부터 이어 실행(registry retry)
    doc.status = 'processing';
    doc.failed_reason = null;
    doc.stageIndex = doc.fromIndex;
    doc.startedAt = now();
    doc.updated_at = iso();
    return ok(docView(doc), 202);
  }],
  ['GET', /^\/documents\/([^/]+)\/status$/, (_, [id]) => {
    const doc = docOf(id ?? '');
    return doc ? ok(docView(doc)) : notFoundDoc();
  }],
  ['GET', /^\/documents$/, (_, __, query) => {
    const status = query.get('status');
    return ok(page(db.docs.filter((d) => !status || d.status === status).map(docView), query));
  }],
  ['GET', /^\/drafts\/([^/]+)$/, (_, params) => withReview(params, (doc, review) => ok(draftView(doc, review)))],
  ['PATCH', /^\/drafts\/([^/]+)$/, (body, params) => withReview(params, (doc, review) => {
    const req = body as DraftEditsIn;
    if (doc.status !== 'in_review') return fail(409, 'INVALID_STATE', '검토 대기 상태가 아닙니다');
    if (req.review_round !== review.payload.review_round) {
      return fail(409, 'STALE_ROUND', `화면이 본 라운드(${req.review_round})가 현재 라운드(${review.payload.review_round})와 다릅니다. 새로 고쳐 주세요`);
    }
    const unknown = Object.keys(req.edits).filter((k) => !review.payload.properties.some((p) => p.prop_key === k));
    if (unknown.length) return fail(422, 'UNKNOWN_PROPERTY', `명세에 없는 속성입니다: ${unknown.join(', ')}`, { prop_keys: unknown });
    const pending = { ...review.pending };
    for (const [key, value] of Object.entries(req.edits)) pending[key] = { value, round: req.review_round };
    // "" = 저장 취소
    review.pending = Object.fromEntries(Object.entries(pending).filter(([, e]) => e.value !== ''));
    return ok(draftView(doc, review));
  })],
  ['POST', /^\/drafts\/([^/]+)\/apply$/, (body, params) => withReview(params, (doc, review) => {
    const req = body as ApplyIn;
    const existing = db.actions.get(`${doc.review_id}-r${req.review_round}`);
    if (!existing && !Object.keys(review.pending).length) return fail(409, 'NO_PENDING_EDITS', '반영할 저장분이 없습니다');
    const edits = Object.fromEntries(Object.entries(review.pending).map(([k, e]) => [k, e.value]));
    const res = startAction(doc, review, 'apply', req.review_round, { ...req, edits });
    if (res.status === 202) review.pending = {}; // 저장분을 작업에 담고 지운다(한 트랜잭션)
    return res;
  })],
  ['POST', /^\/drafts\/([^/]+)\/approve$/, (body, params) => withReview(params, (doc, review) => {
    const req = body as ApproveIn;
    const existing = db.actions.get(`${doc.review_id}-r${req.review_round}`);
    if (!existing && Object.keys(review.pending).length) {
      return fail(409, 'PENDING_EDITS', '반영하지 않은 저장분이 있습니다. 서버에 반영한 뒤 승인하세요', { prop_keys: Object.keys(review.pending) });
    }
    return startAction(doc, review, 'approve', req.review_round, { ...req });
  })],
  ['POST', /^\/drafts\/([^/]+)\/reject$/, (body, params) => withReview(params, (doc, review) => {
    const req = body as RejectIn;
    const res = startAction(doc, review, 'reject', req.review_round, { ...req, discarded_edits: review.pending });
    if (res.status === 202) review.pending = {};
    return res;
  })],
  ['POST', /^\/drafts\/([^/]+)\/class$/, (body, params) => withReview(params, (doc, review) => {
    const req = body as SetClassIn;
    if (!findClass(req.class_code)?.at(-1)?.leaf) return fail(422, 'NOT_LEAF_CLASS', `${req.class_code}는 리프 클래스가 아닙니다`);
    const res = startAction(doc, review, 'class', req.review_round, { ...req, discarded_edits: review.pending });
    if (res.status === 202) review.pending = {};
    return res;
  })],
  ['GET', /^\/actions\/([^/]+)$/, (_, [id]) => {
    const a = db.actions.get(id ?? '');
    return a ? ok(a.view) : fail(404, 'ACTION_NOT_FOUND', '작업을 찾을 수 없습니다');
  }],
  ['GET', /^\/parts$/, (_, __, query) => {
    const q = (query.get('q') || '').toLowerCase();
    const cls = query.get('class');
    const allowed = cls ? descendants(cls) : null;
    const items = db.parts
      .filter((p) => (!allowed || allowed.has(p.class_code)) && (!q || `${p.part_no} ${p.label}`.toLowerCase().includes(q)))
      .map(summary);
    return ok(page(items, query));
  }],
  ['GET', /^\/parts\/([^/]+)$/, (_, [id]) => {
    const p = db.parts.find((x) => x.part_no === id);
    return p ? ok(p) : fail(404, 'PART_NOT_FOUND', '부품을 찾을 수 없습니다');
  }],
  ['GET', /^\/parts\/([^/]+)\/export$/, (_, [id]) => {
    const p = db.parts.find((x) => x.part_no === id);
    if (!p) return fail(404, 'PART_NOT_FOUND', '부품을 찾을 수 없습니다');
    return ok({
      part_no: p.part_no, class_code: p.class_code,
      values: Object.fromEntries(p.values.map((v) => [v.prop_key, v.value])),
      supplier_parts: p.supplier_parts.map((s) => ({ supplier: s.supplier, supplier_part_no: s.supplier_part_no })),
      doc_ids: p.documents.map((d) => d.doc_id)
    });
  }],
  ['GET', /^\/suppliers$/, () => ok(SUPPLIERS)],
  ['GET', /^\/classes$/, () => ok([countTree(CLASS_TREE)])]
];

export async function handle(method: Method, url: string, body?: RequestBody): Promise<MockResponse> {
  if (latencyMs) await new Promise((r) => setTimeout(r, latencyMs));
  const [path = '', search = ''] = url.split('?');
  db.log.push({ method, path, body: body instanceof FormData ? '[FormData]' : body });
  tick();
  const query = new URLSearchParams(search);
  if (path.startsWith('/products')) return handleProducts(method, path, query);
  for (const [m, re, fn] of routes) {
    const match = m === method ? re.exec(path) : null;
    if (match) return fn(body, match.slice(1).map(decodeURIComponent), query);
  }
  return fail(404, 'NOT_FOUND', `${method} ${path} 경로가 없습니다 (${MOCK_MARKER})`);
}

/** 테스트용: 처리 단계를 건너뛰고 바로 검토 대기인 문서를 만든다. review_id를 돌려준다 */
export function seedReview(filename: string, opts: { supplier?: string; supplierPartNo?: string } = {}): string {
  const form = new FormData();
  form.append('file', new File([new Uint8Array(16)], filename));
  if (opts.supplier) form.append('supplier', opts.supplier);
  if (opts.supplierPartNo) form.append('supplier_part_no', opts.supplierPartNo);
  createDocument(form);
  const doc = db.docs[0] as MockDoc;
  doc.status = 'in_review';
  doc.stageIndex = REVIEW;
  db.reviews.set(doc.review_id, { payload: firstPayload(doc), pending: {} });
  return doc.review_id;
}
