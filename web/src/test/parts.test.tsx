// 부품 상세(S-04)가 출처 문구를 서버의 origin 값으로만 고르는지, 이전 전 품목(A-09 409)을 기존 오류 표시로 보이는지 본다.
// 응답은 계약 예시(contracts/examples)를 주는 fetch 대역(fetchStub.ts)이다. 출처 판단과 409 변환은 백엔드 테스트가 본다(CR-002 D10).
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { ApiError, ClassNode, PartExport, PartView, SourceTextView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import PartsPage from '../pages/PartsPage';
import { example, stubApi, type Call, type Reply } from './fetchStub';

const PART_NO = 'P-00000000001';
const seedPart = example<PartView>('PartView.p00000000001');
const provenanceMissing: ApiError = {
  error: {
    code: 'PROVENANCE_MISSING',
    message: '부품 출처 기록이 없습니다. 관리자가 `registry migrate parts --apply`를 실행해야 합니다',
    details: { part_no: PART_NO, command: 'registry migrate parts --apply' }
  }
};

const sourceText = example<SourceTextView>('SourceTextView.spec03');

/** A-09 응답 하나로 부품 상세 화면을 그린다. 목록(A-08)·내보내기(A-10)·클래스 트리(A-15)·원문(A-25)은 정상 응답 */
function openPartStub(detail: Reply): Call[] {
  return stubApi([
    ['GET', /^\/documents\/[^/]+\/source\/text$/, [{ body: sourceText, def: 'SourceTextView' }]],
    ['GET', /^\/parts\/[^/?]+\/export$/, [{ body: example<PartExport>('PartExport.p00000000001'), def: 'PartExport' }]],
    ['GET', /^\/parts\/[^/?]+$/, [detail]],
    ['GET', /^\/parts(\?|$)/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'PartPage' }]],
    ['GET', /^\/classes$/, [{ body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' }]]
  ]);
}

function renderPart(detail: Reply): Call[] {
  const calls = openPartStub(detail);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/parts/${PART_NO}`]}>
        <Routes>
          <Route path="/parts/:partNo" element={<PartsPage />} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}

describe('부품 상세의 출처 문구(서버 origin 값의 문구 표)', () => {
  it('origin=seed이고 연결 문서가 없으면 초기 등록 데이터', async () => {
    renderPart({ body: { ...seedPart, documents: [] }, def: 'PartView' });
    expect(await screen.findByText(/초기 등록 데이터/)).toBeInTheDocument();
    expect(screen.queryByText(/연결된 문서가 없습니다/)).not.toBeInTheDocument();
  });

  it('origin=review이고 연결 문서가 없으면 연결된 문서가 없습니다', async () => {
    const reviewPart: PartView = { ...seedPart, documents: [], origin: 'review', created_by_review: '01JBX3K5Q7R8S9T0V1W2X3Y4Z5' };
    renderPart({ body: reviewPart, def: 'PartView' });
    expect(await screen.findByText(/연결된 문서가 없습니다/)).toBeInTheDocument();
    expect(screen.queryByText(/초기 등록 데이터/)).not.toBeInTheDocument();
  });

  it('A-09가 409 PROVENANCE_MISSING이면 기존 오류 표시가 서버 message를 보인다', async () => {
    renderPart({ status: 409, body: provenanceMissing, def: 'ApiError' });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(provenanceMissing.error.message);
    expect(alert).toHaveTextContent('409 PROVENANCE_MISSING');
  });
});

// CR-006 5절 5: 연결 문서의 원본 내려받기 아이콘은 서버 값 source_kind가 있을 때만
describe('부품 상세 연결 문서 원본 내려받기(CR-006)', () => {
  it('source_kind가 있는 연결 문서에만 내려받기 아이콘이 있다', async () => {
    const [first] = seedPart.documents;
    if (!first) throw new Error('예시 PartView에 연결 문서가 없습니다');
    const stored = { ...first, doc_id: '01JBXB1A1B3D5F7H9K1N3Q5T7W', filename: 'stored.md', source_kind: 'text' as const };
    const legacy = { ...first, filename: 'legacy.md', source_kind: null };
    renderPart({ body: { ...seedPart, documents: [stored, legacy] }, def: 'PartView' });
    expect(await screen.findByRole('button', { name: 'stored.md 원본 내려받기' })).toBeInTheDocument();
    expect(screen.getByText('legacy.md')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'legacy.md 원본 내려받기' })).not.toBeInTheDocument();
  });
});

// 목록에서 부품을 고르면 그 품번의 상세(A-09)·표준 JSON(A-10)만 보인다
describe('부품 고르기', () => {
  function Where() {
    const l = useLocation();
    return <output data-testid="where">{l.pathname}</output>;
  }
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  const summary = (part_no: string, label: string) => ({
    part_no, label, class_code: seedPart.class_code, class_label: seedPart.class_label, path_labels: seedPart.path_labels, created_at: '2026-10-01T00:00:00Z'
  });
  const exported = example<PartExport>('PartExport.p00000000001');

  /** 목록(A-08)은 items, 상세·내보내기는 detail이 정한다. 부른 경로를 돌려준다 */
  function openList(items: ReturnType<typeof summary>[], detail: (path: string) => Promise<Response>): string[] {
    const calls: string[] = [];
    vi.stubGlobal('fetch', async (url: string) => {
      const path = url.replace(/^\/api\/v1/, '');
      calls.push(path);
      if (path === '/classes') return json([example<ClassNode>('ClassNode.tree')]);
      if (path.startsWith('/parts?')) return json({ items, total: items.length, page: 1, size: 200 });
      return detail(path);
    });
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={['/parts']}>
          <Where />
          <Routes>
            <Route path="/parts" element={<PartsPage />} />
            <Route path="/parts/:partNo" element={<PartsPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    return calls;
  }

  it('A를 고른 뒤 B를 고르면 늦게 도착한 A의 상세·JSON이 B를 덮지 않는다', async () => {
    let releaseA: () => void = () => {};
    const gateA = new Promise<void>((r) => { releaseA = r; });
    const A = 'P-00000000001';
    const B = 'P-00000000002';
    openList([summary(A, '부품 A'), summary(B, '부품 B')], async (path) => {
      if (path.startsWith(`/parts/${A}`)) await gateA;
      const partNo = path.startsWith(`/parts/${A}`) ? A : B;
      if (path.endsWith('/export')) return json({ ...exported, part_no: partNo });
      return json({ ...seedPart, part_no: partNo, label: partNo === A ? '부품 A 상세' : '부품 B 상세' });
    });
    const user = userEvent.setup();
    await user.click(await screen.findByText('부품 A'));
    await user.click(screen.getByText('부품 B'));
    await screen.findByRole('heading', { name: '부품 B 상세' });
    const copyButton = screen.getByRole('button', { name: /JSON 복사/ });
    await waitFor(() => expect(copyButton).toBeEnabled());
    releaseA();
    await new Promise((r) => setTimeout(r, 50)); // 늦은 A 응답이 처리될 틈
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('부품 B 상세');
    // JSON 미리보기는 없앴다(KAN-114). 복사되는 표준 JSON이 B의 것인지로 본다(user-event가 클립보드를 대신한다)
    await user.click(copyButton);
    expect(await navigator.clipboard.readText()).toContain(`"part_no": "${B}"`);
  });

  it("품번에 '#'·'/' 같은 주소 예약 문자가 있어도 그 품번의 상세를 부른다", async () => {
    const calls = openList([summary('HB#08/30', '샵 품번 부품')], async (path) =>
      path.endsWith('/export') ? json({ ...exported, part_no: 'HB#08/30' }) : json({ ...seedPart, part_no: 'HB#08/30', label: '샵 품번 상세' }));
    await userEvent.click(await screen.findByText('샵 품번 부품'));
    expect(await screen.findByRole('heading', { name: '샵 품번 상세' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/parts/HB%2308%2F30');
    expect(calls.filter((c) => /^\/parts\/[^?]/.test(c))).toEqual(['/parts/HB%2308%2F30', '/parts/HB%2308%2F30/export']);
  });
});

// 부품 상세의 원문·단추(KAN-114 추가 기능 6). 표준 JSON 미리보기 자리에 연결 문서의 원문(A-25)을 보이고, 협력사 품번 칸은 없앴다
describe('부품 상세 원문(KAN-114)', () => {
  const [base] = seedPart.documents;
  if (!base) throw new Error('예시 PartView에 연결 문서가 없습니다');
  const docOf = (n: number, linked_at: string, source_kind: 'text' | 'spreadsheet' | null = 'text') => ({
    ...base, doc_id: `01JBXB1A1B3D5F7H9K1N3Q5T${String(n).padStart(2, '0')}`, doc_no: `doc-00${n}`, filename: `spec_${n}.md`, linked_at, source_kind
  });
  const sourceReads = (calls: Call[]) => calls.filter((c) => c.path.endsWith('/source/text')).map((c) => c.path);
  const region = () => within(screen.getByRole('region', { name: '원문' }));

  it('연결 문서가 하나면 고르는 단추 없이 그 문서의 원문을 보인다', async () => {
    const calls = renderPart({ body: { ...seedPart, documents: [docOf(1, '2026-10-30T10:00:00+09:00')] }, def: 'PartView' });
    await screen.findByRole('region', { name: '원문' }); // 상세(A-09)를 읽은 뒤 나타난다
    expect(await region().findByText(sourceText.lines[1] as string)).toBeInTheDocument();
    expect(region().getByText('spec_1.md')).toBeInTheDocument();
    expect(screen.queryByRole('tablist', { name: '원문 문서' })).toBeNull();
    expect(sourceReads(calls)).toEqual([`/documents/${docOf(1, '').doc_id}/source/text`]);
  });

  it('여럿이면 문서 번호 단추로 고르고, 처음에는 가장 최근에 연결된 문서를 보인다', async () => {
    const older = docOf(1, '2026-10-01T09:00:00+09:00');
    const newer = docOf(2, '2026-10-30T09:00:00+09:00');
    const calls = renderPart({ body: { ...seedPart, documents: [older, newer] }, def: 'PartView' });
    const tabs = await screen.findByRole('tablist', { name: '원문 문서' });
    expect(within(tabs).getAllByRole('tab').map((t) => t.textContent)).toEqual(['doc-002', 'doc-001']);
    expect(within(tabs).getByRole('tab', { name: 'doc-002' })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => expect(sourceReads(calls)).toEqual([`/documents/${newer.doc_id}/source/text`]));
    await userEvent.click(within(tabs).getByRole('tab', { name: 'doc-001' }));
    expect(within(tabs).getByRole('tab', { name: 'doc-001' })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => expect(sourceReads(calls).at(-1)).toBe(`/documents/${older.doc_id}/source/text`));
  });

  it('연결 문서가 없으면 원문이 없다고 안내한다', async () => {
    const calls = renderPart({ body: { ...seedPart, documents: [] }, def: 'PartView' });
    expect(await screen.findByText('연결된 원문이 없습니다.')).toBeInTheDocument();
    expect(sourceReads(calls)).toHaveLength(0);
  });

  it('스프레드시트·보관되지 않은 원본은 원문 대신 안내를 보이고 A-25를 부르지 않는다', async () => {
    const calls = renderPart({ body: { ...seedPart, documents: [docOf(1, '2026-10-30T10:00:00+09:00', 'spreadsheet')] }, def: 'PartView' });
    expect(await screen.findByText(/스프레드시트\(xlsx\) 원본은 원문 보기를 지원하지 않습니다/)).toBeInTheDocument();
    expect(sourceReads(calls)).toHaveLength(0);
  });

  it('표준 JSON 미리보기와 협력사 품번 칸이 없고, 상세 단추는 낱말 단위로만 줄을 바꾼다', async () => {
    renderPart({ body: seedPart, def: 'PartView' });
    await screen.findByRole('heading', { level: 2 });
    expect(screen.queryByText(/표준 JSON 미리보기/)).toBeNull();
    expect(screen.queryByText('협력사 품번')).toBeNull();
    expect(screen.getByRole('button', { name: /JSON 복사/ })).toHaveClass('break-keep');
    expect(screen.getByRole('button', { name: /표준 내보내기/ })).toHaveClass('break-keep');
  });
});

// JSON 복사가 막힌 브라우저(KAN-114). 클립보드 API가 거절하면 보이지 않는 글 상자를 선택해 예전 복사 방식으로 복사해 본다
describe('JSON 복사 대체 경로(KAN-114)', () => {
  const withBlockedClipboard = (execResult: boolean) => {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: () => Promise.reject(new Error('blocked')) } });
    const exec = vi.fn(() => execResult);
    Object.defineProperty(document, 'execCommand', { configurable: true, value: exec });
    return exec;
  };

  it('클립보드 API가 막히면 글 상자를 선택해 복사하고, 성공하면 복사했다고 알린다', async () => {
    renderPart({ body: seedPart, def: 'PartView' });
    const button = await screen.findByRole('button', { name: /JSON 복사/ });
    await waitFor(() => expect(button).toBeEnabled());
    const exec = withBlockedClipboard(true);
    button.click();
    expect(await screen.findByText('JSON을 복사했습니다')).toBeInTheDocument();
    expect(exec).toHaveBeenCalledWith('copy');
    expect(document.querySelector('textarea')).toBeNull(); // 쓴 글 상자는 지운다
  });

  it('그래도 복사하지 못하면 표준 내보내기로 내려받으라고 알린다', async () => {
    renderPart({ body: seedPart, def: 'PartView' });
    const button = await screen.findByRole('button', { name: /JSON 복사/ });
    await waitFor(() => expect(button).toBeEnabled());
    withBlockedClipboard(false);
    button.click();
    expect(await screen.findByText('복사하지 못했습니다. 표준 내보내기로 내려받으세요')).toBeInTheDocument();
  });
});

// PR 리뷰: 연결 시각은 글자가 아니라 시각으로 비교한다(시간대 표기 +00:00·+09:00이 섞여도 최근 것이 먼저)
describe('부품 상세 원문 정렬(PR 리뷰)', () => {
  it('시간대 표기가 달라도 실제로 더 최근에 연결된 문서를 먼저 보인다', async () => {
    const [base] = seedPart.documents;
    if (!base) throw new Error('예시 PartView에 연결 문서가 없습니다');
    // 글자로 비교하면 '…T09…'가 '…T01…'보다 뒤라 kst가 먼저지만, 시각은 kst 00:00Z < utc 01:00Z
    const kst = { ...base, doc_id: '01JBXB1A1B3D5F7H9K1N3Q5T81', doc_no: 'doc-0081', linked_at: '2026-10-30T09:00:00+09:00', source_kind: 'text' as const };
    const utc = { ...base, doc_id: '01JBXB1A1B3D5F7H9K1N3Q5T82', doc_no: 'doc-0082', linked_at: '2026-10-30T01:00:00+00:00', source_kind: 'text' as const };
    renderPart({ body: { ...seedPart, documents: [kst, utc] }, def: 'PartView' });
    const tabs = await screen.findByRole('tablist', { name: '원문 문서' });
    expect(within(tabs).getAllByRole('tab').map((t) => t.textContent)).toEqual(['doc-0082', 'doc-0081']);
    expect(within(tabs).getByRole('tab', { name: 'doc-0082' })).toHaveAttribute('aria-selected', 'true');
  });
});
