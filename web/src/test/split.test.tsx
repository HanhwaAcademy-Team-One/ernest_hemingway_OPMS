// 분할 확인(CR-012 v1.4, A-36·A-37). 화면은 서버 값(allowed, plan_state, reasons, decision)만 보고 그리며,
// 체크를 푼 후보 번호를 exclude로 보내고, 서버의 409·422 문장을 그대로 보인다. 응답은 계약 예시를 쓴다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ToastProvider } from '../components/ui';
import type { DocumentPage, DocumentView, SplitProposalView } from '../contract.gen';
import SplitPage from '../pages/SplitPage';
import StatusPage from '../pages/StatusPage';
import { TEST_REVIEWER, example, presetReviewer, stubApi, type Call, type Reply } from './fetchStub';
import { assertMatches } from './schema';

const table = example<SplitProposalView>('SplitProposalView.spec09_table_rows');
const ambiguous = example<SplitProposalView>('SplitProposalView.ambiguous_single');
const confirmed = example<SplitProposalView>('SplitProposalView.spec10_sections_confirmed');
const multi = example<DocumentView>('DocumentView.multi_candidate');

const asView = (v: SplitProposalView, status = 200): Reply => ({ status, body: v, def: 'SplitProposalView' });
const apiError = (status: number, code: string, message: string): Reply => ({ status, body: { error: { code, message, details: null } }, def: 'ApiError' });
const accepted: Reply = { status: 200, body: multi, def: 'DocumentView' };

function open(get: Reply[], post: Reply[] = [accepted], name: string | null = TEST_REVIEWER): Call[] {
  presetReviewer(name);
  const calls = stubApi([
    ['GET', /^\/documents\/[^/]+\/split$/, get],
    ['POST', /^\/documents\/[^/]+\/split$/, post]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/documents/${table.doc_id}/split`]}>
        <Routes>
          <Route path="/documents/:docId/split" element={<SplitPage />} />
          <Route path="/documents" element={<p>처리 현황 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}
const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST');
const splitButton = () => screen.getByRole('button', { name: '이대로 나누기' });
const noSplitButton = () => screen.getByRole('button', { name: '나누지 않기' });
const cardOf = (title: RegExp | string) => screen.getByText(title).closest('article') as HTMLElement;

describe('분할 확인 화면', () => {
  it('파일 이름, 확인 이유(서버 문장), 규칙이 권한 것을 위에 보인다', async () => {
    open([asView(table)]);
    expect(await screen.findByText(table.filename, { exact: false })).toBeInTheDocument();
    expect(screen.getByText(table.reasons[0]?.message as string)).toBeInTheDocument();
    expect(screen.getByText('규칙은 부품 4개로 나누기를 권합니다')).toBeInTheDocument();
  });

  it('블록을 후보별로 묶고 후보마다 체크박스(기본 체크)와 표시 이름을 보이며, 공통 블록은 공통 표시와 함께 흐리게 그린다', async () => {
    open([asView(table)]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes).toHaveLength(4);
    boxes.forEach((b) => expect(b).toBeChecked());
    const first = within(cardOf(table.proposal?.candidates[0]?.label as string));
    expect(first.getByText(/품명=육각볼트 \| 규격=M10x50 \| 재질=SUS304/)).toBeInTheDocument();
    const common = within(cardOf('공통 블록'));
    expect(common.getByText('협력사: 한빛정밀')).toBeInTheDocument();
    expect(common.getAllByText('공통')).toHaveLength(2);
    expect(first.queryByText('공통')).toBeNull();
    expect(screen.queryByRole('tab')).toBeNull(); // 나눠 보기 안이 없으면 탭이 없다
  });

  it('allowed에 있는 버튼만 그린다(권장 분할: 이대로 나누기·나누지 않기)', async () => {
    open([asView({ ...table, allowed: ['no_split'] })]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    expect(screen.queryByRole('button', { name: '이대로 나누기' })).toBeNull();
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
    expect(noSplitButton()).toBeInTheDocument();
  });

  it('체크를 푼 후보 번호가 exclude이고, 결정자 이름과 함께 A-37로 보내면 처리 현황으로 간다', async () => {
    const calls = open([asView(table)]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    await userEvent.click(screen.getByRole('checkbox', { name: '후보 4 포함' }));
    expect(within(cardOf('품명=합계 | 수량=500')).getByText(/후보에서 뺌/)).toBeInTheDocument();
    await userEvent.click(splitButton());
    await screen.findByText('처리 현황 화면');
    const [post] = posts(calls) as [Call];
    expect(post.path).toBe(`/documents/${table.doc_id}/split`);
    expect(post.body).toEqual({ action: 'split', use: 'proposal', exclude: [4], reviewer: TEST_REVIEWER });
    assertMatches('SplitDecisionIn', post.body);
  });

  it('나누지 않기는 no_split을 보낸다(체크를 풀어 둔 값은 보내지 않는다)', async () => {
    const calls = open([asView(table)]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    await userEvent.click(screen.getByRole('checkbox', { name: '후보 1 포함' }));
    await userEvent.click(noSplitButton());
    await screen.findByText('처리 현황 화면');
    expect(posts(calls).map((c) => c.body)).toEqual([{ action: 'no_split', use: 'proposal', exclude: [], reviewer: TEST_REVIEWER }]);
  });

  it('검토자 이름이 비면 요청을 보내지 않는다', async () => {
    const calls = open([asView(table)], [accepted], null);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    await userEvent.click(splitButton());
    expect(await screen.findByText('검토자 이름을 입력해야 요청할 수 있습니다')).toBeInTheDocument();
    expect(posts(calls)).toHaveLength(0);
  });

  it('후보 표시 이름과 블록 텍스트는 HTML로 해석하지 않는다', async () => {
    const html = '<img src=x onerror=alert(1)>';
    const view: SplitProposalView = {
      ...table,
      proposal: table.proposal && { ...table.proposal, candidates: table.proposal.candidates.map((c, i) => (i === 0 ? { ...c, label: html } : c)) },
      blocks: table.blocks.map((b) => (b.block_id === 'r5' ? { ...b, text: '<b>굵게</b>' } : b))
    };
    open([asView(view)]);
    expect(await screen.findByText(html)).toBeInTheDocument();
    expect(screen.getByText('<b>굵게</b>')).toBeInTheDocument();
    expect(document.body.querySelector('img')).toBeNull();
    expect(document.body.querySelector('b')).toBeNull();
  });
});

describe('분할 확인 화면의 나눠 보기 탭', () => {
  it('권장이 나누지 않기이고 나눠 보기 안이 있으면 탭을 보이고, 나누지 않은 문서 탭에서는 나누기 버튼이 없다', async () => {
    open([asView(ambiguous)]);
    await screen.findByText('규칙은 나누지 않기를 권합니다');
    expect(screen.getByRole('tab', { name: '나누지 않은 문서' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: '나눠 보기' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '이대로 나누기' })).toBeNull();
    expect(noSplitButton()).toBeInTheDocument();
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
  });

  it('나눠 보기 탭은 그 안을 보이고, 이대로 나누기는 use=alternative로 보낸다', async () => {
    const calls = open([asView(ambiguous)]);
    await screen.findByText('규칙은 나누지 않기를 권합니다');
    await userEvent.click(screen.getByRole('tab', { name: '나눠 보기' }));
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    expect(screen.getByText('## 볼트 치수')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: '후보 2 포함' }));
    await userEvent.click(splitButton());
    await screen.findByText('처리 현황 화면');
    expect(posts(calls).map((c) => c.body)).toEqual([{ action: 'split', use: 'alternative', exclude: [2], reviewer: TEST_REVIEWER }]);
    assertMatches('SplitDecisionIn', posts(calls)[0]?.body);
  });

  it('권장 분할과 나눠 보기 안이 함께 있으면 탭 둘을 보이고, 탭을 바꾸면 체크를 푼 상태를 비운다', async () => {
    const both: SplitProposalView = { ...table, alternative: ambiguous.alternative, allowed: ['split_proposal', 'split_alternative', 'no_split'] };
    open([asView(both)]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    expect(screen.getByRole('tab', { name: '권장 분할' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('checkbox', { name: '후보 1 포함' }));
    await userEvent.click(screen.getByRole('tab', { name: '나눠 보기' }));
    await userEvent.click(screen.getByRole('tab', { name: '권장 분할' }));
    expect(screen.getByRole('checkbox', { name: '후보 1 포함' })).toBeChecked();
  });
});

describe('분할 확인 화면의 확인 뒤', () => {
  it('확인 뒤에는 결정 내용을 읽기 전용으로 보이고(버튼·체크·이름 칸 없음) 문서 현황 링크가 있다', async () => {
    open([asView(confirmed)]);
    const result = within(await screen.findByRole('region', { name: '확인 결과' }));
    expect(result.getByText(/이대로 나누기 · 권장 안 · kim/)).toBeInTheDocument();
    expect(result.getByRole('link', { name: '문서 현황으로' })).toHaveAttribute('href', '/documents');
    expect(screen.queryByRole('button', { name: '이대로 나누기' })).toBeNull();
    expect(screen.queryByRole('button', { name: '나누지 않기' })).toBeNull();
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
    expect(screen.queryByLabelText(/검토자 이름/)).toBeNull();
  });

  it('뺀 후보는 읽기 전용 화면에서도 후보에서 뺀 것으로 보인다', async () => {
    const decided: SplitProposalView = {
      ...table, plan_state: 'confirmed', allowed: [],
      decision: { action: 'split', use: 'proposal', exclude: [4], reviewer: 'kim', decided_at: '2026-11-05T02:10:00+00:00' }
    };
    open([asView(decided)]);
    const result = within(await screen.findByRole('region', { name: '확인 결과' }));
    expect(result.getByText(/뺀 후보 4/)).toBeInTheDocument();
    expect(within(cardOf('품명=합계 | 수량=500')).getByText(/후보에서 뺌/)).toBeInTheDocument();
  });
});

describe('분할 확인 화면의 오류', () => {
  it('남은 후보가 2개 미만이어도 버튼을 막지 않고, 서버 422 문장을 그대로 보인다', async () => {
    const message = '남은 후보가 2개 미만입니다. 나누지 않기를 고르세요';
    const calls = open([asView(table)], [apiError(422, 'SPLIT_TOO_FEW', message)]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    for (const no of [2, 3, 4]) await userEvent.click(screen.getByRole('checkbox', { name: `후보 ${no} 포함` }));
    expect(splitButton()).toBeEnabled();
    await userEvent.click(splitButton());
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('alert')).toHaveTextContent('422 SPLIT_TOO_FEW');
    expect(posts(calls)).toHaveLength(1);
    expect(splitButton()).toBeEnabled();
    expect(screen.queryByText('처리 현황 화면')).toBeNull();
  });

  it('409 SPLIT_NOT_PENDING이면 다시 읽어 먼저 확인한 결정 내용을 보인다', async () => {
    const message = '이미 분할을 확인한 문서입니다';
    const calls = open([asView(table), asView(confirmed)], [apiError(409, 'SPLIT_NOT_PENDING', message)]);
    await screen.findByText('규칙은 부품 4개로 나누기를 권합니다');
    await userEvent.click(splitButton());
    const result = await screen.findByRole('region', { name: '확인 결과' });
    expect(result).toHaveTextContent('이대로 나누기');
    expect(screen.getByRole('alert')).toHaveTextContent(message);
    expect(calls.filter((c) => c.method === 'GET')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: '이대로 나누기' })).toBeNull();
  });

  it('404 SPLIT_NOT_FOUND면 서버 문장과 처리 현황 링크를 보인다', async () => {
    open([apiError(404, 'SPLIT_NOT_FOUND', '이 문서에는 확인할 분할안이 없습니다')]);
    expect(await screen.findByRole('alert')).toHaveTextContent('이 문서에는 확인할 분할안이 없습니다');
    expect(screen.getByRole('link', { name: '처리 현황' })).toHaveAttribute('href', '/documents');
  });
});

describe('문서 현황의 분할 확인', () => {
  const pending = (extra: Partial<DocumentView> = {}): DocumentView => ({
    ...multi, doc_id: table.doc_id, filename: table.filename, status: 'uploaded', current_stage: null, review_round: 0, last_action: null,
    plan_state: 'proposed', candidate: null, candidates: [], ...extra
  });
  const page = (items: DocumentView[], total = items.length): Reply => ({ body: { items, total, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' });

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
      ['GET', /^\/documents\?plan_state=proposed/, [page([pending()], 3)]],
      ['GET', /^\/documents\?/, [page([pending(), { ...pending(), doc_id: '01JC1A4K5N7Q9S1V3X5Z7B9D77', review_id: '01JC1A4M6P8R0T2W4Y6A8C0E77', filename: 'plain.md', plan_state: null }])]]
    ]);
    const row = within((await screen.findByText(table.filename)).closest('tr') as HTMLElement);
    expect(row.getByText('분할 확인 필요')).toBeInTheDocument();
    expect(row.queryByRole('button', { name: '이 문서 처리' })).toBeNull();
    expect(row.getByText('분할 확인 대기')).toBeInTheDocument();
    expect(row.getByRole('link', { name: '분할 확인' })).toHaveAttribute('href', `/documents/${table.doc_id}/split`);
    const plain = within(screen.getByText('plain.md').closest('tr') as HTMLElement);
    expect(plain.getByRole('button', { name: '이 문서 처리' })).toBeInTheDocument();
    expect(plain.queryByText('분할 확인 필요')).toBeNull();
  });

  it('목록 위에 확인 대기 문서 수를 보인다(A-11 plan_state=proposed의 total). 0이면 줄이 없다', async () => {
    const calls = renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [page([], 3)]],
      ['GET', /^\/documents\?/, [page([pending()])]]
    ]);
    expect(await screen.findByText(/분할 확인이 필요한 문서 3건/)).toBeInTheDocument();
    expect(calls.map((c) => c.path)).toContain('/documents?plan_state=proposed&size=1');
  });

  it('확인 대기가 0건이면 안내 줄이 없다', async () => {
    renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [page([], 0)]],
      ['GET', /^\/documents\?/, [page([{ ...pending(), plan_state: null }])]]
    ]);
    await screen.findByText(table.filename);
    expect(screen.queryByText(/분할 확인이 필요한 문서/)).toBeNull();
  });

  it('A-02가 409 SPLIT_CONFIRM_REQUIRED면 서버 문장과 분할 확인 화면 링크를 보인다', async () => {
    const message = '분할 확인이 필요한 문서입니다';
    renderStatus([
      ['POST', /\/process$/, [apiError(409, 'SPLIT_CONFIRM_REQUIRED', message)]],
      ['GET', /^\/documents\?plan_state=proposed/, [page([], 1)]],
      ['GET', /^\/documents\?/, [page([{ ...pending(), plan_state: null }]), page([pending()])]]
    ]);
    await userEvent.click(within((await screen.findByText(table.filename)).closest('tr') as HTMLElement).getByRole('button', { name: '이 문서 처리' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    await userEvent.click(await screen.findByRole('link', { name: '분할 확인 화면으로' }));
    expect(await screen.findByText('분할 확인 화면')).toBeInTheDocument();
  });

  it('분할 확인 대기 문서만 있으면 자동 갱신하지 않는다(사람이 확인해야 움직인다)', async () => {
    renderStatus([
      ['GET', /^\/documents\?plan_state=proposed/, [page([], 1)]],
      ['GET', /^\/documents\?/, [page([pending()])]]
    ]);
    await screen.findByText(table.filename);
    await waitFor(() => expect(screen.getByText('처리 중인 문서 없음')).toBeInTheDocument());
  });
});
