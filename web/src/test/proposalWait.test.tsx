// 온톨로지 제안 대기(A-18)의 취소와 시간 초과(BUG-002).
// A-18 응답을 테스트가 원하는 때 풀어 주려고 fetchStub 대신 이 파일의 작은 대역을 쓴다. 응답은 계약 예시이고 스키마로 검사한다.
// 화면의 대기 간격·제한 시간은 vi.mock으로 바꿔 둔다. 단위 테스트는 실제 함수(vi.importActual)를 부른다.
// 시간 경과는 테스트가 정한다: Date만 가짜로 두고(setTimeout은 실제라 testing-library 대기는 그대로) A-18 응답 하나마다
// 시계를 POLL_STEP_MS만큼 옮긴다. 그래서 시간 초과 전 A-18 횟수가 실행 속도와 상관없이 정해진다(병렬 실행에서 흔들리지 않는다).
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type * as Client from '../api/client';
import type { ClassNode, DraftView, OntologyProposalView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import ReviewPage from '../pages/ReviewPage';
import { example } from './fetchStub';
import { assertMatches, type DefRef } from './schema';

const SHORT_WAIT = { intervalMs: 0, timeoutMs: 1000 };
const POLL_STEP_MS = 600; // 응답 하나마다 지나는 가짜 시간. 600(≤1000)에서는 다시 묻고 1200(>1000)에서 시간 초과: A-18 정확히 2번
const POLLS_BEFORE_TIMEOUT = 2;

vi.mock('../api/client', async (importOriginal) => {
  const real = await importOriginal<typeof Client>();
  return {
    ...real,
    waitForProposal: (id: string, opts: Client.WaitOptions = {}) => real.waitForProposal(id, { ...opts, ...SHORT_WAIT })
  };
});

const queued = example<OntologyProposalView>('OntologyProposalView.spec08_queued');
const finished = example<OntologyProposalView>('OntologyProposalView.spec08_draft');
const base = example<DraftView>('DraftView.spec08_can_request');
const draftA: DraftView = { ...base, ontology_proposal: queued, can_request_proposal: false };
const finishedA = example<DraftView>('DraftView.spec08_proposal_draft');
const REVIEW_B = '01JBX8V4Y6A8C0E2G4J6M8P0ZZ';
const draftB: DraftView = {
  ...base, review_id: REVIEW_B, review_no: 'rv-9999', can_request_proposal: false, ontology_proposal: null,
  document: { ...base.document, review_id: REVIEW_B, filename: 'other-spec.md' }
};

type Reply = { body: unknown; def: DefRef; status?: number };
type Handler = (path: string) => Reply | Promise<Reply>;

/** 경로마다 응답 함수를 둔다. 정하지 않은 요청은 실패한다. 기록은 "GET /drafts/…" 꼴 */
function stubFetch(routes: [method: string, path: RegExp, handler: Handler][]): string[] {
  const calls: string[] = [];
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^\/api\/v1/, '');
    // 카드 안 그래프(A-34, KAN-133)는 이 파일이 보는 A-18 대기와 무관하다. 기록하지 않고 예시로 답한다
    if (path.endsWith('/graph')) return new Response(JSON.stringify(example('ProposalGraphView.nut_draft')), { status: 200, headers: { 'Content-Type': 'application/json' } });
    calls.push(`${method} ${path}`);
    const route = routes.find(([m, re]) => m === method && re.test(path));
    if (!route) throw new Error(`대역에 정하지 않은 요청: ${method} ${path}`);
    const reply = await route[2](path);
    assertMatches(reply.def, reply.body);
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  });
  return calls;
}

/** 테스트가 풀어 줄 때까지 끝나지 않는 응답 */
function deferred(): { promise: Promise<Reply>; release: (r: Reply) => void } {
  let release: (r: Reply) => void = () => {};
  const promise = new Promise<Reply>((resolve) => { release = resolve; });
  return { promise, release };
}

const asDraft = (d: DraftView): Reply => ({ body: d, def: 'DraftView' });
const asProposal = (p: OntologyProposalView): Reply => ({ body: p, def: 'OntologyProposalView' });
const classes: Reply = { body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' };
const draftsById = (byId: Record<string, DraftView>): Handler => (path) => {
  const id = path.split('/').pop() ?? '';
  const d = byId[id];
  if (!d) throw new Error(`정하지 않은 검토 건 ${id}`);
  return asDraft(d);
};

/** Date만 가짜로 둔다. 시계는 tick()을 부를 때만 움직인다 */
function fakeClock(): () => void {
  vi.useFakeTimers({ toFake: ['Date'] });
  return () => vi.setSystemTime(Date.now() + POLL_STEP_MS);
}
afterEach(() => vi.useRealTimers());

function GoTo({ to }: { to: string }) {
  const navigate = useNavigate();
  return <button type="button" onClick={() => navigate(to)}>다른 검토 건으로</button>;
}

function renderReview(reviewId: string) {
  return render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/review/${reviewId}`]}>
        <GoTo to={`/review/${REVIEW_B}`} />
        <Routes>
          <Route path="/review/:reviewId" element={<ReviewPage />} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
}

/** 대기 중인 Promise 사슬(fetch → json → setState)을 모두 흘려보낸다 */
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

const card = () => screen.getByLabelText('온톨로지 제안');

describe('온톨로지 제안 대기(A-18) 취소와 시간 초과', () => {
  it('다른 검토 건으로 옮긴 뒤 옛 제안의 A-18이 끝나도 옛 검토 건을 다시 읽거나 화면을 덮지 않는다', async () => {
    const user = userEvent.setup();
    const late = deferred();
    const calls = stubFetch([
      ['GET', /^\/drafts\/[^/]+$/, draftsById({ [draftA.review_id]: draftA, [REVIEW_B]: draftB })],
      ['GET', /^\/ontology-proposals\//, () => late.promise],
      ['GET', /^\/classes$/, () => classes]
    ]);
    renderReview(draftA.review_id);
    await within(await screen.findByLabelText('온톨로지 제안')).findByText('제안을 만드는 중');
    await waitFor(() => expect(calls).toContain(`GET /ontology-proposals/${queued.proposal_id}`));
    await user.click(screen.getByRole('button', { name: '다른 검토 건으로' }));
    await screen.findByText('rv-9999');
    const before = calls.length;
    late.release(asProposal(finished));
    await settle();
    expect(calls.slice(before)).toEqual([]); // 옛 검토 건의 A-04도, 다음 A-18도 보내지 않는다
    expect(screen.getByText('rv-9999')).toBeInTheDocument();
    expect(screen.queryByText(draftA.review_no)).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('화면을 떠난 뒤 A-18이 끝나도 A-04를 다시 부르지 않는다', async () => {
    const late = deferred();
    const calls = stubFetch([
      ['GET', /^\/drafts\/[^/]+$/, draftsById({ [draftA.review_id]: draftA })],
      ['GET', /^\/ontology-proposals\//, () => late.promise],
      ['GET', /^\/classes$/, () => classes]
    ]);
    const { unmount } = renderReview(draftA.review_id);
    await waitFor(() => expect(calls).toContain(`GET /ontology-proposals/${queued.proposal_id}`));
    unmount();
    const before = calls.length;
    late.release(asProposal(finished));
    await settle();
    expect(calls.slice(before)).toEqual([]);
  });

  it('제한 시간이 지나면 문구와 "다시 확인"을 보이고, 누르면 A-18을 다시 물어 끝난 제안으로 다시 그린다', async () => {
    const user = userEvent.setup();
    const tick = fakeClock();
    let done = false;
    const calls = stubFetch([
      ['GET', /^\/drafts\/[^/]+$/, () => asDraft(done ? finishedA : draftA)],
      ['GET', /^\/ontology-proposals\//, () => { tick(); return asProposal(done ? finished : queued); }],
      ['GET', /^\/classes$/, () => classes]
    ]);
    const polls = () => calls.filter((c) => c.startsWith('GET /ontology-proposals/')).length;
    renderReview(draftA.review_id);
    expect(await screen.findByText('온톨로지 제안을 기다리다 시간이 지났습니다')).toBeInTheDocument();
    const recheck = within(card()).getByRole('button', { name: '다시 확인' });
    expect(polls()).toBe(POLLS_BEFORE_TIMEOUT);
    await settle();
    expect(polls()).toBe(POLLS_BEFORE_TIMEOUT); // 시간이 지나면 더 묻지 않는다
    done = true;
    await user.click(recheck);
    await within(card()).findByText('제안 초안 · 관리자 검토 대기');
    expect(polls()).toBe(POLLS_BEFORE_TIMEOUT + 1);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(within(card()).queryByRole('button', { name: '다시 확인' })).toBeNull();
  });
});

describe('waitForProposal', () => {
  it('신호를 끊으면 다음 A-18을 보내지 않고 AbortError로 끝난다', async () => {
    const real = await vi.importActual<typeof Client>('../api/client');
    const calls = stubFetch([['GET', /^\/ontology-proposals\//, () => asProposal(queued)]]);
    const ctrl = new AbortController();
    const waiting = real.waitForProposal(queued.proposal_id, { signal: ctrl.signal, intervalMs: 60_000 });
    await waitFor(() => expect(calls).toHaveLength(1));
    ctrl.abort();
    await expect(waiting).rejects.toSatisfy(real.isAbort);
    expect(calls).toHaveLength(1);
  });

  it('제한 시간이 지나면 408 PROPOSAL_TIMEOUT', async () => {
    const real = await vi.importActual<typeof Client>('../api/client');
    const tick = fakeClock();
    const calls = stubFetch([['GET', /^\/ontology-proposals\//, () => { tick(); return asProposal(queued); }]]);
    await expect(real.waitForProposal(queued.proposal_id, SHORT_WAIT))
      .rejects.toMatchObject({ status: 408, code: 'PROPOSAL_TIMEOUT' });
    expect(calls).toHaveLength(POLLS_BEFORE_TIMEOUT);
  });

  it('기본 간격·제한 시간은 한곳(PROPOSAL_WAIT·ACTION_WAIT)에 있다', async () => {
    const real = await vi.importActual<typeof Client>('../api/client');
    expect(real.PROPOSAL_WAIT).toEqual({ intervalMs: 1000, timeoutMs: 300_000 });
    expect(real.ACTION_WAIT).toEqual({ intervalMs: 500, timeoutMs: 120_000 });
  });
});
