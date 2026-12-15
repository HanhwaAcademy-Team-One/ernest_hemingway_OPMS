// 검토 화면의 '협력사·단가' 패널과 부품 상세의 협력사별 단가(KAN-supplier-price 8절)가 서버 값만 그리는지 본다.
// 응답은 계약 예시(contracts/examples)를 주는 fetch 대역(fetchStub.ts)이다. 서버의 확인 필요·허용 판단은 백엔드 테스트(test_api_quote.py)가 본다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ActionView, ClassNode, DraftView, PartExport, PartView, QuoteView, ReviewHistoryView, SourceTextView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import PartsPage from '../pages/PartsPage';
import ReviewPage from '../pages/ReviewPage';
import { TEST_REVIEWER, draftOf, example, presetReviewer, stubApi, type Call, type Reply } from './fetchStub';

const asDraft = (draft: DraftView): Reply => ({ body: draft, def: 'DraftView' });
const asAction = (view: ActionView, status = 200): Reply => ({ status, body: view, def: 'ActionView' });
const registered = example<ActionView>('ActionView.approve_registered');
const classes: Reply = { body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' };
const noHistory = (d: DraftView): Reply => ({
  body: { review_id: d.review_id, review_no: d.review_no, status: d.document.status, part_no: null, entries: [], omitted: 0 } satisfies ReviewHistoryView,
  def: 'ReviewHistoryView'
});

/** 예시 payload로 만든 초안에서 quote만 바꾼다(서버가 준 값이라고 보고 그린다) */
function withQuote(name: string, change: (q: QuoteView) => QuoteView): DraftView {
  const d = draftOf(name);
  if (!d.quote) throw new Error(`${name} 예시에 quote가 없습니다`);
  return { ...d, quote: change(d.quote) };
}

function open(drafts: DraftView[], extra: [string, RegExp, Reply[]][] = []): Call[] {
  presetReviewer(TEST_REVIEWER);
  const calls = stubApi([
    ...extra,
    ['GET', /^\/drafts\/[^/]+$/, drafts.map(asDraft)],
    ['GET', /^\/classes$/, [classes]],
    ['GET', /^\/reviews\/[^/]+\/history$/, [noHistory(drafts[0] as DraftView)]],
    ['POST', /\/approve$/, [asAction(registered, 202)]],
    ['GET', /^\/actions\//, [asAction(registered)]]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/review/${(drafts[0] as DraftView).review_id}`]}>
        <Routes>
          <Route path="/review/:reviewId" element={<ReviewPage />} />
          <Route path="/parts/:partNo" element={<p>부품 상세 화면</p>} />
          <Route path="/documents" element={<p>처리 현황 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}

const panel = () => screen.getByRole('region', { name: '협력사·단가' });
const approveButton = () => screen.getByRole('button', { name: '승인' });
const approveBody = (calls: Call[]) => calls.find((c) => c.path.endsWith('/approve'))?.body;

async function finalApprove(user: ReturnType<typeof userEvent.setup>) {
  await user.click(approveButton());
  const dialog = await screen.findByRole('dialog');
  await user.click(within(dialog).getByRole('button', { name: '최종 승인' }));
  await screen.findByText('부품 상세 화면');
}

describe('검토 화면: 협력사·단가 패널', () => {
  it('quote가 없으면 패널을 그리지 않는다', async () => {
    open([draftOf('spec03_round2')]);
    await screen.findByText('추출 속성 검증');
    expect(screen.queryByRole('region', { name: '협력사·단가' })).toBeNull();
  });

  it('문서의 협력사·마스터 일치·견적 값(단가·통화·수량·금액)을 서버 값 그대로 그린다', async () => {
    open([draftOf('spec03_quote_unconfirmed')]);
    await screen.findByText('추출 속성 검증');
    const p = within(panel());
    expect(p.getByText('마스터와 일치')).toBeInTheDocument();
    expect(p.getByText('문서에서 읽음')).toBeInTheDocument();
    expect(p.getAllByText('가상 협력사 A').length).toBeGreaterThan(0);
    expect(p.getByLabelText('단가 값')).toHaveValue('120');
    expect(p.getByLabelText('통화 값')).toHaveValue('KRW');
    expect(p.getByLabelText('수량 값')).toHaveValue('1000'); // 서버의 정규형 문자열 그대로(쉼표·환산 없음)
    expect(p.getByLabelText('금액 값')).toHaveValue('120000');
  });

  it('문서에서 읽은 협력사 이름·원문 구절은 텍스트로만 그린다(이스케이프)', async () => {
    const evil = '<img src=x onerror=alert(1)><script>alert(2)</script>';
    const d = withQuote('spec03_quote_unconfirmed', (q) => ({
      ...q, supplier: q.supplier && { ...q.supplier, doc_name: evil, raw_text: evil }
    }));
    open([d]);
    await screen.findByText('추출 속성 검증');
    expect(within(panel()).getByText(evil)).toBeInTheDocument();
    expect(panel().querySelector('img, script')).toBeNull();
  });

  it('협력사 확인 체크는 서버 값 can_confirm_supplier일 때만 있고, 체크한 때만 confirm_doc_supplier를 보낸다', async () => {
    const user = userEvent.setup();
    // 서버가 확인할 수 없다고 하면(마스터에 없음 등) 체크가 없고 플래그도 없다
    const none = withQuote('spec03_quote_unconfirmed', (q) => ({ ...q, can_confirm_supplier: false }));
    const calls = open([none]);
    await screen.findByText('추출 속성 검증');
    expect(screen.queryByLabelText('문서의 협력사 확인')).toBeNull();
    await finalApprove(user);
    expect(approveBody(calls)).not.toHaveProperty('confirm_doc_supplier');
  });

  it('확인을 체크하면 승인 확인 창에 다시 보이고 approve 본문에 confirm_doc_supplier: true가 실린다. 체크하지 않으면 실리지 않는다', async () => {
    const user = userEvent.setup();
    const unchecked = open([draftOf('spec03_quote_unconfirmed')]);
    await screen.findByText('추출 속성 검증');
    expect(approveButton()).toBeEnabled(); // 확인은 승인을 막지 않는다(확인하지 않으면 단가 없이 등록)
    await finalApprove(user);
    expect(approveBody(unchecked)).not.toHaveProperty('confirm_doc_supplier');
    expect(approveBody(unchecked)).not.toHaveProperty('accept_price_change');
  });

  it('체크한 확인은 승인 본문에 실린다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_quote_unconfirmed')]);
    await screen.findByText('추출 속성 검증');
    await user.click(within(panel()).getByLabelText('문서의 협력사 확인'));
    await user.click(approveButton());
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText('협력사·단가 확인')).toHaveTextContent('문서의 협력사 가상 협력사 A');
    await user.click(within(dialog).getByRole('button', { name: '최종 승인' }));
    await screen.findByText('부품 상세 화면');
    expect(approveBody(calls)).toMatchObject({ confirm_doc_supplier: true, review_round: 2 });
  });

  it('통화가 없으면(서버 approve_blockers) 승인이 막히고, 통화는 서버가 준 선택지에서 고른다', async () => {
    open([draftOf('spec03_quote_currency_missing')]);
    await screen.findByText('추출 속성 검증');
    expect(approveButton()).toBeDisabled();
    expect(approveButton().title).toContain('해결하지 않은 오류 1건');
    const select = within(panel()).getByLabelText('통화 값');
    const codes = within(select).getAllByRole('option').map((o) => (o as HTMLOptionElement).value);
    expect(codes).toEqual(expect.arrayContaining(['', 'KRW', 'USD', 'EUR', 'JPY', 'CNY']));
  });

  it('고친 견적 값은 저장 없이 quote_edits로만 반영한다(apply 본문에 속성 edits는 없다). 반영 전에는 승인할 수 없다', async () => {
    const user = userEvent.setup();
    const first = draftOf('spec03_quote_currency_missing');
    const actionId = `${first.review_id}-r2`;
    const queued: ActionView = { action_id: actionId, review_id: first.review_id, kind: 'apply', status: 'queued', result: null, error: null };
    const done: ActionView = { ...queued, status: 'done', result: { review_status: 'in_review', review_round: 3, part_no: null, returned_issues: [] } };
    const calls = open([first, draftOf('spec03_quote_unconfirmed')], [
      ['POST', /\/apply$/, [asAction(queued, 202)]],
      ['GET', /-r2$/, [asAction(done)]]
    ]);
    await screen.findByText('추출 속성 검증');
    const apply = () => screen.getByRole('button', { name: /서버에 반영/ });
    expect(apply()).toBeDisabled();

    await user.selectOptions(within(panel()).getByLabelText('통화 값'), 'KRW');
    expect(within(panel()).getByText('입력 중')).toBeInTheDocument();
    expect(apply()).toBeEnabled();
    expect(approveButton().title).toContain('서버에 반영하지 않은 견적 입력 1건');
    await user.click(apply());

    await waitFor(() => expect(approveButton()).toBeEnabled()); // 반영 뒤 서버가 준 다음 라운드(통화 오류 없음)
    const body = calls.find((c) => c.path.endsWith('/apply'))?.body as Record<string, unknown>;
    expect(body).toMatchObject({ reviewer: TEST_REVIEWER, review_round: 2, quote_edits: { currency: 'KRW' } });
    expect(body).not.toHaveProperty('edits');
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(0); // 견적 값은 저장분(A-05)을 거치지 않는다
  });

  it('비운 견적 값은 null로 보낸다', async () => {
    const user = userEvent.setup();
    const first = draftOf('spec03_quote_unconfirmed');
    const actionId = `${first.review_id}-r2`;
    const queued: ActionView = { action_id: actionId, review_id: first.review_id, kind: 'apply', status: 'queued', result: null, error: null };
    const done: ActionView = { ...queued, status: 'done', result: { review_status: 'in_review', review_round: 3, part_no: null, returned_issues: [] } };
    const calls = open([first, first], [['POST', /\/apply$/, [asAction(queued, 202)]], ['GET', /-r2$/, [asAction(done)]]]);
    await screen.findByText('추출 속성 검증');
    await user.clear(within(panel()).getByLabelText('수량 값'));
    await user.click(screen.getByRole('button', { name: /서버에 반영/ }));
    await screen.findByText('추출 속성 검증');
    expect(calls.find((c) => c.path.endsWith('/apply'))?.body).toMatchObject({ quote_edits: { quantity: null } });
  });
});

describe('검토 화면: 단가 충돌(price_conflict)', () => {
  it('기존 단가와 이번 단가를 각자 통화로 따로 보이고 합산·환산·차이를 계산하지 않는다', async () => {
    const d = withQuote('spec03_quote_price_conflict', (q) => ({
      ...q,
      price_conflict: q.price_conflict && { ...q.price_conflict, existing_currency: 'USD', existing_unit_price: '0.09', currency: 'KRW', unit_price: '150' }
    }));
    open([d]);
    await screen.findByText('추출 속성 검증');
    const box = within(screen.getByRole('group', { name: '단가 충돌' }));
    expect(box.getByText('기존 단가').parentElement).toHaveTextContent('0.09USD');
    expect(box.getByText('이번 문서').parentElement).toHaveTextContent('150KRW');
    expect(box.queryByText(/차이|합계|환산/)).toBeNull();
  });

  it('단가 변경 허용은 서버 값 can_accept_price_change일 때만 있고, 체크한 때만 accept_price_change를 보낸다', async () => {
    const user = userEvent.setup();
    const calls = open([draftOf('spec03_quote_price_conflict')]);
    await screen.findByText('추출 속성 검증');
    expect(approveButton()).toBeEnabled(); // price_conflict는 feedback이라 승인을 막지 않는다(서버 approve_blockers가 비어 있다)
    await user.click(within(panel()).getByLabelText('단가 변경 허용'));
    await finalApprove(user);
    expect(approveBody(calls)).toMatchObject({ link_to: 'P-00000000001', accept_price_change: true, review_round: 3 });
    expect(approveBody(calls)).not.toHaveProperty('confirm_doc_supplier');
  });

  it('서버가 허용하지 않으면 체크가 없고 체크 상태가 있어도 보내지 않는다', async () => {
    const user = userEvent.setup();
    const d = withQuote('spec03_quote_price_conflict', (q) => ({ ...q, can_accept_price_change: false }));
    const calls = open([d]);
    await screen.findByText('추출 속성 검증');
    expect(screen.queryByLabelText('단가 변경 허용')).toBeNull();
    await finalApprove(user);
    expect(approveBody(calls)).not.toHaveProperty('accept_price_change');
  });

  it('price_conflict가 없으면 충돌 상자가 없다', async () => {
    open([draftOf('spec03_quote_unconfirmed')]);
    await screen.findByText('추출 속성 검증');
    expect(screen.queryByRole('group', { name: '단가 충돌' })).toBeNull();
  });
});

// ---------------------------------------------------------------- 부품 상세

const seedPart = example<PartView>('PartView.p00000000001');
const PART_NO = 'P-00000000001';

function renderPart(part: PartView) {
  stubApi([
    ['GET', /^\/documents\/[^/]+\/source\/text$/, [{ body: example<SourceTextView>('SourceTextView.spec03'), def: 'SourceTextView' }]],
    ['GET', /^\/parts\/[^/?]+\/export$/, [{ body: example<PartExport>('PartExport.p00000000001'), def: 'PartExport' }]],
    ['GET', /^\/parts\/[^/?]+$/, [{ body: part, def: 'PartView' }]],
    ['GET', /^\/parts(\?|$)/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'PartPage' }]],
    ['GET', /^\/classes$/, [classes]]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/parts/${PART_NO}`]}>
        <Routes>
          <Route path="/parts/:partNo" element={<PartsPage />} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
}

describe('부품 상세: 협력사별 단가', () => {
  it('단가가 없으면 안내 문구만 보인다', async () => {
    renderPart(seedPart);
    const section = await screen.findByRole('region', { name: '협력사 단가' });
    expect(within(section).getByText('저장된 협력사 단가가 없습니다.')).toBeInTheDocument();
  });

  it('통화별로 표를 따로 그리고 단가는 서버 문자열 그대로이며 합계를 만들지 않는다', async () => {
    renderPart(example<PartView>('PartView.p00000000001_supplies'));
    const section = within(await screen.findByRole('region', { name: '협력사 단가' }));
    const krw = within(section.getByRole('group', { name: '원화 단가' }));
    const usd = within(section.getByRole('group', { name: '미국 달러 단가' }));
    expect(krw.getAllByRole('listitem')).toHaveLength(2);
    expect(krw.getByText('가상 협력사 A').closest('li')).toHaveTextContent('120KRW');
    expect(krw.getByText('가상 협력사 B').closest('li')).toHaveTextContent('118.5KRW');
    expect(usd.getAllByRole('listitem')).toHaveLength(1);
    expect(usd.getByText('협력사 C').closest('li')).toHaveTextContent('0.09USD');
    expect(section.getByText('3건')).toBeInTheDocument();
    expect(section.queryByText(/합계|평균|환산/)).toBeNull();
  });

  it('저장된 단가 수가 보인 행보다 많으면 일부만 보임을 알린다', async () => {
    renderPart({ ...example<PartView>('PartView.p00000000001_supplies'), supplies_total: 1500 });
    const section = within(await screen.findByRole('region', { name: '협력사 단가' }));
    expect(section.getByText('1500건 중 3건만 보입니다.')).toBeInTheDocument();
  });
});
