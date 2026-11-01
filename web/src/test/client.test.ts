// API 클라이언트의 요청 머리(BUG-006). 서버는 JSON 본문 쓰기에 application/json이 아니면 415를 낸다.
// JSON 쓰기는 늘 Content-Type: application/json을 붙이고, 업로드(FormData)는 붙이지 않으며(브라우저가 multipart 경계를 정한다),
// 본문 없는 처리 요청(A-02)은 본문도 머리도 보내지 않는다.
import { describe, expect, it, vi } from 'vitest';
import {
  applyDraft,
  approveDraft,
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
    expect(sent).toHaveLength(8);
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
