// 협력사 숨김(KAN-105). VITE_FEATURE_SUPPLIERS가 false면 협력사를 보이거나 입력받지 않고,
// 협력사 목록(A-14)을 부르지 않으며 요청에 supplier를 싣지 않는다. 켠 상태는 upload·queue·review 테스트가 본다.
// 대역에 /suppliers 경로가 없으므로 화면이 A-14를 부르면 테스트가 실패한다.
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { ActionView, ClassNode, DocumentView, PartExport, PartView, ReviewHistoryView, ReviewQueuePage as QueuePage } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import PartsPage from '../pages/PartsPage';
import ReviewPage from '../pages/ReviewPage';
import ReviewQueuePage from '../pages/ReviewQueuePage';
import UploadPage from '../pages/UploadPage';
import { draftOf, example, presetReviewer, stubApi, type Call, type Reply } from './fetchStub';

vi.hoisted(() => vi.stubEnv('VITE_FEATURE_SUPPLIERS', 'false'));

const classes: Reply = { body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' };
const suppliersCalled = (calls: Call[]) => calls.some((c) => c.path === '/suppliers');

describe('협력사 숨김(KAN-105)', () => {
  it('업로드: 협력사 칸·안내가 없고, A-14를 부르지 않으며 A-01에 supplier를 싣지 않는다', async () => {
    const doc: DocumentView = {
      ...example<DocumentView>('DocumentView.spec03_in_review'),
      filename: 'a.md', status: 'uploaded', current_stage: null, review_round: 0, last_action: null
    };
    const calls = stubApi([['POST', /^\/documents$/, [{ body: doc, def: 'DocumentView' }]]]);
    const { container } = render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/upload']}>
          <Routes>
            <Route path="/upload" element={<UploadPage />} />
            <Route path="/documents" element={<p>처리 현황 화면</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    await userEvent.upload(container.querySelector<HTMLInputElement>('#file-input') as HTMLInputElement, new File(['# 사양서'], 'a.md'));
    expect(await screen.findByText('a.md')).toBeInTheDocument();
    expect(screen.queryByText(/협력사/)).toBeNull(); // 안내 문구·머리 칸·선택 상자 모두 없다
    await userEvent.click(screen.getByRole('button', { name: /업로드 후 처리 시작/ }));
    await screen.findByText('처리 현황 화면');
    const form = calls.find((c) => c.method === 'POST' && c.path === '/documents')?.body as FormData;
    expect(form.has('supplier')).toBe(false);
    expect(form.has('supplier_part_no')).toBe(false);
    expect(suppliersCalled(calls)).toBe(false);
  });

  it('검토 대기: 협력사 필터·열이 없고, 주소의 supplier는 요청에 싣지 않으며 A-14를 부르지 않는다', async () => {
    const page = example<QueuePage>('ReviewQueuePage.example');
    const calls = stubApi([
      ['GET', /^\/review-queue/, [{ body: page, def: 'ReviewQueuePage' }]],
      ['GET', /^\/classes$/, [classes]]
    ]);
    render(<MemoryRouter initialEntries={['/review?supplier=SupplierB&order=newest']}><ReviewQueuePage /></MemoryRouter>);
    expect(await screen.findByText((page.items[0] as DocumentView).filename)).toBeInTheDocument();
    expect(calls.filter((c) => c.path.startsWith('/review-queue')).map((c) => c.path)).toEqual(['/review-queue?order=newest']);
    expect(screen.queryByLabelText('협력사')).toBeNull();
    expect(screen.queryByRole('columnheader', { name: '협력사' })).toBeNull();
    expect(suppliersCalled(calls)).toBe(false);
  });

  it('검토: 협력사 품번으로 찾음 문구와 연결 승인 창의 저장 체크가 없고, confirm_doc_supplier_part_no는 false로 보낸다', async () => {
    presetReviewer();
    const draft = draftOf('spec05_doc_supplier_part');
    const registered = example<ActionView>('ActionView.approve_registered');
    const history: ReviewHistoryView = {
      review_id: draft.review_id, review_no: draft.review_no, status: draft.document.status, part_no: null, entries: [], omitted: 0
    };
    const calls = stubApi([
      ['GET', /^\/drafts\/[^/]+$/, [{ body: draft, def: 'DraftView' }]],
      ['GET', /^\/classes$/, [classes]],
      ['GET', /^\/reviews\/[^/]+\/history$/, [{ body: history, def: 'ReviewHistoryView' }]],
      ['POST', /\/approve$/, [{ status: 202, body: registered, def: 'ActionView' }]],
      ['GET', /^\/actions\//, [{ body: registered, def: 'ActionView' }]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={[`/review/${draft.review_id}`]}>
          <Routes>
            <Route path="/review/:reviewId" element={<ReviewPage />} />
            <Route path="/parts/:partNo" element={<p>부품 상세 화면</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    const approve = await screen.findByRole('button', { name: '승인' });
    expect(screen.queryByText(/협력사 품번으로 찾음/)).toBeNull();
    await userEvent.click(approve);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByLabelText('문서의 협력사 품번을 마스터에 저장')).toBeNull();
    await userEvent.click(within(dialog).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(calls.find((c) => c.path.endsWith('/approve'))?.body).toMatchObject({ link_to: 'P-00000000001', confirm_doc_supplier_part_no: false });
  });

  it('부품 상세: 협력사 품번 칸이 없다(내보내기 JSON은 서버 값 그대로)', async () => {
    stubApi([
      ['GET', /^\/parts\/[^/?]+\/export$/, [{ body: example<PartExport>('PartExport.p00000000001'), def: 'PartExport' }]],
      ['GET', /^\/parts\/[^/?]+$/, [{ body: example<PartView>('PartView.p00000000001'), def: 'PartView' }]],
      ['GET', /^\/parts(\?|$)/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'PartPage' }]],
      ['GET', /^\/classes$/, [classes]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/parts/P-00000000001']}>
          <Routes>
            <Route path="/parts/:partNo" element={<PartsPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    expect(await screen.findByText('연결 문서')).toBeInTheDocument();
    expect(screen.queryByText('협력사 품번')).toBeNull();
    expect(screen.queryByText('연결된 협력사 품번이 없습니다.')).toBeNull();
    expect(screen.queryByText(/협력사 품번, 연결 문서/)).toBeNull(); // 머리 설명 문구
  });
});
