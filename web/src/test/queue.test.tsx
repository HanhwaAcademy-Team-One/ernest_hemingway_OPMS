// 처리 현황의 검토 대기 보기(KAN-114, 예전 검토 대기 화면 S-03, CR-004 5.1절·7.3절 W1). 탭·묶음·필터·정렬·개수·쪽 나눔은 서버(A-21) 값이고,
// 화면은 쿼리를 보내고 받은 값을 그리기만 하는지 본다. 응답은 계약 예시(ReviewQueuePage.example)를 고쳐 쓴다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { AgentAssessment, DocumentView, ReasonItem, ReviewQueueCounts, ReviewQueuePage as QueuePage, ReviewReasons } from '../contract.gen';
import QueueView from '../pages/status/QueueView';
import { example, stubApi, type Call, type Reply } from './fetchStub';

const base = example<QueuePage>('ReviewQueuePage.example');
const [blockedDoc, linkDoc] = base.items as [DocumentView, DocumentView];
const blockedReasons = blockedDoc.review_reasons as ReviewReasons;
const linkReasons = linkDoc.review_reasons as ReviewReasons;

const docOf = (n: number, extra: Partial<DocumentView> = {}): DocumentView => ({
  ...blockedDoc, doc_id: `01JBX3K7PZ8D2F4H6J8K0M2N${String(n).padStart(2, '0')}`, doc_no: `doc-01${n}`,
  review_id: `01JBX3K7Q2M4V8N6R1T5Y9W0${String(n).padStart(2, '0')}`, review_no: `rv-01${n}`, filename: `queue_${n}.txt`, ...extra
});
const pageOf = (items: DocumentView[], extra: Partial<QueuePage> = {}, counts: Partial<ReviewQueueCounts> = {}): Reply => ({
  body: { ...base, items, ...extra, counts: { ...base.counts, ...counts } } satisfies QueuePage, def: 'ReviewQueuePage'
});

async function renderQueue(replies: Reply[], path = '/review'): Promise<Call[]> {
  const calls = stubApi([
    ['GET', /^\/review-queue/, replies],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]]
  ]); // 협력사 목록(A-14)은 읽지 않는다(KAN-114 협력사 필터 삭제). 대역에 없으므로 부르면 테스트가 실패한다
  render(<MemoryRouter initialEntries={[path]}><QueueView refreshKey={0} /></MemoryRouter>);
  await waitFor(() => expect(queries(calls)).toHaveLength(1));
  return calls;
}

const queries = (calls: Call[]) => calls.filter((c) => c.path.startsWith('/review-queue')).map((c) => c.path);
const lastQuery = (calls: Call[]) => queries(calls).at(-1);
const rowOf = (filename: string) => screen.getByText(filename).closest('tr') as HTMLElement;

describe('검토 대기 탭·개수(D13)', () => {
  it('탭 개수와 재확인 수는 counts 값이다(쪽 안의 수가 아니다)', async () => {
    await renderQueue([pageOf(base.items, {}, { total: 120, approvable_total: 70, needs_action_total: 45, recheck: 9 })]);
    expect(await screen.findByRole('tab', { name: '전체 120' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: '승인 가능 70' })).toHaveAttribute('aria-selected', 'false');
    expect(screen.getByRole('tab', { name: '조치 필요 45' })).toBeInTheDocument();
    expect(screen.getByText('재확인 필요 9건')).toBeInTheDocument();
  });

  it('주소의 매개변수를 첫 요청에 그대로 보낸다(새로 고쳐도 남는다). 예전 주소의 supplier는 싣지 않는다(KAN-114)', async () => {
    const calls = await renderQueue([pageOf([linkDoc])], '/review?tab=approvable&group=link_required&class=Bolt&supplier=SupplierB&order=newest&page=2');
    expect(lastQuery(calls)).toBe('/review-queue?tab=approvable&group=link_required&class=Bolt&order=newest&page=2&size=25');
    expect(await screen.findByRole('tab', { name: /^승인 가능/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText('정렬')).toHaveValue('newest');
  });

  it('탭을 바꾸면 tab을 보내고 묶음을 풀고 1쪽으로 간다', async () => {
    const calls = await renderQueue([pageOf(base.items)], '/review?group=blocked&page=3');
    await userEvent.click(await screen.findByRole('tab', { name: /^조치 필요/ }));
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?tab=needs_action&size=25'));
  });
});

describe('묶음(D11)', () => {
  it('행을 서버 group 순서대로 소제목 아래 나누고, 소제목 숫자는 counts의 그 묶음 수다', async () => {
    // 서버가 approvable → link_required → blocked 순으로 줘도 소제목 순서는 정해진 순서다
    const ok = docOf(1, { review_reasons: { ...linkReasons, group: 'approvable', reasons: [], top_duplicate: null, duplicate_count: 0 } });
    await renderQueue([pageOf([ok, linkDoc, blockedDoc], {}, { approvable: 31, link_required: 4, blocked: 17 })]);
    const groups = await screen.findAllByRole('rowgroup');
    const names = groups.map((g) => g.getAttribute('aria-label')).filter(Boolean);
    expect(names).toEqual(['오류 해결 필요', '기존 품번 연결 필요', '승인 가능']);
    expect(within(screen.getByRole('rowgroup', { name: '오류 해결 필요' })).getByText(blockedDoc.filename)).toBeInTheDocument();
    expect(within(screen.getByRole('rowgroup', { name: '기존 품번 연결 필요' })).getByText(linkDoc.filename)).toBeInTheDocument();
    expect(within(screen.getByRole('rowgroup', { name: '승인 가능' })).getByText('queue_1.txt')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '오류 해결 필요 17' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '기존 품번 연결 필요 4' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '승인 가능 31' })).toBeInTheDocument();
  });

  it('소제목을 누르면 그 묶음만 요청하고(탭은 그대로), 묶음 드롭다운의 전체로 되돌린다', async () => {
    const calls = await renderQueue([pageOf(base.items)], '/review?tab=approvable');
    await userEvent.click(await screen.findByRole('button', { name: /^기존 품번 연결 필요/ }));
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?tab=approvable&group=link_required&size=25'));
    expect(screen.getByLabelText('묶음')).toHaveValue('link_required');
    expect(screen.queryByRole('button', { name: '묶음 해제' })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText('묶음'), '');
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?tab=approvable&size=25'));
  });

  it('묶음 드롭다운은 counts의 개수를 보이고, 고르면 탭을 전체로 두고 1쪽부터 그 묶음만 요청한다', async () => {
    const counts = { class_pending: 2, blocked: 17, pending_edits: 0, agent_approved: 0, link_required: 4, approvable: 31 };
    const calls = await renderQueue([pageOf(base.items, {}, counts)], '/review?tab=approvable&page=2');
    await screen.findByRole('option', { name: '오류 해결 필요 (17)' });
    const options = within(screen.getByLabelText('묶음')).getAllByRole('option').map((o) => o.textContent);
    expect(options).toEqual(['전체', '클래스 지정 필요 (2)', '오류 해결 필요 (17)', '저장분 반영 필요 (0)', '에이전트 승인 (0)', '기존 품번 연결 필요 (4)', '승인 가능 (31)']);
    await userEvent.selectOptions(screen.getByLabelText('묶음'), 'blocked');
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?group=blocked&size=25'));
    expect(screen.getByRole('tab', { name: /^전체/ })).toHaveAttribute('aria-selected', 'true');
  });


  it('review_reasons가 없는 행은 끝의 사유 미계산 아래에 둔다', async () => {
    const raw = docOf(2, { review_reasons: null, recheck: null });
    await renderQueue([pageOf([raw, blockedDoc])]);
    const groups = (await screen.findAllByRole('rowgroup')).map((g) => g.getAttribute('aria-label')).filter(Boolean);
    expect(groups).toEqual(['오류 해결 필요', '사유 미계산']);
    const row = within(within(screen.getByRole('rowgroup', { name: '사유 미계산' })).getByText('queue_2.txt').closest('tr') as HTMLElement);
    expect(row.queryByLabelText('검토 사유')).toBeNull();
    expect(row.queryByText('후보 없음')).toBeNull();
  });

  it('counts.unsummarized가 있으면 이전 명령 안내 띠를 보인다', async () => {
    await renderQueue([pageOf(base.items, {}, { unsummarized: 3 })]);
    expect(await screen.findByRole('note')).toHaveTextContent('registry migrate review-queue --apply');
  });

  it('unsummarized가 0이면 안내 띠가 없다', async () => {
    await renderQueue([pageOf(base.items)]);
    await screen.findByText(blockedDoc.filename);
    expect(screen.queryByRole('note')).toBeNull();
  });
});

describe('행(D14·D15·D1)', () => {
  const reason = (code: string, level: ReasonItem['level'], count = 1): ReasonItem => ({ code, label: `이름 ${code}`, level, kind: 'state', count });

  it('사유 칩은 앞 3개를 label ×count로, 나머지는 +n으로 보인다', async () => {
    const many = docOf(3, {
      review_reasons: { ...blockedReasons, reasons: [reason('a', 'error', 2), reason('b', 'error'), reason('c', 'warning', 4), reason('d', 'warning'), reason('e', 'warning')] }
    });
    await renderQueue([pageOf([many])]);
    const chips = within(within(await screen.findByText('queue_3.txt').then((e) => e.closest('tr') as HTMLElement)).getByLabelText('검토 사유'));
    expect(chips.getByText('이름 a ×2')).toHaveAttribute('title', 'a');
    expect(chips.getByText('이름 b ×1')).toBeInTheDocument();
    expect(chips.getByText('이름 c ×4')).toBeInTheDocument();
    expect(chips.queryByText(/이름 d/)).toBeNull();
    expect(chips.getByText('+2')).toHaveAttribute('title', '이름 d, 이름 e');
  });

  it('칸은 검토 건·파일명·검토 사유·업로드 일시·작업이고, 칸 설정 단추가 없다(KAN-114: 1순위 후보·협력사·라운드 삭제)', async () => {
    await renderQueue([pageOf([linkDoc])]);
    await screen.findByText(linkDoc.filename);
    const head = screen.getByRole('table').querySelector('thead') as HTMLElement; // 묶음 소제목 줄(th colgroup)은 빼고 머리 줄만 본다
    expect(within(head).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['검토 건', '파일명', '검토 사유', '업로드 일시', '작업']);
    expect(rowOf(linkDoc.filename).children).toHaveLength(5);
    expect(screen.queryByLabelText('1순위 후보')).toBeNull();
    expect(screen.queryByRole('button', { name: '칸' })).toBeNull();
  });

  it('재확인 배지는 새 품번 수와 title(품번, 넘치면 외 n)을 보인다', async () => {
    const many = docOf(5, { recheck: { part_nos: ['P-00000000004', 'P-00000000005'], total: 7 } });
    await renderQueue([pageOf([blockedDoc, many, linkDoc])]);
    expect(within(rowOf(blockedDoc.filename)).getByText('재확인 필요 · 새 품번 1')).toHaveAttribute('title', 'P-00000000004');
    expect(within(rowOf('queue_5.txt')).getByText('재확인 필요 · 새 품번 7')).toHaveAttribute('title', 'P-00000000004, P-00000000005 외 5');
    expect(within(rowOf(linkDoc.filename)).queryByText(/재확인 필요/)).toBeNull();
  });

  it('returned면 직전 요청 반영 안 됨 배지를 보인다', async () => {
    const back = docOf(6, { review_reasons: { ...blockedReasons, returned: true } });
    await renderQueue([pageOf([back, linkDoc])]);
    expect(within(rowOf('queue_6.txt')).getByText('직전 요청 반영 안 됨')).toBeInTheDocument();
    expect(within(rowOf(linkDoc.filename)).queryByText('직전 요청 반영 안 됨')).toBeNull();
  });

  it('검토하기와 파일명은 그 검토 건 화면으로 간다', async () => {
    await renderQueue([pageOf([linkDoc])]);
    const row = within(rowOf(linkDoc.filename));
    expect(row.getByRole('link', { name: '검토하기' })).toHaveAttribute('href', `/review/${linkDoc.review_id}`);
    expect(row.getByRole('link', { name: linkDoc.filename })).toHaveAttribute('href', `/review/${linkDoc.review_id}`); // KAN-114
  });
});

describe('에이전트 판정(CR-013)', () => {
  const approved = (link_to: string | null, basis: string[]): AgentAssessment => (
    { verdict: 'agent_approved', link_to, basis, reasons: [], rule_version: '1' });
  const agentDoc = (n: number, assessment: AgentAssessment): DocumentView => docOf(n, {
    review_reasons: { ...linkReasons, group: 'agent_approved', reasons: [], agent_assessment: assessment }
  });

  it('에이전트 승인 건은 소제목 아래에 배지(신규·연결 품번)와 근거 title을 보인다', async () => {
    const newDoc = agentDoc(7, approved(null, ['중복 후보 0건 → 신규 등록', '피치: 관례로 채움']));
    const link = agentDoc(8, approved('P-00000000003', ['확정 중복 P-00000000003에 연결(점수 1.00, 핵심 속성 4개 일치)']));
    await renderQueue([pageOf([newDoc, link], {}, { agent_approved: 2 })]);
    const section = await screen.findByRole('rowgroup', { name: '에이전트 승인' });
    expect(within(section).getByRole('button', { name: /에이전트 승인\s*2/ })).toBeInTheDocument();
    const badge = within(rowOf('queue_7.txt')).getByText(/에이전트 승인 · 신규/);
    expect(badge).toHaveAttribute('title', '중복 후보 0건 → 신규 등록\n피치: 관례로 채움');
    expect(within(rowOf('queue_8.txt')).getByText(/에이전트 승인 · P-00000000003 연결/)).toBeInTheDocument();
    expect(within(rowOf('queue_8.txt')).queryByLabelText('에이전트 사람 검토 사유')).toBeNull();
  });

  it('사람 검토 건은 배지 없이, 이슈가 아닌 사유만 따로 보인다(이슈 사유는 사유 칩 그대로)', async () => {
    const human = docOf(9, {
      review_reasons: {
        ...blockedReasons, agent_assessment: {
          verdict: 'needs_human', link_to: null, basis: [], rule_version: '1',
          reasons: [{ code: 'missing_required', label: '필수값 누락', kind: 'issue' },
            { code: 'not_first_round', label: '처음 검토가 아님', kind: 'agent' }]
        }
      }
    });
    await renderQueue([pageOf([human])]);
    const row = within(rowOf('queue_9.txt'));
    expect(row.queryByText(/에이전트 승인/)).toBeNull();
    const own = within(row.getByLabelText('에이전트 사람 검토 사유'));
    expect(own.getByText('처음 검토가 아님')).toBeInTheDocument();
    expect(own.queryByText('필수값 누락')).toBeNull();
  });

  it('판정이 없으면(null) 배지도 사유도 그리지 않는다', async () => {
    const none = docOf(10, { review_reasons: { ...blockedReasons, agent_assessment: null } });
    await renderQueue([pageOf([none])]);
    const row = within(rowOf('queue_10.txt'));
    expect(row.queryByText(/에이전트 승인/)).toBeNull();
    expect(row.queryByLabelText('에이전트 사람 검토 사유')).toBeNull();
  });
});

describe('필터·정렬', () => {
  it('클래스·정렬을 바꾸면 쿼리를 바꾸고 1쪽으로 간다', async () => {
    const calls = await renderQueue([pageOf(base.items)], '/review?page=2');
    const user = userEvent.setup();
    await screen.findByRole('option', { name: /볼트 \(Bolt\)/ });
    await user.selectOptions(screen.getByLabelText('클래스'), 'Bolt');
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?class=Bolt&size=25'));
    await user.selectOptions(screen.getByLabelText('정렬'), 'newest');
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?class=Bolt&order=newest&size=25'));
    await user.selectOptions(screen.getByLabelText('클래스'), '');
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?order=newest&size=25'));
  });

  it('필터는 묶음·클래스·정렬이고 협력사 필터가 없다(KAN-114)', async () => {
    await renderQueue([pageOf(base.items)]);
    await screen.findByText(blockedDoc.filename);
    expect(screen.getByLabelText('묶음')).toBeInTheDocument();
    expect(screen.getByLabelText('클래스')).toBeInTheDocument();
    expect(screen.getByLabelText('정렬')).toBeInTheDocument();
    expect(screen.queryByLabelText('협력사')).toBeNull();
  });

  it('클래스 선택 상자는 A-15 트리를 상위부터 펼친다', async () => {
    await renderQueue([pageOf(base.items)]);
    await screen.findByRole('option', { name: /HexBolt/ });
    const options = within(screen.getByLabelText('클래스')).getAllByRole('option').map((o) => (o as HTMLOptionElement).value);
    expect(options).toEqual(['', 'MechanicalPart', 'Fastener', 'Bolt', 'HexBolt', 'HexFlangeBolt']);
  });

  it('클래스를 고르면 분류 없는 검토 건이 빠진다는 안내를 보인다', async () => {
    const text = '클래스가 정해지지 않은 검토 건(분류 없음)은 클래스 필터에서 빠집니다';
    await renderQueue([pageOf(base.items)]);
    await screen.findByText(blockedDoc.filename);
    expect(screen.queryByText(text)).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText('클래스'), await screen.findByRole('option', { name: /HexBolt/ }));
    expect(await screen.findByText(text)).toBeInTheDocument();
  });
});

describe('쪽 나눔·빈 상태·오류', () => {
  it('total이 size보다 크면 쪽 이동을 보이고 page를 보낸다', async () => {
    const calls = await renderQueue([pageOf(base.items, { total: 120, size: 50, page: 1 }), pageOf(base.items, { total: 120, size: 50, page: 2 })]);
    const nav = within(await screen.findByRole('navigation', { name: '쪽 이동' }));
    expect(nav.getByText('1 / 3')).toBeInTheDocument();
    expect(nav.getByRole('button', { name: '이전' })).toBeDisabled();
    await userEvent.click(nav.getByRole('button', { name: '다음' }));
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?page=2&size=25'));
    expect(await screen.findByText('2 / 3')).toBeInTheDocument();
  });

  it('한 쪽에 다 들어가면 쪽 이동이 없다', async () => {
    await renderQueue([pageOf(base.items)]);
    await screen.findByText(blockedDoc.filename);
    expect(screen.queryByRole('navigation', { name: '쪽 이동' })).toBeNull();
  });

  it('조건에 맞는 건이 없으면 안내와 필터 초기화(정렬은 남긴다)를 보인다', async () => {
    const calls = await renderQueue([pageOf([], { total: 0 }, { total: 5 })], '/review?tab=approvable&class=Bolt&order=newest');
    expect(await screen.findByText('조건에 맞는 검토 대기 문서가 없습니다')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '필터 초기화' }));
    await waitFor(() => expect(lastQuery(calls)).toBe('/review-queue?order=newest&size=25'));
  });

  it('전체가 0건이면 기존 문구를 보인다', async () => {
    const zero: Partial<ReviewQueueCounts> = { total: 0, approvable_total: 0, needs_action_total: 0, blocked: 0, link_required: 0, recheck: 0 };
    await renderQueue([pageOf([], { total: 0 }, zero)]);
    expect(await screen.findByText(/검토 대기 중인 문서가 없습니다/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '처리 현황 보기' })).toHaveAttribute('href', '/documents');
    expect(screen.queryByRole('button', { name: '필터 초기화' })).toBeNull();
  });

  it('A-21이 실패하면 서버 문장을 오류 배너로 보인다', async () => {
    const message = 'group은(는) 이 탭의 묶음이 아닙니다';
    await renderQueue([{ status: 422, body: { error: { code: 'INVALID_REQUEST', message, details: null } }, def: 'ApiError' }], '/review?tab=approvable&group=blocked');
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('alert')).toHaveTextContent('422 INVALID_REQUEST');
    expect(screen.queryByText('불러오는 중…')).toBeNull();
  });
});
