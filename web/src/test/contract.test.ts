// 계약 예시와 가짜 API의 모든 응답이 contracts/registry_api.schema.json을 통과하는지, 9.2절 동작을 흉내 내는지 본다.
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { beforeEach, describe, expect, it } from 'vitest';
import type { ActionView, DocumentView, DraftView } from '../contract.gen';
import { advanceClock, handle, reset, seedReview, setActionDelay, setLatency } from '../api/mockServer';
import type { Method, RequestBody } from '../api/client';
import { assertMatches, type DefName } from './schema';

const examplesDir = join(__dirname, '../../../contracts/examples');

/** 경로 → 응답 모델. 배열 응답은 원소 모델 */
function defOf(method: Method, path: string, status: number): DefName | null {
  if (status >= 400) return 'ApiError';
  if (/^\/documents$/.test(path)) return method === 'POST' ? 'DocumentView' : 'DocumentPage';
  if (/^\/documents\/[^/]+\/(process|status)$/.test(path)) return 'DocumentView';
  if (/^\/drafts\/[^/]+$/.test(path)) return 'DraftView';
  if (/^\/drafts\/[^/]+\/(apply|approve|reject|class)$/.test(path)) return 'ActionView';
  if (/^\/actions\//.test(path)) return 'ActionView';
  if (/^\/parts$/.test(path)) return 'PartPage';
  if (/^\/parts\/[^/]+\/export$/.test(path)) return 'PartExport';
  if (/^\/parts\/[^/]+$/.test(path)) return 'PartView';
  if (path === '/suppliers') return 'SupplierView';
  if (path === '/classes') return 'ClassNode';
  return null;
}

/** 가짜 API를 부르고 응답을 스키마로 검사한다 */
async function call<T>(method: Method, path: string, body?: RequestBody): Promise<{ status: number; body: T }> {
  const res = await handle(method, path, body);
  const def = defOf(method, path.split('?')[0] ?? '', res.status);
  if (!def) throw new Error(`응답 모델을 모르는 경로: ${method} ${path}`);
  for (const item of Array.isArray(res.body) ? res.body : [res.body]) assertMatches(def, item);
  return res as { status: number; body: T };
}

const upload = (name: string, extra: Record<string, string> = {}) => {
  const form = new FormData();
  form.append('file', new File([new Uint8Array(32)], name));
  for (const [k, v] of Object.entries(extra)) form.append(k, v);
  return call<DocumentView>('POST', '/documents', form);
};
const round = (draft: DraftView) => ({ reviewer: 'kim', review_round: draft.review_round });
async function finish(action: ActionView) {
  advanceClock(5_000);
  return (await call<ActionView>('GET', `/actions/${action.action_id}`)).body;
}

beforeEach(() => {
  reset();
  setLatency(0);
  setActionDelay(600);
});

describe('계약 예시', () => {
  const files = readdirSync(examplesDir).filter((f) => f.endsWith('.json'));
  it.each(files)('%s가 스키마를 통과한다', (file) => {
    const def = file.split('.')[0] as DefName;
    assertMatches(def, JSON.parse(readFileSync(join(examplesDir, file), 'utf8')));
  });
});

describe('가짜 API (9.2절)', () => {
  it('spec_03: 업로드 → 8단계 → 저장 → 반영 → 확정 중복 연결 승인 → 부품 상세', async () => {
    expect((await call('GET', '/suppliers')).status).toBe(200);
    expect((await call('GET', '/classes')).status).toBe(200);

    const doc = (await upload('spec_03_bom_sts.txt')).body;
    expect(doc.status).toBe('uploaded');
    expect(doc.stages.map((s) => s.name)).toEqual(['upload', 'parse', 'map_class', 'extract', 'validate', 'dedupe', 'review', 'register']);
    expect((await call('POST', `/documents/${doc.doc_id}/process`)).status).toBe(202);
    advanceClock(20_000);
    const status = (await call<DocumentView>('GET', `/documents/${doc.doc_id}/status`)).body;
    expect(status.status).toBe('in_review');
    expect((await call('GET', '/documents?status=in_review')).status).toBe(200);

    let draft = (await call<DraftView>('GET', `/drafts/${doc.review_id}`)).body;
    expect(draft.review_round).toBe(1);
    expect(draft.approve_blockers).toEqual(['unresolved_concept:material', 'missing_required:strengthGrade']);

    draft = (await call<DraftView>('PATCH', `/drafts/${doc.review_id}`, { ...round(draft), edits: { material: 'SUS304', strengthGrade: 'A2-70' } })).body;
    expect(draft.pending_edits).toEqual({ material: 'SUS304', strengthGrade: 'A2-70' });
    expect(draft.review_round).toBe(1); // 저장은 라운드를 만들지 않는다

    const blocked = await call('POST', `/drafts/${doc.review_id}/approve`, round(draft));
    expect(blocked.status).toBe(409);
    expect((blocked.body as { error: { code: string } }).error.code).toBe('PENDING_EDITS');

    const apply = await call<ActionView>('POST', `/drafts/${doc.review_id}/apply`, round(draft));
    expect(apply.status).toBe(202);
    const again = await call<ActionView>('POST', `/drafts/${doc.review_id}/apply`, round(draft));
    expect(again.status).toBe(200); // 이중 클릭은 같은 작업
    expect(again.body.action_id).toBe(apply.body.action_id);
    const other = await call('POST', `/drafts/${doc.review_id}/approve`, round(draft));
    expect((other.body as { error: { code: string } }).error.code).toBe('ACTION_EXISTS');
    const applied = await finish(apply.body);
    expect(applied.result).toMatchObject({ review_status: 'in_review', review_round: 2, returned_issues: [] });

    const stale = await call('POST', `/drafts/${doc.review_id}/approve`, round(draft));
    expect((stale.body as { error: { code: string } }).error.code).toBe('STALE_ROUND');

    draft = (await call<DraftView>('GET', `/drafts/${doc.review_id}`)).body;
    expect(draft.review_round).toBe(2);
    expect(draft.approve_blockers).toEqual([]);
    expect(draft.pending_edits).toEqual({});
    expect(draft.duplicates[0]).toMatchObject({ part_no: 'B-10234', verdict: 'confirmed' });

    // 확정 중복을 신규로 승인하면 되돌아온다(duplicate_unresolved). 되돌아온 이슈는 승인을 막지 않는다
    const asNew = await finish((await call<ActionView>('POST', `/drafts/${doc.review_id}/approve`, round(draft))).body);
    expect(asNew.result?.review_status).toBe('in_review');
    expect(asNew.result?.returned_issues.map((i) => i.code)).toEqual(['duplicate_unresolved']);
    draft = (await call<DraftView>('GET', `/drafts/${doc.review_id}`)).body;
    expect(draft.review_round).toBe(3);
    expect(draft.issues.some((i) => i.code === 'duplicate_unresolved' && i.stage === 'reserve')).toBe(true);
    expect(draft.approve_blockers).toEqual([]);

    const linked = await finish((await call<ActionView>('POST', `/drafts/${doc.review_id}/approve`, { ...round(draft), link_to: 'B-10234' })).body);
    expect(linked.result).toMatchObject({ review_status: 'registered', part_no: 'B-10234' });
    const part = (await call<{ documents: unknown[] }>('GET', '/parts/B-10234')).body;
    expect(part.documents).toHaveLength(1);
    expect((await call('GET', '/parts/B-10234/export')).status).toBe(200);
    expect((await call('GET', '/parts?class=Bolt')).status).toBe(200);
  });

  it('저신뢰 매핑(spec_06): set_class·reject만 허용, 이 클래스로 진행 후 신규 등록', async () => {
    const rid = seedReview('spec_06_bolt_generic.md', { supplier: 'SupplierA' });
    let draft = (await call<DraftView>('GET', `/drafts/${rid}`)).body;
    expect(draft.allowed_actions).toEqual(['set_class', 'reject']);
    expect(draft.properties).toEqual([]);
    const done = await finish((await call<ActionView>('POST', `/drafts/${rid}/class`, { ...round(draft), class_code: 'HexBolt' })).body);
    expect(done.result?.review_status).toBe('in_review');
    draft = (await call<DraftView>('GET', `/drafts/${rid}`)).body;
    expect(draft.allowed_actions).toEqual(['approve', 'edit', 'set_class', 'reject']);
    expect(draft.issues.some((i) => i.code === 'low_confidence')).toBe(false);
    const reg = await finish((await call<ActionView>('POST', `/drafts/${rid}/approve`, round(draft))).body);
    expect(reg.result).toMatchObject({ review_status: 'registered', part_no: 'P-000001' });
    expect((await call('GET', '/parts/P-000001')).status).toBe(200);
  });

  it('클래스 없음(spec_07): 분류 없음 payload, 반려', async () => {
    const rid = seedReview('spec_07_not_a_part.txt');
    const draft = (await call<DraftView>('GET', `/drafts/${rid}`)).body;
    expect(draft.class).toMatchObject({ code: null, label: null, path: [], confidence: 0 });
    const rej = await finish((await call<ActionView>('POST', `/drafts/${rid}/reject`, { ...round(draft), reject_reason: 'NOT_PART' })).body);
    expect(rej.result?.review_status).toBe('rejected');
  });

  it('link-fail: 연결 승인이 한 번 되돌아오고(link_not_found) 다시 승인하면 등록', async () => {
    const rid = seedReview('spec_05_link-fail.xlsx', { supplier: 'SupplierB' });
    let draft = (await call<DraftView>('GET', `/drafts/${rid}`)).body;
    expect(draft.duplicates[0]).toMatchObject({ via: 'supplier_part_no', supplier_part_source: 'document' });
    const first = await finish((await call<ActionView>('POST', `/drafts/${rid}/approve`, { ...round(draft), link_to: 'B-10234' })).body);
    expect(first.result?.returned_issues.map((i) => i.code)).toEqual(['link_not_found']);
    draft = (await call<DraftView>('GET', `/drafts/${rid}`)).body;
    const second = await finish((await call<ActionView>('POST', `/drafts/${rid}/approve`, { ...round(draft), link_to: 'B-10234' })).body);
    expect(second.result?.review_status).toBe('registered');
  });

  it('업로드 검사: 형식 415, 크기 413, 모르는 협력사 422, 같은 파일이면 duplicate_of', async () => {
    expect((await upload('drawing.dwg')).status).toBe(415);
    const big = new FormData();
    big.append('file', new File([new Uint8Array(5_000_001)], 'big.txt'));
    expect((await call('POST', '/documents', big)).status).toBe(413);
    expect((await upload('spec_01_hexbolt_clean.md', { supplier: 'Nobody' })).status).toBe(422);
    const first = (await upload('spec_01_hexbolt_clean.md', { supplier: 'SupplierA' })).body;
    const second = (await upload('spec_01_hexbolt_clean.md', { supplier: 'SupplierA' })).body;
    expect(second.duplicate_of?.doc_id).toBe(first.doc_id);
  });

  it('처리 실패 후 다시 처리하면 실패한 단계부터 이어서 검토까지 간다', async () => {
    const doc = (await upload('spec_09_fail.txt')).body;
    await call('POST', `/documents/${doc.doc_id}/process`);
    advanceClock(20_000);
    let s = (await call<DocumentView>('GET', `/documents/${doc.doc_id}/status`)).body;
    expect(s.status).toBe('failed');
    expect(s.current_stage).toBe('extract');
    expect(s.failed_reason).toBeTruthy();
    await call('POST', `/documents/${doc.doc_id}/process`);
    advanceClock(20_000);
    s = (await call<DocumentView>('GET', `/documents/${doc.doc_id}/status`)).body;
    expect(s.status).toBe('in_review');
  });
});
