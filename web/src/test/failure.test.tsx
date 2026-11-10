// 실패 화면(KAN-114 추가 기능 2). 실패 단계·오류는 서버 값(current_stage·failed_reason)을 그대로 보이고, 원문은 A-25,
// 결정 이력은 A-20(기록이 있을 때만)으로 보인다. 다시 처리(A-02)의 허용 여부는 서버가 정한다(409·429).
// 처리 현황에서 넘겨받은 줄로 여는 경로는 status.test가 본다. 여기서는 주소를 직접 열었을 때(A-03으로 읽음)를 본다
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ToastProvider } from '../components/ui';
import type { DocumentView, ReviewHistoryView, SourceTextView } from '../contract.gen';
import FailurePage from '../pages/FailurePage';
import { example, stubApi, type Call, type Reply } from './fetchStub';

const base = example<DocumentView>('DocumentView.spec03_in_review');
const failed: DocumentView = {
  ...base, status: 'failed', current_stage: 'validate', failed_reason: 'PartNoFormatUnrecorded: 품번 형식이 기록되지 않았습니다', last_action: null
};
const multi = example<DocumentView>('DocumentView.multi_candidate');
const source = example<SourceTextView>('SourceTextView.spec03');
const noHistory = (d: DocumentView): ReviewHistoryView => ({ review_id: d.review_id, review_no: d.review_no, status: d.status, part_no: null, entries: [], omitted: 0 });
const apiError = (status: number, code: string, message: string): Reply => ({ status, body: { error: { code, message, details: null } }, def: 'ApiError' });

interface Opts {
  doc?: DocumentView;
  reviewId?: string;
  history?: ReviewHistoryView;
  a02?: Reply[];
  a03?: Reply[];
}

async function openFailure({ doc = failed, reviewId = doc.review_id, history = noHistory(doc), a02 = [], a03 }: Opts = {}): Promise<Call[]> {
  const calls = stubApi([
    ['GET', /^\/documents\/[^/]+\/status$/, a03 ?? [{ body: doc, def: 'DocumentView' }]],
    ['GET', /^\/documents\/[^/]+\/source\/text$/, [{ body: { ...source, doc_id: doc.doc_id }, def: 'SourceTextView' }]],
    ['GET', /^\/reviews\/[^/]+\/history$/, [{ body: history, def: 'ReviewHistoryView' }]],
    ['POST', /^\/documents\/[^/]+\/process$/, a02]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/documents/${doc.doc_id}/failure?review=${reviewId}`]}>
        <Routes>
          <Route path="/documents/:docId/failure" element={<FailurePage />} />
          <Route path="/documents" element={<p>처리 현황 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  await screen.findByRole('heading', { name: '처리 실패' });
  return calls;
}
const box = () => within(screen.getByRole('region', { name: '실패 내용' }));

describe('실패 화면(KAN-114)', () => {
  it('주소를 직접 열면 A-03으로 읽어 실패 단계·오류·시각을 보이고, 텍스트 원본은 원문을 보인다', async () => {
    await openFailure();
    expect(box().getByText('5/8 정규화·검증')).toBeInTheDocument();
    expect(box().getByText(failed.failed_reason as string)).toBeInTheDocument();
    expect(box().getByText('실패', { selector: 'span' })).toBeInTheDocument();
    expect(await screen.findByText(source.lines[1] as string)).toBeInTheDocument();
    expect(screen.getByText(failed.filename)).toBeInTheDocument();
  });

  it('결정 기록이 없으면 검토 이력을 그리지 않고, 있으면 펼쳐 보인다', async () => {
    const calls = await openFailure();
    await waitFor(() => expect(calls.some((c) => c.path.endsWith('/history'))).toBe(true));
    expect(screen.queryByRole('region', { name: '검토 이력' })).toBeNull();
  });

  it('결정 기록이 있으면 검토 이력을 펼친 채로 보인다', async () => {
    const history = { ...example<ReviewHistoryView>('ReviewHistoryView.registered'), review_id: failed.review_id, status: 'failed' as const };
    await openFailure({ history });
    const panel = await screen.findByRole('region', { name: '검토 이력' });
    expect(within(panel).getByRole('button', { name: /검토 이력 4건/ })).toHaveAttribute('aria-expanded', 'true');
  });

  it('한 문서의 둘째 이후 후보면 후보 요약의 단계를 보이고, 오류 문장은 처리 현황에서 보라고 안내한다', async () => {
    const second = multi.candidates[1];
    if (!second) throw new Error('계약 예시에 후보 둘째 줄이 없다');
    const doc: DocumentView = {
      ...multi, status: 'in_review',
      candidates: multi.candidates.map((c) => (c.review_id === second.review_id ? { ...c, status: 'failed', current_stage: 'extract' } : c))
    };
    await openFailure({ doc, reviewId: second.review_id });
    expect(box().getByText('4/8 속성 추출')).toBeInTheDocument();
    expect(box().getByText('이 검토 건의 오류 내용은 처리 현황에서 파일명을 눌러 확인하세요')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '다시 처리' })).toBeInTheDocument();
  });

  it('스프레드시트 원본은 원문 대신 안내를 보이고 A-25를 부르지 않는다. 보관되지 않았으면 내려받기도 없다', async () => {
    const calls = await openFailure({ doc: { ...failed, source_kind: 'spreadsheet' } });
    expect(screen.getByText(/스프레드시트\(xlsx\) 원본은 원문 보기를 지원하지 않습니다/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '원본 내려받기' })).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith('/source/text'))).toBe(false);
  });

  it('PDF 원본은 PDF 안내를 보이고 A-25를 부르지 않는다', async () => {
    const calls = await openFailure({ doc: { ...failed, source_kind: 'pdf', filename: 'spec.pdf' } });
    expect(screen.getByText(/PDF 원본은 이 화면에서 원문 보기를 지원하지 않습니다/)).toBeInTheDocument();
    expect(screen.queryByText(/스프레드시트\(xlsx\)/)).toBeNull();
    expect(screen.getByRole('button', { name: '원본 내려받기' })).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith('/source/text'))).toBe(false);
  });

  it('원본이 보관되지 않은 문서는 원문·내려받기 없이 안내만 보인다', async () => {
    await openFailure({ doc: { ...failed, source_kind: null } });
    expect(screen.getByText('원본이 보관되지 않은 문서라 원문을 볼 수 없습니다.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '원본 내려받기' })).toBeNull();
  });

  it('다시 처리를 누르면 A-02를 한 번 부르고 처리 현황으로 돌아간다', async () => {
    const calls = await openFailure({ a02: [{ status: 202, body: { ...failed, status: 'processing' }, def: 'DocumentView' }] });
    await userEvent.click(screen.getByRole('button', { name: '다시 처리' }));
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual([`/documents/${failed.doc_id}/process`]);
    expect(screen.getByRole('status')).toHaveTextContent('다시 처리를 시작했습니다');
  });

  it('A-02가 거절하면 서버 문장을 보이고 화면에 남는다', async () => {
    const message = '처리 대기열이 가득 찼습니다';
    await openFailure({ a02: [apiError(429, 'QUEUE_FULL', message)] });
    await userEvent.click(screen.getByRole('button', { name: '다시 처리' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.queryByText('처리 현황 화면')).toBeNull();
  });

  it('이미 실패 상태가 아니면 안내를 보이고 다시 처리 단추가 없다', async () => {
    await openFailure({ doc: { ...failed, status: 'processing', failed_reason: null } });
    expect(box().getByText(/지금 실패 상태가 아닙니다/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '다시 처리' })).toBeNull();
  });

  it('A-03이 실패하면 서버 문장과 처리 현황 링크를 보인다', async () => {
    stubApi([['GET', /^\/documents\/[^/]+\/status$/, [apiError(404, 'DOCUMENT_NOT_FOUND', '문서를 찾을 수 없습니다')]]]);
    render(
      <MemoryRouter initialEntries={['/documents/01JBX3K7PZ8D2F4H6J8K0M2N99/failure?review=x']}>
        <Routes><Route path="/documents/:docId/failure" element={<FailurePage />} /></Routes>
      </MemoryRouter>
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('문서를 찾을 수 없습니다');
    expect(screen.getByRole('link', { name: '처리 현황' })).toHaveAttribute('href', '/documents');
  });
});

// PR 리뷰: 주소(문서·검토 건)가 바뀌면 화면을 새로 만든다. 넘겨받은 줄이 처음 값으로만 쓰여 이전 문서가 남지 않게
describe('실패 화면 주소 변경(PR 리뷰)', () => {
  it('넘겨받은 A를 보다가 B의 주소로 가면 B를 A-03으로 다시 읽어 보인다', async () => {
    const a: DocumentView = { ...failed, failed_reason: 'A의 오류' };
    const b: DocumentView = { ...failed, doc_id: '01JBX3K7PZ8D2F4H6J8K0M2NBB', review_id: '01JBX3K7Q2M4V8N6R1T5Y9W0BB', filename: 'b.md', failed_reason: 'B의 오류' };
    const calls = stubApi([
      ['GET', /^\/documents\/[^/]+\/status$/, [{ body: b, def: 'DocumentView' }]],
      ['GET', /^\/documents\/[^/]+\/source\/text$/, [{ body: source, def: 'SourceTextView' }]],
      ['GET', /^\/reviews\/[^/]+\/history$/, [{ body: noHistory(a), def: 'ReviewHistoryView' }]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={[{ pathname: `/documents/${a.doc_id}/failure`, search: `?review=${a.review_id}`, state: { doc: a } }]}>
          <Link to={`/documents/${b.doc_id}/failure?review=${b.review_id}`}>B로</Link>
          <Routes><Route path="/documents/:docId/failure" element={<FailurePage />} /></Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    expect(await box().findByText('A의 오류')).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith('/status'))).toBe(false); // A는 넘겨받은 줄로 그렸다
    await userEvent.click(screen.getByRole('link', { name: 'B로' }));
    expect(await box().findByText('B의 오류')).toBeInTheDocument();
    expect(box().queryByText('A의 오류')).toBeNull();
    expect(calls.filter((c) => c.path.endsWith('/status')).map((c) => c.path)).toEqual([`/documents/${b.doc_id}/status`]);
  });
});
