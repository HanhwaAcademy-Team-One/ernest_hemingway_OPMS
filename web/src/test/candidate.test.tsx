// 한 문서에서 나온 여러 후보의 표시(CR-012 5절·7.3절). 후보 표시는 서버 값 candidate·candidates·plan_state를 그리기만 한다.
// candidate가 null이면 어떤 화면도 후보 표시를 그리지 않는다('후보 1/1' 금지). 응답은 계약 예시(DocumentView.multi_candidate)를 고쳐 쓴다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import BatchModal from '../pages/BatchModal';
import { ToastProvider } from '../components/ui';
import type { CandidateInfo, DocumentPage, DocumentView, ReviewQueuePage as QueuePage, UploadBatchView } from '../contract.gen';
import ReviewPage from '../pages/ReviewPage';
import QueueView from '../pages/status/QueueView';
import StatusPage from '../pages/StatusPage';
import { TEST_REVIEWER, draftOf, example, presetReviewer, stubApi, type Reply } from './fetchStub';

const multi = example<DocumentView>('DocumentView.multi_candidate');
const info = multi.candidate as CandidateInfo;
const NO_CANDIDATE = /후보 \d+\/\d+/;
const tagOf = (no: number, count: number, label: string): CandidateInfo => ({ ...info, candidate_no: no, candidate_count: count, label });

const docPage = (items: DocumentView[]): Reply => ({ body: { items, total: items.length, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' });
/** 한 문서(doc_id 같음)의 후보 줄. 줄 키는 review_id라 줄마다 다르다 */
const rowOf = (no: number, extra: Partial<DocumentView> = {}): DocumentView => ({
  ...multi, status: 'uploaded', current_stage: null, review_round: 0, last_action: null, plan_state: 'confirmed',
  review_id: `01JC1A4M6P8R0T2W4Y6A8C0E${String(no).padStart(2, '0')}`, review_no: `rv-00${no}`,
  candidate: tagOf(no, 2, `부품 ${no}`), candidates: [], ...extra
});

describe('문서 현황의 후보 표시', () => {
  function renderStatus() {
    return render(<ToastProvider><MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter></ToastProvider>);
  }

  it('candidate가 있는 줄은 파일 이름 옆에 후보 n/N과 표시 이름을 보이고, null이면 후보 표시가 없다', async () => {
    const plain = { ...rowOf(9), candidate: null, doc_id: '01JC1A4K5N7Q9S1V3X5Z7B9D99', filename: 'single.md' };
    stubApi([['GET', /^\/documents\?/, [docPage([rowOf(1), rowOf(2), plain])]]]);
    renderStatus();
    const first = await screen.findByText('후보 1/2 · 부품 1');
    expect(first.closest('tr')).toHaveTextContent(multi.filename);
    expect(screen.getByText('후보 2/2 · 부품 2')).toBeInTheDocument();
    expect(within(screen.getByText('single.md').closest('tr') as HTMLElement).queryByText(NO_CANDIDATE)).toBeNull();
  });

  it('표시 이름은 텍스트로만 그린다(HTML을 해석하지 않는다)', async () => {
    const html = '<img src=x onerror=alert(1)>';
    stubApi([['GET', /^\/documents\?/, [docPage([rowOf(1, { candidate: tagOf(1, 2, html) })])]]]);
    const { container } = renderStatus();
    expect(await screen.findByText(`후보 1/2 · ${html}`)).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
  });

  it('같은 문서의 두 줄을 경고 없이 그리고, 한 줄의 처리 요청이 형제 줄을 시작 중으로 막지 않는다', async () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
    let release: () => void = () => {};
    const held = new Promise<void>((r) => { release = r; });
    const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } });
    const posts: string[] = [];
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      const path = url.replace(/^\/api\/v1/, '');
      if (init?.method === 'POST') {
        posts.push(path);
        await held; // 첫 요청을 붙잡아 '시작 중' 상태를 유지한다
        return json(rowOf(1, { status: 'processing' }), 202);
      }
      return json(path.includes('plan_state=') ? { items: [], total: 0, page: 1, size: 1 } : { items: [rowOf(1), rowOf(2)], total: 2, page: 1, size: 200 });
    });
    renderStatus();
    const row = (label: string) => screen.getByText(label).closest('tr') as HTMLElement;
    await screen.findByText('후보 1/2 · 부품 1');
    await userEvent.click(within(row('후보 1/2 · 부품 1')).getByRole('button', { name: '이 문서 처리' }));
    expect(within(row('후보 1/2 · 부품 1')).getByRole('button', { name: '이 문서 처리' })).toBeDisabled();
    expect(within(row('후보 2/2 · 부품 2')).getByRole('button', { name: '이 문서 처리' })).toBeEnabled();
    expect(posts).toHaveLength(1);
    release();
    await waitFor(() => expect(within(row('후보 1/2 · 부품 1')).getByRole('button', { name: '이 문서 처리' })).toBeEnabled());
    expect(errors).not.toHaveBeenCalled(); // 같은 doc_id의 두 줄이 콘솔 경고(중복 키 등) 없이 그려진다
    errors.mockRestore();
  });
});

describe('검토 대기 목록의 후보 표시', () => {
  it('candidate가 있는 줄만 파일 이름 옆에 후보 n/N · 표시 이름을 보인다', async () => {
    const base = example<QueuePage>('ReviewQueuePage.example');
    const [a, b] = base.items as [DocumentView, DocumentView];
    const withTag = { ...a, candidate: tagOf(2, 4, '플랜지볼트 M8') };
    stubApi([
      ['GET', /^\/review-queue/, [{ body: { ...base, items: [withTag, { ...b, candidate: null }] } satisfies QueuePage, def: 'ReviewQueuePage' }]],
      ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]
    ]);
    render(<MemoryRouter initialEntries={['/review']}><QueueView refreshKey={0} /></MemoryRouter>);
    const tag = await screen.findByText('후보 2/4 · 플랜지볼트 M8');
    expect(tag.closest('tr')).toHaveTextContent(a.filename);
    expect(screen.getAllByText(NO_CANDIDATE)).toHaveLength(1);
  });
});

describe('검토 화면의 후보 표시', () => {
  function open(candidate: CandidateInfo | null, candidates: DocumentView['candidates'] = []) {
    presetReviewer(TEST_REVIEWER);
    const draft = draftOf('spec03_round2');
    const first = draft.blocks[0]?.block_id as string;
    const document: DocumentView = { ...draft.document, candidate: candidate && { ...candidate, common_block_ids: [first] } };
    const calls = stubApi([
      ['GET', /^\/drafts\/[^/]+$/, [{ body: { ...draft, document }, def: 'DraftView' }]],
      ['GET', /^\/documents\/[^/]+\/status$/, [{ body: { ...multi, candidates }, def: 'DocumentView' }]],
      ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
      ['GET', /^\/reviews\/[^/]+\/history$/, [{
        body: { review_id: draft.review_id, review_no: draft.review_no, status: 'in_review', part_no: null, entries: [], omitted: 0 }, def: 'ReviewHistoryView'
      }]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={[`/review/${draft.review_id}`]}>
          <Routes><Route path="/review/:reviewId" element={<ReviewPage />} /></Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    return { calls, first, draft };
  }

  it('머리에 후보 n/N을 보이고, 공통 블록은 공통 표시와 함께 흐리게 그린다', async () => {
    const { first, draft } = open(tagOf(2, 4, '플랜지볼트 M8'));
    expect(await screen.findByText('후보 2/4 · 플랜지볼트 M8')).toBeInTheDocument();
    await screen.findByText('추출 속성 검증');
    const common = document.querySelector(`[data-block="${first}"]`) as HTMLElement;
    expect(within(common).getByText('공통')).toBeInTheDocument();
    const other = document.querySelector(`[data-block="${draft.blocks[1]?.block_id}"]`) as HTMLElement;
    expect(within(other).queryByText('공통')).toBeNull();
  });

  it('협력사 품번을 쓰지 않은 문서면 안내 문구를 보인다. 아니면 문구가 없다', async () => {
    open({ ...tagOf(1, 2, 'a'), supplier_part_no_withheld: true });
    expect(await screen.findByText(/협력사 품번\(업로드 입력값·문서 표기\)으로 중복을 찾지 않았습니다. 속성으로만 비교했습니다/)).toBeInTheDocument();
  });

  it('후보 표시와 안내는 candidate가 null이면 없고 A-03도 읽지 않는다', async () => {
    const { calls } = open(null);
    await screen.findByText('추출 속성 검증');
    expect(screen.queryByText(NO_CANDIDATE)).toBeNull();
    expect(screen.queryByText(/중복을 찾지 않았습니다/)).toBeNull();
    expect(screen.queryByText('공통')).toBeNull();
    expect(calls.filter((c) => c.path.endsWith('/status'))).toHaveLength(0);
  });

  it('A-03의 candidates가 2개 이상이면 후보 표(번호·표시 이름·상태·클래스·품번)와 각 행의 검토 화면 링크를 보인다', async () => {
    const { calls } = open({ ...info, supplier_part_no_withheld: false }, multi.candidates);
    const panel = await screen.findByRole('region', { name: '같은 문서의 후보' });
    const toggle = within(panel).getByRole('button', { name: /이 문서의 후보/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false'); // 기본은 접힘: 목록이 길어도 검토 내용을 밀어내지 않는다
    expect(within(panel).queryByRole('table')).toBeNull();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const table = within(panel);
    expect(calls.filter((c) => c.path.endsWith('/status'))).toHaveLength(1);
    const [c1, c2] = multi.candidates as [DocumentView['candidates'][number], DocumentView['candidates'][number]];
    const row1 = within(table.getByText(c1.label as string).closest('tr') as HTMLElement);
    expect(row1.getByText(c1.review_no)).toBeInTheDocument();
    expect(row1.getByText('검토 대기')).toBeInTheDocument();
    expect(row1.getByText(c1.class_code as string)).toBeInTheDocument();
    expect(row1.getByRole('link', { name: `${c1.review_no} 검토 화면` })).toHaveAttribute('href', `/review/${c1.review_id}`);
    const row2 = within(table.getByText(c2.label as string).closest('tr') as HTMLElement);
    expect(row2.getByText('업로드됨')).toBeInTheDocument();
    expect(row2.getAllByText('-').length).toBeGreaterThan(0); // 클래스·품번이 아직 없다
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(within(panel).queryByRole('table')).toBeNull(); // 다시 접으면 목록이 사라진다
  });

});

describe('묶음 창의 후보 표시', () => {
  const batch = example<UploadBatchView>('UploadBatchView.archive');
  const [m1, m2] = batch.documents as [DocumentView, DocumentView];

  function renderModal(documents: DocumentView[]) {
    stubApi([['GET', /^\/upload-batches\/[^/]+$/, [{ body: { ...batch, documents }, def: 'UploadBatchView' }]]]);
    render(<BatchModal batch={{ batch_id: batch.batch_id, kind: batch.kind, filename: batch.filename }} onClose={() => {}} />);
  }

  it('형제 줄에 후보 n/N을 붙이고, 개수는 파일 수 기준이며 검토 건 수를 따로 보인다', async () => {
    const siblings = [
      { ...m1, candidate: tagOf(1, 2, 'a') },
      { ...m1, review_id: `${m1.review_id.slice(0, -2)}XY`, review_no: 'rv-0099', candidate: tagOf(2, 2, 'b') },
      { ...m2, candidate: null }
    ];
    renderModal(siblings);
    const list = within(await screen.findByRole('list', { name: '묶음 문서' }));
    expect(list.getAllByText(NO_CANDIDATE).map((e) => e.textContent)).toEqual(['후보 1/2', '후보 2/2']);
    expect(screen.getByText('문서', { selector: 'dt' }).nextElementSibling).toHaveTextContent('2건 (파일 수 기준)');
    expect(screen.getByText('검토 건', { selector: 'dt' }).nextElementSibling).toHaveTextContent('3건');
  });

  it('후보가 없으면 후보 표시도 검토 건 줄도 없다', async () => {
    renderModal([m1, m2]);
    const list = within(await screen.findByRole('list', { name: '묶음 문서' }));
    expect(list.queryByText(NO_CANDIDATE)).toBeNull();
    expect(screen.queryByText('검토 건', { selector: 'dt' })).toBeNull();
  });
});
