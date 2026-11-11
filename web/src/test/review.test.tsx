// 검토 화면(S-03)이 서버 값만 보고 버튼을 그리는지, 저장과 반영이 나뉘는지, 이중 클릭이 한 번만 처리되는지 본다.
// 응답은 계약 예시(contracts/examples)를 주는 fetch 대역(fetchStub.ts)이다. 서버 규칙은 백엔드 테스트가 본다.
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ActionView, ClassNode, DraftView, ReviewHistoryView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import { ACTION_WAIT } from '../api/client';
import ReviewPage from '../pages/ReviewPage';
import { TEST_REVIEWER, draftOf, example, presetReviewer, stubApi, type Call, type Reply } from './fetchStub';

function renderReview(reviewId: string) {
  return render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/review/${reviewId}`]}>
        <Routes>
          <Route path="/review/:reviewId" element={<ReviewPage />} />
          <Route path="/parts/:partNo" element={<p>부품 상세 화면</p>} />
          <Route path="/documents" element={<p>처리 현황 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
}

const classes: Reply = { body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' };
const asDraft = (draft: DraftView): Reply => ({ body: draft, def: 'DraftView' });
const asAction = (view: ActionView, status = 200): Reply => ({ status, body: view, def: 'ActionView' });
const registered = example<ActionView>('ActionView.approve_registered');
/** 결정 이력(A-20)의 기본 응답: 기록 없음. 이력 패널은 history.test.tsx가 본다 */
const noHistory = (draft: DraftView): Reply => ({
  body: { review_id: draft.review_id, review_no: draft.review_no, status: draft.document.status, part_no: null, entries: [], omitted: 0 } satisfies ReviewHistoryView,
  def: 'ReviewHistoryView'
});

/** 검토 초안(차례대로) + 승인 결과로 대역을 띄우고 화면을 그린다. extra는 기본 응답보다 먼저 본다 */
function open(drafts: DraftView[], extra: [string, RegExp, Reply[]][] = [], name: string | null = TEST_REVIEWER): Call[] {
  presetReviewer(name);
  const calls = stubApi([
    ...extra, // 테스트가 정한 응답을 먼저 본다
    ['GET', /^\/drafts\/[^/]+$/, drafts.map(asDraft)],
    ['GET', /^\/classes$/, [classes]],
    ['GET', /^\/reviews\/[^/]+\/history$/, [noHistory(drafts[0] as DraftView)]],
    ['POST', /\/approve$/, [asAction(registered, 202)]],
    ['GET', /^\/actions\//, [asAction(registered)]]
  ]);
  renderReview((drafts[0] as DraftView).review_id);
  return calls;
}

const approveButton = () => screen.getByRole('button', { name: '승인' });
const count = (calls: Call[], method: string, suffix: string) => calls.filter((c) => c.method === method && c.path.endsWith(suffix)).length;

describe('검토 화면', () => {
  it('approve_blockers가 있으면 승인 버튼이 비활성이다(spec_03 첫 라운드)', async () => {
    open([draftOf('spec03_round1')]);
    await screen.findByText('추출 속성 검증');
    expect(approveButton()).toBeDisabled();
    expect(approveButton().title).toContain('해결하지 않은 오류 2건');
  });

  it('입력 중이거나 저장분이 있으면 승인할 수 없고, 저장은 PATCH만 보내고 반영(apply)은 보내지 않는다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [['PATCH', /^\/drafts\/[^/]+$/, [asDraft(draftOf('spec03_round2', { strengthGrade: 'A4-80' }))]]]);
    await screen.findByText('추출 속성 검증');
    expect(approveButton()).toBeEnabled();

    await user.clear(screen.getByLabelText('강도 등급 값'));
    await user.type(screen.getByLabelText('강도 등급 값'), 'A4-80');
    expect(approveButton()).toBeDisabled();
    expect(screen.getByText('입력 중')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^저장/ }));
    await screen.findByText('저장됨 · 반영 전');
    expect(approveButton()).toBeDisabled();
    expect(approveButton().title).toContain('서버에 반영하지 않은 저장분 1건');
    expect(calls.find((c) => c.method === 'PATCH')?.body).toMatchObject({ edits: { strengthGrade: 'A4-80' }, review_round: 2 });
    expect(count(calls, 'PATCH', '')).toBe(1);
    expect(count(calls, 'POST', '/apply')).toBe(0);
  });

  it('allowed_actions에 없는 버튼은 그리지 않는다(저신뢰 매핑: 승인·속성 표 없음, 이 클래스로 진행 있음)', async () => {
    open([draftOf('spec06_low_confidence')]);
    await screen.findByLabelText('클래스 지정');
    expect(screen.queryByRole('button', { name: '승인' })).toBeNull();
    expect(screen.queryByText('추출 속성 검증')).toBeNull();
    expect(screen.getByRole('button', { name: /이 클래스로 진행/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '반려' })).toBeInTheDocument();
    // 클래스 목록(A-15)이 채워진다. 다른 리프 선택에는 현재 클래스(HexBolt)가 빠진다
    const panel = screen.getByLabelText('클래스 지정');
    expect(await within(panel).findByRole('option', { name: '육각플랜지볼트 (HexFlangeBolt)' })).toBeInTheDocument();
    expect(within(panel).queryByRole('option', { name: '육각볼트 (HexBolt)' })).toBeNull();
  });

  it('클래스 없음 payload에서는 이 클래스로 진행이 없다(spec_07)', async () => {
    open([draftOf('spec07_no_class')]);
    const panel = await screen.findByLabelText('클래스 지정');
    expect(within(panel).getByText(/분류 없음/)).toBeInTheDocument();
    // 클래스 목록(A-15)이 채워진 뒤에도 진행 버튼은 없고, 리프 클래스는 모두 고를 수 있다
    expect(await within(panel).findByRole('option', { name: '육각볼트 (HexBolt)' })).toBeInTheDocument();
    expect(within(panel).getByRole('option', { name: '육각플랜지볼트 (HexFlangeBolt)' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /이 클래스로 진행/ })).toBeNull();
  });

  it('신규 등록과 반려 선택지는 중복 후보 N건 제목 위에 있다', async () => {
    open([draftOf('spec03_round2')]);
    await screen.findByText('추출 속성 검증');
    const panel = within(screen.getByRole('region', { name: '중복 후보' }));
    const title = panel.getByText(/^중복 후보 \d+건$/);
    for (const control of [panel.getByRole('radio', { name: '신규 등록' }), panel.getByRole('button', { name: /^반려/ })]) {
      expect(control.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
  });

  it('confirmed 후보가 있으면 신규 등록을 고를 수 없다', async () => {
    open([draftOf('spec03_round2')]);
    await screen.findByText('추출 속성 검증');
    expect(screen.getByRole('radio', { name: '신규 등록' })).toBeDisabled();
    expect(screen.getByRole('radio', { name: 'P-00000000001에 연결' })).toBeChecked();
  });

  it('의심까지만인 사유는 서버 플래그(capped·class_capped)대로 보인다(KAN-115)', async () => {
    open([draftOf('spec03_round2')]);
    await screen.findByText('추출 속성 검증');
    const row = (partNo: string) => screen.getByRole('radio', { name: `${partNo}에 연결` }).closest('label') as HTMLElement;
    expect(within(row('P-00000000003')).getByText('다른 종류(클래스)라 의심까지만')).toBeInTheDocument();
    expect(within(row('P-00000000003')).queryByText('불완전한 값이 있어 의심까지만')).toBeNull();
    expect(within(row('P-00000000001')).queryByText('다른 종류(클래스)라 의심까지만')).toBeNull();
  });

  it('문서 출처 협력사 품번 후보에 연결하면 마스터 저장 확인을 받고 confirm_doc_supplier_part_no로 보낸다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec05_doc_supplier_part')]);
    await screen.findByText('문서에서 읽은 협력사 품번으로 찾음');
    await user.click(approveButton());
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByLabelText('문서의 협력사 품번을 마스터에 저장'));
    await user.click(within(dialog).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(calls.find((c) => c.path.endsWith('/approve'))?.body).toMatchObject({ link_to: 'P-00000000001', confirm_doc_supplier_part_no: true, review_round: 1 });
  });

  it('승인을 빠르게 두 번 눌러도 요청은 하나다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec05_doc_supplier_part')]);
    await screen.findByText('추출 속성 검증');
    await user.click(approveButton());
    const confirm = within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' });
    act(() => {
      confirm.click();
      confirm.click();
    });
    await screen.findByText('부품 상세 화면');
    expect(count(calls, 'POST', '/approve')).toBe(1);
  });

  it('되돌아온 이유는 "직전 요청이 반영되지 않았습니다" 아래에 서버 메시지 그대로 보이고 승인은 켜져 있다', async () => {
    const user = userEvent.setup();
    const returned = example<ActionView>('ActionView.approve_returned');
    const stale = draftOf('spec03_stale');
    open([draftOf('spec03_round2'), stale], [
      ['POST', /\/approve$/, [asAction(returned, 202)]],
      ['GET', /^\/actions\//, [asAction(returned)]]
    ]);
    await screen.findByText('추출 속성 검증');
    await user.click(approveButton());
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' }));

    await screen.findByText(/검토로 되돌아왔습니다/);
    const group = await screen.findByRole('group', { name: '직전 요청이 반영되지 않았습니다' });
    const feedback = stale.issues.find((i) => i.code === 'duplicate_appeared');
    expect(within(group).getByText(feedback?.message ?? '')).toBeInTheDocument();
    expect(within(group).queryByText('duplicate_appeared')).toBeNull();
    expect(stale.approve_blockers).toEqual([]);
    expect(approveButton()).toBeEnabled();
  });

  it('spec_03 전체 흐름: 고침 → 저장 → 서버에 반영 → 오류 0건·P-00000000001 확정 → 연결 승인 → 부품 상세', async () => {
    const user = userEvent.setup();
    const round1 = draftOf('spec03_round1');
    const actionId = `${round1.review_id}-r1`;
    const applyQueued: ActionView = { action_id: actionId, review_id: round1.review_id, kind: 'apply', status: 'queued', result: null, error: null };
    const applyDone: ActionView = { ...applyQueued, status: 'done', result: { review_status: 'in_review', review_round: 2, part_no: null, returned_issues: [] } };
    const calls = open([round1, draftOf('spec03_round2')], [
      ['PATCH', /^\/drafts\/[^/]+$/, [asDraft(draftOf('spec03_round1', { material: 'SUS304', strengthGrade: 'A2-70' }))]],
      ['POST', /\/apply$/, [asAction(applyQueued, 202)]],
      ['GET', /-r1$/, [asAction(applyDone)]]
    ]);
    await screen.findByText('추출 속성 검증');
    expect(screen.getByRole('radio', { name: '신규 등록' })).toBeEnabled(); // suspected만 있으면 신규 가능

    await user.selectOptions(screen.getByLabelText('재질 값'), 'SUS304');
    await user.type(screen.getByLabelText('강도 등급 값'), 'A2-70');
    await user.click(screen.getByRole('button', { name: /^저장/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: /서버에 반영 \(2\)/ })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: /서버에 반영/ }));

    await screen.findByText('라운드 2');
    expect(screen.getAllByText('반영됨')).toHaveLength(2);
    expect(screen.getByRole('radio', { name: '신규 등록' })).toBeDisabled();
    expect(screen.getByRole('radio', { name: 'P-00000000001에 연결' })).toBeChecked();
    expect(approveButton()).toBeEnabled();
    expect(count(calls, 'POST', '/apply')).toBe(1);
    expect(count(calls, 'PATCH', '')).toBe(1);

    await user.click(approveButton());
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(calls.find((c) => c.path.endsWith('/approve'))?.body).toMatchObject({ link_to: 'P-00000000001', review_round: 2 });
  });
});

describe('중복 다시 확인(CR-004 5.2절)', () => {
  const hint = { part_nos: ['P-00000000004'], total: 1 };
  /** 재확인이 가능한 초안: resume_actions에 recheck, 재확인 표시(document.recheck)는 주면 넣는다 */
  const recheckable = (name: string, recheck: DraftView['document']['recheck'] = null, pending: DraftView['pending_edits'] = {}): DraftView => {
    const d = draftOf(name, pending);
    return { ...d, document: { ...d.document, recheck }, resume_actions: [...d.allowed_actions, 'recheck'] };
  };
  const recheckButton = () => screen.queryByRole('button', { name: '중복 다시 확인' });

  it('resume_actions에 recheck가 없으면 띠가 있어도 버튼을 그리지 않는다', async () => {
    const d = draftOf('spec03_round2');
    open([{ ...d, document: { ...d.document, recheck: hint } }]);
    const band = await screen.findByRole('region', { name: '재확인 필요' });
    expect(within(band).getByText('P-00000000004')).toBeInTheDocument();
    expect(recheckButton()).toBeNull();
  });

  it('document.recheck가 없으면 띠가 없고, resume_actions에 recheck가 있으면 중복 후보 위에 보조 버튼이 있다', async () => {
    open([recheckable('spec03_round2')]);
    await screen.findByText('추출 속성 검증');
    expect(screen.queryByRole('region', { name: '재확인 필요' })).toBeNull();
    expect(recheckButton()).toBeEnabled();
  });

  it('띠는 새 품번을 보이고 서버가 준 수를 넘치면 "외 n건"을 붙인다', async () => {
    open([recheckable('spec03_round2', { part_nos: ['P-00000000004', 'P-00000000005'], total: 7 })]);
    const band = await screen.findByRole('region', { name: '재확인 필요' });
    expect(within(band).getByText('P-00000000004, P-00000000005 외 5건')).toBeInTheDocument();
    expect(within(band).getByRole('button', { name: '중복 다시 확인' })).toBeEnabled();
    expect(screen.getAllByRole('button', { name: '중복 다시 확인' })).toHaveLength(1); // 띠가 있으면 보조 버튼은 없다
  });

  it('반영하지 않은 저장분이 있으면 버튼이 비활성이고 설명을 보인다', async () => {
    open([recheckable('spec03_round2', hint, { strengthGrade: 'A4-80' })]);
    const band = await screen.findByRole('region', { name: '재확인 필요' });
    expect(within(band).getByRole('button', { name: '중복 다시 확인' })).toBeDisabled();
    expect(within(band).getByText('저장분을 서버에 반영하면 중복도 다시 확인합니다')).toBeInTheDocument();
  });

  it('누르면 A-19 → A-16 → A-04 다시 읽기 순서로 부르고 다음 라운드를 그린다. 결정 이력도 다시 읽는다', async () => {
    const user = userEvent.setup();
    const first = recheckable('spec03_round2', hint);
    const next: DraftView = { ...recheckable('spec03_round2'), review_round: 3, document: { ...first.document, review_round: 3, recheck: null } };
    const actionId = `${first.review_id}-r2`;
    const queued: ActionView = { action_id: actionId, review_id: first.review_id, kind: 'recheck', status: 'queued', result: null, error: null };
    const done: ActionView = { ...queued, status: 'done', result: { review_status: 'in_review', review_round: 3, part_no: null, returned_issues: [] } };
    const calls = open([first, next], [
      ['POST', /\/recheck$/, [asAction(queued, 202)]],
      ['GET', /^\/actions\//, [asAction(done)]]
    ]);
    const band = await screen.findByRole('region', { name: '재확인 필요' });
    await user.click(within(band).getByRole('button', { name: '중복 다시 확인' }));

    await screen.findByText('라운드 3');
    expect(screen.queryByRole('region', { name: '재확인 필요' })).toBeNull();
    const order = calls.filter((c) => /\/recheck$|^\/actions\/|^\/drafts\/[^/]+$/.test(c.path)).map((c) => `${c.method} ${c.path.split('/')[1]}`);
    expect(order).toEqual(['GET drafts', 'POST drafts', 'GET actions', 'GET drafts']);
    expect(calls.find((c) => c.path.endsWith('/recheck'))?.body).toEqual({ reviewer: TEST_REVIEWER, review_round: 2 });
    await waitFor(() => expect(count(calls, 'GET', '/history')).toBe(2)); // 진입 때 한 번, 재개 결과 뒤 한 번
  });

  it('409 응답이면 오류 배너에 서버 메시지를 보이고 초안을 다시 읽는다', async () => {
    const user = userEvent.setup();
    const pendingError = { error: { code: 'PENDING_EDITS', message: '반영하지 않은 저장분이 있습니다. 서버에 반영하면 중복도 다시 확인합니다', details: { prop_keys: ['strengthGrade'] } } };
    const calls = open([recheckable('spec03_round2', hint)], [['POST', /\/recheck$/, [{ status: 409, body: pendingError, def: 'ApiError' }]]]);
    const band = await screen.findByRole('region', { name: '재확인 필요' });
    await user.click(within(band).getByRole('button', { name: '중복 다시 확인' }));
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText(pendingError.error.message)).toBeInTheDocument();
    expect(within(alert).getByText('409 PENDING_EDITS')).toBeInTheDocument();
    await waitFor(() => expect(count(calls, 'GET', draftPath(calls))).toBe(2));
    expect(count(calls, 'GET', '/actions')).toBe(0);
  });
});

/** 첫 A-04 요청 경로(검토 건 id로 끝난다) */
const draftPath = (calls: Call[]) => (calls.find((c) => c.method === 'GET' && /^\/drafts\/[^/]+$/.test(c.path)) as Call).path;

describe('검토자 이름(CR-010 J9)', () => {
  const nameField = () => screen.getByLabelText(/검토자 이름/);
  /** 재개 요청 하나(202 → A-16 done)의 응답 */
  const resumed = (draft: DraftView, kind: ActionView['kind'], reviewStatus: 'in_review' | 'rejected' = 'in_review'): [string, RegExp, Reply[]][] => {
    const queued: ActionView = { action_id: `${draft.review_id}-${kind}`, review_id: draft.review_id, kind, status: 'queued', result: null, error: null };
    const done: ActionView = { ...queued, status: 'done', result: { review_status: reviewStatus, review_round: draft.review_round + 1, part_no: null, returned_issues: [] } };
    return [
      ['POST', new RegExp(`/${kind === 'class' ? 'class' : kind}$`), [asAction(queued, 202)]],
      ['GET', /^\/actions\//, [asAction(done)]]
    ];
  };
  const posted = (calls: Call[], suffix: string) => calls.find((c) => c.method === 'POST' && c.path.endsWith(suffix))?.body;

  it('이름이 비면 승인 확인 창을 열지 않고 문장과 함께 이름 칸에 초점을 준다. 이름을 넣으면 열린다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [], null);
    await screen.findByText('추출 속성 검증');
    expect(nameField()).toHaveValue('');
    await user.click(approveButton());
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByText('검토자 이름을 입력해야 요청할 수 있습니다')).toBeInTheDocument();
    expect(nameField()).toHaveFocus();
    expect(nameField()).toHaveAttribute('aria-invalid', 'true');
    await user.type(nameField(), '박검토');
    expect(screen.queryByText('검토자 이름을 입력해야 요청할 수 있습니다')).toBeNull();
    await user.click(approveButton());
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(calls.filter((c) => c.method !== 'GET')).toHaveLength(0);
  });

  it('공백뿐인 이름도 비었다고 본다(저장·반영 요청을 보내지 않는다)', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [], null);
    await screen.findByText('추출 속성 검증');
    await user.type(nameField(), '   ');
    await user.clear(screen.getByLabelText('강도 등급 값'));
    await user.type(screen.getByLabelText('강도 등급 값'), 'A4-80');
    await user.click(screen.getByRole('button', { name: /^저장/ }));
    expect(screen.getByText('검토자 이름을 입력해야 요청할 수 있습니다')).toBeInTheDocument();
    expect(count(calls, 'PATCH', '')).toBe(0);
  });

  it('수정(A-05 저장·A-12 반영)은 입력한 이름을 보내고, 이름은 브라우저에 기억한다', async () => {
    const user = userEvent.setup();
    const d = draftOf('spec03_round2');
    const calls = open([d, draftOf('spec03_round2')], [
      ['PATCH', /^\/drafts\/[^/]+$/, [asDraft(draftOf('spec03_round2', { strengthGrade: 'A4-80' }))]],
      ...resumed(d, 'apply')
    ], null);
    await screen.findByText('추출 속성 검증');
    await user.type(nameField(), '박검토');
    expect(localStorage.getItem('kplm.reviewer')).toBe('박검토');
    await user.clear(screen.getByLabelText('강도 등급 값'));
    await user.type(screen.getByLabelText('강도 등급 값'), 'A4-80');
    await user.click(screen.getByRole('button', { name: /^저장/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: /서버에 반영 \(1\)/ })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: /서버에 반영/ }));
    await waitFor(() => expect(count(calls, 'POST', '/apply')).toBe(1));
    expect(calls.find((c) => c.method === 'PATCH')?.body).toMatchObject({ reviewer: '박검토' });
    expect(posted(calls, '/apply')).toEqual({ reviewer: '박검토', review_round: 2 });
  });

  it('승인(A-06)은 입력한 이름을 보낸다(앞뒤 공백은 뺀다)', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [], '  최승인 ');
    await screen.findByText('추출 속성 검증');
    expect(nameField()).toHaveValue('  최승인 ');
    await user.click(approveButton());
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(posted(calls, '/approve')).toMatchObject({ reviewer: '최승인', review_round: 2 });
  });

  it('반려(A-07)는 입력한 이름을 보낸다', async () => {
    const user = userEvent.setup();
    const d = draftOf('spec03_round2');
    const calls = open([d], resumed(d, 'reject', 'rejected'), '이반려');
    await screen.findByText('추출 속성 검증');
    await user.click(screen.getByRole('button', { name: '반려' }));
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '반려 확정' }));
    await screen.findByText('처리 현황 화면');
    expect(posted(calls, '/reject')).toMatchObject({ reviewer: '이반려', review_round: 2 });
  });

  it('클래스 지정(A-13)은 입력한 이름을 보낸다', async () => {
    const user = userEvent.setup();
    const d = draftOf('spec06_low_confidence');
    const calls = open([d, draftOf('spec06_after_set_class')], resumed(d, 'class'), '정분류');
    await user.click(await screen.findByRole('button', { name: /이 클래스로 진행/ }));
    await waitFor(() => expect(count(calls, 'POST', '/class')).toBe(1));
    expect(posted(calls, '/class')).toMatchObject({ reviewer: '정분류', class_code: 'HexBolt', review_round: d.review_round });
  });

  it('중복 다시 확인(A-19)은 입력한 이름을 보낸다', async () => {
    const user = userEvent.setup();
    const base = draftOf('spec03_round2');
    const d: DraftView = { ...base, resume_actions: [...base.allowed_actions, 'recheck'] };
    const calls = open([d, d], resumed(d, 'recheck'), '한재확');
    await user.click(await screen.findByRole('button', { name: '중복 다시 확인' }));
    await waitFor(() => expect(count(calls, 'POST', '/recheck')).toBe(1));
    expect(posted(calls, '/recheck')).toEqual({ reviewer: '한재확', review_round: 2 });
  });
});

describe('재개 대기 중 화면을 떠나면', () => {
  function Where() {
    return <output data-testid="where">{useLocation().pathname}</output>;
  }

  it('늦게 끝난 승인 결과가 사용자를 부품 상세로 끌고 가지 않고, A-16 대기도 멈춘다', async () => {
    presetReviewer();
    const draft = draftOf('spec03_round2');
    const running: ActionView = { ...registered, status: 'running', result: null };
    const calls = stubApi([
      ['GET', /^\/drafts\/[^/]+$/, [asDraft(draft)]],
      ['GET', /^\/classes$/, [classes]],
      ['GET', /^\/reviews\/[^/]+\/history$/, [noHistory(draft)]],
      ['POST', /\/approve$/, [asAction(running, 202)]],
      ['GET', /^\/actions\//, [asAction(running), asAction(registered)]] // 첫 확인은 진행 중, 다음은 등록 완료
    ]);
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={[`/review/${draft.review_id}`]}>
          <Link to="/elsewhere">다른 화면</Link>
          <Where />
          <Routes>
            <Route path="/review/:reviewId" element={<ReviewPage />} />
            <Route path="/elsewhere" element={<p>다른 화면 본문</p>} />
            <Route path="/parts/:partNo" element={<p>부품 상세 화면</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    await screen.findByText('추출 속성 검증');
    await user.click(approveButton());
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' }));
    await waitFor(() => expect(count(calls, 'GET', registered.action_id)).toBe(1)); // 첫 A-16(진행 중)을 받았다
    await user.click(screen.getByRole('link', { name: '다른 화면' }));
    // 대기 간격(ACTION_WAIT.intervalMs)보다 오래 기다려도 다음 A-16을 보내지 않고 이동하지 않는다
    await new Promise((r) => setTimeout(r, ACTION_WAIT.intervalMs * 2));
    expect(screen.getByTestId('where')).toHaveTextContent('/elsewhere');
    expect(screen.queryByText('부품 상세 화면')).toBeNull();
    expect(count(calls, 'GET', registered.action_id)).toBe(1);
  });
});

describe('빈 칸 저장·반영(D24: 빈 칸은 null = 근거 부족으로 값 없음)', () => {
  /** 반영 요청 하나(202 → A-16 done)의 응답 */
  const applied = (d: DraftView): [string, RegExp, Reply[]][] => {
    const queued: ActionView = { action_id: `${d.review_id}-apply`, review_id: d.review_id, kind: 'apply', status: 'queued', result: null, error: null };
    const done: ActionView = { ...queued, status: 'done', result: { review_status: 'in_review', review_round: d.review_round + 1, part_no: null, returned_issues: [] } };
    return [['POST', /\/apply$/, [asAction(queued, 202)]], ['GET', /-apply$/, [asAction(done)]]];
  };
  /** 저장(A-05)은 그 키의 null 저장분을 돌려준다 */
  const savedBlank = (key: string): [string, RegExp, Reply[]] =>
    ['PATCH', /^\/drafts\/[^/]+$/, [asDraft(draftOf('spec03_round2', { [key]: null }))]];
  const edits = (calls: Call[]) => (calls.find((c) => c.method === 'PATCH')?.body as { edits: unknown } | undefined)?.edits;
  const saveAndWait = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(screen.getByRole('button', { name: /^저장/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: /서버에 반영 \(1\)/ })).toBeEnabled());
  };

  it('숫자 칸을 비우고 저장하면 ""가 아니라 null을 보내고, 반영 버튼이 켜진다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [savedBlank('length')]);
    await screen.findByText('추출 속성 검증');
    await user.clear(screen.getByLabelText('길이 값'));
    await saveAndWait(user);
    expect(edits(calls)).toEqual({ length: null });
    expect(count(calls, 'POST', '/apply')).toBe(0);
  });

  it('공백만 넣고 저장해도 null을 보낸다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [savedBlank('length')]);
    await screen.findByText('추출 속성 검증');
    await user.clear(screen.getByLabelText('길이 값'));
    await user.type(screen.getByLabelText('길이 값'), '   ');
    await saveAndWait(user);
    expect(edits(calls)).toEqual({ length: null });
  });

  it("개념형 칸에서 '선택 안 함'을 고르면 null을 보낸다(is_none 개념으로 바꾸지 않는다)", async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_round2')], [savedBlank('surfaceTreatment')]);
    await screen.findByText('추출 속성 검증');
    await user.selectOptions(screen.getByLabelText('표면처리 값'), '');
    await saveAndWait(user);
    expect(edits(calls)).toEqual({ surfaceTreatment: null });
  });

  it('null 저장분을 반영하면 A-12를 한 번 보내고 검토 초안(A-04)을 다시 읽는다', async () => {
    const user = userEvent.setup();
    const withBlank = draftOf('spec03_round2', { length: null });
    const calls = open([withBlank, draftOf('spec03_round2')], applied(withBlank));
    await screen.findByText('추출 속성 검증');
    await user.click(screen.getByRole('button', { name: /서버에 반영 \(1\)/ }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'GET' && /^\/drafts\/[^/]+$/.test(c.path))).toHaveLength(2));
    expect(count(calls, 'POST', '/apply')).toBe(1);
    expect(count(calls, 'PATCH', '')).toBe(0);
  });

  it("사람 값은 '검토자 입력', 비운 칸은 '검토자가 비움', LLM이 못 찾은 칸은 '원문에 없음'으로 보인다", async () => {
  const d = draftOf('spec03_round2');
  const blanked: DraftView = {
    ...d,
    properties: d.properties.map((p) => p.prop_key === 'surfaceTreatment'
      ? { ...p, value: null, raw_value: null, raw_text: null, presence: 'not_found', source: 'override', methods: ['human'], confidence: 1 }
      : p)
  };
  open([blanked]);
  await screen.findByText('추출 속성 검증');
  expect(screen.getByText(/검토자가 비움/)).toBeInTheDocument();
  expect(screen.getAllByText(/원문에 없음/)).toHaveLength(2); // LLM이 못 찾은 피치·이면폭은 그대로
  expect(screen.getAllByText(/검토자 입력/)).toHaveLength(2); // 예시의 사람 값인 재질·강도 등급
  });
});
