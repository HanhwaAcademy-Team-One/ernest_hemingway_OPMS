// 업로드 대기열(KAN-114 추가 기능 1, 예전 업로드 화면 S-01). 파일 추가 경로(BUG-001)는 협력사 목록(A-14)만 대역이 주고 업로드 요청은 보내지 않는다.
// 협력사 목록은 대기열이 나타날 때(항목이 생길 때) 읽는다.
// 업로드 실행(CR-008 D7)은 A-01 응답을 차례대로 정해 파일별 성공·실패 처리를 본다.
// 처리 시작은 서버가 자동으로 한다(KAN-96). 화면은 A-02를 부르지 않는다(대역에 A-02 경로가 없어 부르면 테스트가 실패한다).
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../components/ui';
import type { DocumentView, UploadBatchView } from '../contract.gen';
import { QUEUE_PREVIEW_ROWS, UploadButton, UploadQueuePanel, useUploadQueue } from '../pages/status/UploadQueue';
import { example, stubApi, type Call, type Reply } from './fetchStub';

// 처리 현황처럼 단추·대기열을 두고 끌어다 놓기를 받는다. 하나라도 올라가면 처리 현황으로 간다(= 목록을 다시 읽는다는 표시.
// 처리 현황이 지금 보기를 다시 읽는 것은 status.test가 본다). 대기열은 앱 셸에 있으므로 renderFlow는 틀을 화면(Routes) 밖에 둔다
function UploadPage() {
  const navigate = useNavigate();
  const queue = useUploadQueue(() => navigate('/documents'));
  return (
    <div data-testid="drop-zone" {...queue.dropProps}>
      <UploadButton queue={queue} />
      <UploadQueuePanel queue={queue} />
    </div>
  );
}
const dropFiles = (files: File[]) =>
  fireEvent.drop(screen.getByTestId('drop-zone'), { dataTransfer: { files, types: ['Files'] } });

async function renderUpload(): Promise<HTMLInputElement> {
  stubApi([['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]]);
  const { container } = render(
    <MemoryRouter initialEntries={['/upload']}>
      <UploadPage />
    </MemoryRouter>
  );
  return container.querySelector<HTMLInputElement>('#file-input') as HTMLInputElement;
}

const fileOf = (name: string, size?: number): File => {
  const f = new File(['# 사양서'], name);
  if (size !== undefined) Object.defineProperty(f, 'size', { value: size });
  return f;
};
const rowCount = () => screen.queryAllByRole('button', { name: /빼기$/ }).length;

describe('업로드 화면 파일 추가(BUG-001)', () => {
  it('input을 비우면 FileList도 비워지는 브라우저에서도 고른 파일이 목록에 남는다(회귀)', async () => {
    const input = await renderUpload();
    // Chromium처럼 value = ''가 input.files가 돌려준 같은 목록 객체를 비우도록 흉내 낸다
    const bag: File[] = [fileOf('spec01.md')];
    Object.defineProperty(input, 'files', { configurable: true, get: () => bag });
    Object.defineProperty(input, 'value', {
      configurable: true,
      get: () => (bag.length ? `C:\\fakepath\\${bag[0]?.name ?? ''}` : ''),
      set: (v: string) => { if (v === '') bag.length = 0; }
    });
    fireEvent.change(input);
    expect(await screen.findByText('spec01.md')).toBeInTheDocument();
    expect(rowCount()).toBe(1);
  });

  it('파일 선택으로 md와 xlsx를 고르면 행 2개가 생기고 지원 형식으로 보인다', async () => {
    const input = await renderUpload();
    await userEvent.upload(input, [fileOf('spec01.md'), fileOf('sheet.xlsx')]);
    expect(rowCount()).toBe(2);
    expect(screen.getByText('MD / 사양서')).toBeInTheDocument();
    expect(screen.getByText('XLSX / 스펙시트')).toBeInTheDocument();
    expect(screen.getByText('총 2개 파일')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(2개\)/ })).toBeEnabled();
  });

  it('같은 파일을 두 번 고르면 행이 2개가 된다(고른 뒤 input을 비운다)', async () => {
    const input = await renderUpload();
    const same = fileOf('spec01.md');
    await userEvent.upload(input, same);
    await userEvent.upload(input, same);
    expect(rowCount()).toBe(2);
    expect(input.value).toBe('');
  });

  it('지원하지 않는 형식과 5MB 초과 파일은 오류 행으로 보이고 처리 대상에서 빠진다', async () => {
    const input = await renderUpload();
    const user = userEvent.setup({ applyAccept: false }); // accept 필터를 끄고 화면의 검사만 본다
    await user.upload(input, [fileOf('spec01.md'), fileOf('drawing.docx'), fileOf('big.md', 5_000_001)]);
    expect(rowCount()).toBe(3);
    expect(screen.getByText('지원하지 않는 형식')).toBeInTheDocument();
    expect(screen.getByText('크기 초과')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(1개\)/ })).toBeEnabled();
  });

  it('끌어다 놓은 파일도 행으로 생긴다', async () => {
    await renderUpload();
    dropFiles([fileOf('spec01.md'), fileOf('note.txt')]);
    expect(await screen.findByText('note.txt')).toBeInTheDocument();
    expect(rowCount()).toBe(2);
  });
});

// 업로드 실행(CR-008 D7): 파일은 차례대로 올리고, 한 파일의 실패가 나머지를 멈추지 않는다.
const docOf = (n: number, name: string): DocumentView => ({
  ...example<DocumentView>('DocumentView.spec03_in_review'),
  doc_id: `01JBX3K7PZ8D2F4H6J8K0M2N${String(n).padStart(2, '0')}`, doc_no: `doc-00${n}`, filename: name,
  status: 'uploaded', current_stage: null, review_round: 0, last_action: null
});
const uploaded = (n: number, name: string): Reply => ({ body: docOf(n, name), def: 'DocumentView' });
const apiError = (status: number, code: string, message: string): Reply => ({ status, body: { error: { code, message, details: null } }, def: 'ApiError' });
const UNSUPPORTED = '지원하지 않는 형식입니다. md, txt, xlsx 파일만 올릴 수 있어요.';
const AUTO_START = '대기열에 자리가 나면 자동으로 처리를 시작합니다';

async function renderFlow(a01: Reply[]): Promise<{ input: HTMLInputElement; calls: Call[] }> {
  const calls = stubApi([
    ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
    ['POST', /^\/documents$/, a01]
  ]);
  const { container } = render(
    <ToastProvider>
      <MemoryRouter initialEntries={['/upload']}>
        <UploadPage />
        <Routes>
          <Route path="/upload" element={null} />
          <Route path="/documents" element={<p>처리 현황 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return { input: container.querySelector<HTMLInputElement>('#file-input') as HTMLInputElement, calls };
}

const uploads = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && c.path === '/documents');
const processes = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && c.path.endsWith('/process'));
const sentName = (c: Call) => ((c.body as FormData).get('file') as File).name;
const startButton = () => screen.getByRole('button', { name: /업로드 후 처리 시작/ });
const idle = () => waitFor(() => expect(screen.queryByText('올리는 중…')).not.toBeInTheDocument());

describe('업로드 화면 파일별 실패 처리(CR-008 D7)', () => {
  it('세 파일 중 둘째 A-01이 415면 첫째·셋째는 올라가 빠지고, 둘째 행에 서버 문장이 남으며, 올라간 것이 있으니 목록을 다시 읽는다', async () => {
    const { input, calls } = await renderFlow(
      [uploaded(1, 'a.md'), apiError(415, 'UNSUPPORTED_FILE_TYPE', UNSUPPORTED), uploaded(3, 'c.md')]
    );
    await userEvent.upload(input, [fileOf('a.md'), fileOf('b.md'), fileOf('c.md')]);
    await userEvent.click(startButton());
    await idle();
    expect(uploads(calls).map(sentName)).toEqual(['a.md', 'b.md', 'c.md']);
    expect(processes(calls)).toHaveLength(0);
    expect(rowCount()).toBe(1);
    expect(screen.getByText('b.md')).toBeInTheDocument();
    expect(screen.queryByText('a.md')).not.toBeInTheDocument();
    expect(screen.queryByText('c.md')).not.toBeInTheDocument();
    expect(screen.getByText('올리기 실패')).toBeInTheDocument();
    expect(screen.getByText(UNSUPPORTED)).toBeInTheDocument();
    expect(screen.getByText(/올리지 못한 파일 1개가 목록에 남았습니다/)).toBeInTheDocument();
    expect(screen.getByText('처리 현황 화면')).toBeInTheDocument(); // PR 리뷰: 일부만 올라가도 목록을 다시 읽는다
  });

  it('모두 성공하면 A-02를 부르지 않고 자동 시작 안내 토스트를 띄운 뒤 /documents로 이동한다(KAN-96)', async () => {
    const { input, calls } = await renderFlow([uploaded(1, 'a.md'), uploaded(2, 'b.md')]);
    await userEvent.upload(input, [fileOf('a.md'), fileOf('b.md')]);
    await userEvent.click(startButton());
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(`2개 문서를 올렸습니다. ${AUTO_START}`);
    expect(uploads(calls)).toHaveLength(2);
    expect(processes(calls)).toHaveLength(0);
  });

  it('부분 실패 뒤 다시 누르면 실패한 행만 다시 보낸다', async () => {
    const { input, calls } = await renderFlow(
      [uploaded(1, 'a.md'), apiError(415, 'UNSUPPORTED_FILE_TYPE', UNSUPPORTED), uploaded(3, 'c.md'), uploaded(2, 'b.md')]
    );
    await userEvent.upload(input, [fileOf('a.md'), fileOf('b.md'), fileOf('c.md')]);
    await userEvent.click(startButton());
    await idle();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(1개\)/ })).toBeEnabled();
    await userEvent.click(startButton());
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
    expect(uploads(calls).map(sentName)).toEqual(['a.md', 'b.md', 'c.md', 'b.md']);
    expect(processes(calls)).toHaveLength(0);
  });

  it('올리는 중에는 행 삭제·파일 선택·끌어다 놓기를 막는다(삭제했는데 올라가는 어긋남 방지)', async () => {
    const { input } = await renderFlow([uploaded(1, 'a.md'), uploaded(2, 'b.md')]);
    await userEvent.upload(input, [fileOf('a.md'), fileOf('b.md')]);
    // A-01을 테스트가 풀 때까지 붙잡아 '올리는 중' 상태를 만든다(시간에 기대지 않는다)
    const stubbed = globalThis.fetch;
    let release = () => {};
    const gate = new Promise<void>((r) => { release = r; });
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') await gate;
      return stubbed(url, init);
    });
    await userEvent.click(startButton());
    expect(await screen.findByText('올리는 중…')).toBeInTheDocument();
    for (const name of ['a.md 빼기', 'b.md 빼기']) {
      const del = screen.getByRole('button', { name });
      expect(del).toBeDisabled();
      expect(del).toHaveAttribute('aria-disabled', 'true');
    }
    expect(screen.getByRole('button', { name: /문서 업로드/ })).toBeDisabled(); // 파일 선택·폴더 선택 메뉴를 열 수 없다
    expect(input).toBeDisabled();
    dropFiles([fileOf('late.md')]);
    expect(screen.queryByText('late.md')).not.toBeInTheDocument();
    release();
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
  });
});

// 묶음 업로드(CR-006 5절 6). 행 종류만 화면이 고르고, 건너뜀·크기·형식 판단은 서버(A-26)가 한다
const batchExample = example<UploadBatchView>('UploadBatchView.archive');
const batchReply = (view: Partial<UploadBatchView> = {}): Reply => ({ body: { ...batchExample, ...view }, def: 'UploadBatchView' });
const folderFile = (path: string, size?: number): File => {
  const f = fileOf(path.split('/').pop() as string, size);
  Object.defineProperty(f, 'webkitRelativePath', { value: path });
  return f;
};

interface BatchFlow {
  file: HTMLInputElement;
  folder: HTMLInputElement;
  calls: Call[];
}

async function renderBatchFlow(a26: Reply[], a01: Reply[] = []): Promise<BatchFlow> {
  const calls = stubApi([
    ['GET', /^\/suppliers$/, [{ body: [{ code: 'SupplierA', name: '에이볼트' }], def: 'SupplierView[]' }]],
    ['POST', /^\/upload-batches$/, a26],
    ['POST', /^\/documents$/, a01]
  ]);
  const { container } = render(
    <ToastProvider>
      <MemoryRouter initialEntries={['/upload']}>
        <UploadPage />
        <Routes>
          <Route path="/upload" element={null} />
          <Route path="/documents" element={<p>처리 현황 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return {
    file: container.querySelector<HTMLInputElement>('#file-input') as HTMLInputElement,
    folder: container.querySelector<HTMLInputElement>('#folder-input') as HTMLInputElement,
    calls
  };
}
const batches = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && c.path === '/upload-batches');
const formOf = (c: Call | undefined) => c?.body as FormData;
const noFilter = () => userEvent.setup({ applyAccept: false });

describe('묶음 업로드(CR-006)', () => {
  it('폴더 선택은 webkitdirectory input이고, 고른 파일 전부가 폴더 행 하나가 된다(거르기는 서버)', async () => {
    const { folder } = await renderBatchFlow([batchReply()]);
    expect(folder).toHaveAttribute('webkitdirectory');
    await noFilter().upload(folder, [folderFile('bolts/a.md'), folderFile('bolts/.DS_Store'), folderFile('bolts/sub/drawing.pdf')]);
    expect(rowCount()).toBe(1);
    expect(screen.getByText('bolts')).toBeInTheDocument();
    expect(screen.getByText('폴더 · 서버가 지원 형식만 문서로 등록 · 파일 3개')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(1개\)/ })).toBeEnabled();
  });

  it('zip은 압축 행이 되고, 묶음 행의 협력사 품번 칸은 협력사를 골라도 비활성이다', async () => {
    const { file } = await renderBatchFlow([batchReply()]);
    expect(file.accept).toContain('.zip');
    await userEvent.upload(file, fileOf('supplier_a_2611.zip'));
    expect(rowCount()).toBe(1);
    expect(screen.getByText('압축 파일 · 서버에서 풀어 문서별로 등록')).toBeInTheDocument();
    await screen.findByRole('option', { name: /에이볼트/ }); // 협력사 목록은 대기열이 나타날 때 읽는다
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'supplier_a_2611.zip 협력사' }), 'SupplierA');
    const partNo = screen.getByRole('textbox', { name: 'supplier_a_2611.zip 협력사 품번' });
    expect(partNo).toBeDisabled();
    expect(partNo).toHaveAttribute('placeholder', '묶음은 문서에서 읽음, 검토 때 확인');
  });

  it('폴더를 시작하면 A-26에 files·paths를 같은 순서로, supplier와 함께 보내고 A-02는 부르지 않는다(KAN-96)', async () => {
    const { folder, calls } = await renderBatchFlow([batchReply({ kind: 'folder', archive_stored: false, skipped: [] })]);
    await noFilter().upload(folder, [folderFile('bolts/hexbolt_m8.md'), folderFile('bolts/flange_bolts.xlsx')]);
    await screen.findByRole('option', { name: /에이볼트/ });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'bolts 협력사' }), 'SupplierA');
    await userEvent.click(startButton());
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
    const form = formOf(batches(calls)[0]);
    expect(form.getAll('files').map((f) => (f as File).name)).toEqual(['hexbolt_m8.md', 'flange_bolts.xlsx']);
    expect(form.getAll('paths')).toEqual(['bolts/hexbolt_m8.md', 'bolts/flange_bolts.xlsx']);
    expect(form.get('supplier')).toBe('SupplierA');
    expect(form.has('archive')).toBe(false);
    expect(processes(calls)).toHaveLength(0);
    expect(screen.getByRole('status')).toHaveTextContent(`2개 문서를 올렸습니다. ${AUTO_START}`); // 묶음 안 문서 수로 센다
  });

  it('압축을 시작하면 A-26에 archive 하나를 보내고, 건너뛴 항목이 있으면 토스트로 알린다', async () => {
    const { file, calls } = await renderBatchFlow([batchReply()]);
    await userEvent.upload(file, fileOf('supplier_a_2611.zip'));
    await userEvent.click(startButton());
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
    const form = formOf(batches(calls)[0]);
    expect((form.get('archive') as File).name).toBe('supplier_a_2611.zip');
    expect(form.has('files')).toBe(false);
    expect(form.has('supplier')).toBe(false);
    expect(screen.getByRole('status')).toHaveTextContent('묶음 supplier_a_2611.zip: 문서 2건, 건너뜀 2건(문서 현황의 묶음 칩에서 확인)');
  });

  it('A-26이 413 REQUEST_TOO_LARGE면 그 행에 서버 문장이 남고, 다음 행은 그대로 올린다', async () => {
    const tooLarge = '요청 본문이 너무 큽니다(최대 52000000바이트)';
    const { file, folder, calls } = await renderBatchFlow(
      [apiError(413, 'REQUEST_TOO_LARGE', tooLarge), batchReply({ kind: 'folder', archive_stored: false, skipped: [] })],
      [uploaded(1, 'a.md')]
    );
    await userEvent.upload(file, fileOf('huge.zip'));
    await noFilter().upload(folder, [folderFile('later/x.md')]);
    await userEvent.upload(file, fileOf('a.md'));
    expect(rowCount()).toBe(3);
    await userEvent.click(startButton());
    await idle();
    expect(screen.getByText(tooLarge)).toBeInTheDocument();
    expect(screen.getByText('huge.zip')).toBeInTheDocument();
    expect(rowCount()).toBe(1);
    expect(batches(calls)).toHaveLength(2);
    expect(uploads(calls).map(sentName)).toEqual(['a.md']);
    expect(processes(calls)).toHaveLength(0);
    expect(screen.getByText(/올리지 못한 파일 1개가 목록에 남았습니다/)).toBeInTheDocument();
  });

  it('올리는 중에는 폴더 선택 버튼과 폴더 input도 막는다', async () => {
    const { file, folder } = await renderBatchFlow([batchReply()]);
    await userEvent.upload(file, fileOf('supplier_a_2611.zip'));
    const stubbed = globalThis.fetch;
    let release = () => {};
    const gate = new Promise<void>((r) => { release = r; });
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') await gate;
      return stubbed(url, init);
    });
    await userEvent.click(startButton());
    expect(await screen.findByText('올리는 중…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /문서 업로드/ })).toBeDisabled();
    expect(folder).toBeDisabled();
    release();
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
  });
});

describe('올리는 중 화면을 떠나면', () => {
  function Where() {
    return <output data-testid="where">{useLocation().pathname}</output>;
  }

  it('올리기가 늦게 끝나도 처리 현황으로 끌고 가지 않고, 결과는 토스트로 알린다', async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => { release = r; });
    const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } });
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      const path = url.replace(/^\/api\/v1/, '');
      if (path === '/suppliers') return json([]);
      if (path === '/documents' && init?.method === 'POST') { await gate; return json(docOf(1, 'a.md'), 201); }
      throw new Error(`정하지 않은 요청 ${path}`);
    });
    const { container } = render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/upload']}>
          <Link to="/elsewhere">다른 화면</Link>
          <Where />
          <Routes>
            <Route path="/upload" element={<UploadPage />} />
            <Route path="/elsewhere" element={<p>다른 화면 본문</p>} />
            <Route path="/documents" element={<p>처리 현황 화면</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    await userEvent.upload(container.querySelector('#file-input') as HTMLInputElement, fileOf('a.md'));
    await userEvent.click(startButton());
    await userEvent.click(screen.getByRole('link', { name: '다른 화면' }));
    release();
    expect(await screen.findByText(`1개 문서를 올렸습니다. ${AUTO_START}`)).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/elsewhere');
    expect(screen.queryByText('처리 현황 화면')).toBeNull();
  });
});

// csv 업로드(CR-012 M12). 허용 형식 판단은 서버가 최종이고, 화면은 같은 목록으로 미리 거른다
describe('업로드 화면 csv·pdf 선택', () => {
  it('파일 선택 칸이 csv를 받고, csv 파일은 지원 형식 행이 된다', async () => {
    const input = await renderUpload();
    expect(input.accept.split(',')).toContain('.csv');
    await userEvent.upload(input, fileOf('quote_2611.csv'));
    expect(rowCount()).toBe(1);
    expect(screen.getByText('CSV / 견적서·BOM')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(1개\)/ })).toBeEnabled();
  });

  it('지원하지 않는 형식은 오류 행이 되고 처리 대상에서 빠진다', async () => {
    const input = await renderUpload();
    await userEvent.setup({ applyAccept: false }).upload(input, fileOf('drawing.docx'));
    expect(screen.getByText('지원하지 않는 형식')).toBeInTheDocument();
    expect(screen.getByText('지원하지 않는 형식입니다. md, txt, xlsx, csv, pdf 파일만 올릴 수 있어요.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(0개\)/ })).toBeDisabled();
  });

  it('pdf 파일은 지원 형식 행이 된다', async () => {
    const input = await renderUpload();
    expect(input.accept.split(',')).toContain('.pdf');
    await userEvent.upload(input, fileOf('drawing.pdf'));
    expect(screen.getByText('PDF / 사양서')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(1개\)/ })).toBeEnabled();
  });
});

// 문서 업로드 단추·대기열 모양(KAN-114 추가 기능 1). 브라우저는 한 선택 창에서 파일과 폴더를 함께 고르지 못해 단추가 메뉴를 연다
describe('업로드 대기열(KAN-114)', () => {
  it('비어 있으면 대기열이 없고 협력사 목록도 읽지 않으며, 항목이 생기면 나타나 협력사 목록을 읽는다', async () => {
    const calls = stubApi([['GET', /^\/suppliers$/, [{ body: [{ code: 'SupplierA', name: '에이볼트' }], def: 'SupplierView[]' }]]]);
    const { container } = render(<MemoryRouter><UploadPage /></MemoryRouter>);
    expect(screen.queryByRole('region', { name: '업로드 대기열' })).toBeNull();
    expect(calls).toHaveLength(0);
    await userEvent.upload(container.querySelector('#file-input') as HTMLInputElement, fileOf('a.md'));
    expect(await screen.findByRole('region', { name: '업로드 대기열' })).toBeInTheDocument();
    expect(await screen.findByRole('option', { name: '에이볼트 (SupplierA)' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '대기열 비우기' }));
    expect(screen.queryByRole('region', { name: '업로드 대기열' })).toBeNull();
  });

  it('문서 업로드를 누르면 파일 선택·폴더 선택 메뉴가 열리고, 고르면 그 선택 창을 연다', async () => {
    const { container } = render(<MemoryRouter><UploadPage /></MemoryRouter>);
    const fileClick = vi.spyOn(container.querySelector('#file-input') as HTMLInputElement, 'click');
    const folderClick = vi.spyOn(container.querySelector('#folder-input') as HTMLInputElement, 'click');
    await userEvent.click(screen.getByRole('button', { name: /문서 업로드/ }));
    const menu = screen.getByRole('menu', { name: '문서 업로드' });
    expect(within(menu).getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['upload_file파일 선택', 'drive_folder_upload폴더 선택']);
    await userEvent.click(within(menu).getByRole('menuitem', { name: /파일 선택/ }));
    expect(fileClick).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /문서 업로드/ }));
    await userEvent.click(screen.getByRole('menuitem', { name: /폴더 선택/ }));
    expect(folderClick).toHaveBeenCalledTimes(1);
  });

  it(`${QUEUE_PREVIEW_ROWS}개까지는 다 보이고, 넘으면 ${QUEUE_PREVIEW_ROWS}줄만 보이다가 전체 보기로 펴고 접기로 접는다`, async () => {
    const input = await renderUpload();
    await userEvent.upload(input, [fileOf('a.md'), fileOf('b.md'), fileOf('c.md')]);
    expect(rowCount()).toBe(3);
    expect(screen.queryByRole('button', { name: /전체 .*개 보기/ })).toBeNull();
    await userEvent.upload(input, fileOf('d.md'));
    expect(rowCount()).toBe(QUEUE_PREVIEW_ROWS);
    expect(screen.queryByText('d.md')).toBeNull();
    expect(screen.getByText('총 4개 파일')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(4개\)/ })).toBeEnabled(); // 접혀 있어도 전부 올린다
    await userEvent.click(screen.getByRole('button', { name: /전체 4개 보기/ }));
    expect(rowCount()).toBe(4);
    expect(screen.getByRole('button', { name: /접기/ })).toHaveAttribute('aria-expanded', 'true');
    await userEvent.click(screen.getByRole('button', { name: /접기/ }));
    expect(rowCount()).toBe(QUEUE_PREVIEW_ROWS);
  });

  it('파일이 아닌 것을 끌어다 놓으면 무시한다', async () => {
    await renderUpload();
    fireEvent.drop(screen.getByTestId('drop-zone'), { dataTransfer: { files: [], types: ['text/plain'] } });
    expect(screen.queryByRole('region', { name: '업로드 대기열' })).toBeNull();
  });
});

// 폴더 끌어다 놓기(KAN-114 추가 기능 1). 브라우저는 폴더를 놓으면 files에 빈 항목만 넣으므로 항목(webkitGetAsEntry)으로 안을 읽는다.
// jsdom에는 이 기능이 없어 가짜 항목을 만든다. readEntries는 실제 브라우저처럼 나눠 주고 마지막에 빈 목록을 준다
type FakeEntry = { isFile: boolean; isDirectory: boolean; name: string };
const fileEntry = (file: File): FakeEntry & { file: (ok: (f: File) => void) => void } =>
  ({ isFile: true, isDirectory: false, name: file.name, file: (ok) => ok(file) });
const dirEntry = (name: string, children: FakeEntry[], chunk = 2): FakeEntry & { createReader: () => { readEntries: (ok: (e: FakeEntry[]) => void) => void } } => ({
  isFile: false, isDirectory: true, name,
  createReader: () => {
    let at = 0;
    return { readEntries: (ok) => { ok(children.slice(at, at + chunk)); at += chunk; } };
  }
});
const dropEntries = (entries: FakeEntry[]) => fireEvent.drop(screen.getByTestId('drop-zone'), {
  dataTransfer: { types: ['Files'], files: [], items: entries.map((e) => ({ webkitGetAsEntry: () => e })) }
});

describe('폴더 끌어다 놓기(KAN-114)', () => {
  it('폴더를 놓으면 하위 폴더까지 읽어 폴더 행 하나가 되고, A-26에 상대 경로를 같은 순서로 보낸다', async () => {
    const { calls } = await renderBatchFlow([batchReply({ kind: 'folder', archive_stored: false, skipped: [] })]);
    dropEntries([dirEntry('bolts', [
      fileEntry(fileOf('a.md')), dirEntry('sub', [fileEntry(fileOf('b.xlsx'))]), fileEntry(fileOf('.DS_Store'))
    ])]);
    expect(await screen.findByText('bolts')).toBeInTheDocument();
    expect(rowCount()).toBe(1);
    expect(screen.getByText('폴더 · 서버가 지원 형식만 문서로 등록 · 파일 3개')).toBeInTheDocument(); // 거르기는 서버가 한다
    await userEvent.click(startButton());
    expect(await screen.findByText('처리 현황 화면')).toBeInTheDocument();
    const form = formOf(batches(calls)[0]);
    expect(form.getAll('paths')).toEqual(['bolts/a.md', 'bolts/sub/b.xlsx', 'bolts/.DS_Store']);
    expect(form.getAll('files').map((f) => (f as File).name)).toEqual(['a.md', 'b.xlsx', '.DS_Store']);
  });

  it('파일과 폴더를 섞어 놓으면 놓은 순서대로 파일 행·폴더 행이 되고, 빈 폴더는 건너뛴다', async () => {
    await renderUpload();
    dropEntries([fileEntry(fileOf('first.md')), dirEntry('empty', []), dirEntry('nuts', [fileEntry(fileOf('n.md'))]), fileEntry(fileOf('last.txt'))]);
    expect(await screen.findByText('nuts')).toBeInTheDocument();
    expect(rowCount()).toBe(3);
    const names = screen.getAllByRole('button', { name: /빼기$/ }).map((b) => b.getAttribute('aria-label'));
    expect(names).toEqual(['first.md 빼기', 'nuts 빼기', 'last.txt 빼기']);
    expect(screen.queryByText('empty')).toBeNull();
  });

  it('폴더 안 항목이 많아 나눠 와도 모두 읽는다', async () => {
    await renderUpload();
    const many = Array.from({ length: 5 }, (_, i) => fileEntry(fileOf(`p${i}.md`)));
    dropEntries([dirEntry('parts', many, 2)]);
    expect(await screen.findByText('폴더 · 서버가 지원 형식만 문서로 등록 · 파일 5개')).toBeInTheDocument();
  });
});

// PR 리뷰: 일부만 올라갔을 때와 하나도 올라가지 않았을 때를 가른다
describe('일부 성공·일부 실패(PR 리뷰)', () => {
  it('하나도 올라가지 않으면 목록을 다시 읽지 않고, 실패한 줄만 남는다', async () => {
    const { input } = await renderFlow([apiError(415, 'UNSUPPORTED_FILE_TYPE', UNSUPPORTED)]);
    await userEvent.upload(input, fileOf('only.md'));
    await userEvent.click(startButton());
    await idle();
    expect(screen.getByText('only.md')).toBeInTheDocument();
    expect(screen.getByText(/올리지 못한 파일 1개가 목록에 남았습니다/)).toBeInTheDocument();
    expect(screen.queryByText('처리 현황 화면')).toBeNull();
  });
});
