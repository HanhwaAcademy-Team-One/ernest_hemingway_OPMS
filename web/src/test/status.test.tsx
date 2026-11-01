// 문서 현황 화면(S-02)의 행 작업 버튼(CR-008 5.2절). 버튼은 서버가 준 status로만 보이고, 처리 여부의 판단은 서버(A-02의 409·429)가 한다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { DocumentPage, DocumentView } from '../contract.gen';
import StatusPage from '../pages/StatusPage';
import { example, stubApi, type Call, type Reply } from './fetchStub';

type Status = DocumentView['status'];
const base = example<DocumentView>('DocumentView.spec03_in_review');
const docOf = (n: number, status: Status, extra: Partial<DocumentView> = {}): DocumentView => ({
  ...base, doc_id: `01JBX3K7PZ8D2F4H6J8K0M2N${String(n).padStart(2, '0')}`, doc_no: `doc-00${n}`, filename: `spec_${n}.md`,
  status, ...extra
});
const STATUSES: Status[] = ['uploaded', 'failed', 'in_review', 'needs_review', 'rejected', 'registered'];
const docs = STATUSES.map((s, i) =>
  docOf(i + 1, s, s === 'failed' ? { failed_reason: '추출 실패' } : s === 'registered' ? { part_no: 'P-00000000001' } : {})
);
const page = (items: DocumentView[]): Reply => ({ body: { items, total: items.length, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' });

async function renderStatus(a02: Reply[]): Promise<Call[]> {
  const calls = stubApi([
    ['GET', /^\/documents\?/, [page(docs)]],
    ['POST', /^\/documents\/[^/]+\/process$/, a02]
  ]);
  render(
    <MemoryRouter initialEntries={['/documents']}>
      <StatusPage />
    </MemoryRouter>
  );
  await screen.findByText('spec_1.md');
  return calls;
}

const rowOf = (n: number) => screen.getByText(`spec_${n}.md`).closest('tr') as HTMLElement;
const lists = (calls: Call[]) => calls.filter((c) => c.method === 'GET' && c.path.startsWith('/documents?'));
const processes = (calls: Call[]) => calls.filter((c) => c.method === 'POST');

describe('문서 현황 행 작업(CR-008 D7)', () => {
  it('uploaded 행에만 처리 시작, failed 행에만 다시 처리가 있고 그 밖의 상태에는 둘 다 없다', async () => {
    await renderStatus([{ body: docs[0], def: 'DocumentView' }]);
    STATUSES.forEach((s, i) => {
      const row = within(rowOf(i + 1));
      expect(row.queryAllByRole('button', { name: '처리 시작' })).toHaveLength(s === 'uploaded' ? 1 : 0);
      expect(row.queryAllByRole('button', { name: '다시 처리' })).toHaveLength(s === 'failed' ? 1 : 0);
    });
  });

  it('처리 시작을 누르면 그 문서의 A-02를 한 번 부르고 목록을 다시 읽는다', async () => {
    const calls = await renderStatus([{ body: { ...docs[0], status: 'processing' }, def: 'DocumentView' }]);
    expect(lists(calls)).toHaveLength(1);
    await userEvent.click(within(rowOf(1)).getByRole('button', { name: '처리 시작' }));
    await waitFor(() => expect(lists(calls)).toHaveLength(2));
    expect(processes(calls).map((c) => c.path)).toEqual([`/documents/${docs[0]?.doc_id}/process`]);
  });

  it('다시 처리는 지금처럼 failed 문서의 A-02를 부른다', async () => {
    const calls = await renderStatus([{ body: { ...docs[1], status: 'processing' }, def: 'DocumentView' }]);
    await userEvent.click(within(rowOf(2)).getByRole('button', { name: '다시 처리' }));
    await waitFor(() => expect(lists(calls)).toHaveLength(2));
    expect(processes(calls).map((c) => c.path)).toEqual([`/documents/${docs[1]?.doc_id}/process`]);
  });

  it('A-02가 429면 서버 문장을 ErrorBanner로 보이고 목록은 다시 읽지 않는다', async () => {
    const message = '처리 대기열이 가득 찼습니다. 잠시 뒤 다시 시도해 주세요';
    const calls = await renderStatus([{ status: 429, body: { error: { code: 'QUEUE_FULL', message, details: null } }, def: 'ApiError' }]);
    await userEvent.click(within(rowOf(1)).getByRole('button', { name: '처리 시작' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('alert')).toHaveTextContent('429 QUEUE_FULL');
    expect(lists(calls)).toHaveLength(1);
  });
});
