// 챗봇 링크의 화면 조건(ChatLinkTarget.query, 에이전트 L): chatTargetPath가 화면별 허용 키·값만 주소 검색 매개변수로 붙인다.
// 서버를 믿지 않는다: 허용되지 않는 키·값은 버리고 나머지로 이동한다. 이동 버튼과 자동 이동(navigate)은 같은 함수를 쓴다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ChatDock from '../components/chat/ChatDock';
import { LEAVE_REVIEW_CONFIRM } from '../components/chat/useChatGo';
import type { ChatAskOut, ChatLinkTarget } from '../contract.gen';
import { chatTargetPath, DOC_FILTER_STATUS, PROPOSAL_FILTER_STATUS } from '../lib/paths';
import { GROUP_LABELS, ORDER_LABELS, parseQueueParams, TAB_LABELS } from '../pages/queue/query';
import { example, stubApi, type Reply } from './fetchStub';

type Screen = ChatLinkTarget['screen'];
const q = (screen: Screen, query: Record<string, string>): ChatLinkTarget => ({ screen, id: null, query });

describe('chatTargetPath: 화면 조건(query)', () => {
  it('검토 대기는 앱이 쓰는 주소(/documents?view=queue&…)로 조건을 붙인다', () => {
    expect(chatTargetPath(q('review_queue', { group: 'blocked' }))).toBe('/documents?view=queue&group=blocked');
    expect(chatTargetPath(q('review_queue', { group: 'class_pending', class: 'HexBolt' }))).toBe('/documents?view=queue&group=class_pending&class=HexBolt');
    expect(chatTargetPath(q('review_queue', { tab: 'needs_action', order: 'newest' }))).toBe('/documents?view=queue&tab=needs_action&order=newest');
  });

  it('키 순서는 서버가 준 순서와 무관하게 고정이다', () => {
    expect(chatTargetPath(q('review_queue', { class: 'HexBolt', group: 'blocked' }))).toBe('/documents?view=queue&group=blocked&class=HexBolt');
  });

  it('주소의 값을 검토 대기 화면이 그대로 읽는다(parseQueueParams)', () => {
    const search = chatTargetPath(q('review_queue', { tab: 'needs_action', group: 'blocked', class: 'HexBolt', order: 'newest' })).split('?')[1];
    expect(parseQueueParams(new URLSearchParams(search))).toEqual({ tab: 'needs_action', group: 'blocked', classCode: 'HexBolt', order: 'newest', page: 1 });
  });

  it('처리 현황은 status만 받는다', () => {
    expect(chatTargetPath(q('documents', { status: 'failed' }))).toBe('/documents?status=failed');
    for (const status of Object.keys(DOC_FILTER_STATUS)) expect(chatTargetPath(q('documents', { status }))).toBe(`/documents?status=${status}`);
    expect(chatTargetPath(q('documents', { status: 'needs_review' }))).toBe('/documents'); // 화면에 없는 상태는 버린다
    expect(chatTargetPath(q('documents', { group: 'blocked' }))).toBe('/documents'); // 검토 대기의 키는 처리 현황이 모르는 키다
  });

  it('허용되지 않는 키는 버리고 나머지로 이동한다', () => {
    expect(chatTargetPath(q('review_queue', { group: 'blocked', evil: 'x', page: '9', view: 'docs' }))).toBe('/documents?view=queue&group=blocked');
  });

  it('허용되지 않는 값은 그 키만 버린다', () => {
    expect(chatTargetPath(q('review_queue', { group: 'nope', class: 'HexBolt' }))).toBe('/documents?view=queue&class=HexBolt');
    expect(chatTargetPath(q('review_queue', { group: 'blocked', order: 'sideways' }))).toBe('/documents?view=queue&group=blocked');
    expect(chatTargetPath(q('review_queue', { class: 'Hex Bolt' }))).toBe('/review'); // 공백
    expect(chatTargetPath(q('review_queue', { class: 'a/b' }))).toBe('/review');
    expect(chatTargetPath(q('review_queue', { class: 'x'.repeat(65) }))).toBe('/review');
    expect(chatTargetPath(q('review_queue', { class: 'x'.repeat(64) }))).toBe(`/documents?view=queue&class=${'x'.repeat(64)}`);
  });

  it('전부 버려지면 쿼리 없이 그 목록으로 간다(빈 query·빈 값 포함)', () => {
    expect(chatTargetPath(q('review_queue', {}))).toBe('/review');
    expect(chatTargetPath(q('review_queue', { group: 'nope', evil: '1' }))).toBe('/review');
    expect(chatTargetPath(q('documents', { status: 'nope' }))).toBe('/documents');
    expect(chatTargetPath(q('review_queue', { group: '' }))).toBe('/review');
    expect(chatTargetPath(q('review_queue', { class: '' }))).toBe('/review');
  });

  it('값에 주소 구분 문자가 있으면 새 매개변수가 되지 않고 버려진다', () => {
    expect(chatTargetPath(q('review_queue', { group: 'blocked&tab=approvable' }))).toBe('/review');
    expect(chatTargetPath(q('review_queue', { class: 'A&group=blocked' }))).toBe('/review');
    expect(chatTargetPath(q('review_queue', { class: 'A#b' }))).toBe('/review');
  });

  it('query가 이상한 모양이어도(null·없음·배열·문자열이 아닌 값) 죽지 않고 쿼리 없이 간다', () => {
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: null })).toBe('/review');
    expect(chatTargetPath({ screen: 'review_queue', id: null } as ChatLinkTarget)).toBe('/review'); // 옛 서버·옛 저장값
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: ['group'] as unknown as Record<string, string> })).toBe('/review');
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: { group: 3 } as unknown as Record<string, string> })).toBe('/review');
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: { group: { a: 1 } } as unknown as Record<string, string> })).toBe('/review');
  });

  it('상속받은 키(prototype)로는 값을 읽지 않는다', () => {
    const inherited = Object.create({ group: 'blocked' }) as Record<string, string>;
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: inherited })).toBe('/review');
    const own = JSON.parse('{"__proto__":"x","group":"blocked"}') as Record<string, string>;
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: own })).toBe('/documents?view=queue&group=blocked');
  });

  it('등록 부품 목록은 class·q를 받는다(KAN-130)', () => {
    expect(chatTargetPath(q('parts', { class: 'HexBolt' }))).toBe('/parts?class=HexBolt');
    expect(chatTargetPath(q('parts', { q: 'M8' }))).toBe('/parts?q=M8');
    expect(chatTargetPath(q('parts', { q: 'P-00000000001', class: 'Bolt' }))).toBe('/parts?class=Bolt&q=P-00000000001'); // 키 순서는 고정
    expect(chatTargetPath(q('parts', { class: 'Hex Bolt', q: 'M8' }))).toBe('/parts?q=M8'); // 허용되지 않는 값은 그 키만 버린다
    expect(chatTargetPath(q('parts', { q: '육각' }))).toBe('/parts'); // 한글·공백은 싣지 못한다
    expect(chatTargetPath(q('parts', { q: 'M 8' }))).toBe('/parts');
    expect(chatTargetPath(q('parts', { q: 'x'.repeat(65) }))).toBe('/parts');
    expect(chatTargetPath(q('parts', { q: 'a&class=Evil' }))).toBe('/parts'); // 새 매개변수가 되지 않는다
    expect(chatTargetPath(q('parts', { group: 'blocked', 'c.threadSize': 'M8' }))).toBe('/parts'); // 속성 조건(c.*)은 받지 않는다
  });

  it('온톨로지 제안 목록은 화면의 상태 칩 값만 받는다(KAN-130)', () => {
    for (const status of ['draft', 'invalid', 'accepted', 'declined']) expect(chatTargetPath(q('ontology_proposals', { status }))).toBe(`/ontology/proposals?status=${status}`);
    for (const status of ['applied', 'queued', 'approved', 'nope', '']) expect(chatTargetPath(q('ontology_proposals', { status }))).toBe('/ontology/proposals');
    expect(chatTargetPath(q('ontology_proposals', { status: 'draft', page: '2', evil: 'x' }))).toBe('/ontology/proposals?status=draft');
  });

  it('query를 읽지 않는 화면은 query를 무시한다(상세·스키마 버전·메인)', () => {
    expect(chatTargetPath({ screen: 'review', id: 'R1', query: { group: 'blocked' } })).toBe('/review/R1');
    expect(chatTargetPath({ screen: 'review', id: null, query: { group: 'blocked' } })).toBe('/review');
    expect(chatTargetPath({ screen: 'part', id: 'P-00000000001', query: { class: 'Bolt' } })).toBe('/parts/P-00000000001'); // 상세는 id만
    expect(chatTargetPath(q('ontology_versions', { status: 'draft' }))).toBe('/ontology/versions');
    expect(chatTargetPath(q('upload', { group: 'blocked' }))).toBe('/upload');
  });
});

describe('웹의 허용 값 표가 화면과 같다', () => {
  it('검토 대기의 탭·묶음·정렬 값은 query.ts의 표 그대로다(모든 값이 통과한다)', () => {
    for (const tab of Object.keys(TAB_LABELS)) expect(chatTargetPath(q('review_queue', { tab }))).toBe(`/documents?view=queue&tab=${tab}`);
    for (const group of Object.keys(GROUP_LABELS)) expect(chatTargetPath(q('review_queue', { group }))).toBe(`/documents?view=queue&group=${group}`);
    for (const order of Object.keys(ORDER_LABELS)) expect(chatTargetPath(q('review_queue', { order }))).toBe(`/documents?view=queue&order=${order}`);
  });

  it('제안 목록의 상태 값은 화면 칩(STATUS_FILTERS)과 같고, 부품 목록·제안 목록이 읽는 주소 키와 같다', () => {
    const text = readFileSync(join(__dirname, '../pages/ontology/proposals/proposalText.ts'), 'utf8');
    const start = text.indexOf('export const STATUS_FILTERS');
    const chips = [...text.slice(start, text.indexOf('];', start)).matchAll(/\['(\w+)',/g)].map((m) => m[1]);
    expect(chips.length).toBeGreaterThan(0);
    expect([...chips].sort()).toEqual(Object.keys(PROPOSAL_FILTER_STATUS).sort());
    const proposals = readFileSync(join(__dirname, '../pages/ontology/proposals/ProposalsPage.tsx'), 'utf8');
    expect(proposals).toContain("params.get('status')");
    const parts = readFileSync(join(__dirname, '../pages/PartsPage.tsx'), 'utf8');
    expect(parts).toContain("params.get('class')");
    expect(parts).toContain("params.get('q')");
  });

  it('처리 현황 상태 값은 DocsView의 FILTERS와 같다', () => {
    const docs = readFileSync(join(__dirname, '../pages/status/DocsView.tsx'), 'utf8');
    const start = docs.indexOf('const FILTERS');
    const filters = docs.slice(start, docs.indexOf('];', start));
    const statuses = [...filters.matchAll(/status:\s*'(\w+)'/g)].map((m) => m[1]);
    expect(statuses.length).toBeGreaterThan(0);
    expect([...statuses].sort()).toEqual(Object.keys(DOC_FILTER_STATUS).sort());
  });
});

// ---- 이동 버튼과 자동 이동(navigate)은 같은 경로로 간다 ----

const ok = (a: ChatAskOut): Reply => ({ body: a, def: 'ChatAskOut' });
const filtered = (): ChatAskOut => example<ChatAskOut>('ChatAskOut.navigate_filtered');

function Probe() {
  const { pathname, search } = useLocation();
  return <output data-testid="url">{`${pathname}${search}`}</output>;
}

function renderChat(start = '/documents') {
  return render(<MemoryRouter initialEntries={[start]}><Probe /><ChatDock /></MemoryRouter>);
}

const url = () => screen.getByTestId('url').textContent;

async function ask(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: '마놀리 열기' }));
  await user.type(screen.getByRole('textbox', { name: '질문' }), '오류 해결 필요 건 화면에서 보여줘{Enter}');
}

describe('챗봇 이동: 필터가 실린 링크', () => {
  beforeEach(() => sessionStorage.clear());
  afterEach(() => {
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it('계약 예시(navigate_filtered)는 query가 실린 같은 target을 links와 navigate에 갖는다', () => {
    const out = filtered();
    expect(out.navigate).toEqual({ screen: 'review_queue', id: null, query: { group: 'blocked' } });
    expect(out.links.map((l) => l.target)).toEqual([out.navigate]);
  });

  it('navigate: 검토 대기 화면이 오류 해결 필요 묶음으로 열린다', async () => {
    const user = userEvent.setup();
    stubApi([['POST', /^\/chat\/ask$/, [ok(filtered())]]]);
    renderChat('/documents');
    await ask(user);
    await screen.findByRole('link', { name: /오류 해결 필요 건 보기/ });
    expect(url()).toBe('/documents?view=queue&group=blocked');
  });

  it('이동 버튼의 주소는 navigate가 가는 주소와 같다', async () => {
    const user = userEvent.setup();
    stubApi([['POST', /^\/chat\/ask$/, [ok({ ...filtered(), navigate: null })]]]);
    renderChat('/parts');
    await ask(user);
    const link = await screen.findByRole('link', { name: /오류 해결 필요 건 보기/ });
    expect(url()).toBe('/parts'); // navigate가 없으면 이동하지 않는다
    expect(link).toHaveAttribute('href', chatTargetPath(filtered().navigate as ChatLinkTarget));
    await user.click(link);
    expect(url()).toBe('/documents?view=queue&group=blocked');
  });

  it('서버가 모르는 키·값을 실어도 허용된 것만 가고 나머지는 버린다', async () => {
    const user = userEvent.setup();
    const target: ChatLinkTarget = { screen: 'review_queue', id: null, query: { group: 'blocked', evil: 'x', class: 'a.b' } };
    stubApi([['POST', /^\/chat\/ask$/, [ok({ ...filtered(), links: [{ label: '보기', target }], navigate: target })]]]);
    renderChat('/documents');
    await ask(user);
    await screen.findByRole('link', { name: '보기' });
    expect(url()).toBe('/documents?view=queue&group=blocked');
  });

  it('/review/ 화면에서의 이동은 필터가 있어도 확인한다(취소하면 이동하지 않는다)', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    stubApi([['POST', /^\/chat\/ask$/, [ok(filtered())]]]);
    renderChat('/review/OTHER');
    await ask(user);
    await screen.findByTestId('chat-answer');
    expect(confirm).toHaveBeenCalledWith(LEAVE_REVIEW_CONFIRM);
    expect(url()).toBe('/review/OTHER');
  });

  it('/review/ 화면에서 확인하면 필터가 걸린 화면으로 간다', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    stubApi([['POST', /^\/chat\/ask$/, [ok(filtered())]]]);
    renderChat('/review/OTHER');
    await ask(user);
    await screen.findByTestId('chat-answer');
    expect(url()).toBe('/documents?view=queue&group=blocked');
  });
});
