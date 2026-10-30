// 검토 화면(S-03)이 서버 값만 보고 버튼을 그리는지, 저장과 반영이 나뉘는지, 이중 클릭이 한 번만 처리되는지 본다.
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it } from 'vitest';
import { getDraft } from '../api/client';
import { mockState, reset, seedReview, setActionDelay, setLatency } from '../api/mockServer';
import { ToastProvider } from '../components/ui';
import ReviewPage from '../pages/ReviewPage';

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

const approveButton = () => screen.getByRole('button', { name: '승인' });
const calls = (method: string, suffix: string) => mockState().log.filter((l) => l.method === method && l.path.endsWith(suffix));

beforeEach(() => {
  reset();
  setLatency(0);
  setActionDelay(0);
});

describe('검토 화면', () => {
  it('approve_blockers가 있으면 승인 버튼이 비활성이다(spec_03 첫 라운드)', async () => {
    renderReview(seedReview('spec_03_bom_sts.txt'));
    await screen.findByText('추출 속성 검증');
    expect(approveButton()).toBeDisabled();
    expect(approveButton().title).toContain('해결하지 않은 오류 2건');
  });

  it('입력 중이거나 저장분이 있으면 승인할 수 없고, 저장은 PATCH만 보내고 반영(apply)은 보내지 않는다', async () => {
    const user = userEvent.setup();
    renderReview(seedReview('spec_05_supplier_known.xlsx', { supplier: 'SupplierB' }));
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
    expect(calls('PATCH', '')).toHaveLength(1);
    expect(calls('POST', '/apply')).toHaveLength(0);
  });

  it('allowed_actions에 없는 버튼은 그리지 않는다(저신뢰 매핑: 승인·속성 표 없음, 이 클래스로 진행 있음)', async () => {
    renderReview(seedReview('spec_06_bolt_generic.md'));
    await screen.findByLabelText('클래스 지정');
    expect(screen.queryByRole('button', { name: '승인' })).toBeNull();
    expect(screen.queryByText('추출 속성 검증')).toBeNull();
    expect(screen.getByRole('button', { name: /이 클래스로 진행/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '반려' })).toBeInTheDocument();
  });

  it('클래스 없음 payload에서는 이 클래스로 진행이 없다(spec_07)', async () => {
    renderReview(seedReview('spec_07_not_a_part.txt'));
    const panel = await screen.findByLabelText('클래스 지정');
    expect(within(panel).getByText(/분류 없음/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /이 클래스로 진행/ })).toBeNull();
  });

  it('confirmed 후보가 있으면 신규 등록을 고를 수 없다', async () => {
    renderReview(seedReview('spec_05_supplier_known.xlsx', { supplier: 'SupplierB' }));
    await screen.findByText('추출 속성 검증');
    expect(screen.getByRole('radio', { name: '신규 등록' })).toBeDisabled();
    expect(screen.getByRole('radio', { name: 'B-10234에 연결' })).toBeChecked();
  });

  it('문서 출처 협력사 품번 후보에 연결하면 마스터 저장 확인을 받고 confirm_doc_supplier_part_no로 보낸다', async () => {
    const user = userEvent.setup();
    renderReview(seedReview('spec_05_supplier_known.xlsx', { supplier: 'SupplierB' }));
    await screen.findByText('문서에서 읽은 협력사 품번으로 찾음');
    await user.click(approveButton());
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByLabelText('문서의 협력사 품번을 마스터에 저장'));
    await user.click(within(dialog).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(calls('POST', '/approve')[0]?.body).toMatchObject({ link_to: 'B-10234', confirm_doc_supplier_part_no: true, review_round: 1 });
  });

  it('승인을 빠르게 두 번 눌러도 요청과 작업은 하나다', async () => {
    const user = userEvent.setup();
    renderReview(seedReview('spec_05_supplier_known.xlsx', { supplier: 'SupplierB' }));
    await screen.findByText('추출 속성 검증');
    await user.click(approveButton());
    const confirm = within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' });
    act(() => {
      confirm.click();
      confirm.click();
    });
    await screen.findByText('부품 상세 화면');
    expect(calls('POST', '/approve')).toHaveLength(1);
    expect(mockState().actions.filter((a) => a.kind === 'approve')).toHaveLength(1);
  });

  it('승인을 막지 않는 오류는 "직전 요청이 반영되지 않았습니다" 아래에 서버 메시지 그대로 보이고 승인은 켜져 있다', async () => {
    const user = userEvent.setup();
    const reviewId = seedReview('spec_05_supplier_known_link-fail.xlsx', { supplier: 'SupplierB' });
    renderReview(reviewId);
    await screen.findByText('추출 속성 검증');
    await user.click(approveButton());
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' }));

    const group = await screen.findByRole('group', { name: '직전 요청이 반영되지 않았습니다' });
    const draft = await getDraft(reviewId);
    const returned = draft.issues.filter((i) => i.code === 'link_not_found');
    expect(returned).toHaveLength(1);
    expect(draft.approve_blockers).toEqual([]);
    expect(within(group).getByText(returned[0]?.message ?? '')).toBeInTheDocument();
    expect(within(group).queryByText('link_not_found')).toBeNull();
    expect(approveButton()).toBeEnabled();
  });

  it('spec_03 전체 흐름: 고침 → 저장 → 서버에 반영 → 오류 0건·B-10234 확정 → 연결 승인 → 부품 상세', async () => {
    const user = userEvent.setup();
    renderReview(seedReview('spec_03_bom_sts.txt'));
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
    expect(screen.getByRole('radio', { name: 'B-10234에 연결' })).toBeChecked();
    expect(approveButton()).toBeEnabled();
    expect(calls('POST', '/apply')).toHaveLength(1);
    expect(calls('PATCH', '')).toHaveLength(1);

    await user.click(approveButton());
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(calls('POST', '/approve')[0]?.body).toMatchObject({ link_to: 'B-10234', review_round: 2 });
  });
});
