// 문서 현황 화면(S-02)의 행 작업 버튼(CR-008 5.2절). 버튼은 서버가 준 status로만 보이고, 처리 여부의 판단은 서버(A-02의 409·429)가 한다.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/ui';
import type { DocumentPage, DocumentView, ReviewQueuePage as ReviewQueuePageView, SplitProposalView, UploadBatchView } from '../contract.gen';
import FailurePage from '../pages/FailurePage';
import StatusPage from '../pages/StatusPage';
import { UploadQueueProvider } from '../pages/status/UploadQueue';
import { example, statusCounts, stubApi, type Call, type Reply } from './fetchStub';

type Status = DocumentView['status'];
const base = example<DocumentView>('DocumentView.spec03_in_review');
const docOf = (n: number, status: Status, extra: Partial<DocumentView> = {}): DocumentView => ({
  ...base, doc_id: `01JBX3K7PZ8D2F4H6J8K0M2N${String(n).padStart(2, '0')}`, doc_no: `doc-00${n}`, filename: `spec_${n}.md`,
  review_id: `01JBX3K7Q2M4V8N6R1T5Y9W0${String(n).padStart(2, '0')}`, review_no: `rv-00${n}`, // 줄 키가 review_id라 줄마다 다르다(CR-012)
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
// 목록 읽기. 분할 확인 대기 수만 읽는 요청(plan_state=proposed, CR-012)은 따로 센다
const lists = (calls: Call[]) => calls.filter((c) => c.method === 'GET' && c.path.startsWith('/documents?') && !c.path.includes('plan_state='));
const processes = (calls: Call[]) => calls.filter((c) => c.method === 'POST');
// 필터 패널의 '상태' 선택지(KAN-114, 상태 카드·표머리 드롭다운을 대신한다). 이름은 상태 글자, 개수는 설명(aria-describedby)이다
const facet = () => screen.getByRole('group', { name: '상태' });
const option = (label: string) => within(facet()).getByRole('radio', { name: label });

describe('문서 현황 행 작업(CR-008 D7)', () => {
  it('uploaded 행에만 처리 시작, failed 행에만 다시 처리가 있고 그 밖의 상태에는 둘 다 없다', async () => {
    await renderStatus([{ body: docs[0], def: 'DocumentView' }]);
    STATUSES.forEach((s, i) => {
      const row = within(rowOf(i + 1));
      expect(row.queryAllByRole('button', { name: '이 문서 처리' })).toHaveLength(s === 'uploaded' ? 1 : 0);
      expect(row.queryAllByRole('button', { name: '다시 처리' })).toHaveLength(s === 'failed' ? 1 : 0);
    });
  });

  it('처리 시작을 누르면 그 문서의 A-02를 한 번 부르고 목록을 다시 읽는다', async () => {
    const calls = await renderStatus([{ body: { ...docs[0], status: 'processing' }, def: 'DocumentView' }]);
    expect(lists(calls)).toHaveLength(1);
    await userEvent.click(within(rowOf(1)).getByRole('button', { name: '이 문서 처리' }));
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
    await userEvent.click(within(rowOf(1)).getByRole('button', { name: '이 문서 처리' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('alert')).toHaveTextContent('429 QUEUE_FULL');
    expect(lists(calls)).toHaveLength(1);
  });
});

// 묶음·원본(CR-006 5절 4). 묶음 칩·내려받기 아이콘·relative_path는 서버 값(batch·source_kind·relative_path)으로만 그린다
describe('문서 현황 묶음·원본(CR-006)', () => {
  const batchView = example<UploadBatchView>('UploadBatchView.archive');
  const member = batchView.documents[0] as DocumentView;
  const plain = docOf(9, 'uploaded', { source_kind: null });

  async function renderBatch(a27: Reply[]): Promise<Call[]> {
    const calls = stubApi([
      ['GET', /^\/documents\?/, [page([member, plain])]],
      ['GET', /^\/upload-batches\/[^/]+$/, a27]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/documents']}>
          <StatusPage />
        </MemoryRouter>
      </ToastProvider>
    );
    await screen.findByText(member.filename);
    return calls;
  }
  const memberRow = () => screen.getByText(member.filename).closest('tr') as HTMLElement;

  it('묶음 문서는 relative_path와 묶음 칩을 보이고, 원본 내려받기 아이콘은 source_kind가 있을 때만 있다', async () => {
    await renderBatch([{ body: batchView, def: 'UploadBatchView' }]);
    const row = within(memberRow());
    expect(row.getByText(member.relative_path as string)).toBeInTheDocument();
    expect(row.getByRole('button', { name: /supplier_a_2611\.zip/ })).toBeInTheDocument();
    expect(row.getByRole('button', { name: `${member.filename} 원본 내려받기` })).toBeInTheDocument();
    const other = within(screen.getByText(plain.filename).closest('tr') as HTMLElement);
    expect(other.queryByRole('button', { name: /원본 내려받기/ })).not.toBeInTheDocument();
    expect(other.queryByRole('button', { name: /\.zip/ })).not.toBeInTheDocument();
  });

  it('묶음 칩을 누르면 A-27로 문서 수, 건너뜀 목록(이유 표시 이름), 압축 원본 내려받기를 보인다', async () => {
    const calls = await renderBatch([{ body: batchView, def: 'UploadBatchView' }]);
    await userEvent.click(within(memberRow()).getByRole('button', { name: /supplier_a_2611\.zip/ }));
    const dialog = await screen.findByRole('dialog', { name: '묶음 supplier_a_2611.zip' });
    const view = within(dialog);
    const summary = await view.findByText('문서', { selector: 'dt' });
    expect(summary.nextElementSibling).toHaveTextContent('2건');
    expect(view.getByText('건너뜀', { selector: 'dt' }).nextElementSibling).toHaveTextContent('2건');
    const skipped = within(view.getByRole('list', { name: '건너뛴 항목' }));
    expect(skipped.getByText('__MACOSX/bolts/._hexbolt_m8.md')).toBeInTheDocument();
    expect(skipped.getByText('OS·숨김 파일')).toBeInTheDocument();
    expect(skipped.getByText('지원하지 않는 형식')).toBeInTheDocument();
    expect(view.getByRole('button', { name: '압축 원본 내려받기' })).toBeInTheDocument();
    expect(calls.filter((c) => c.path.startsWith('/upload-batches/')).map((c) => c.path)).toEqual([`/upload-batches/${batchView.batch_id}`]);
    await userEvent.click(view.getByRole('button', { name: '닫기' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('archive_stored가 false면(폴더 묶음) 압축 원본 내려받기가 없다', async () => {
    await renderBatch([{ body: { ...batchView, kind: 'folder', archive_stored: false }, def: 'UploadBatchView' }]);
    await userEvent.click(within(memberRow()).getByRole('button', { name: /supplier_a_2611\.zip/ }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('폴더');
    expect(within(dialog).queryByRole('button', { name: '압축 원본 내려받기' })).not.toBeInTheDocument();
  });

  it('A-27이 404 BATCH_NOT_FOUND면 창 안에 서버 문장을 보인다', async () => {
    const message = '묶음을 찾을 수 없습니다';
    await renderBatch([{ status: 404, body: { error: { code: 'BATCH_NOT_FOUND', message, details: null } }, def: 'ApiError' }]);
    await userEvent.click(within(memberRow()).getByRole('button', { name: /supplier_a_2611\.zip/ }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(message);
  });
});

// 목록(A-11)·처리 시작(A-02)의 순서와 개수. 응답을 늦추는 대역으로 순서를 테스트가 정한다(시간에 기대지 않는다)
describe('문서 현황 목록 순서·연타·전체 수', () => {
  const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } });
  const pageOf = (items: DocumentView[], total = items.length): DocumentPage => ({ items, total, page: 1, size: 200 });
  const gate = () => {
    let open: () => void = () => {};
    const wait = new Promise<void>((r) => { open = r; });
    return { wait, open };
  };

  it('처리 시작 뒤 늦게 도착한 이전 목록 응답이 처리 중 상태를 덮지 않고, 자동 갱신도 이어진다', async () => {
    const slow = gate();
    let n = 0;
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      const path = url.replace(/^\/api\/v1/, '');
      if (path === '/stats/status-counts') return json(statusCounts());
      if (path.includes('plan_state=')) return json(pageOf([])); // 분할 확인 대기 수(CR-012)는 목록 순서와 따로 센다
      if (path.endsWith('/process') && init?.method === 'POST') return json(docOf(1, 'processing'), 202);
      n += 1;
      if (n === 1) return json(pageOf([docOf(1, 'uploaded'), docOf(2, 'processing')]));
      if (n === 2) { await slow.wait; return json(pageOf([docOf(1, 'uploaded'), docOf(2, 'in_review')])); } // 새로고침: 늦게 온다
      return json(pageOf([docOf(1, 'processing'), docOf(2, 'in_review')]));
    });
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    await userEvent.click(screen.getByRole('button', { name: '새로고침' }));
    await userEvent.click(within(rowOf(1)).getByRole('button', { name: '이 문서 처리' }));
    await waitFor(() => expect(within(rowOf(1)).queryByRole('button', { name: '이 문서 처리' })).toBeNull());
    slow.open();
    await new Promise((r) => setTimeout(r, 50)); // 늦은 응답이 처리될 틈
    expect(within(rowOf(1)).queryByRole('button', { name: '이 문서 처리' })).toBeNull();
    expect(within(rowOf(1)).getByText('처리 중')).toBeInTheDocument(); // 상태 칩(KAN-114: 현재 단계 칸 삭제)
    expect(screen.getByText(/자동 갱신 중/)).toBeInTheDocument();
  });

  it('처리 시작을 연달아 눌러도 A-02는 한 번이고 오류 띠가 없다', async () => {
    const slow = gate();
    let state: Status = 'uploaded';
    let listCount = 0;
    const posts: number[] = [];
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      const path = url.replace(/^\/api\/v1/, '');
      if (path === '/stats/status-counts') return json(statusCounts());
      if (path.includes('plan_state=')) return json(pageOf([])); // 분할 확인 대기 수(CR-012)는 목록 순서와 따로 센다
      if (path.endsWith('/process') && init?.method === 'POST') {
        if (state !== 'uploaded') {
          posts.push(409);
          return json({ error: { code: 'INVALID_STATE', message: '지금 상태(processing)에서는 처리할 수 없습니다', details: null } }, 409);
        }
        state = 'processing';
        posts.push(202);
        return json(docOf(1, 'processing'), 202);
      }
      listCount += 1;
      if (listCount > 1) await slow.wait; // 처리 시작 뒤 다시 읽기가 늦다
      return json(pageOf([docOf(1, state)]));
    });
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    const start = within(rowOf(1)).getByRole('button', { name: '이 문서 처리' });
    await userEvent.click(start);
    await userEvent.click(start);
    expect(posts).toEqual([202]);
    expect(screen.queryByRole('alert')).toBeNull();
    slow.open();
    await waitFor(() => expect(within(rowOf(1)).queryByRole('button', { name: '이 문서 처리' })).toBeNull());
    expect(posts).toEqual([202]);
  });

  it('문서가 한 쪽보다 많으면 서버 total을 보이고 다음 쪽으로 갈 수 있다', async () => {
    const many = Array.from({ length: 3 }, (_, i) => docOf(i + 1, 'in_review')); // 행 수는 줄이고(그리기 시간) 서버 total만 쪽보다 크게
    const calls = stubApi([
      ['GET', /^\/documents\?.*page=2/, [{ body: { items: [docOf(201, 'registered')], total: 450, page: 2, size: 200 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?/, [{ body: pageOf(many, 450), def: 'DocumentPage' }]]
    ]);
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    expect(screen.getByText('표시 중: 3 / 450 문서')).toBeInTheDocument();
    expect(screen.getByText('총 450건')).toBeInTheDocument();
    expect(screen.queryByText(/상태별 수는/)).toBeNull(); // 상태별 수는 서버 값(A-39)이라 '이 쪽 기준' 안내가 없다
    await userEvent.click(screen.getByRole('button', { name: '다음' }));
    expect(await screen.findByText('spec_201.md')).toBeInTheDocument();
    expect(screen.getByText('표시 중: 1 / 450 문서')).toBeInTheDocument();
    expect(lists(calls).map((c) => c.path)).toEqual(['/documents?page=1&size=25', '/documents?page=2&size=25']);
  });
});

// 시작 대기(uploaded)는 서버가 대기열에 자리가 나면 자동으로 시작한다(KAN-96). 화면은 수를 따로 세고 진행을 보여 주기만 한다
describe('문서 현황 시작 대기(KAN-96)', () => {
  const render1 = async (lists: Reply[], a02: Reply[] = [], counts: Parameters<typeof statusCounts>[0] = {}): Promise<Call[]> => {
    const calls = stubApi([
      ['GET', /^\/stats\/status-counts$/, [{ body: statusCounts(counts), def: 'StatusCountsView' }]],
      ['GET', /^\/documents\?/, lists],
      ['POST', /^\/documents\/[^/]+\/process$/, a02]
    ]);
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    return calls;
  };

  it('시작 대기를 처리 중과 따로 센다', async () => {
    await render1([page([docOf(1, 'uploaded'), docOf(2, 'uploaded'), docOf(3, 'processing')])], [], { uploaded: 2, processing: 1 });
    expect(option('시작 대기')).toHaveAccessibleDescription('2');
    expect(option('처리 중')).toHaveAccessibleDescription('1');
  });

  it('시작 대기만 있어도 자동 갱신한다(행 안내 문구는 현재 단계 칸과 함께 없앴다, KAN-114)', async () => {
    await render1([page([docOf(1, 'uploaded')])]);
    expect(screen.getByText(/자동 갱신 중/)).toBeInTheDocument();
    expect(within(rowOf(1)).getByText('업로드됨')).toBeInTheDocument();
  });

  it('처리 시작이 409면(자동 시작이 먼저 시작했다) 오류 띠 없이 목록을 다시 읽는다', async () => {
    const calls = await render1(
      [page([docOf(1, 'uploaded')]), page([docOf(1, 'processing')])],
      [{ status: 409, body: { error: { code: 'INVALID_STATE', message: '지금 상태에서는 처리할 수 없습니다', details: null } }, def: 'ApiError' }]
    );
    await userEvent.click(within(rowOf(1)).getByRole('button', { name: '이 문서 처리' }));
    await waitFor(() => expect(within(rowOf(1)).queryByRole('button', { name: '이 문서 처리' })).toBeNull());
    expect(lists(calls)).toHaveLength(2);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});


// 상태 거르기(KAN-98). 거르기는 서버(A-11 status)가 하고, 필터 패널의 상태별 수는 늘 거르지 않은 목록에서 센다(KAN-114)
describe('문서 현황 상태 거르기(KAN-98)', () => {
  const reg = docOf(3, 'registered', { part_no: 'P-00000000001' });
  const all = [docOf(1, 'uploaded'), docOf(2, 'processing'), reg];
  const renderAt = async (path: string, filtered: Reply[], unfiltered: Reply[] = [page(all)], counts: Parameters<typeof statusCounts>[0] = { uploaded: 1, processing: 1, registered: 1 }): Promise<Call[]> => {
    const calls = stubApi([
      ['GET', /^\/stats\/status-counts$/, [{ body: statusCounts(counts), def: 'StatusCountsView' }]],
      ['GET', /^\/documents\?status=/, filtered],
      ['GET', /^\/documents\?/, unfiltered]
    ]);
    render(<MemoryRouter initialEntries={[path]}><StatusPage /></MemoryRouter>);
    await waitFor(() => expect(lists(calls).length).toBeGreaterThan(0));
    return calls;
  };
  const paths = (calls: Call[]) => lists(calls).map((c) => c.path);

  it('상태 선택지는 전체와 처리 순서의 상태이고, 고르면 표는 그 상태만 읽고 상태별 수는 전체를 센다', async () => {
    const calls = await renderAt('/documents', [page([reg])]);
    await screen.findByText('spec_1.md');
    expect(within(facet()).getAllByRole('radio').map((r) => r.getAttribute('aria-label')))
      .toEqual(['전체', '시작 대기', '처리 중', '검토 대기', '등록 완료', '반려', '실패']);
    expect(option('전체')).toBeChecked();
    expect(paths(calls)).toEqual(['/documents?page=1&size=25']); // 목록은 한 번만 읽는다
    await userEvent.click(option('등록 완료'));
    await waitFor(() => expect(screen.queryByText('spec_1.md')).toBeNull());
    expect(screen.getByText('spec_3.md')).toBeInTheDocument();
    expect(paths(calls).slice(1)).toEqual(['/documents?status=registered&page=1&size=25']); // 상태별 수는 A-39라 목록을 더 읽지 않는다
    expect(option('등록 완료')).toBeChecked();
    expect(option('전체')).toHaveAccessibleDescription('3');
    expect(option('시작 대기')).toHaveAccessibleDescription('1');
    expect(option('처리 중')).toHaveAccessibleDescription('1');
    expect(option('등록 완료')).toHaveAccessibleDescription('1');
    expect(screen.getByText('총 1건')).toBeInTheDocument(); // 표의 수는 걸러진 수
  });

  it('주소의 status로 첫 요청부터 거르고, 빈 목록이면 전체 보기로 거르기를 푼다', async () => {
    const calls = await renderAt('/documents?status=failed', [page([])]);
    expect(await screen.findByText('이 상태의 문서가 없습니다')).toBeInTheDocument();
    expect(option('실패')).toBeChecked();
    expect(paths(calls).slice(0, 1)).toEqual(['/documents?status=failed&page=1&size=25']);
    await userEvent.click(screen.getByRole('button', { name: '전체 보기' }));
    expect(await screen.findByText('spec_1.md')).toBeInTheDocument();
    expect(option('전체')).toBeChecked();
    expect(paths(calls).at(-1)).toBe('/documents?page=1&size=25');
  });

  it('끝난 상태로 걸러도 전체에 처리 중·시작 대기가 있으면 자동 갱신한다', async () => {
    await renderAt('/documents?status=registered', [page([reg])]);
    await screen.findByText('spec_3.md');
    expect(screen.getByText(/자동 갱신 중/)).toBeInTheDocument();
  });

  it('전체에도 처리 중·시작 대기가 없으면 자동 갱신하지 않는다', async () => {
    await renderAt('/documents?status=registered', [page([reg])], [page([reg])], { registered: 1 });
    await screen.findByText('spec_3.md');
    expect(screen.getByText('처리 중인 문서 없음')).toBeInTheDocument();
  });

  it('처리 중인 문서가 지금 쪽에 없어도 서버 건수로 자동 갱신한다', async () => {
    await renderAt('/documents?page=2', [], [page([reg])], { registered: 30, processing: 1 });
    await screen.findByText('spec_3.md');
    expect(await screen.findByText(/자동 갱신 중/)).toBeInTheDocument();
  });

  it('시작 대기가 모두 분할 확인 대기면 자동 갱신하지 않는다', async () => {
    const calls = stubApi([
      ['GET', /^\/stats\/status-counts$/, [{ body: statusCounts({ uploaded: 1 }), def: 'StatusCountsView' }]],
      ['GET', /^\/documents\?plan_state=proposed/, [{ body: { items: [], total: 1, page: 1, size: 1 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?/, [page([reg])]]
    ]);
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_3.md');
    await waitFor(() => expect(screen.getByText('처리 중인 문서 없음')).toBeInTheDocument());
    expect(calls.length).toBeGreaterThan(0);
  });

  it('주소의 쪽 번호로 읽고, 쪽을 넘기면 주소에 남는다', async () => {
    function Where() {
      const l = useLocation();
      return <output data-testid="page-where">{l.search}</output>;
    }
    const calls = stubApi([
      ['GET', /^\/documents\?plan_state=proposed/, [{ body: { items: [], total: 0, page: 1, size: 1 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?page=4/, [{ body: { items: [docOf(77, 'registered', { part_no: 'P-00000000001' })], total: 100, page: 4, size: 25 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?page=3/, [{ body: { items: [reg], total: 100, page: 3, size: 25 } satisfies DocumentPage, def: 'DocumentPage' }]]
    ]);
    render(<MemoryRouter initialEntries={['/documents?page=3']}><StatusPage /><Where /></MemoryRouter>);
    await screen.findByText('spec_3.md');
    expect(paths(calls)[0]).toBe('/documents?page=3&size=25');
    await userEvent.click(screen.getByRole('button', { name: '다음' }));
    await screen.findByText('spec_77.md');
    expect(screen.getByTestId('page-where').textContent).toBe('?page=4');
  });

  it('보던 쪽이 비면 마지막 쪽으로 간다', async () => {
    const calls = stubApi([
      ['GET', /^\/documents\?plan_state=proposed/, [{ body: { items: [], total: 0, page: 1, size: 1 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?page=3/, [{ body: { items: [], total: 30, page: 3, size: 25 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?page=2/, [{ body: { items: [reg], total: 30, page: 2, size: 25 } satisfies DocumentPage, def: 'DocumentPage' }]]
    ]);
    render(<MemoryRouter initialEntries={['/documents?page=3']}><StatusPage /></MemoryRouter>);
    expect(await screen.findByText('spec_3.md')).toBeInTheDocument();
    expect(paths(calls)).toEqual(['/documents?page=3&size=25', '/documents?page=2&size=25']);
  });

  it('다른 쪽을 보다가 상태를 고르면 1쪽부터 읽는다', async () => {
    const many = Array.from({ length: 3 }, (_, i) => docOf(i + 1, 'in_review'));
    const calls = stubApi([
      ['GET', /^\/documents\?status=/, [page([docOf(4, 'registered', { part_no: 'P-00000000001' })])]],
      ['GET', /^\/documents\?page=2/, [{ body: { items: [docOf(201, 'registered', { part_no: 'P-00000000001' })], total: 450, page: 2, size: 200 } satisfies DocumentPage, def: 'DocumentPage' }]],
      ['GET', /^\/documents\?/, [{ body: { items: many, total: 450, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' }]]
    ]);
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    await userEvent.click(screen.getByRole('button', { name: '다음' }));
    await screen.findByText('spec_201.md');
    await userEvent.click(option('등록 완료'));
    expect(await screen.findByText('spec_4.md')).toBeInTheDocument();
    expect(paths(calls)).toContain('/documents?status=registered&page=1&size=25');
  });
});

// 분할 확인(CR-012 v1.4). 표시는 서버 값 plan_state와 A-11 plan_state=proposed의 total만 본다
describe('문서 현황의 분할 확인(CR-012)', () => {
  const table = example<SplitProposalView>('SplitProposalView.spec09_table_rows');
  const multi = example<DocumentView>('DocumentView.multi_candidate');
  const pending = (extra: Partial<DocumentView> = {}): DocumentView => ({
    ...multi, doc_id: table.doc_id, filename: table.filename, status: 'uploaded', current_stage: null, review_round: 0, last_action: null,
    plan_state: 'proposed', candidate: null, candidates: [], ...extra
  });
  const pageOf = (items: DocumentView[], total = items.length): Reply => ({ body: { items, total, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' });
  const apiError = (status: number, code: string, message: string): Reply => ({ status, body: { error: { code, message, details: null } }, def: 'ApiError' });

  function renderStatus(routes: Parameters<typeof stubApi>[0]) {
    const calls = stubApi(routes);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/documents']}>
          <Routes>
            <Route path="/documents" element={<StatusPage />} />
            <Route path="/documents/:docId/split" element={<p>분할 확인 화면</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    return calls;
  }

  it('plan_state가 proposed인 줄에 분할 확인 필요 배지와 분할 확인 버튼을 그리고, 이 문서 처리는 그리지 않는다', async () => {
    renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [pageOf([pending()], 3)]],
      ['GET', /^\/documents\?/, [pageOf([pending(), { ...pending(), doc_id: '01JC1A4K5N7Q9S1V3X5Z7B9D77', review_id: '01JC1A4M6P8R0T2W4Y6A8C0E77', filename: 'plain.md', plan_state: null }])]]
    ]);
    const row = within((await screen.findByText(table.filename)).closest('tr') as HTMLElement);
    expect(row.getByText('분할 확인 필요')).toBeInTheDocument();
    expect(row.queryByRole('button', { name: '이 문서 처리' })).toBeNull();
    expect(row.getByRole('link', { name: '분할 확인' })).toHaveAttribute('href', `/documents/${table.doc_id}/split`);
    expect(row.getByRole('link', { name: table.filename })).toHaveAttribute('href', `/documents/${table.doc_id}/split`); // 파일명도 분할 확인으로(KAN-114)
    const plain = within(screen.getByText('plain.md').closest('tr') as HTMLElement);
    expect(plain.getByRole('button', { name: '이 문서 처리' })).toBeInTheDocument();
    expect(plain.queryByText('분할 확인 필요')).toBeNull();
  });

  it('목록 위에 확인 대기 문서 수를 보인다(A-11 plan_state=proposed의 total). 0이면 줄이 없다', async () => {
    const calls = renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [pageOf([], 3)]],
      ['GET', /^\/documents\?/, [pageOf([pending()])]]
    ]);
    expect(await screen.findByText(/분할 확인이 필요한 문서 3건/)).toBeInTheDocument();
    expect(calls.map((c) => c.path)).toContain('/documents?plan_state=proposed&size=1');
  });

  it('확인 대기가 0건이면 안내 줄이 없다', async () => {
    renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [pageOf([], 0)]],
      ['GET', /^\/documents\?/, [pageOf([{ ...pending(), plan_state: null }])]]
    ]);
    await screen.findByText(table.filename);
    expect(screen.queryByText(/분할 확인이 필요한 문서/)).toBeNull();
  });

  it('A-02가 409 SPLIT_CONFIRM_REQUIRED면 서버 문장을 보이고, 다시 읽은 줄의 분할 확인 링크로 갈 수 있다', async () => {
    const message = '분할 확인이 필요한 문서입니다';
    renderStatus([
      ['POST', /\/process$/, [apiError(409, 'SPLIT_CONFIRM_REQUIRED', message)]],
      ['GET', /^\/documents\?plan_state=proposed/, [pageOf([], 1)]],
      ['GET', /^\/documents\?/, [pageOf([{ ...pending(), plan_state: null }]), pageOf([pending()])]]
    ]);
    await userEvent.click(within((await screen.findByText(table.filename)).closest('tr') as HTMLElement).getByRole('button', { name: '이 문서 처리' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    await userEvent.click(await screen.findByRole('link', { name: '분할 확인' }));
    expect(await screen.findByText('분할 확인 화면')).toBeInTheDocument();
  });

  it('분할 확인 대기 문서만 있으면 자동 갱신하지 않는다(사람이 확인해야 움직인다)', async () => {
    renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [pageOf([], 1)]],
      ['GET', /^\/documents\?/, [pageOf([pending()])]]
    ]);
    await screen.findByText(table.filename);
    await waitFor(() => expect(screen.getByText('처리 중인 문서 없음')).toBeInTheDocument());
  });

  it('2초 갱신은 목록만 다시 읽고 확인 대기 수는 읽지 않는다. 새로고침은 둘 다 읽는다', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const calls = renderStatus([
        ['GET', /^\/documents\?plan_state=proposed/, [pageOf([], 1)]],
        ['GET', /^\/documents\?/, [pageOf([{ ...pending(), plan_state: null }])]]
      ]);
      const counts = () => ({
        list: calls.filter((c) => c.path.startsWith('/documents?') && !c.path.includes('plan_state=')).length,
        pending: calls.filter((c) => c.path.includes('plan_state=')).length
      });
      await screen.findByText(table.filename);
      expect(counts()).toEqual({ list: 1, pending: 1 });
      await vi.advanceTimersByTimeAsync(4100); // 시작 대기 문서가 있어 자동 갱신 중
      expect(counts().list).toBeGreaterThanOrEqual(3);
      expect(counts().pending).toBe(1);
      await userEvent.click(screen.getByRole('button', { name: '새로고침' }));
      await waitFor(() => expect(counts().pending).toBe(2));
    } finally {
      vi.useRealTimers();
    }
  });
});

// 필터 패널(KAN-114). 접고 펴기만 하고, 접어도 고른 상태와 표는 그대로다
describe('문서 현황 필터 패널(KAN-114)', () => {
  it('접으면 펴기 단추만 남고 표는 그대로이며, 다시 펴면 고른 상태가 남아 있다', async () => {
    stubApi([
      ['GET', /^\/documents\?status=/, [page([docOf(6, 'registered', { part_no: 'P-00000000001' })])]],
      ['GET', /^\/documents\?/, [page(docs)]]
    ]);
    render(<MemoryRouter initialEntries={['/documents?status=registered']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_6.md');
    await userEvent.click(screen.getByRole('button', { name: '필터 접기' }));
    expect(screen.queryByRole('group', { name: '상태' })).toBeNull();
    expect(screen.getByText('spec_6.md')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '필터 펴기' }));
    expect(option('등록 완료')).toBeChecked();
  });
});

// 업로드 대기열(KAN-114 추가 기능 1). 머리의 단추·화면에 끌어다 놓기로 쌓고 보기 위에 보인다. 파일 고르기·올리기의 세부는 upload.test가 본다
describe('문서 현황 업로드 대기열(KAN-114)', () => {
  const renderAt = async (path: string, a01: Reply[] = []): Promise<Call[]> => {
    const calls = stubApi([
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
      ['POST', /^\/documents$/, a01],
      ['GET', /^\/documents\?/, [page(docs)]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <StatusPage />
        </MemoryRouter>
      </ToastProvider>
    );
    await screen.findByText('spec_1.md');
    return calls;
  };
  const queueBox = () => screen.queryByRole('region', { name: '업로드 대기열' });

  it('처음에는 대기열이 없고, 파일을 고르면 보기 전환 위에 나타난다', async () => {
    const calls = await renderAt('/documents');
    expect(queueBox()).toBeNull();
    expect(calls.some((c) => c.path === '/suppliers')).toBe(false);
    await userEvent.upload(document.querySelector('#file-input') as HTMLInputElement, new File(['# 사양서'], 'new.md'));
    const box = await screen.findByRole('region', { name: '업로드 대기열' });
    const tabs = screen.getByRole('tablist', { name: '보기' });
    expect(box.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('화면 어디에 끌어다 놓아도 대기열에 더한다', async () => {
    await renderAt('/documents');
    fireEvent.drop(screen.getByRole('group', { name: '상태' }), { dataTransfer: { files: [new File(['# 사양서'], 'dropped.md')], types: ['Files'] } });
    expect(await screen.findByText('dropped.md')).toBeInTheDocument();
  });

  it('모두 올리면 대기열이 사라지고 지금 보기를 다시 읽는다', async () => {
    const calls = await renderAt('/documents', [{ body: docOf(9, 'uploaded'), def: 'DocumentView' }]);
    await userEvent.upload(document.querySelector('#file-input') as HTMLInputElement, new File(['# 사양서'], 'new.md'));
    const before = lists(calls).length;
    await userEvent.click(await screen.findByRole('button', { name: /업로드 후 처리 시작/ }));
    await waitFor(() => expect(queueBox()).toBeNull());
    await waitFor(() => expect(lists(calls).length).toBeGreaterThan(before));
  });
});

// 보기 전환(KAN-114). 문서·검토 대기 보기를 주소 view로 고르고, 보기마다 자기 목록만 읽는다
describe('문서 현황 보기 전환(KAN-114)', () => {
  const queuePage = example<ReviewQueuePageView>('ReviewQueuePage.example');
  const where = () => screen.getByTestId('where').textContent;
  function Where() {
    const { pathname, search } = useLocation();
    return <output data-testid="where">{pathname + search}</output>;
  }
  const renderAt = async (path: string): Promise<Call[]> => {
    const calls = stubApi([
      ['GET', /^\/review-queue/, [{ body: queuePage, def: 'ReviewQueuePage' }]],
      ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
      ['GET', /^\/documents\?/, [page(docs)]]
    ]);
    render(<MemoryRouter initialEntries={[path]}><Where /><StatusPage /></MemoryRouter>);
    return calls;
  };
  const view = (name: string) => within(screen.getByRole('tablist', { name: '보기' })).getByRole('tab', { name });
  const queueReads = (calls: Call[]) => calls.filter((c) => c.path.startsWith('/review-queue'));

  it('처음에는 문서 보기이고, 검토 대기를 누르면 view=queue로 A-21만 읽으며, 문서를 누르면 돌아온다', async () => {
    const calls = await renderAt('/documents?status=failed');
    await screen.findByRole('group', { name: '상태' });
    expect(view('문서')).toHaveAttribute('aria-selected', 'true');
    expect(queueReads(calls)).toHaveLength(0);
    await userEvent.click(view('검토 대기'));
    expect(await screen.findByText((queuePage.items[0] as DocumentView).filename)).toBeInTheDocument();
    expect(where()).toBe('/documents?view=queue');
    expect(view('검토 대기')).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByRole('group', { name: '상태' })).toBeNull();
    const docReads = lists(calls).length;
    await userEvent.click(view('문서'));
    expect(where()).toBe('/documents');
    await screen.findByRole('group', { name: '상태' });
    await waitFor(() => expect(lists(calls).length).toBeGreaterThan(docReads));
  });

  it('검토 대기 보기에서 필터를 바꿔도 view=queue가 주소에 남는다', async () => {
    const calls = await renderAt('/documents?view=queue');
    await waitFor(() => expect(queueReads(calls)).toHaveLength(1));
    await userEvent.selectOptions(screen.getByLabelText('정렬'), 'newest');
    await waitFor(() => expect(queueReads(calls).at(-1)?.path).toBe('/review-queue?order=newest&size=25'));
    expect(where()).toBe('/documents?order=newest&view=queue');
    expect(lists(calls)).toHaveLength(0); // 문서 목록(A-11)은 읽지 않는다
  });

  it('검토 대기 보기에서 새로고침을 누르면 같은 쿼리로 A-21을 다시 읽는다', async () => {
    const calls = await renderAt('/documents?view=queue&tab=approvable');
    await waitFor(() => expect(queueReads(calls)).toHaveLength(1));
    await userEvent.click(screen.getByRole('button', { name: '새로고침' }));
    await waitFor(() => expect(queueReads(calls)).toHaveLength(2));
    expect(queueReads(calls).map((c) => c.path)).toEqual(['/review-queue?tab=approvable&size=25', '/review-queue?tab=approvable&size=25']);
  });
});

// 문서 보기의 칸과 파일명(KAN-114 추가 기능 2). 칸은 고정 5칸이고, 파일명은 그 줄의 다음 화면으로 가는 링크다(화면 이동만, 요청은 작업 칸 단추로)
describe('문서 현황 칸·파일명(KAN-114)', () => {
  const rows: DocumentView[] = [
    docOf(1, 'uploaded'), docOf(2, 'processing'), docOf(3, 'in_review'), docOf(4, 'needs_review'),
    docOf(5, 'registered', { part_no: 'P-00000000001' }), docOf(6, 'rejected'), docOf(7, 'failed', { failed_reason: '추출 실패', current_stage: 'extract' })
  ];
  const renderRows = async () => {
    // 실패 화면은 원문(A-25)·이력(A-20)만 읽는다. A-03(/status) 경로가 없으므로 다시 읽으면 테스트가 실패한다
    stubApi([
      ['GET', /^\/documents\?/, [page(rows)]],
      ['GET', /^\/documents\/[^/]+\/source\/text$/, [{ body: example('SourceTextView.spec03'), def: 'SourceTextView' }]],
      ['GET', /^\/reviews\/[^/]+\/history$/, [{ body: { review_id: rows[6]?.review_id, review_no: rows[6]?.review_no, status: 'failed', part_no: null, entries: [], omitted: 0 }, def: 'ReviewHistoryView' }]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/documents']}>
          <Routes>
            <Route path="/documents" element={<StatusPage />} />
            <Route path="/documents/:docId/failure" element={<FailurePage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    await screen.findByText('spec_1.md');
  };
  const fileName = (n: number) => within(rowOf(n)).getByText(`spec_${n}.md`);

  it('칸은 문서·파일명·상태·업로드 일시·작업이고, 칸 설정 단추가 없다', async () => {
    await renderRows();
    expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['문서', '파일명', '상태', '업로드 일시', '작업']);
    expect(screen.queryByRole('button', { name: '칸' })).toBeNull();
  });

  it('파일명은 검토 대기·보류·등록·반려면 검토 화면, 실패면 실패 화면으로 가고, 시작 대기·처리 중은 링크가 아니다', async () => {
    await renderRows();
    for (const n of [3, 4, 5, 6]) expect(fileName(n).closest('a')).toHaveAttribute('href', `/review/${rows[n - 1]?.review_id}`);
    const failed = rows[6] as DocumentView;
    expect(fileName(7).closest('a')).toHaveAttribute('href', `/documents/${failed.doc_id}/failure?review=${failed.review_id}`);
    expect(fileName(1).closest('a')).toBeNull();
    expect(fileName(2).closest('a')).toBeNull();
  });

  it('실패한 파일명을 누르면 그 줄의 실패 단계·오류를 실패 화면에 넘긴다(A-03을 다시 읽지 않는다)', async () => {
    await renderRows();
    await userEvent.click(fileName(7));
    expect(await screen.findByRole('heading', { name: '처리 실패' })).toBeInTheDocument();
    const box = within(screen.getByRole('region', { name: '실패 내용' }));
    expect(box.getByText('추출 실패')).toBeInTheDocument();
    expect(box.getByText('4/8 속성 추출')).toBeInTheDocument();
  });

  it('파일명 뒤에 후보 표시를 그리지 않는다', async () => {
    stubApi([['GET', /^\/documents\?/, [page([docOf(1, 'in_review', { candidate: example<DocumentView>('DocumentView.multi_candidate').candidate })])]]]);
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    expect(screen.queryByText(/후보 \d+\/\d+/)).toBeNull();
  });
});

// PR 리뷰: 업로드 대기열은 앱 셸(UploadQueueProvider)에 있어 화면을 옮겨도 남고, 일부만 올라가도 목록을 다시 읽는다
describe('문서 현황 업로드 대기열 리뷰 반영', () => {
  const file = (name: string) => new File(['# 사양서'], name);
  const queueBox = () => screen.queryByRole('region', { name: '업로드 대기열' });

  it('일부만 올라가도 목록을 다시 읽고, 실패한 줄은 대기열에 남는다', async () => {
    const calls = stubApi([
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
      ['POST', /^\/documents$/, [
        { status: 201, body: docOf(9, 'uploaded'), def: 'DocumentView' },
        { status: 415, body: { error: { code: 'UNSUPPORTED_FILE_TYPE', message: '지원하지 않는 형식입니다', details: null } }, def: 'ApiError' }
      ]],
      ['GET', /^\/documents\?/, [page(docs)]]
    ]);
    render(<ToastProvider><MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter></ToastProvider>);
    await screen.findByText('spec_1.md');
    await userEvent.upload(document.querySelector('#file-input') as HTMLInputElement, [file('ok.md'), file('bad.md')]);
    const before = lists(calls).length;
    await userEvent.click(await screen.findByRole('button', { name: /업로드 후 처리 시작/ }));
    await waitFor(() => expect(lists(calls).length).toBeGreaterThan(before));
    const box = within(queueBox() as HTMLElement);
    expect(box.getByText('bad.md')).toBeInTheDocument();
    expect(box.queryByText('ok.md')).toBeNull();
  });

  it('대기열은 앱 셸에 있어 다른 화면에 갔다 와도 고른 파일이 남는다', async () => {
    stubApi([
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
      ['GET', /^\/documents\?/, [page(docs)]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/documents']}>
          <UploadQueueProvider>
            <Link to="/elsewhere">다른 화면</Link>
            <Link to="/documents">처리 현황</Link>
            <Routes>
              <Route path="/documents" element={<StatusPage />} />
              <Route path="/elsewhere" element={<p>다른 화면 본문</p>} />
            </Routes>
          </UploadQueueProvider>
        </MemoryRouter>
      </ToastProvider>
    );
    await screen.findByText('spec_1.md');
    await userEvent.upload(document.querySelector('#file-input') as HTMLInputElement, file('kept.md'));
    expect(await screen.findByText('kept.md')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('link', { name: '다른 화면' }));
    expect(await screen.findByText('다른 화면 본문')).toBeInTheDocument();
    expect(queueBox()).toBeNull();
    await userEvent.click(screen.getByRole('link', { name: '처리 현황' }));
    expect(await screen.findByText('kept.md')).toBeInTheDocument();
    expect(queueBox()).not.toBeNull();
  });
});
