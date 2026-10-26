// 브라우저 안에서 도는 가짜 FastAPI. 경로·요청·응답 형식은 "제품 등록 API 초안"을 그대로 따른다.
// 백엔드가 준비되면 이 파일은 지우지 않고 테스트용으로 남겨 둔다.
import { ONTOLOGY, TEMPLATES, pickTemplate, seedProducts } from './fixtures.js';

const STAGES = ['upload', 'parse', 'extract', 'map', 'validate'];
const STAGE_MS = 1500;
const ALLOWED_TYPES = ['pdf', 'xlsx', 'xls', 'csv'];
const LATENCY_MS = 250;

let db;
export function reset() {
  db = {
    nextDoc: 1020,
    nextProduct: 8,
    documents: [
      {
        document_id: 'D-1019', file_name: 'GB-12_감속기.pdf', file_type: 'pdf', size_bytes: 1830400,
        template: 'reducer_fail', status: 'failed', stageIndex: 2, startedAt: null,
        error: { stage: 'extract', code: 'TABLE_PARSE_FAILED', message: '2쪽 표를 읽지 못했습니다' },
        draft_id: null, product_id: null, created_at: '2026-10-24T17:40:00+09:00'
      },
      {
        document_id: 'D-1018', file_name: 'CP-2200_사양서.pdf', file_type: 'pdf', size_bytes: 990000,
        template: null, status: 'registered', stageIndex: 5, startedAt: null, error: null,
        draft_id: null, product_id: 'P-0007', created_at: '2026-10-20T14:03:00+09:00'
      }
    ],
    drafts: {},
    products: seedProducts()
  };
}
reset();

const now = () => new Date().toISOString().replace('Z', '+00:00');
const ok = (body, status = 200) => ({ status, body: structuredClone(body) });
const fail = (status, code, message, details) => ({ status, body: { error: { code, message, ...(details ? { details } : {}) } } });
const page = (items, query) => {
  const size = Number(query.get('size') || 20);
  const pageNo = Number(query.get('page') || 1);
  return { items: items.slice((pageNo - 1) * size, pageNo * size), total: items.length, page: pageNo, size };
};

/* ---------- 처리 시뮬레이션: 조회할 때마다 경과 시간으로 단계를 계산한다 ---------- */
function advance(doc) {
  if (doc.status !== 'processing') return;
  const idx = doc.fromIndex + Math.floor((Date.now() - doc.startedAt) / STAGE_MS);
  if (doc.template === 'reducer_fail' && idx > 2) {
    doc.status = 'failed';
    doc.stageIndex = 2;
    doc.error = { stage: 'extract', code: 'TABLE_PARSE_FAILED', message: '다시 실패: 2쪽 표를 읽지 못했습니다. 원본 파일을 확인하세요' };
    return;
  }
  if (idx >= STAGES.length) {
    doc.status = 'review';
    doc.stageIndex = STAGES.length;
    doc.draft_id = 'DR-' + doc.document_id.slice(2);
    db.drafts[doc.draft_id] = createDraft(doc);
    return;
  }
  doc.stageIndex = idx;
}

function stagesOf(doc) {
  return STAGES.map((name, i) => {
    let state = 'waiting';
    if (i < doc.stageIndex) state = 'done';
    else if (i === doc.stageIndex && doc.status === 'processing') state = 'running';
    else if (i === doc.stageIndex && doc.status === 'failed') state = 'failed';
    return { name, state };
  });
}
const currentStage = (doc) => STAGES[Math.min(doc.stageIndex, STAGES.length - 1)];

const docSummary = (doc) => ({
  document_id: doc.document_id, file_name: doc.file_name, status: doc.status,
  current_stage: currentStage(doc), draft_id: doc.draft_id, product_id: doc.product_id,
  error: doc.error, created_at: doc.created_at
});

/* ---------- 검토 초안 ---------- */
function createDraft(doc) {
  const t = TEMPLATES[doc.template];
  return {
    draft_id: 'DR-' + doc.document_id.slice(2),
    document_id: doc.document_id,
    status: 'review',
    source: { file_name: doc.file_name, lines: t.lines.map(([pageNo, text], i) => ({ line_id: 'L' + i, page: pageNo, text })) },
    ontology_class: ONTOLOGY[t.classId],
    attributes: t.attributes.map((a) => ({
      key: a.key, label: a.label, value: a.value, unit: a.unit, required: !!a.required,
      source_line_id: 'L' + a.line, confidence: a.confidence,
      _allowed: a.allowed_units || null, _numeric: !!a.numeric
    })),
    bom: structuredClone(t.bom),
    duplicates: structuredClone(t.duplicates),
    duplicate_decision: null
  };
}

function validate(draft) {
  const errors = [];
  for (const a of draft.attributes) {
    const v = a.value == null ? '' : String(a.value).trim();
    if (a.required && !v) errors.push({ attribute: a.key, code: 'REQUIRED_MISSING', message: '필수값 누락' });
    else if (v && a._numeric && Number.isNaN(Number(v))) errors.push({ attribute: a.key, code: 'NOT_A_NUMBER', message: '숫자만 입력' });
    else if (v && a._allowed && !a._allowed.includes((a.unit || '').trim()))
      errors.push({ attribute: a.key, code: 'INVALID_UNIT', message: `단위 오류: ${a._allowed.join(' 또는 ')}`, allowed_units: a._allowed });
  }
  return errors;
}

function draftView(draft) {
  const errors = validate(draft);
  const dupOk = draft.duplicates.length === 0 || draft.duplicate_decision === 'separate';
  const { attributes, ...rest } = draft;
  return {
    ...rest,
    attributes: attributes.map(({ _allowed, _numeric, ...a }) => a),
    validation: { errors },
    can_approve: errors.length === 0 && dupOk
  };
}

/* ---------- 제품 ---------- */
const productView = (p) => ({
  product_id: p.product_id, name: p.name, model_number: p.model_number, manufacturer: p.manufacturer,
  ontology_class: { id: ONTOLOGY[p.classId].id, label: ONTOLOGY[p.classId].label, path: ONTOLOGY[p.classId].path },
  attributes: p.attributes, bom: p.bom, source_document: p.source_document, registered_at: p.registered_at
});
const productSummary = (p) => ({
  product_id: p.product_id, name: p.name, model_number: p.model_number, manufacturer: p.manufacturer,
  category: ONTOLOGY[p.classId].category, class_label: ONTOLOGY[p.classId].label, registered_at: p.registered_at
});

/* ---------- 라우터 ---------- */
const routes = [
  ['POST', /^\/documents$/, (body) => {
    const file = body?.get?.('file');
    if (!file) return fail(400, 'FILE_REQUIRED', '파일을 선택하세요');
    const ext = file.name.split('.').pop().toLowerCase();
    if (!ALLOWED_TYPES.includes(ext))
      return fail(415, 'UNSUPPORTED_FILE_TYPE', '지원하지 않는 형식입니다. PDF, XLSX, XLS, CSV 파일만 올릴 수 있어요.', { file_name: file.name });
    const doc = {
      document_id: 'D-' + db.nextDoc++, file_name: file.name, file_type: ext, size_bytes: file.size,
      template: pickTemplate(file.name), status: 'uploaded', stageIndex: 1, startedAt: null, error: null,
      draft_id: null, product_id: null, created_at: now()
    };
    db.documents.unshift(doc);
    const { document_id, file_name, file_type, size_bytes, status, created_at } = doc;
    return ok({ document_id, file_name, file_type, size_bytes, status, created_at }, 201);
  }],
  ['POST', /^\/documents\/([^/]+)\/process$/, (body, [id]) => {
    const doc = db.documents.find((d) => d.document_id === id);
    if (!doc) return fail(404, 'DOCUMENT_NOT_FOUND', '문서를 찾을 수 없습니다');
    if (!['uploaded', 'failed'].includes(doc.status)) return fail(409, 'INVALID_STATE', '지금 상태에서는 처리할 수 없습니다');
    const from = body?.from_stage ? STAGES.indexOf(body.from_stage) : 1;
    doc.status = 'processing';
    doc.error = null;
    doc.fromIndex = Math.max(1, from);
    doc.stageIndex = doc.fromIndex;
    doc.startedAt = Date.now();
    return ok({ document_id: doc.document_id, status: doc.status, current_stage: currentStage(doc) }, 202);
  }],
  ['GET', /^\/documents\/([^/]+)\/status$/, (_, [id]) => {
    const doc = db.documents.find((d) => d.document_id === id);
    if (!doc) return fail(404, 'DOCUMENT_NOT_FOUND', '문서를 찾을 수 없습니다');
    advance(doc);
    return ok({ ...docSummary(doc), stages: stagesOf(doc), updated_at: now() });
  }],
  ['GET', /^\/documents$/, (_, __, query) => {
    db.documents.forEach(advance);
    const status = query.get('status');
    const items = db.documents.filter((d) => !status || d.status === status)
      .map((d) => ({ ...docSummary(d), stages: stagesOf(d) }));
    return ok(page(items, query));
  }],
  ['GET', /^\/drafts\/([^/]+)$/, (_, [id]) => {
    const draft = db.drafts[id];
    return draft ? ok(draftView(draft)) : fail(404, 'DRAFT_NOT_FOUND', '검토 초안을 찾을 수 없습니다');
  }],
  ['PATCH', /^\/drafts\/([^/]+)$/, (body, [id]) => {
    const draft = db.drafts[id];
    if (!draft) return fail(404, 'DRAFT_NOT_FOUND', '검토 초안을 찾을 수 없습니다');
    if (draft.status !== 'review') return fail(409, 'INVALID_STATE', '이미 처리된 초안입니다');
    for (const change of body?.attributes || []) {
      const a = draft.attributes.find((x) => x.key === change.key);
      if (!a) continue;
      if ('value' in change) a.value = change.value === '' ? null : change.value;
      if ('unit' in change) a.unit = change.unit;
    }
    if (body && 'duplicate_decision' in body) draft.duplicate_decision = body.duplicate_decision;
    return ok(draftView(draft));
  }],
  ['POST', /^\/drafts\/([^/]+)\/approve$/, (body, [id]) => {
    const draft = db.drafts[id];
    if (!draft) return fail(404, 'DRAFT_NOT_FOUND', '검토 초안을 찾을 수 없습니다');
    const view = draftView(draft);
    if (!view.can_approve) {
      const n = view.validation.errors.length;
      return fail(409, 'APPROVAL_BLOCKED', n ? `해결하지 않은 검증 오류가 ${n}건 있습니다` : '중복 후보에 대한 판단이 필요합니다',
        { errors: view.validation.errors });
    }
    const get = (k) => draft.attributes.find((a) => a.key === k)?.value;
    const product = {
      product_id: 'P-' + String(db.nextProduct++).padStart(4, '0'),
      name: get('name'), model_number: get('modelNumber'), manufacturer: get('manufacturer'),
      classId: draft.ontology_class.id, registered_at: now(),
      attributes: draft.attributes.filter((a) => !['name', 'modelNumber', 'manufacturer'].includes(a.key) && a.value != null)
        .map((a) => ({ key: a.key, label: a.label, value: a._numeric ? Number(a.value) : a.value, unit: a.unit })),
      bom: draft.bom,
      source_document: { document_id: draft.document_id, file_name: draft.source.file_name },
      approved_by: body?.reviewer
    };
    db.products.unshift(product);
    draft.status = 'approved';
    const doc = db.documents.find((d) => d.document_id === draft.document_id);
    doc.status = 'registered';
    doc.product_id = product.product_id;
    return ok({ product_id: product.product_id, document_id: doc.document_id, status: doc.status }, 201);
  }],
  ['POST', /^\/drafts\/([^/]+)\/reject$/, (body, [id]) => {
    const draft = db.drafts[id];
    if (!draft) return fail(404, 'DRAFT_NOT_FOUND', '검토 초안을 찾을 수 없습니다');
    if (!body?.reason) return fail(400, 'REASON_REQUIRED', '반려 사유를 고르세요');
    draft.status = 'rejected';
    const doc = db.documents.find((d) => d.document_id === draft.document_id);
    doc.status = 'rejected';
    doc.error = { stage: null, code: body.reason, message: body.memo || null };
    return ok({ document_id: doc.document_id, status: doc.status });
  }],
  ['GET', /^\/products$/, (_, __, query) => {
    const q = (query.get('q') || '').toLowerCase();
    const category = query.get('category');
    const items = db.products
      .filter((p) => (!category || ONTOLOGY[p.classId].category === category) && (!q || (p.name + p.model_number).toLowerCase().includes(q)))
      .map(productSummary);
    return ok(page(items, query));
  }],
  ['GET', /^\/products\/([^/]+)$/, (_, [id]) => {
    const p = db.products.find((x) => x.product_id === id);
    return p ? ok(productView(p)) : fail(404, 'PRODUCT_NOT_FOUND', '제품을 찾을 수 없습니다');
  }],
  ['GET', /^\/products\/([^/]+)\/export$/, (_, [id]) => {
    const p = db.products.find((x) => x.product_id === id);
    if (!p) return fail(404, 'PRODUCT_NOT_FOUND', '제품을 찾을 수 없습니다');
    const v = productView(p);
    return ok({ ...v, attributes: v.attributes.map(({ label, ...a }) => a) });
  }]
];

export async function handle(method, url, body) {
  await new Promise((r) => setTimeout(r, LATENCY_MS));
  const [path, search = ''] = url.split('?');
  const query = new URLSearchParams(search);
  for (const [m, re, fn] of routes) {
    const match = m === method && path.match(re);
    if (match) return fn(body, match.slice(1).map(decodeURIComponent), query);
  }
  return fail(404, 'NOT_FOUND', `${method} ${path} 경로가 없습니다`);
}
