// API 클라이언트의 요청 머리(BUG-006). 서버는 JSON 본문 쓰기에 application/json이 아니면 415를 낸다.
// JSON 쓰기는 늘 Content-Type: application/json을 붙이고, 업로드(FormData)는 붙이지 않으며(브라우저가 multipart 경계를 정한다),
// 본문 없는 처리 요청(A-02)은 본문도 머리도 보내지 않는다.
import { describe, expect, it, vi } from 'vitest';
import {
  applyDraft,
  approveDraft,
  decideProposal,
  decideSplit,
  getSplitProposal,
  listDocuments,
  listProposals,
  processDocument,
  rejectDraft,
  requestProposal,
  saveDraftEdits,
  searchParts,
  setDraftClass,
  recheckDraft,
  uploadBatch,
  uploadDocument
} from '../api/client';

interface Sent {
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

function captureFetch(): Sent[] {
  const sent: Sent[] = [];
  vi.stubGlobal('fetch', async (_url: string, init?: RequestInit) => {
    sent.push({
      method: init?.method ?? 'GET',
      headers: { ...((init?.headers as Record<string, string> | undefined) ?? {}) },
      body: init?.body
    });
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
  });
  return sent;
}

const anyBody = {} as never;

describe('API 클라이언트 요청 머리(BUG-006)', () => {
  it('JSON 본문 쓰기는 모두 Content-Type: application/json을 보낸다', async () => {
    const sent = captureFetch();
    await saveDraftEdits('R1', anyBody);
    await applyDraft('R1', anyBody);
    await approveDraft('R1', anyBody);
    await rejectDraft('R1', anyBody);
    await setDraftClass('R1', anyBody);
    await recheckDraft('R1', anyBody);
    await requestProposal('R1', anyBody);
    await searchParts(anyBody);
    await decideProposal('P1', anyBody); // CR-010 A-35
    expect(sent).toHaveLength(9);
    for (const s of sent) {
      expect(s.headers['Content-Type']).toBe('application/json');
      expect(typeof s.body).toBe('string');
    }
  });

  it('업로드는 FormData를 보내고 Content-Type을 직접 정하지 않는다', async () => {
    const sent = captureFetch();
    await uploadDocument(new File(['# x'], 'a.md'), { supplier: null, supplierPartNo: null });
    await uploadBatch({ archive: new File(['x'], 'a.zip'), supplier: null });
    expect(sent).toHaveLength(2);
    for (const s of sent) {
      expect(s.body).toBeInstanceOf(FormData);
      expect(s.headers['Content-Type']).toBeUndefined();
    }
  });

  it('본문 없는 처리 요청(A-02)은 본문과 Content-Type이 없다', async () => {
    const sent = captureFetch();
    await processDocument('D1');
    expect(sent[0]).toEqual({ method: 'POST', headers: {}, body: undefined });
  });
});

describe('제안 목록 질의(CR-010 A-33)', () => {
  it('status는 반복하고, 주지 않으면 빼며, 쪽·크기를 붙인다', async () => {
    const urls: string[] = [];
    vi.stubGlobal('fetch', async (url: string) => {
      urls.push(url);
      return new Response('{"items":[],"total":0,"page":1,"size":20}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    await listProposals();
    await listProposals({ status: ['draft', 'accepted'], page: 2, size: 50 });
    expect(urls.map((u) => u.replace(/^\/api\/v1/, ''))).toEqual([
      '/ontology-proposals', '/ontology-proposals?status=draft&status=accepted&page=2&size=50'
    ]);
  });
});

describe('분할 확인과 문서 목록 질의(CR-012 A-36·A-37·A-11)', () => {
  it('A-36은 GET, A-37은 JSON 본문에 Content-Type을 붙인다(BUG-006). 문서 id는 경로 조각으로 인코딩한다', async () => {
    const seen: { url: string; method: string; type: string | undefined }[] = [];
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      seen.push({ url: url.replace(/^\/api\/v1/, ''), method: init?.method ?? 'GET', type: (init?.headers as Record<string, string> | undefined)?.['Content-Type'] });
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    await getSplitProposal('D/1');
    await decideSplit('D1', { action: 'no_split', reviewer: 'kim' });
    expect(seen).toEqual([
      { url: '/documents/D%2F1/split', method: 'GET', type: undefined },
      { url: '/documents/D1/split', method: 'POST', type: 'application/json' }
    ]);
  });

  it('A-11은 plan_state=proposed 필터를 보낸다', async () => {
    const urls: string[] = [];
    vi.stubGlobal('fetch', async (url: string) => {
      urls.push(url.replace(/^\/api\/v1/, ''));
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    await listDocuments({ plan_state: 'proposed', size: 1 });
    expect(urls).toEqual(['/documents?plan_state=proposed&size=1']);
  });
});
