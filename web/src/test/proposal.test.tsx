// 온톨로지 제안(CR-003)이 서버 값만 보고 그려지는지 본다. 버튼(can_request_proposal), 상태별 카드, 고정 오류 문장,
// 텍스트 노드로만 그리기, class_suggestion의 기본 선택·진행 버튼, class_assignment의 '사람이 지정', 목록 배지.
// 응답은 계약 예시(contracts/examples)를 주는 fetch 대역(fetchStub.ts)이다. 서버 규칙은 백엔드 테스트가 본다.
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ActionView, ClassNode, DocumentView, DraftView, OntologyProposalView, ReviewQueuePage as QueuePage } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import ReviewPage from '../pages/ReviewPage';
import QueueView from '../pages/status/QueueView';
import ProposalPanel, { DECLINED_GUIDE } from '../pages/review/ProposalPanel';
import { TEST_REVIEWER, draftOf, example, presetReviewer, stubApi, type Call, type Reply } from './fetchStub';

const asDraft = (draft: DraftView): Reply => ({ body: draft, def: 'DraftView' });
const asProposal = (p: OntologyProposalView, status = 200): Reply => ({ status, body: p, def: 'OntologyProposalView' });
const proposalDraft = example<OntologyProposalView>('OntologyProposalView.spec08_draft');
const proposalQueued = example<OntologyProposalView>('OntologyProposalView.spec08_queued');
const proposalFailed = example<OntologyProposalView>('OntologyProposalView.spec08_failed');

function leaf(code: string, label: string): ClassNode {
  return { code, label, leaf: true, part_count: 0, children: [] };
}
// 반영 뒤의 클래스 트리(A-15는 현재 규칙): 볼트 둘 + 새 너트
const treeWithNut: ClassNode = {
  code: 'MechanicalPart', label: '기계 부품', leaf: false, part_count: 3, children: [{
    code: 'Fastener', label: '체결 부품', leaf: false, part_count: 3, children: [
      { code: 'Bolt', label: '볼트', leaf: false, part_count: 3, children: [leaf('HexBolt', '육각볼트'), leaf('HexFlangeBolt', '육각플랜지볼트')] },
      { code: 'Nut', label: '너트', leaf: false, part_count: 0, children: [leaf('HexNut', '육각너트')] }
    ]
  }]
};

function open(drafts: DraftView[], extra: [string, RegExp, Reply[]][] = [], tree: ClassNode = example<ClassNode>('ClassNode.tree')): Call[] {
  presetReviewer();
  const calls = stubApi([
    ...extra,
    ['GET', /^\/drafts\/[^/]+$/, drafts.map(asDraft)],
    ['GET', /^\/classes$/, [{ body: [tree], def: 'ClassNode[]' }]],
    // 검토 화면이 진입 때 읽는 결정 이력(CR-004 A-20). 이력 패널은 history.test.tsx가 본다
    ['GET', /^\/reviews\/[^/]+\/history$/, [{ body: example('ReviewHistoryView.registered'), def: 'ReviewHistoryView' }]]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/review/${(drafts[0] as DraftView).review_id}`]}>
        <Routes>
          <Route path="/review/:reviewId" element={<ReviewPage />} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}

const requestButton = () => screen.queryByRole('button', { name: /온톨로지 제안 요청|제안 다시 요청/ });

describe('온톨로지 제안', () => {
  it('제안 버튼은 can_request_proposal일 때만 그린다', async () => {
    open([draftOf('spec06_low_confidence')]); // 저신뢰지만 서버가 false(생성 함수 미조립 등)
    await screen.findByLabelText('클래스 지정');
    expect(requestButton()).toBeNull();
    expect(screen.queryByLabelText('온톨로지 제안')).toBeNull();
  });

  it('버튼을 누르면 A-17을 한 번 보내고, A-18로 끝난 제안을 받아 서버 값으로 다시 그린다', async () => {
    const user = userEvent.setup();
    const calls = open(
      [example<DraftView>('DraftView.spec08_can_request'), example<DraftView>('DraftView.spec08_proposal_draft')],
      [
        ['POST', /\/ontology-proposals$/, [asProposal(proposalQueued, 202)]],
        ['GET', /^\/ontology-proposals\//, [asProposal(proposalDraft)]]
      ]
    );
    await user.click(await screen.findByRole('button', { name: '온톨로지 제안 요청' }));
    const card = await screen.findByLabelText('온톨로지 제안');
    await within(card).findByText('제안 초안 · 관리자 검토 대기');
    expect(within(card).getByText('육각너트')).toBeInTheDocument();
    expect(within(card).getByText(/tolerance_missing/)).toBeInTheDocument();
    expect(requestButton()).toBeNull(); // 서버가 can_request_proposal=false(draft가 있다)
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0]?.body).toEqual({ reviewer: TEST_REVIEWER, review_round: 1 });
    expect(calls.some((c) => c.path.startsWith('/actions'))).toBe(false); // A-16은 쓰지 않는다
  });

  it.each<[OntologyProposalView['status'], Partial<OntologyProposalView>, string]>([
    ['queued', {}, '제안을 만드는 중'],
    ['running', {}, '제안을 만드는 중'],
    ['draft', {}, '제안 초안 · 관리자 검토 대기'],
    ['invalid', { check: { errors: [{ code: 'not_additive', target: 'Class:HexBolt', message: '기존 클래스를 바꾼다' }], warnings: [], impacts: [] } }, '검사를 통과하지 못한 제안'],
    ['accepted', {}, '등록 승인됨 · 관리자 반영 대기'],
    ['declined', {}, '웹에서 반려됨 · 관리자 확인 대기'],
    ['approved', {}, '관리자가 원본에 반영했습니다 · sync 대기'],
    ['applied', { applied_version: '0.4.0' }, '새 규칙에 반영됐습니다'],
    ['rejected', { decision_reason: '너트는 다음 분기에' }, '관리자가 반려했습니다'],
    ['superseded', {}, '다른 제안으로 반영됐습니다']
  ])('제안 카드는 상태 %s를 고정 문구로 보인다', (status, changes, title) => {
    render(<ProposalPanel proposal={{ ...proposalDraft, status, ...changes }} canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    expect(screen.getByText(title)).toBeInTheDocument();
    if (status === 'invalid') expect(screen.getByText(/기존 클래스를 바꾼다/)).toBeInTheDocument();
    if (status === 'applied') expect(screen.getByText('규칙 버전 0.4.0에 반영됐습니다.')).toBeInTheDocument();
    if (status === 'rejected') expect(screen.getByText('반려 사유: 너트는 다음 분기에')).toBeInTheDocument();
  });

  it('관계 그래프 링크는 본문이 있는 상태에만 있고 제안 화면으로 간다(CR-010 X4)', () => {
    const { rerender } = render(<ProposalPanel proposal={proposalDraft} canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    expect(screen.getByRole('link', { name: '관계 그래프로 보기' })).toHaveAttribute('href', `/ontology/proposals/${proposalDraft.proposal_id}`);
    for (const status of ['queued', 'running', 'failed'] as const) {
      rerender(<ProposalPanel proposal={{ ...proposalDraft, status }} canRequest={false} requesting={false} onRequest={() => {}} />);
      expect(screen.queryByRole('link', { name: '관계 그래프로 보기' })).toBeNull();
    }
    for (const status of ['invalid', 'accepted', 'declined', 'approved', 'applied'] as const) {
      rerender(<ProposalPanel proposal={{ ...proposalDraft, status }} canRequest={false} requesting={false} onRequest={() => {}} />);
      expect(screen.getByRole('link', { name: '관계 그래프로 보기' })).toBeInTheDocument();
    }
  });

  it('마지막 웹 판단을 한 줄로 보이고, current가 거짓이면 "이전 판단"을 붙인다(J15)', () => {
    const acceptedP = example<OntologyProposalView>('OntologyProposalView.spec08_accepted');
    const last = acceptedP.last_decision as NonNullable<OntologyProposalView['last_decision']>;
    const { rerender } = render(<ProposalPanel proposal={acceptedP} canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    const line = screen.getByTestId('last-decision');
    expect(line).toHaveTextContent('마지막 웹 판단: 등록 승인');
    expect(line).toHaveTextContent(`${last.reviewer} (본인 확인 안 됨)`);
    expect(within(line).queryByText('이전 판단')).toBeNull();
    rerender(<ProposalPanel proposal={{ ...acceptedP, status: 'draft', last_decision: { ...last, current: false } }} canRequest={false} requesting={false} onRequest={() => {}} />);
    expect(within(screen.getByTestId('last-decision')).getByText('이전 판단')).toBeInTheDocument();
    rerender(<ProposalPanel proposal={{ ...acceptedP, last_decision: null }} canRequest={false} requesting={false} onRequest={() => {}} />);
    expect(screen.queryByTestId('last-decision')).toBeNull();
  });

  it('declined에는 다시 요청하는 길을 고정 안내로 보인다(J14). 다른 상태에는 없다', () => {
    const { rerender } = render(<ProposalPanel proposal={{ ...proposalDraft, status: 'declined' }} canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    expect(screen.getByText(DECLINED_GUIDE)).toBeInTheDocument();
    expect(DECLINED_GUIDE).toContain('클래스를 지정해 라운드를 넘기거나');
    rerender(<ProposalPanel proposal={{ ...proposalDraft, status: 'accepted' }} canRequest={false} requesting={false} onRequest={() => {}} />);
    expect(screen.queryByText(DECLINED_GUIDE)).toBeNull();
  });

  it('마지막 판단의 이름·메모는 텍스트로만 그린다', () => {
    const attack = '<img src=x onerror="window.__pwned=1">';
    const acceptedP = example<OntologyProposalView>('OntologyProposalView.spec08_accepted');
    const last = acceptedP.last_decision as NonNullable<OntologyProposalView['last_decision']>;
    const { container } = render(<ProposalPanel proposal={{ ...acceptedP, last_decision: { ...last, reviewer: attack, comment: attack } }}
      canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByTestId('last-decision').textContent).toContain(attack);
  });

  it('실패는 서버가 준 고정 문장만 보이고 오류 코드나 원문을 보이지 않는다. 다시 요청은 서버가 허용할 때만', () => {
    const { rerender } = render(<ProposalPanel proposal={proposalFailed} canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    const card = screen.getByLabelText('온톨로지 제안');
    expect(within(card).getByText(proposalFailed.error ?? '')).toBeInTheDocument();
    expect(within(card).queryByText(/llm_error/)).toBeNull();
    expect(requestButton()).toBeNull();
    rerender(<ProposalPanel proposal={proposalFailed} canRequest requesting={false} onRequest={() => {}} />);
    expect(screen.getByRole('button', { name: '제안 다시 요청' })).toBeInTheDocument();
  });

  it('제안의 문자열은 텍스트 노드로만 그린다(<img onerror>를 넣어도 요소가 생기지 않는다)', () => {
    const attack = '<img src=x onerror="window.__pwned=1">';
    const hostile: OntologyProposalView = {
      ...proposalDraft,
      reason: `<b>굵게</b>${attack}`,
      classes: proposalDraft.classes.map((c) => ({ ...c, label_ko: attack, definition: `<script>alert(1)</script>`, terms: [attack] })),
      properties: proposalDraft.properties.map((p) => ({ ...p, label_ko: attack, quote: { ...p.quote, quote: attack } })),
      check: { errors: [{ code: 'text_rejected', target: attack, message: attack }], warnings: [], impacts: [attack] }
    };
    const { container } = render(<ProposalPanel proposal={hostile} canRequest={false} requesting={false} onRequest={() => {}} />, { wrapper: MemoryRouter });
    expect(container.querySelector('img, script, b')).toBeNull();
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined();
    expect(container.textContent).toContain(attack);
    expect(container.textContent).toContain('<script>alert(1)</script>');
  });

  it('class_suggestion이 있으면 클래스 패널의 기본 선택과 진행 버튼이 그 클래스이고, 진행은 A-13 set_class다', async () => {
    const user = userEvent.setup();
    const suggested = example<DraftView>('DraftView.spec08_class_suggestion');
    const queued: ActionView = { action_id: `${suggested.review_id}-r1`, review_id: suggested.review_id, kind: 'class', status: 'queued', result: null, error: null };
    const done: ActionView = { ...queued, status: 'done', result: { review_status: 'in_review', review_round: 2, part_no: null, returned_issues: [] } };
    const calls = open([suggested], [
      ['POST', /\/class$/, [{ status: 202, body: queued, def: 'ActionView' }]],
      ['GET', /^\/actions\//, [{ body: done, def: 'ActionView' }]]
    ], treeWithNut);
    const panel = await screen.findByLabelText('클래스 지정');
    await within(panel).findByRole('option', { name: '육각너트 (HexNut)' });
    expect((within(panel).getByLabelText('다른 클래스 선택') as HTMLSelectElement).value).toBe('HexNut');
    expect(within(panel).getByRole('group', { name: '반영된 온톨로지 제안' })).toHaveTextContent('규칙 0.4.0');
    await user.click(within(panel).getByRole('button', { name: '제안된 클래스로 진행 (육각너트)' }));
    await screen.findAllByLabelText('클래스 지정');
    expect(calls.find((c) => c.path.endsWith('/class'))?.body).toMatchObject({ class_code: 'HexNut', review_round: 1 });
  });

  it('class_suggestion이 없으면 기본 선택이 없다', async () => {
    open([draftOf('spec06_low_confidence')]);
    const panel = await screen.findByLabelText('클래스 지정');
    await within(panel).findByRole('option', { name: '육각플랜지볼트 (HexFlangeBolt)' }); // 목록이 채워진 뒤에 본다(빈 목록이면 늘 '')
    expect((within(panel).getByLabelText('다른 클래스 선택') as HTMLSelectElement).value).toBe('');
    expect(within(panel).queryByRole('group', { name: '반영된 온톨로지 제안' })).toBeNull();
  });

  it('class_assignment가 있으면 매핑 점수 대신 "사람이 지정"을 보인다', async () => {
    const user = userEvent.setup();
    const assigned: DraftView = { ...draftOf('spec06_after_set_class'), class_assignment: { class_code: 'HexBolt', reviewer: 'kim', review_round: 1 } };
    open([assigned]);
    await user.click(await screen.findByRole('button', { name: '클래스 변경' }));
    const panel = await screen.findByLabelText('클래스 지정');
    expect(within(panel).getByText(/사람이 지정 · kim · 라운드 1/)).toBeInTheDocument();
    expect(within(panel).queryByText(/매핑 점수/)).toBeNull();
  });

  it('검토 대기 목록은 proposal_state 배지를 서버 값대로 보인다', async () => {
    const doc = example<DocumentView>('DocumentView.spec03_in_review');
    // 목록은 CR-004 A-21(검토 대기 목록)이다. 필터 선택지(A-14·A-15)는 빈 목록으로 준다
    const page: QueuePage = {
      ...example<QueuePage>('ReviewQueuePage.example'),
      items: [
        { ...doc, proposal_state: 'ready' },
        { ...doc, review_id: 'R2', review_no: 'rv-0010', proposal_state: 'applied' },
        { ...doc, review_id: 'R3', review_no: 'rv-0011' },
        // CR-010: 웹 판단 상태(accepted·declined)와 원본 반영(approved)은 다른 문구다
        { ...doc, review_id: 'R4', review_no: 'rv-0012', proposal_state: 'accepted' },
        { ...doc, review_id: 'R5', review_no: 'rv-0013', proposal_state: 'declined' },
        { ...doc, review_id: 'R6', review_no: 'rv-0014', proposal_state: 'approved' }
      ],
      total: 6
    };
    stubApi([
      ['GET', /^\/review-queue/, [{ body: page, def: 'ReviewQueuePage' }]],
      ['GET', /^\/classes$/, [{ body: [], def: 'ClassNode[]' }]],
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]
    ]);
    render(<MemoryRouter><QueueView refreshKey={0} /></MemoryRouter>);
    expect(await screen.findByText('제안 검토 대기')).toBeInTheDocument();
    expect(screen.getByText('새 클래스 반영됨')).toBeInTheDocument();
    expect(screen.getByText('제안 등록 승인됨')).toBeInTheDocument();
    expect(screen.getByText('제안 웹 반려')).toBeInTheDocument();
    expect(screen.getByText('제안 원본 반영됨')).toBeInTheDocument();
    expect(screen.getAllByText(/^제안|^새 클래스/)).toHaveLength(5); // 제안이 없는 건(null)은 배지가 없다
  });
});
