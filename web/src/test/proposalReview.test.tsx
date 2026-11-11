// 온톨로지 제안 목록·판단 화면(CR-010 C10-4, A-33~A-35). 응답은 계약 예시(contracts/examples)를 주는 fetch 대역이다.
// 화면은 판단하지 않는다: 단추는 decision.allowed, 막는 이유는 decision.blockers, 보내는 expected_status·expected_digest는 A-34 값 그대로.
// 서버 규칙(상태 기계·지문·멱등)은 백엔드 테스트가 본다.
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import App from '../App';
import type { OntologyProposalPage, ProposalDecisionResult, ProposalGraphView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import { DECISION_NOTICE } from '../pages/ontology/proposals/DecisionPanel';
import ProposalReviewPage, { REVIEW_PAGE_TEXT } from '../pages/ontology/proposals/ProposalReviewPage';
import ProposalsPage from '../pages/ontology/proposals/ProposalsPage';
import { APPLY_BY_CLI, BLOCKER_TEXT, DEMO_NOTICE } from '../pages/ontology/proposals/proposalText';
import { TEST_REVIEWER, example, presetReviewer, stubApi, type Call, type Reply } from './fetchStub';

const graph = (name: string): ProposalGraphView => example<ProposalGraphView>(`ProposalGraphView.${name}`);
const asGraph = (v: ProposalGraphView, status = 200): Reply => ({ status, body: v, def: 'ProposalGraphView' });
const asPage = (p: OntologyProposalPage): Reply => ({ body: p, def: 'OntologyProposalPage' });
const fail = (status: number, code: string, message: string, details: Record<string, unknown> | null = null): Reply =>
  ({ status, body: { error: { code, message, details } }, def: 'ApiError' });
const accepted = example<ProposalDecisionResult>('ProposalDecisionResult.accepted');
const asResult = (r: ProposalDecisionResult): Reply => ({ body: r, def: 'ProposalDecisionResult' });
/** 다른 예시와 겹치지 않는 지문: 화면이 받은 값을 그대로 돌려보내는지 본다 */
const DIGEST = `v1:${'ab'.repeat(32)}`;

const draftView = (): ProposalGraphView => ({ ...graph('nut_draft'), content_digest: DIGEST });
/** 웹 반려된 제안: 다시 등록 승인만 할 수 있다(서버 값을 바꿔 넣는다) */
const declinedView = (): ProposalGraphView => {
  const v = draftView();
  return {
    ...v, proposal: { ...v.proposal, status: 'declined' },
    decision: { ...v.decision, allowed: ['accept'], blockers: ['status_not_decidable'] }
  };
};
/** 관리자가 원본에 반영한 제안: 웹 판단 없음 */
const approvedView = (): ProposalGraphView => {
  const v = draftView();
  return { ...v, proposal: { ...v.proposal, status: 'approved' }, decision: { ...v.decision, allowed: [], blockers: ['status_not_decidable'] } };
};

const PROPOSAL_ID = graph('nut_draft').proposal.proposal_id;
const graphRe = /^\/ontology-proposals\/[^/]+\/graph$/;
const decisionRe = /^\/ontology-proposals\/[^/]+\/decision$/;

/** 판단 화면을 그린다. 그래프(A-34)는 차례대로, 판단(A-35)은 주면 그 응답 */
function openReview(graphs: Reply[], decision: Reply[] = [], name: string | null = TEST_REVIEWER): Call[] {
  presetReviewer(name);
  // 실제 그래프 컴포넌트(C10-3)가 폭 질의를 써도 jsdom에서 그려지게 데스크톱 폭으로 둔다
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
  const calls = stubApi([
    ['GET', graphRe, graphs],
    ['POST', decisionRe, decision]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/ontology/proposals/${PROPOSAL_ID}`]}>
        <Routes>
          <Route path="/ontology/proposals/:proposalId" element={<ProposalReviewPage />} />
          <Route path="/review/:reviewId" element={<p>검토 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}

const count = (calls: Call[], method: string, re: RegExp) => calls.filter((c) => c.method === method && re.test(c.path)).length;
const panel = async () => screen.findByRole('region', { name: '판단' });
const acceptButton = () => screen.queryByRole('button', { name: '등록 승인' });
const declineButton = () => screen.queryByRole('button', { name: '반려' });

describe('제안 목록(A-33)', () => {
  function openList(path: string, pages: Reply[]): Call[] {
    const calls = stubApi([['GET', /^\/ontology-proposals(\?.*)?$/, pages]]);
    render(
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/ontology/proposals" element={<ProposalsPage />} />
          <Route path="/ontology/proposals/:proposalId" element={<p>판단 화면</p>} />
        </Routes>
      </MemoryRouter>
    );
    return calls;
  }
  const page = () => example<OntologyProposalPage>('OntologyProposalPage.default');

  it('서버 기본 목록(상태 없이)을 그리고 상태·개수·마지막 판단을 서버 값대로 보인다', async () => {
    const calls = openList('/ontology/proposals', [asPage(page())]);
    const rows = await screen.findAllByTestId('proposal-row');
    expect(rows).toHaveLength(2);
    expect(calls[0]?.path).toBe('/ontology-proposals?page=1&size=25');
    expect(within(rows[0] as HTMLElement).getByText('스프링핀')).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByText('판단 대기')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText('등록 승인 · 반영 대기')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText('경고 1')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText(/본인 확인 안 됨/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '전체' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('상태 칩을 누르면 그 상태로 다시 묻고 1쪽부터 본다', async () => {
    const user = userEvent.setup();
    const calls = openList('/ontology/proposals?page=2', [asPage({ ...page(), page: 2, total: 30 }), asPage({ ...page(), items: [] })]);
    await screen.findAllByTestId('proposal-row');
    await user.click(screen.getByRole('button', { name: '등록 승인' }));
    expect(await screen.findByText('이 조건의 제안이 없습니다')).toBeInTheDocument();
    expect(calls.map((c) => c.path)).toEqual(['/ontology-proposals?page=2&size=25', '/ontology-proposals?status=accepted&page=1&size=25']);
    expect(screen.getByRole('button', { name: '등록 승인' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('쪽 나눔은 서버 total·size로 계산하고 다음 쪽을 묻는다', async () => {
    const user = userEvent.setup();
    const calls = openList('/ontology/proposals?status=draft', [asPage({ ...page(), total: 45 }), asPage({ ...page(), total: 45, page: 2 })]);
    expect(await screen.findByText('총 45건 · 1 / 3 쪽')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '이전' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '다음' }));
    expect(await screen.findByText('총 45건 · 2 / 3 쪽')).toBeInTheDocument();
    expect(calls.map((c) => c.path)).toEqual(['/ontology-proposals?status=draft&page=1&size=25', '/ontology-proposals?status=draft&page=2&size=25']);
  });

  it('행을 누르면 판단 화면으로 간다', async () => {
    const user = userEvent.setup();
    openList('/ontology/proposals', [asPage(page())]);
    const rows = await screen.findAllByTestId('proposal-row');
    await user.click(within(rows[1] as HTMLElement).getByText('rv-0008'));
    expect(await screen.findByText('판단 화면')).toBeInTheDocument();
  });

  it('목록 문자열은 텍스트로만 그린다', async () => {
    const attack = '<img src=x onerror="window.__pwned=1">';
    const p = page();
    const hostile = { ...p, items: p.items.map((s) => ({ ...s, target_label: attack, last_decision: s.last_decision && { ...s.last_decision, reviewer: attack } })) };
    openList('/ontology/proposals', [asPage(hostile)]);
    await screen.findAllByTestId('proposal-row');
    expect(document.querySelector('img')).toBeNull();
    expect(screen.getAllByText(attack).length).toBeGreaterThan(0);
  });
});

describe('메뉴(CR-010 X4)', () => {
  it('사이드바 온톨로지 구역의 스크롤 영역 안에 "온톨로지 제안"이 있고 목록으로 간다', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
    stubApi([
      ['GET', /^\/documents/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'DocumentPage' }]],
      ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
      ['GET', /^\/ontology\/versions/, [{ body: example('OntologyVersionPage.two_versions'), def: 'OntologyVersionPage' }]],
      ['GET', /^\/ontology-proposals(\?.*)?$/, [asPage(example<OntologyProposalPage>('OntologyProposalPage.default'))]]
    ]);
    render(<MemoryRouter initialEntries={['/ontology/versions']}><App /></MemoryRouter>);
    const nav = screen.getByRole('navigation', { name: '온톨로지' });
    const link = within(nav).getByRole('link', { name: '온톨로지 제안' });
    const menu = document.querySelector('#app-sidebar-menu') as HTMLElement;
    expect(menu).toContainElement(link);
    expect(link).toHaveAttribute('href', '/ontology/proposals');
    await userEvent.click(link);
    expect(await screen.findByRole('heading', { name: '온톨로지 제안' })).toBeInTheDocument();
    expect(link).toHaveAttribute('aria-current', 'page');
    expect(within(nav).getByRole('link', { name: '스키마 버전' })).not.toHaveAttribute('aria-current');
    expect(document.querySelector('header')).toHaveTextContent('온톨로지 제안');
  });
});

describe('판단 화면 상태(A-34)', () => {
  it('draft: 등록 승인·반려 단추, 고정 안내, 검토 건 링크, 기준 → 현재', async () => {
    openReview([asGraph(draftView())]);
    const p = await panel();
    expect(within(p).getByRole('button', { name: '등록 승인' })).toBeInTheDocument();
    expect(within(p).getByRole('button', { name: '반려' })).toBeInTheDocument();
    expect(within(p).getByText(APPLY_BY_CLI)).toBeInTheDocument();
    expect(within(p).getByText('아직 웹 판단이 없습니다')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /검토 건 rv-0008/ })).toHaveAttribute('href', `/review/${draftView().proposal.review_id}`);
    expect(screen.queryByText(REVIEW_PAGE_TEXT.stale)).toBeNull();
    expect(screen.queryByText(DEMO_NOTICE)).toBeNull();
  });

  it('accepted: 반려만 있고 막는 이유 문장, 판단 이력에 "이전 판단"(current=false) 표기', async () => {
    openReview([asGraph(graph('nut_accepted_history'))]);
    const p = await panel();
    expect(acceptButton()).toBeNull();
    expect(declineButton()).toBeInTheDocument();
    expect(within(p).getByText(BLOCKER_TEXT.status_not_decidable)).toBeInTheDocument();
    const history = within(p).getAllByTestId('decision-history');
    expect(history).toHaveLength(2);
    expect(within(history[0] as HTMLElement).queryByText('이전 판단')).toBeNull();
    expect(within(history[1] as HTMLElement).getByText('이전 판단')).toBeInTheDocument();
    expect(within(history[1] as HTMLElement).getByText('반려')).toBeInTheDocument();
  });

  it('declined: 다시 등록 승인만 있다', async () => {
    openReview([asGraph(declinedView())]);
    await panel();
    expect(acceptButton()).toBeInTheDocument();
    expect(declineButton()).toBeNull();
    expect(screen.getAllByText('웹 반려').length).toBeGreaterThan(0);
  });

  it('approved: 판단 단추가 없고 이름·메모 칸도 없다', async () => {
    openReview([asGraph(approvedView())]);
    const p = await panel();
    expect(acceptButton()).toBeNull();
    expect(declineButton()).toBeNull();
    expect(within(p).queryByLabelText(/검토자 이름/)).toBeNull();
    expect(within(p).getAllByText('원본 반영됨 · sync 대기').length).toBeGreaterThan(0);
  });

  it('invalid(덮어 그리기): 단추 없음, invalid_proposal 문장, 덮어 그리기 띠, 변경 목록 없음, 검사 결과는 출처별', async () => {
    const user = userEvent.setup();
    openReview([asGraph(graph('nut_invalid_overlay'))]);
    const p = await panel();
    expect(acceptButton()).toBeNull();
    expect(declineButton()).toBeNull();
    expect(within(p).getByText(BLOCKER_TEXT.invalid_proposal)).toBeInTheDocument();
    expect(screen.getByText(/현재 규칙 위에 제안 본문을 덮어 그렸고/)).toBeInTheDocument(); // 그래프 컴포넌트(C10-3)의 띠
    await user.click(screen.getByRole('tab', { name: /변경 목록/ }));
    expect(screen.getByText(REVIEW_PAGE_TEXT.noChanges)).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /검사 결과/ }));
    expect(screen.getAllByTestId('finding')).toHaveLength(3);
    expect(within(screen.getByRole('region', { name: '현재 규칙 기준' })).getAllByTestId('finding')).toHaveLength(2);
    expect(within(screen.getByRole('region', { name: '생성 때' })).getAllByTestId('finding')).toHaveLength(1);
  });

  it('stale: 띠 문구와 basis_check_failed 문장, 반려만 있다', async () => {
    openReview([asGraph(graph('nut_stale_already_present'))]);
    const p = await panel();
    expect(screen.getByText(REVIEW_PAGE_TEXT.stale)).toBeInTheDocument();
    expect(within(p).getByText(BLOCKER_TEXT.basis_check_failed)).toBeInTheDocument();
    expect(acceptButton()).toBeNull();
    expect(declineButton()).toBeInTheDocument();
  });

  it('변경 목록 탭은 CR-007 변경 표(ChangeTable)로 서버 변경을 그린다', async () => {
    const user = userEvent.setup();
    openReview([asGraph(draftView())]);
    await panel();
    await user.click(screen.getByRole('tab', { name: /변경 목록/ }));
    expect(screen.getByRole('tab', { name: /변경 목록/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getAllByTestId('change-row')).toHaveLength(draftView().changes.length);
  });

  it('enabled 거짓이면 "웹 판단을 껐습니다"만 보이고 단추가 없다. demo면 데모 문구', async () => {
    const v = draftView();
    openReview([asGraph({ ...v, decision: { ...v.decision, enabled: false, demo: true, allowed: [], blockers: ['web_decisions_disabled'] } })]);
    const p = await panel();
    expect(within(p).getByText(BLOCKER_TEXT.web_decisions_disabled)).toBeInTheDocument();
    expect(within(p).getByText(DEMO_NOTICE)).toBeInTheDocument();
    expect(acceptButton()).toBeNull();
    expect(declineButton()).toBeNull();
  });

  it('없는 제안(404)은 서버 문장과 다시 불러오기를 보인다', async () => {
    openReview([fail(404, 'PROPOSAL_NOT_FOUND', '제안을 찾을 수 없습니다')]);
    expect(await screen.findByText('제안을 찾을 수 없습니다')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '다시 불러오기' })).toBeInTheDocument();
  });

  it('판단 이력의 이름·메모는 텍스트로만 그린다', async () => {
    const attack = '<img src=x onerror="window.__pwned=1">';
    const v = graph('nut_accepted_history');
    const history = v.decision.history.map((h) => ({ ...h, reviewer: attack, comment: attack }));
    openReview([asGraph({ ...v, decision: { ...v.decision, history } })]);
    await panel();
    expect(document.querySelector('img')).toBeNull();
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined();
  });
});

describe('판단 보내기(A-35)', () => {
  it('등록 승인: 확인 창(새 요소 개수) → 받은 상태·지문 그대로 보내고 → A-34를 다시 읽는다', async () => {
    const user = userEvent.setup();
    const calls = openReview([asGraph(draftView()), asGraph(graph('nut_accepted_history'))], [asResult(accepted)]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    const dialog = await screen.findByRole('dialog', { name: '등록 승인' });
    expect(within(dialog).getByText(/새 클래스 2 · 새 속성 1 · 새 개념 0/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: '등록 승인 확정' }));
    expect(await screen.findByText('등록 승인 판단을 저장했습니다')).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      reviewer: TEST_REVIEWER, decision: 'accept', expected_status: 'draft', expected_digest: DIGEST, comment: ''
    });
    await waitFor(() => expect(count(calls, 'GET', graphRe)).toBe(2));
    expect(await screen.findAllByTestId('decision-history')).toHaveLength(2);
    expect(acceptButton()).toBeNull();
  });

  it('승인을 빠르게 두 번 눌러도 요청은 하나다', async () => {
    const user = userEvent.setup();
    const calls = openReview([asGraph(draftView()), asGraph(graph('nut_accepted_history'))], [asResult(accepted)]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    const confirm = within(await screen.findByRole('dialog')).getByRole('button', { name: '등록 승인 확정' });
    act(() => {
      confirm.click();
      confirm.click();
    });
    await screen.findByText('등록 승인 판단을 저장했습니다');
    expect(count(calls, 'POST', decisionRe)).toBe(1);
  });

  it('반려는 메모가 비면 막고, 적으면 decline과 메모를 보낸다', async () => {
    const user = userEvent.setup();
    const declined = { ...accepted, decision: { ...accepted.decision, decision: 'decline' as const, to_status: 'declined' as const } };
    const calls = openReview([asGraph(draftView()), asGraph(declinedView())], [asResult(declined)]);
    await panel();
    await user.click(declineButton() as HTMLElement);
    expect(await screen.findByText(DECISION_NOTICE.commentRequired)).toBeInTheDocument();
    expect(screen.getByLabelText(/메모/)).toHaveFocus();
    expect(count(calls, 'POST', decisionRe)).toBe(0);
    await user.type(screen.getByLabelText(/메모/), '근거 인용이 짧음');
    await user.click(declineButton() as HTMLElement);
    await screen.findByText('반려 판단을 저장했습니다');
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      reviewer: TEST_REVIEWER, decision: 'decline', expected_status: 'draft', expected_digest: DIGEST, comment: '근거 인용이 짧음'
    });
  });

  it('메모 칸은 계약 상한(1000자)을 maxLength로 두고 남은 글자 수를 보인다', async () => {
    const user = userEvent.setup();
    openReview([asGraph(draftView())]);
    await panel();
    const box = screen.getByLabelText(/메모/);
    expect(box).toHaveAttribute('maxLength', '1000');
    await user.type(box, '가나다');
    expect(screen.getByText('997자 남음')).toBeInTheDocument();
  });

  it('이름이 비면 요청을 막고 이름 칸에 초점을 준다', async () => {
    const user = userEvent.setup();
    const calls = openReview([asGraph(draftView())], [], null);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(await screen.findByText('검토자 이름을 입력해야 요청할 수 있습니다')).toBeInTheDocument();
    expect(screen.getByLabelText(/검토자 이름/)).toHaveFocus();
    expect(count(calls, 'POST', decisionRe)).toBe(0);
  });

  it('409 PROPOSAL_STATE_CHANGED: 알림을 남기고 A-34를 다시 읽는다(다시 읽은 뒤에도 알림이 남는다)', async () => {
    const user = userEvent.setup();
    const changed = example('ApiError.proposal_state_changed');
    const calls = openReview([asGraph(draftView()), asGraph(graph('nut_accepted_history'))], [{ status: 409, body: changed, def: 'ApiError' }]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '등록 승인 확정' }));
    expect(await screen.findByText(DECISION_NOTICE.changed)).toBeInTheDocument();
    await waitFor(() => expect(count(calls, 'GET', graphRe)).toBe(2));
    expect(await screen.findAllByTestId('decision-history')).toHaveLength(2); // 새 내용으로 다시 그렸다
    expect(screen.getByText(DECISION_NOTICE.changed)).toBeInTheDocument();
    expect(screen.getByText(/409 PROPOSAL_STATE_CHANGED/)).toBeInTheDocument();
  });

  it('409 DECISION_NOT_ALLOWED: 서버 blockers를 문장으로 보이고 다시 읽는다', async () => {
    const user = userEvent.setup();
    const calls = openReview([asGraph(draftView()), asGraph(graph('nut_stale_already_present'))],
      [{ status: 409, body: example('ApiError.decision_not_allowed'), def: 'ApiError' }]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '등록 승인 확정' }));
    const alert = await screen.findByText(new RegExp(DECISION_NOTICE.notAllowed));
    expect(alert).toHaveTextContent(BLOCKER_TEXT.basis_check_failed);
    await waitFor(() => expect(count(calls, 'GET', graphRe)).toBe(2));
    expect(await screen.findByText(REVIEW_PAGE_TEXT.stale)).toBeInTheDocument();
  });

  it('403 WEB_DECISION_DISABLED: 꺼짐 알림, 다시 읽은 뒤 단추가 사라진다', async () => {
    const user = userEvent.setup();
    const v = draftView();
    const off = { ...v, decision: { ...v.decision, enabled: false, allowed: [], blockers: ['web_decisions_disabled' as const] } };
    const calls = openReview([asGraph(v), asGraph(off)], [fail(403, 'WEB_DECISION_DISABLED', '웹 판단이 꺼져 있습니다')]);
    await panel();
    await user.type(screen.getByLabelText(/메모/), '사유');
    await user.click(declineButton() as HTMLElement);
    expect(await screen.findByText(DECISION_NOTICE.disabled)).toBeInTheDocument();
    await waitFor(() => expect(declineButton()).toBeNull());
    expect(acceptButton()).toBeNull();
    expect(count(calls, 'GET', graphRe)).toBe(2);
  });

  it('같은 판단 반복(replayed): 다시 쓰지 않았다고 알린다', async () => {
    const user = userEvent.setup();
    openReview([asGraph(draftView()), asGraph(graph('nut_accepted_history'))], [asResult({ ...accepted, replayed: true })]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '등록 승인 확정' }));
    expect(await screen.findByText(DECISION_NOTICE.replayed)).toBeInTheDocument();
  });

  it('503: 저장되지 않았다고 알리고 다시 읽지 않으며 단추는 다시 쓸 수 있다', async () => {
    const user = userEvent.setup();
    const calls = openReview([asGraph(draftView())], [fail(503, 'ONTOLOGY_BUSY', '온톨로지 저장소가 바쁩니다')]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '등록 승인 확정' }));
    expect(await screen.findByText(DECISION_NOTICE.busy)).toBeInTheDocument();
    expect(screen.getByText(/503 ONTOLOGY_BUSY/)).toBeInTheDocument();
    expect(count(calls, 'GET', graphRe)).toBe(1);
    expect(acceptButton()).toBeEnabled();
  });

  it('판단은 200인데 A-34 다시 읽기가 503이면 "판단은 저장됐습니다"와 다시 불러오기, 단추는 막힌다', async () => {
    const user = userEvent.setup();
    const calls = openReview([asGraph(draftView()), fail(503, 'ONTOLOGY_BUSY', '온톨로지 저장소가 바쁩니다'), asGraph(graph('nut_accepted_history'))],
      [asResult(accepted)]);
    await panel();
    await user.click(acceptButton() as HTMLElement);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '등록 승인 확정' }));
    expect(await screen.findByText(REVIEW_PAGE_TEXT.savedButReloadFailed)).toBeInTheDocument();
    expect(acceptButton()).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '다시 불러오기' }));
    await waitFor(() => expect(screen.queryByText(REVIEW_PAGE_TEXT.savedButReloadFailed)).toBeNull());
    expect(count(calls, 'GET', graphRe)).toBe(3);
    expect(await screen.findAllByTestId('decision-history')).toHaveLength(2);
  });
});
