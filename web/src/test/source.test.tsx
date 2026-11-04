// 검토 화면 근거 패널의 원본 열람(CR-006 5절). 탭·내려받기 버튼은 서버 값 source_kind로만, 줄 강조는 서버 값 locations로만 정한다.
// A-25 원문은 계약 예시(SourceTextView.spec03)를, A-24 내려받기는 바이트 응답(Content-Disposition attachment)을 대역이 준다.
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, dispositionFilename, downloadBatchSource } from '../api/client';
import { ToastProvider } from '../components/ui';
import type { BlockView, DocumentView, ReviewPayload, SourceTextView } from '../contract.gen';
import SourcePanel from '../pages/review/SourcePanel';
import { example, stubApi, type Call, type Reply } from './fetchStub';

const payload = example<ReviewPayload>('ReviewPayload.spec03_round1');
const textDoc = example<DocumentView>('DocumentView.spec03_in_review'); // source_kind: "text"
const sourceText = example<SourceTextView>('SourceTextView.spec03');
const KOREAN = '사양서 원본.txt';
const DISPOSITION = `attachment; filename="spec_03.txt"; filename*=UTF-8''${encodeURIComponent(KOREAN)}`;

interface Panel {
  calls: Call[];
  rerender: (hover: string | null) => void;
}

/** 근거 패널을 그린다. download는 A-24 응답(없으면 바이트 성공 응답). A-25는 text */
function renderPanel(document: DocumentView, opts: { text?: Reply; download?: Reply; hover?: string | null } = {}): Panel {
  const calls = stubApi([
    ['GET', /^\/documents\/[^/]+\/source\/text$/, [opts.text ?? { body: sourceText, def: 'SourceTextView' }]],
    ['GET', /^\/documents\/[^/]+\/source$/, [opts.download ?? { body: null }]]
  ]);
  if (!opts.download) {
    // 성공 내려받기는 JSON이 아니라 바이트다. 대역의 기록은 그대로 두고 응답만 바꾼다
    const stubbed = globalThis.fetch;
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      const res = await stubbed(url, init);
      if (!/\/source$/.test(url)) return res;
      return new Response('BOLT, HEX M8-30', { status: 200, headers: { 'Content-Type': 'text/plain', 'Content-Disposition': DISPOSITION } });
    });
  }
  const blocks: BlockView[] = payload.blocks;
  const tree = (hover: string | null) => (
    <ToastProvider>
      <SourcePanel document={document} blocks={blocks} hover={hover} errorBlocks={new Set(['b2'])} onHover={() => {}} />
    </ToastProvider>
  );
  const { rerender } = render(tree(opts.hover ?? null));
  return { calls, rerender: (hover) => rerender(tree(hover)) };
}

const textCalls = (calls: Call[]) => calls.filter((c) => c.path.endsWith('/source/text'));
const downloads = (calls: Call[]) => calls.filter((c) => /\/source$/.test(c.path));
const lineOf = (n: number) => document.querySelector<HTMLElement>(`[data-line="${n}"]`) as HTMLElement;

const saved: string[] = [];
const scrolled = vi.fn();
beforeEach(() => {
  saved.length = 0;
  scrolled.mockClear();
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:source') });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
  Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, value: scrolled });
});
afterEach(() => { vi.restoreAllMocks(); });

describe('근거 패널 원문 탭(A-25)', () => {
  it("'원문' 탭은 source_kind가 text일 때만 있고, 처음 열 때 A-25를 한 번만 부른다", async () => {
    const { calls } = renderPanel(textDoc);
    expect(screen.getByRole('tab', { name: '파싱 결과' })).toHaveAttribute('aria-selected', 'true');
    expect(textCalls(calls)).toHaveLength(0);
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    expect(await screen.findByText('BOLT, HEX M8-30 STS Zn')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: '파싱 결과' }));
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    expect(textCalls(calls)).toHaveLength(1);
    expect(textCalls(calls)[0]?.path).toBe(`/documents/${textDoc.doc_id}/source/text`);
  });

  it('속성 행에 올린 block_id의 줄 범위(locations)를 강조하고 scrollIntoView를 부른다. 오류 블록 줄은 강조 중에도 오류 바탕색으로 남는다', async () => {
    const panel = renderPanel(textDoc);
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    await screen.findByText('BOLT, HEX M8-30 STS Zn');
    expect(lineOf(2).className).toContain('bg-status-err-soft/40'); // 오류 블록 b2(속성 표 오류 행과 같은 바탕색)
    panel.rerender('b1');
    await waitFor(() => expect(lineOf(1)).toHaveAttribute('data-highlight', 'true'));
    expect(lineOf(2)).not.toHaveAttribute('data-highlight');
    expect(lineOf(2).className).toContain('bg-status-err-soft/40'); // 다른 줄을 강조해도 오류 위치는 남는다
    expect(scrolled).toHaveBeenCalledWith({ block: 'nearest' });
    expect(screen.queryByText('이 블록의 원문 위치를 확인하지 못했습니다')).not.toBeInTheDocument();
  });

  it('locations에 없는 블록이면 위치를 확인하지 못했다는 안내를 보이고 아무 줄도 강조하지 않는다', async () => {
    const panel = renderPanel(textDoc, { text: { body: { ...sourceText, locations: {} }, def: 'SourceTextView' } });
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    await screen.findByText('BOLT, HEX M8-30 STS Zn');
    panel.rerender('b2');
    expect(await screen.findByText('이 블록의 원문 위치를 확인하지 못했습니다')).toBeInTheDocument();
    expect(document.querySelectorAll('[data-highlight]')).toHaveLength(0);
    expect(scrolled).not.toHaveBeenCalled();
  });

  it('원문 텍스트의 <script>와 HTML은 해석하지 않고 글자 그대로 보인다', async () => {
    const lines = ['<script>alert(1)</script>', '<b>굵게</b> &amp;'];
    const { calls } = renderPanel(textDoc, { text: { body: { ...sourceText, lines, locations: {} }, def: 'SourceTextView' } });
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    expect(await screen.findByText('<script>alert(1)</script>')).toBeInTheDocument();
    expect(screen.getByText('<b>굵게</b> &amp;')).toBeInTheDocument();
    expect(document.querySelector('[data-line] script, [data-line] b')).toBeNull();
    expect(textCalls(calls)).toHaveLength(1);
  });

  it('A-25가 415 SOURCE_NOT_TEXT면 서버 문장을 오류로 보인다', async () => {
    const message = '텍스트로 읽을 수 없는 원본입니다';
    renderPanel(textDoc, { text: { status: 415, body: { error: { code: 'SOURCE_NOT_TEXT', message, details: null } }, def: 'ApiError' } });
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(message);
    expect(alert).toHaveTextContent('415 SOURCE_NOT_TEXT');
  });
});

describe('근거 패널 원본 내려받기(A-24)', () => {
  it('엑셀(spreadsheet)은 탭 없이 내려받기만 있다', () => {
    renderPanel({ ...textDoc, source_kind: 'spreadsheet' });
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.getByText('원문 (파싱 결과)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '원본 내려받기' })).toBeInTheDocument();
  });

  it('source_kind가 null이면(원본 미보관) 탭도 내려받기도 없다', () => {
    renderPanel({ ...textDoc, source_kind: null });
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '원본 내려받기' })).not.toBeInTheDocument();
  });

  it('내려받기가 성공하면 서버 Content-Disposition의 이름(filename*, 한글)으로 저장한다', async () => {
    const { calls } = renderPanel(textDoc);
    await userEvent.click(screen.getByRole('button', { name: '원본 내려받기' }));
    await waitFor(() => expect(saved).toEqual([KOREAN]));
    expect(downloads(calls).map((c) => c.path)).toEqual([`/documents/${textDoc.doc_id}/source`]);
  });

  it.each([
    [404, 'SOURCE_MISSING', '보관된 원본 파일을 찾지 못했습니다'],
    [429, 'DOWNLOAD_BUSY', '내려받기가 많습니다. 잠시 뒤 다시 시도해 주세요']
  ])('내려받기가 %s %s면 저장하지 않고 서버 문장을 보인다', async (status, code, message) => {
    renderPanel(textDoc, { download: { status, body: { error: { code, message, details: null } }, def: 'ApiError' } });
    await userEvent.click(screen.getByRole('button', { name: '원본 내려받기' }));
    expect(await screen.findByRole('status')).toHaveTextContent(message);
    expect(saved).toEqual([]);
  });
});

describe('Content-Disposition 이름 읽기', () => {
  it('filename*(UTF-8)을 먼저, 없으면 filename, 둘 다 없으면 null', () => {
    expect(dispositionFilename(DISPOSITION)).toBe(KOREAN);
    expect(dispositionFilename('attachment; filename="plain.md"')).toBe('plain.md');
    expect(dispositionFilename("attachment; filename=\"x.md\"; filename*=UTF-8''%E0%A4%A")).toBe('x.md'); // 잘못된 인코딩
    expect(dispositionFilename('attachment')).toBeNull();
    expect(dispositionFilename(null)).toBeNull();
  });
});

describe('오류 위치 표시(KAN-95): 오류 바탕색과 문구는 강조와 상관없이 남는다', () => {
  const NOTICE = '※ 오류가 있는 속성의 근거 위치입니다';
  const ERROR_BG = 'bg-status-err-soft/40'; // 속성 표의 오류 행과 같은 바탕색
  const blockOf = (id: string) => document.querySelector<HTMLElement>(`[data-block="${id}"]`) as HTMLElement;

  it('파싱 결과: 오류 블록은 오류 바탕색과 문구를 보이고, 다른 블록을 강조하는 동안에도 그대로 남는다', () => {
    const panel = renderPanel(textDoc);
    expect(blockOf('b2').className).toContain(ERROR_BG);
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    panel.rerender('b1');
    expect(blockOf('b1').className).toContain('bg-doc-highlight');
    expect(blockOf('b2').className).toContain(ERROR_BG);
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
  });

  it('파싱 결과: 오류 블록 자체를 강조하면 다른 강조와 같은 노랑이 되고, 문구는 남는다', () => {
    const panel = renderPanel(textDoc);
    panel.rerender('b2');
    expect(blockOf('b2').className).toContain('bg-doc-highlight');
    expect(blockOf('b2').className).not.toContain(ERROR_BG);
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
  });

  it('원문: 오류 블록 줄 자체를 강조하면 다른 강조와 같은 노랑이 된다', async () => {
    const panel = renderPanel(textDoc);
    await userEvent.click(screen.getByRole('tab', { name: '원문' }));
    await screen.findByText('BOLT, HEX M8-30 STS Zn');
    panel.rerender('b2');
    await waitFor(() => expect(lineOf(2)).toHaveAttribute('data-highlight', 'true'));
    expect(lineOf(2).className).toContain('bg-doc-highlight');
    expect(lineOf(2).className).not.toContain(ERROR_BG);
  });
});

describe('A-28 압축 원본 내려받기 경로', () => {
  it('묶음 id를 인코딩해 /upload-batches/{id}/source로 보내고, 실패는 ApiError(서버 코드)로 던진다', async () => {
    const calls = stubApi([['GET', /^\/upload-batches\/[^/]+\/source$/, [
      { status: 404, body: { error: { code: 'SOURCE_NOT_STORED', message: '압축 원본이 없습니다', details: null } }, def: 'ApiError' }
    ]]]);
    const err = await downloadBatchSource('a/b').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe('SOURCE_NOT_STORED');
    expect(calls.map((c) => c.path)).toEqual(['/upload-batches/a%2Fb/source']);
  });
});
