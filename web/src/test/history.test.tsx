// 결정 이력 패널(CR-004 5.2절, A-20)·메모 상한·처리 현황의 이력 링크를 본다.
// 사람 입력은 텍스트 노드로만 <bdi> 안에 그리는지, 결과·조치 문구가 서버 값(outcome·action)만 따르는지 확인한다.
// 응답은 계약 예시(contracts/examples)와 그것을 고친 값이고 fetch 대역이 스키마로 검사한다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import schema from '../../../contracts/registry_api.schema.json';
import type { DocumentPage, DocumentView, DraftView, ReviewHistoryEntry, ReviewHistoryView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import ReviewPage from '../pages/ReviewPage';
import StatusPage from '../pages/StatusPage';
import { ApproveModal, RejectModal } from '../pages/review/modals';
import { COMMENT_MAX_LEN } from '../pages/review/types';
import { draftOf, example, stubApi, type Call, type Reply } from './fetchStub';

const ch = (cp: number) => String.fromCodePoint(cp); // 소스에 보이지 않는 문자를 쓰지 않는다(test_source_chars)
const registeredHistory = example<ReviewHistoryView>('ReviewHistoryView.registered');
const historyReply = (h: ReviewHistoryView, status = 200): Reply => ({ status, body: h, def: status === 200 ? 'ReviewHistoryView' : 'ApiError' });

/** 검토 화면을 그린다. 초안의 상태(status)는 테스트가 정한다 */
function openReview(draft: DraftView, history: Reply): Call[] {
  const calls = stubApi([
    ['GET', /^\/drafts\/[^/]+$/, [{ body: draft, def: 'DraftView' }]],
    ['GET', /^\/reviews\/[^/]+\/history$/, [history]],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/review/${draft.review_id}`]}>
        <Routes>
          <Route path="/review/:reviewId" element={<ReviewPage />} />
          <Route path="/parts/:partNo" element={<p>부품 상세 화면</p>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}

/** 검토가 끝난 초안(서버는 in_review가 아니면 resume_actions를 비운다) */
function finished(status: DocumentView['status'], partNo: string | null = null): DraftView {
  const d = draftOf('spec03_round2');
  return { ...d, document: { ...d.document, status, part_no: partNo, review_reasons: null }, resume_actions: [] };
}

const baseEntry = registeredHistory.entries[0] as ReviewHistoryEntry;
const entryOf = (n: number, extra: Partial<ReviewHistoryEntry>): ReviewHistoryEntry => ({
  ...baseEntry, action_id: `${registeredHistory.review_id}-r${n}`, review_round: n, edits: {}, ...extra
});
const entries = () => screen.getAllByRole('listitem').filter((li) => li.getAttribute('aria-label')?.endsWith('결정'));

describe('결정 이력 패널', () => {
  it('검토 대기가 아닌 상태에서는 이력을 펼친 채로 그리고, 등록 건이면 이력 응답의 part_no로 부품 상세 링크를 둔다', async () => {
    openReview(finished('registered', 'P-00000000001'), historyReply(registeredHistory));
    // 상태 안내 상자는 없앴고(KAN-114) 처리 현황으로 돌아가는 단추만 남는다
    expect(await screen.findByRole('link', { name: '처리 현황 보기' })).toHaveAttribute('href', '/documents');
    expect(screen.queryByText(/검토 대기 상태가 아닙니다/)).toBeNull();
    const toggle = await screen.findByRole('button', { name: /검토 이력 4건/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(entries()).toHaveLength(4);
    expect(screen.getByRole('link', { name: /부품 상세 P-00000000001/ })).toHaveAttribute('href', '/parts/P-00000000001');
  });

  it("품번에 '#'이 있어도 부품 상세 링크는 그 품번으로 간다", async () => {
    openReview(finished('registered', 'HB#0830'), historyReply({ ...registeredHistory, part_no: 'HB#0830' }));
    expect(await screen.findByRole('link', { name: /부품 상세 HB#0830/ })).toHaveAttribute('href', '/parts/HB%230830');
  });

  it('항목마다 라운드·조치 문구·결과 칩·검토자·메모·고친 값·되돌아온 이유를 보인다', async () => {
    openReview(finished('registered', 'P-00000000001'), historyReply(registeredHistory));
    await screen.findByRole('button', { name: /검토 이력 4건/ });
    const [r1, r2, r3, r4] = entries().map((li) => within(li));
    expect(r1?.getByText('라운드 1')).toBeInTheDocument();
    expect(r1?.getByText('수정 반영')).toBeInTheDocument();
    expect(r1?.getByText('반영됨')).toBeInTheDocument();
    expect(r1?.getByText('SUS304')).toBeInTheDocument();
    expect(r1?.getByText('material')).toBeInTheDocument();
    expect(r2?.getByText('승인')).toBeInTheDocument();
    expect(r2?.getByText('되돌아옴')).toBeInTheDocument();
    expect(r2?.getByText('신규 품번으로 등록 요청')).toBeInTheDocument();
    expect(r2?.getByText(registeredHistory.entries[1]?.returned_issues[0]?.message ?? '')).toBeInTheDocument();
    expect(r3?.getByText('반영 안 됨')).toBeInTheDocument();
    expect(r4?.getByText('연결 승인 P-00000000001')).toBeInTheDocument();
    expect(r4?.getByText('kim').tagName).toBe('BDI');
  });

  it('반려 사유 문구·버린 저장분·잘림 표시·표시할 수 없는 기록 수·나머지 조치와 결과 문구', async () => {
    const h: ReviewHistoryView = {
      ...registeredHistory, status: 'rejected', part_no: null, omitted: 2,
      entries: [
        entryOf(1, { action: 'set_class', class_code: 'HexFlangeBolt', outcome: 'applied' }),
        entryOf(2, { action: 'recheck', outcome: 'pending' }),
        entryOf(3, { action: 'auto_hold', outcome: 'failed' }),
        entryOf(4, { action: 'reject', reject_reason: 'KEY_PROPERTY_GAP', comment: '같은 치수지만 다른 부품', comment_truncated: true,
          discarded_edits: { strengthGrade: 'A4-80' }, outcome: 'applied' })
      ]
    };
    openReview(finished('rejected'), historyReply(h));
    await screen.findByRole('button', { name: /검토 이력 4건/ });
    const [r1, r2, r3, r4] = entries().map((li) => within(li));
    expect(r1?.getByText('클래스 지정 HexFlangeBolt')).toBeInTheDocument();
    expect(r2?.getByText('중복 다시 확인')).toBeInTheDocument();
    expect(r2?.getByText('처리 중')).toBeInTheDocument();
    expect(r3?.getByText('자동 보류')).toBeInTheDocument();
    expect(r3?.getByText('실패')).toBeInTheDocument();
    expect(r4?.getByText('반려 사유: 핵심 속성은 같지만 다른 부품')).toBeInTheDocument();
    expect(r4?.getByText('메모 (길어서 잘림)')).toBeInTheDocument();
    expect(r4?.getByText('버린 저장분')).toBeInTheDocument();
    expect(r4?.getByText('A4-80')).toBeInTheDocument();
    expect(screen.getByText('표시할 수 없는 기록 2건')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /부품 상세/ })).toBeNull(); // 반려 건에는 부품 링크가 없다
  });

  it('메모와 검토자의 <script>·양방향 문자는 텍스트로 <bdi> 안에 그린다', async () => {
    const comment = `<script>alert(1)</script>${ch(0x202e)}거꾸로\n둘째 줄`;
    const reviewer = `<b>kim</b>${ch(0x202e)}`;
    const h: ReviewHistoryView = { ...registeredHistory, entries: [entryOf(1, { action: 'approve', comment, reviewer, outcome: 'applied' })] };
    openReview(finished('registered', 'P-00000000001'), historyReply(h));
    await screen.findByRole('button', { name: /검토 이력 1건/ });
    const memo = screen.getByText((_, el) => el?.tagName === 'BDI' && el.textContent === comment);
    expect(memo.children).toHaveLength(0); // 태그로 해석되지 않았다
    expect(memo.className).toContain('whitespace-pre-wrap');
    expect(document.querySelector('script')).toBeNull();
    const name = screen.getByText((_, el) => el?.tagName === 'BDI' && el.textContent === reviewer);
    expect(name.querySelector('b')).toBeNull();
  });

  it('검토 대기 중에는 접힌 채로 그리고 누르면 펼친다', async () => {
    const user = userEvent.setup();
    openReview(draftOf('spec03_round2'), historyReply(registeredHistory));
    const toggle = await screen.findByRole('button', { name: /검토 이력 4건/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('연결 승인 P-00000000001')).toBeNull();
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('연결 승인 P-00000000001')).toBeInTheDocument();
  });

  it('이력을 읽지 못하면 패널 안에만 오류를 보이고 검토 화면은 그대로다', async () => {
    const notFound = { error: { code: 'DRAFT_NOT_FOUND', message: '검토 건을 찾을 수 없습니다', details: null } };
    openReview(finished('rejected'), { status: 404, body: notFound, def: 'ApiError' });
    const panel = await screen.findByRole('region', { name: '검토 이력' });
    expect(await within(panel).findByText(notFound.error.message)).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: /불러오지 못함/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '처리 현황 보기' })).toBeInTheDocument(); // 이력 오류와 무관하게 화면은 그대로다
  });
});

describe('메모 상한(CR-004 D20)', () => {
  it('화면 상수 COMMENT_MAX_LEN은 생성 스키마의 메모 maxLength와 같다', () => {
    const defs = schema.$defs;
    for (const m of [defs.ApproveIn, defs.RejectIn, defs.SetClassIn, defs.RecheckIn]) {
      expect(m.properties.comment.maxLength).toBe(COMMENT_MAX_LEN);
    }
  });

  it('승인·반려 모달의 메모 칸은 maxLength가 상한이고 남은 글자 수를 보인다', async () => {
    const user = userEvent.setup();
    const noop = () => {};
    const { unmount } = render(<ApproveModal draft={draftOf('spec03_round2')} choice={{ kind: 'new' }} busy={false} onClose={noop} onSubmit={noop} />);
    const approveMemo = screen.getByLabelText('승인 메모');
    expect(approveMemo).toHaveAttribute('maxLength', String(COMMENT_MAX_LEN));
    expect(screen.getByText(`${COMMENT_MAX_LEN}자 남음`)).toBeInTheDocument();
    await user.type(approveMemo, '연결');
    expect(screen.getByText(`${COMMENT_MAX_LEN - 2}자 남음`)).toBeInTheDocument();
    unmount();

    render(<RejectModal defaultReason="OTHER" busy={false} onClose={noop} onSubmit={noop} />);
    expect(screen.getByLabelText('반려 메모')).toHaveAttribute('maxLength', String(COMMENT_MAX_LEN));
    expect(screen.getByText(`${COMMENT_MAX_LEN}자 남음`)).toBeInTheDocument();
  });

  it('반려 모달은 메모를 그대로 넘긴다', async () => {
    const user = userEvent.setup();
    const sent: [string, string][] = [];
    render(<RejectModal defaultReason="OTHER" busy={false} onClose={() => {}} onSubmit={(r, c) => sent.push([r, c])} />);
    await user.type(screen.getByLabelText('반려 메모'), '다른 부품');
    await user.click(screen.getByRole('button', { name: '반려 확정' }));
    expect(sent).toEqual([['OTHER', '다른 부품']]);
  });
});

describe('처리 현황의 이력 링크(CR-004 5.2절)', () => {
  const base = example<DocumentView>('DocumentView.spec03_in_review');
  const STATUSES: DocumentView['status'][] = ['uploaded', 'failed', 'in_review', 'needs_review', 'rejected', 'registered'];
  const docs = STATUSES.map((status, i) => ({
    ...base, doc_id: `01JBX3K7PZ8D2F4H6J8K0M2N${String(i + 1).padStart(2, '0')}`, review_id: `01JBX3K7Q2M4V8N6R1T5Y9W0${String(i + 1).padStart(2, '0')}`,
    doc_no: `doc-00${i + 1}`, filename: `spec_${i + 1}.md`, status,
    ...(status === 'registered' ? { part_no: 'P-00000000001' } : status === 'failed' ? { failed_reason: '추출 실패' } : {})
  }));

  it('등록·반려된 행에만 이력 링크(/review/{review_id})가 있다', async () => {
    stubApi([['GET', /^\/documents\?/, [{ body: { items: docs, total: docs.length, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' }]]]);
    render(<MemoryRouter initialEntries={['/documents']}><StatusPage /></MemoryRouter>);
    await screen.findByText('spec_1.md');
    docs.forEach((d) => {
      const row = within(screen.getByText(d.filename).closest('tr') as HTMLElement);
      const links = row.queryAllByRole('link', { name: '이력' });
      if (d.status === 'registered' || d.status === 'rejected') {
        expect(links).toHaveLength(1);
        expect(links[0]).toHaveAttribute('href', `/review/${d.review_id}`);
      } else {
        expect(links).toHaveLength(0);
      }
    });
    await waitFor(() => expect(screen.getAllByRole('link', { name: '이력' })).toHaveLength(2));
  });
});
