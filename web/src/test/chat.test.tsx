// 챗봇 화면(KAN-110 PRD 10절): 열기·닫기·Esc·초점, 질문 전송과 outcome별 렌더, 연타 방지, 429·503 문구,
// 이동 버튼과 navigate(/review/ 확인), sessionStorage 저장·복원·실패, history 전송 모양, 경고, 환영 메시지, 이름(마놀리).
// 표·사실 목록·출처 줄은 응답에 있어도 그리지 않는다.
// 서버는 fetch 대역이다: 응답은 contracts/examples의 ChatAskOut 예시를 스키마 검사해 그대로 준다.
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderApp } from './appStub';
import ChatDock from '../components/chat/ChatDock';
import { CHAT_AGENT_NAME, CHAT_WELCOME, withCopula } from '../components/chat/chatBrand';
import { CHAT_PENDING_TEXT } from '../components/chat/ChatWindow';
import { CHAT_BUSY_TEXT, CHAT_DISABLED_TEXT, chatErrorText, CHAT_FAILED_TEXT } from '../components/chat/useChat';
import { LEAVE_REVIEW_CONFIRM } from '../components/chat/useChatGo';
import { ApiError } from '../api/client';
import type { ChatAskIn, ChatAskOut } from '../contract.gen';
import { CHAT_STORAGE_KEY, PROPOSAL_NOT_STORED } from '../lib/chatHistory';
import { example, stubApi, type Call, type Reply } from './fetchStub';
import { assertMatches } from './schema';

const REVIEW_ID = '01JBX3K7Q2M4V8N6R1T5Y9W0ZC';
const out = (name: string): ChatAskOut => example<ChatAskOut>(`ChatAskOut.${name}`);
const ok = (a: ChatAskOut): Reply => ({ body: a, def: 'ChatAskOut' });
const fail = (status: number, code: string, message: string): Reply => ({ status, body: { error: { code, message, details: null } } });

function Probe() {
  const { pathname } = useLocation();
  return <output data-testid="path">{pathname}</output>;
}

/** 챗봇만 그린다(페이지 요청 없이). 현재 경로는 Probe가 보인다 */
function renderChat(start = '/documents') {
  return render(<MemoryRouter initialEntries={[start]}><Probe /><ChatDock /></MemoryRouter>);
}

/** 챗봇 요청에 차례로 줄 응답. 호출 기록을 돌려준다 */
function stubChat(...replies: Reply[]): Call[] {
  return stubApi([['POST', /^\/chat\/ask$/, replies]]);
}

const path = () => screen.getByTestId('path').textContent;
const launcher = () => screen.getByRole('button', { name: /^마놀리 (열기|닫기)$/ });
const dialog = () => screen.getByRole('dialog', { name: '마놀리' });
const welcome = () => screen.getByTestId('chat-welcome');
const input = () => screen.getByRole('textbox', { name: '질문' });
const answers = () => screen.queryAllByTestId('chat-answer');

async function openChat(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: '마놀리 열기' }));
}
async function ask(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(input(), `${text}{Enter}`);
}
const chatBodies = (calls: Call[]) => calls.filter((c) => c.path === '/chat/ask').map((c) => c.body as ChatAskIn);

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe('환영 메시지와 이름', () => {
  it('열면 대화가 비어 있어도 인사와 용도 안내가 첫 말풍선으로 보인다(해요체·글머리, 이름 포함)', async () => {
    const user = userEvent.setup();
    renderChat();
    await openChat(user);
    const box = welcome();
    expect(box).toBeVisible();
    expect(box).toHaveTextContent(`안녕하세요! 저는 ${CHAT_AGENT_NAME}예요.`);
    const items = within(box).getAllByRole('listitem').map((li) => li.textContent);
    expect(items).toEqual(['•검토 대기·문서 처리 현황 확인', '•부품과 온톨로지 정보 찾기', '•화면 위치 안내와 이동 ("검토 대기 화면 열어줘")']);
    expect(box).toHaveTextContent('등록·승인 같은 작업은 화면에서 직접 해 주세요.');
    expect(box.textContent).not.toMatch(/습니다|입니다/);
    expect(answers()).toEqual([]); // 서버 답이 아니라 화면 고정 문구다
  });

  it('환영 메시지는 aria-live 영역 안에 있고, 대화 기록(sessionStorage)과 서버로 보내는 history에 들어가지 않는다', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(out('found')), ok(out('found')));
    renderChat();
    await openChat(user);
    expect(welcome().closest('[aria-live="polite"]')).not.toBeNull();
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).toBeNull(); // 보기만 해서는 저장하지 않는다
    await ask(user, '첫 질문');
    await screen.findByTestId('chat-answer');
    await ask(user, '둘째 질문');
    await vi.waitFor(() => expect(answers()).toHaveLength(2));
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).not.toContain('안녕하세요');
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).not.toContain(CHAT_AGENT_NAME);
    const bodies = chatBodies(calls);
    expect(JSON.stringify(bodies)).not.toContain('안녕하세요');
    expect(bodies[1]?.history?.map((h) => h.question)).toEqual(['첫 질문']);
  });

  it('첫 질문을 보내도 환영 메시지는 대화 맨 위에 그대로 남는다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    await ask(user, '검토 대기 몇 건?');
    await screen.findByTestId('chat-answer');
    const box = welcome();
    expect(box).toBeVisible();
    const list = box.parentElement as HTMLElement;
    expect(list.firstElementChild).toBe(box);
    expect(screen.getByTestId('chat-question').compareDocumentPosition(box) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  });

  it('복원한 대화(다시 마운트) 위에도 환영 메시지가 있다', async () => {
    const user = userEvent.setup();
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([{ question: '옛 질문', answer: out('found') }]));
    renderChat();
    await openChat(user);
    expect(welcome()).toBeVisible();
    expect(screen.getByTestId('chat-question')).toHaveTextContent('옛 질문');
  });

  it('창 제목·런처·입력창 안내문이 이름 상수(마놀리)를 쓴다', async () => {
    const user = userEvent.setup();
    renderChat();
    expect(CHAT_AGENT_NAME).toBe('마놀리');
    expect(launcher()).toHaveAttribute('aria-label', '마놀리 열기');
    expect(launcher()).toHaveAttribute('title', '마놀리 열기');
    await openChat(user);
    expect(launcher()).toHaveAttribute('aria-label', '마놀리 닫기');
    expect(screen.getByRole('heading', { name: '마놀리' })).toBeVisible();
    expect(input()).toHaveAttribute('placeholder', '마놀리에게 물어보세요');
  });

  it('환영 메시지의 이름 뒤 조사는 받침에 맞춘다(withCopula)', () => {
    expect(withCopula('마놀리')).toBe('마놀리예요');
    expect(withCopula('철수')).toBe('철수예요');
    expect(withCopula('달봉')).toBe('달봉이에요');
    expect(withCopula('Bot')).toBe('Bot(이)에요');
    expect(CHAT_WELCOME.split('\n')[0]).toBe('안녕하세요! 저는 마놀리예요.');
  });
});

describe('열기·닫기', () => {
  it('앱을 그릴 때 챗봇 요청을 보내지 않고, 창은 닫혀 있다', async () => {
    const calls = renderApp('/upload');
    expect(await screen.findByRole('button', { name: '마놀리 열기' })).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('dialog', { name: '마놀리' })).toBeNull();
    // 열어도 요청은 없다(질문을 보낼 때만 부른다). 정하지 않은 요청이 오면 대역이 테스트를 실패시킨다
    await userEvent.setup().click(screen.getByRole('button', { name: '마놀리 열기' }));
    expect(dialog()).toBeVisible();
    expect(welcome()).toBeVisible();
    expect(calls.filter((c) => c.path.startsWith('/chat'))).toEqual([]);
  });

  it('런처로 열면 입력창에 초점이 가고, aria 속성이 창을 가리킨다', async () => {
    const user = userEvent.setup();
    renderChat();
    const btn = screen.getByRole('button', { name: '마놀리 열기' });
    expect(btn).toHaveAttribute('aria-controls', 'chat-window');
    await user.click(btn);
    expect(launcher()).toHaveAttribute('aria-expanded', 'true');
    expect(dialog()).toHaveAttribute('id', 'chat-window');
    expect(input()).toHaveFocus();
    expect(welcome()).toBeInTheDocument();
  });

  it('Esc로 닫으면 런처로 초점이 돌아간다', async () => {
    const user = userEvent.setup();
    renderChat();
    await openChat(user);
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: '마놀리' })).toBeNull();
    expect(launcher()).toHaveFocus();
    expect(launcher()).toHaveAttribute('aria-expanded', 'false');
  });

  it('창 닫기 버튼과 런처 다시 누르기로도 닫힌다', async () => {
    const user = userEvent.setup();
    renderChat();
    await openChat(user);
    await user.click(screen.getByRole('button', { name: '창 닫기' }));
    expect(screen.queryByRole('dialog', { name: '마놀리' })).toBeNull();
    expect(launcher()).toHaveFocus();
    await user.click(launcher());
    await user.click(launcher());
    expect(screen.queryByRole('dialog', { name: '마놀리' })).toBeNull();
  });

  it('닫았다 열어도 대화가 남는다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    await ask(user, '검토 대기 몇 건?');
    expect(await screen.findByText(/검토 대기는 2건이에요/)).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await openChat(user);
    expect(screen.getByText(/검토 대기는 2건이에요/)).toBeInTheDocument();
    expect(input()).toHaveFocus();
  });

  it('Layout의 Ctrl/⌘+B 전역 단축키는 챗봇이 열려 있어도 사이드바를 토글한다', async () => {
    const user = userEvent.setup();
    localStorage.removeItem('kplm.sidebar');
    renderApp('/upload');
    await openChat(user);
    expect(document.documentElement.dataset['sidebar']).toBe('expanded');
    await user.keyboard('{Control>}b{/Control}');
    expect(document.documentElement.dataset['sidebar']).toBe('collapsed');
    await user.keyboard('{Control>}b{/Control}');
    expect(document.documentElement.dataset['sidebar']).toBe('expanded');
  });
});

describe('질문 전송과 outcome별 렌더', () => {
  it('found: 문장·이동 버튼·경고만 그리고, 표·사실·출처는 응답에 있어도 그리지 않는다', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(out('found')));
    const served = out('found');
    expect(served.tables.length).toBeGreaterThan(0);
    expect(served.facts.length).toBeGreaterThan(0);
    expect(served.sources.length).toBeGreaterThan(0);
    expect(served.answer_source_ids.length).toBeGreaterThan(0);
    renderChat();
    await openChat(user);
    await ask(user, '검토 대기 중인 건이 몇 건이야?');
    await screen.findByText(/검토 대기는 2건이에요/);
    // 요청: 첫 질문은 history 키가 없고 계약에 맞는다
    expect(chatBodies(calls)).toEqual([{ question: '검토 대기 중인 건이 몇 건이야?' }]);
    assertMatches('ChatAskIn', chatBodies(calls)[0]);
    expect(input()).toHaveValue('');
    const card = screen.getByTestId('chat-answer');
    expect(card).toHaveAttribute('data-outcome', 'found');
    // 표·사실 목록은 그리지 않는다
    expect(screen.queryAllByRole('table')).toEqual([]);
    expect(screen.queryAllByRole('columnheader')).toEqual([]);
    expect(screen.queryAllByRole('cell')).toEqual([]);
    expect(within(card).queryByText(served.facts[0]?.label ?? '__none__')).toBeNull();
    expect(within(card).queryByText(served.tables[0]?.title ?? '__none__')).toBeNull();
    expect(within(card).queryByText('rv-0009')).toBeNull();
    // 개발 환경 경고는 없고(11/10), 이동 버튼만 있다. "출처:" 줄은 그리지 않는다(11/10)
    expect(card.querySelector('[data-warning]')).toBeNull();
    expect(within(card).queryByText(/개발 환경|운영 판단|운영 값/)).toBeNull();
    expect(within(card).getByRole('link', { name: /검토 대기 열기/ })).toHaveAttribute('href', '/review');
    expect(within(card).queryByTestId('chat-sources')).toBeNull();
    expect(within(card).queryByText(/출처/)).toBeNull();
    expect(within(card).queryByText(served.sources[0]?.label ?? '__none__')).toBeNull();
  });

  it.each([
    ['empty', /클래스 'Washer'로 등록된 부품이 없어요/],
    ['unsupported', /도와드리기 어려워요/],
    ['ambiguous', /맞는 부품이 여러 개예요/],
    ['error', /조회하지 못했어요\.\s*잠시 후/]
  ])('%s: 문장과 링크를 그리고 outcome 표시를 단다(표는 그리지 않는다)', async (name, text) => {
    const user = userEvent.setup();
    const answer = out(name);
    stubChat(ok(answer));
    renderChat();
    await openChat(user);
    await ask(user, '질문');
    const card = await screen.findByTestId('chat-answer');
    expect(card).toHaveAttribute('data-outcome', name);
    expect(within(card).getByText(text)).toBeInTheDocument();
    expect(within(card).queryAllByRole('table')).toEqual([]);
    expect(within(card).queryAllByRole('link')).toHaveLength(answer.links.length);
    // 어떤 outcome이어도 출처 줄은 없고, 환경 경고도 없다
    expect(card.querySelector('[data-warning="NON_PRODUCTION_DATA"]')).toBeNull();
    expect(within(card).queryByTestId('chat-sources')).toBeNull();
    expect(within(card).queryByText(/출처/)).toBeNull();
  });

  it('ambiguous 후보 링크는 부품 상세 경로(품번 인코딩)다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('ambiguous')));
    renderChat();
    await openChat(user);
    await ask(user, '볼트');
    const card = await screen.findByTestId('chat-answer');
    expect(within(card).getByRole('link', { name: '부품 P-00000000002' })).toHaveAttribute('href', '/parts/P-00000000002');
  });

  it('서버 문자열은 텍스트로만 그린다(HTML을 해석하지 않는다)', async () => {
    const user = userEvent.setup();
    const answer: ChatAskOut = { ...out('found'), answer: '<img src=x alt="boom"><b>굵게</b>' };
    stubChat(ok(answer));
    renderChat();
    await openChat(user);
    await ask(user, 'x');
    expect(await screen.findByText('<img src=x alt="boom"><b>굵게</b>')).toBeInTheDocument();
    expect(screen.queryByAltText('boom')).toBeNull();
  });

  it('상세 양식 답: `■ ` 제목은 굵은 제목으로, 아래 항목 줄과 글머리 줄은 제목에 붙여 그리고 섹션 사이는 한 칸 띄운다(텍스트 노드로만)', async () => {
    const user = userEvent.setup();
    const form = [
      'P-00000000011(육각볼트)에 맞는 부품은 와셔 1건이에요.',
      '',
      '■ 와셔 (1건)',
      'P-00000000037',
      '평와셔 · M20 · 내경 21 mm · SS400 · <b>아연도금</b>',
      '',
      '■ 짝인 이유',
      '• 규칙: 와셔의 호칭이 볼트의 나사 규격과 같아야 한다',
      '• 와셔: 나사 규격 M20 = M20',
      '',
      '자세한 내용은 아래 버튼으로 볼 수 있어요.'
    ].join('\n');
    stubChat(ok({ ...out('found'), answer: form, warnings: [] }));
    renderChat();
    await openChat(user);
    await ask(user, '볼트에 맞는 와셔는?');
    const text = within(await screen.findByTestId('chat-answer')).getByTestId('chat-answer-text');
    const headings = within(text).getAllByTestId('chat-answer-heading');
    expect(headings.map((h) => h.textContent)).toEqual(['와셔 (1건)', '짝인 이유']);
    expect(headings[0]).toHaveClass('font-semibold');
    expect(headings[0]).toHaveClass('mt-space-sm'); // 앞 문단과 한 칸 띄운다
    expect(text.textContent).not.toContain('■'); // 제목 기호는 그리지 않고 굵기로 보인다
    // 항목 줄(식별자 줄 + 설명 줄)은 제목 바로 아래 한 덩어리이고, 줄바꿈이 그대로 보인다. 마크업은 글로만 보인다
    const items = headings[0]?.nextElementSibling ?? null;
    expect(items).not.toBeNull();
    expect(items).not.toHaveClass('mt-space-sm');
    expect(items?.textContent).toBe('P-00000000037\n평와셔 · M20 · 내경 21 mm · SS400 · <b>아연도금</b>');
    expect(text.querySelector('b')).toBeNull();
    expect(within(text).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      '•규칙: 와셔의 호칭이 볼트의 나사 규격과 같아야 한다', '•와셔: 나사 규격 M20 = M20'
    ]);
    expect(within(text).getByText('자세한 내용은 아래 버튼으로 볼 수 있어요.')).toHaveClass('mt-space-sm');
  });

  it('답 문장은 줄바꿈·글머리가 읽히게 그리고, 남은 경고는 작은 글씨 한 줄로만 보인다', async () => {
    const user = userEvent.setup();
    const answer: ChatAskOut = { ...out('found'), warnings: [{ code: 'TRUNCATED_RESULT', message: '결과가 많아 앞쪽 일부만 보여 드려요.' }] };
    stubChat(ok(answer));
    renderChat();
    await openChat(user);
    await ask(user, '검토 대기 중인 건이 몇 건이야?');
    const card = await screen.findByTestId('chat-answer');
    const text = within(card).getByTestId('chat-answer-text');
    expect(text).toHaveClass('leading-relaxed');
    // 첫 줄 결론 + 글머리 줄 + 버튼 안내 줄이 따로 그려진다
    expect(within(text).getByText('검토 대기는 2건이에요.')).toBeInTheDocument();
    const items = within(text).getAllByRole('listitem').map((li) => li.textContent);
    expect(items).toEqual(['•승인 가능 1건', '•목록: rv-0003, rv-0009']);
    expect(within(text).getByText('자세한 내용은 아래 버튼으로 볼 수 있어요.')).toBeInTheDocument();
    // 남은 경고는 색 있는 배지가 아니라 작은 글씨 한 줄이다
    const warning = card.querySelector('[data-warning="TRUNCATED_RESULT"]');
    expect(warning).not.toBeNull();
    expect(warning).toHaveClass('text-label-sm');
    expect(warning?.className).not.toMatch(/bg-/);
    expect(warning).toHaveTextContent('결과가 많아 앞쪽 일부만 보여 드려요.');
  });

  it('경고를 끄는 단추가 없다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    await ask(user, 'x');
    await screen.findByTestId('chat-answer');
    expect(screen.queryByRole('button', { name: /경고|출처|배지|숨기/ })).toBeNull();
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it('출처가 여럿이거나 목록에 없는 source_id가 있어도 "출처:" 줄을 그리지 않는다', async () => {
    const user = userEvent.setup();
    const base = out('found');
    const s0 = base.sources[0];
    const s1 = { ...s0, source_id: 'part_master:parts', kind: 'part_master' as const, label: '부품 마스터' };
    stubChat({ body: { ...base, sources: [s0, s1], answer_source_ids: [s0.source_id, s1.source_id, 'part_master:ghost'] } });
    renderChat();
    await openChat(user);
    await ask(user, 'x');
    const card = await screen.findByTestId('chat-answer');
    expect(within(card).queryByTestId('chat-sources')).toBeNull();
    expect(card.textContent).not.toMatch(/출처|부품 마스터/);
  });

  it('답을 기다리는 동안 질문과 대기 문구를 보이고, 답이 오면 입력창은 다시 쓸 수 있다', async () => {
    const user = userEvent.setup();
    let release: (r: Response) => void = () => {};
    vi.stubGlobal('fetch', () => new Promise<Response>((res) => { release = res; }));
    renderChat();
    await openChat(user);
    await ask(user, '느린 질문');
    expect(screen.getByText(CHAT_PENDING_TEXT)).toBeInTheDocument();
    expect(screen.getByTestId('chat-question')).toHaveTextContent('느린 질문');
    expect(screen.getByRole('button', { name: '보내기' })).toBeDisabled();
    release(new Response(JSON.stringify(out('found')), { status: 200 }));
    await screen.findByTestId('chat-answer');
    expect(screen.queryByText(CHAT_PENDING_TEXT)).toBeNull();
  });
});

describe('빈 입력과 연타', () => {
  it('빈 입력·공백만은 보내지 않는다', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    expect(screen.getByRole('button', { name: '보내기' })).toBeDisabled();
    await user.type(input(), '   {Enter}');
    await user.keyboard('{Enter}');
    expect(calls).toEqual([]);
  });

  it('질문 글자 수를 계약 상한(300)으로 제한한다', async () => {
    const user = userEvent.setup();
    renderChat();
    await openChat(user);
    expect(input()).toHaveAttribute('maxlength', '300');
  });

  it('답을 기다리는 중에 또 보내도 요청은 한 번이다', async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const releases: ((r: Response) => void)[] = [];
    vi.stubGlobal('fetch', (_url: string, init: RequestInit) => {
      bodies.push(JSON.parse(init.body as string));
      return new Promise<Response>((res) => { releases.push(res); });
    });
    renderChat();
    await openChat(user);
    await ask(user, '첫 질문');
    await user.type(input(), '둘째 질문{Enter}');
    await user.click(screen.getByRole('button', { name: '보내기' }));
    expect(bodies).toHaveLength(1);
    expect(input()).toHaveValue('둘째 질문'); // 막힌 입력은 지우지 않는다
    releases[0]?.(new Response(JSON.stringify(out('found')), { status: 200 }));
    await screen.findByTestId('chat-answer');
    await user.click(input()); // 비활성 단추를 눌러 초점이 빠졌다
    await user.keyboard('{Enter}');
    expect(bodies).toHaveLength(2);
  });
});

describe('오류 문구', () => {
  it('429 CHAT_BUSY: 잠시 후 다시, 질문은 입력창으로 돌아온다', async () => {
    const user = userEvent.setup();
    stubChat(fail(429, 'CHAT_BUSY', '대기열이 가득 찼습니다'));
    renderChat();
    await openChat(user);
    await ask(user, '다시 보낼 질문');
    expect(await screen.findByRole('alert')).toHaveTextContent(CHAT_BUSY_TEXT);
    expect(CHAT_BUSY_TEXT).toMatch(/잠시 후 다시/);
    expect(input()).toHaveValue('다시 보낼 질문');
    expect(answers()).toEqual([]);
  });

  it('503 CHAT_DISABLED: 챗봇을 사용할 수 없어요', async () => {
    const user = userEvent.setup();
    stubChat(fail(503, 'CHAT_DISABLED', '챗봇이 꺼져 있습니다'));
    renderChat();
    await openChat(user);
    await ask(user, '질문');
    expect(await screen.findByRole('alert')).toHaveTextContent('챗봇을 사용할 수 없어요.');
  });

  it('다음 전송이 성공하면 오류 문구가 사라진다', async () => {
    const user = userEvent.setup();
    stubChat(fail(429, 'CHAT_BUSY', 'busy'), ok(out('found')));
    renderChat();
    await openChat(user);
    await ask(user, '질문');
    await screen.findByRole('alert');
    await user.keyboard('{Enter}');
    await screen.findByTestId('chat-answer');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('chatErrorText: 상태·코드로 가르고, 다른 API 오류는 서버 문장, 그 밖은 연결 실패 문구', () => {
    expect(chatErrorText(new ApiError(429, { code: 'CHAT_BUSY', message: 'x' }))).toBe(CHAT_BUSY_TEXT);
    expect(chatErrorText(new ApiError(503, { code: 'CHAT_DISABLED', message: 'x' }))).toBe(CHAT_DISABLED_TEXT);
    expect(chatErrorText(new ApiError(429, { message: 'x' }))).toBe(CHAT_BUSY_TEXT);
    expect(chatErrorText(new ApiError(422, { code: 'INVALID_REQUEST', message: '질문이 비었습니다' }))).toBe('질문이 비었습니다');
    expect(chatErrorText(new TypeError('Failed to fetch'))).toBe(CHAT_FAILED_TEXT);
  });
});

describe('이동', () => {
  it('이동 버튼은 같은 화면에서 이동하고 창·대화를 유지한다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')));
    renderChat('/documents');
    await openChat(user);
    await ask(user, '검토 대기');
    await user.click(await screen.findByRole('link', { name: /검토 대기 열기/ }));
    expect(path()).toBe('/review');
    expect(dialog()).toBeVisible();
    expect(screen.getByText(/검토 대기는 2건이에요/)).toBeInTheDocument();
  });

  it('서버가 navigate를 주면 바로 이동한다(창·대화는 유지)', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('navigate')));
    renderChat('/documents');
    await openChat(user);
    await ask(user, 'rv-0003 열어줘');
    await screen.findByText(/검토 건 rv-0003을 찾았어요/);
    expect(path()).toBe(`/review/${REVIEW_ID}`);
    expect(dialog()).toBeVisible();
  });

  it('메인 화면(upload) navigate는 /upload로 바로 이동한다', async () => {
    const user = userEvent.setup();
    const target = { screen: 'upload', id: null, query: null } as const;
    stubChat(ok({ ...out('navigate'), navigate: target, links: [{ label: '메인 화면 열기', target }] }));
    renderChat('/documents');
    await openChat(user);
    await ask(user, '메인 페이지로 이동해줘');
    await screen.findByRole('link', { name: /메인 화면 열기/ });
    expect(path()).toBe('/upload');
    expect(dialog()).toBeVisible();
  });

  it('navigate가 없으면 링크가 있어도 이동하지 않는다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')), ok(out('ambiguous')));
    renderChat('/documents');
    await openChat(user);
    await ask(user, '검토 대기');
    await screen.findByText(/검토 대기는 2건이에요/);
    await ask(user, '볼트');
    await screen.findByText(/맞는 부품이 여러 개예요/);
    expect(path()).toBe('/documents');
  });

  it('/review/ 화면에서 navigate: 확인 문구를 묻고 취소하면 이동하지 않는다', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    stubChat(ok({ ...out('navigate'), navigate: { screen: 'part', id: 'P-00000000001', query: null }, links: [{ label: '부품', target: { screen: 'part', id: 'P-00000000001', query: null } }] }));
    renderChat('/review/OTHER');
    await openChat(user);
    await ask(user, '부품 열어줘');
    await screen.findByTestId('chat-answer');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm).toHaveBeenCalledWith(LEAVE_REVIEW_CONFIRM);
    expect(path()).toBe('/review/OTHER');
    expect(screen.getByTestId('chat-answer')).toBeInTheDocument();
  });

  it('/review/ 화면에서 navigate: 확인하면 이동한다', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    stubChat(ok(out('navigate')));
    renderChat('/review/OTHER');
    await openChat(user);
    await ask(user, 'rv-0003 열어줘');
    await screen.findByTestId('chat-answer');
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(path()).toBe(`/review/${REVIEW_ID}`);
  });

  it('/review/ 화면의 이동 버튼도 확인한다(취소하면 이동하지 않고, 새 탭 클릭은 묻지 않는다)', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    stubChat(ok(out('found')));
    renderChat('/review/OTHER');
    await openChat(user);
    await ask(user, '검토 대기');
    const link = await screen.findByRole('link', { name: /검토 대기 열기/ });
    await user.click(link);
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(path()).toBe('/review/OTHER');
    confirm.mockReturnValue(true);
    await user.click(link);
    expect(path()).toBe('/review');
  });

  it('/review/ 가 아닌 화면과 목록 화면(/review)에서는 확인하지 않는다', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    stubChat(ok(out('navigate')));
    renderChat('/review');
    await openChat(user);
    await ask(user, 'rv-0003 열어줘');
    await screen.findByTestId('chat-answer');
    expect(confirm).not.toHaveBeenCalled();
    expect(path()).toBe(`/review/${REVIEW_ID}`);
  });

  it('같은 화면으로의 navigate는 확인 없이 그대로 둔다', async () => {
    const user = userEvent.setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    stubChat(ok(out('navigate')));
    renderChat(`/review/${REVIEW_ID}`);
    await openChat(user);
    await ask(user, '이 건 열어줘');
    await screen.findByTestId('chat-answer');
    expect(confirm).not.toHaveBeenCalled();
    expect(path()).toBe(`/review/${REVIEW_ID}`);
  });
});

describe('대화 기록(sessionStorage)', () => {
  const stored = () => JSON.parse(sessionStorage.getItem(CHAT_STORAGE_KEY) ?? 'null') as { question: string; answer: Partial<ChatAskOut> }[] | null;

  it('답을 받으면 저장하고, 다시 마운트하면 복원한다(요청 없이)', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(out('found')));
    const first = renderChat();
    await openChat(user);
    await ask(user, '검토 대기 중인 건이 몇 건이야?');
    await screen.findByTestId('chat-answer');
    expect(stored()?.map((t) => t.question)).toEqual(['검토 대기 중인 건이 몇 건이야?']);
    first.unmount();
    renderChat();
    await openChat(user);
    expect(screen.getByTestId('chat-question')).toHaveTextContent('검토 대기 중인 건이 몇 건이야?');
    expect(screen.getByText(/검토 대기는 2건이에요/)).toBeInTheDocument();
    expect(calls).toHaveLength(1);
  });

  it('복원한 답은 navigate가 있어도 다시 이동시키지 않는다', async () => {
    const user = userEvent.setup();
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([{ question: '열어줘', answer: out('navigate') }]));
    renderChat('/documents');
    await openChat(user);
    expect(screen.getByText(/검토 건 rv-0003을 찾았어요/)).toBeInTheDocument();
    expect(path()).toBe('/documents');
  });

  it('저장소 쓰기가 예외를 던져도 대화는 동작한다', async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('quota', 'QuotaExceededError'); });
    stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    await ask(user, '질문');
    expect(await screen.findByText(/검토 대기는 2건이에요/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('저장소 읽기가 예외를 던지면 빈 기록으로 시작한다', async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('denied', 'SecurityError'); });
    renderChat();
    await openChat(user);
    expect(welcome()).toBeInTheDocument();
    expect(answers()).toEqual([]);
  });

  it.each([
    ['JSON이 깨진 값', 'not json{'],
    ['배열이 아닌 값', '{"a":1}'],
    ['모양이 틀린 턴', JSON.stringify([{ question: 3 }, { question: 'q', answer: { answer: 'a' } }])]
  ])('%s: 빈 기록으로 시작한다', async (_name, raw) => {
    const user = userEvent.setup();
    sessionStorage.setItem(CHAT_STORAGE_KEY, raw);
    renderChat();
    await openChat(user);
    expect(welcome()).toBeInTheDocument();
    expect(answers()).toEqual([]);
  });

  it('온톨로지 제안 스킬을 쓴 답은 문장·링크 문구를 저장하지 않는다(화면에는 그대로 보인다)', async () => {
    const user = userEvent.setup();
    const base = out('found');
    const secret = 'SECRET-PROPOSAL-LABEL';
    const proposal: ChatAskOut = {
      ...base, skill_ids: ['ontology_proposals'], answer: `제안 ${secret}`,
      facts: [{ label: secret, value: { value: secret, source_ids: [base.sources[0].source_id] } }],
      tables: [{ title: secret, columns: ['표기'], rows: [{ 표기: { value: secret, source_ids: [base.sources[0].source_id] } }], truncated: false }],
      links: [{ label: secret, target: { screen: 'ontology_proposals', id: null, query: null } }]
    };
    stubChat(ok(proposal));
    const first = renderChat();
    await openChat(user);
    await ask(user, '제안 보여줘');
    expect(await screen.findByText(`제안 ${secret}`)).toBeInTheDocument();
    const raw = sessionStorage.getItem(CHAT_STORAGE_KEY) ?? '';
    expect(raw).not.toContain(secret);
    const turn = stored()?.[0];
    expect(turn?.question).toBe('제안 보여줘');
    expect(turn?.answer.links).toEqual([]);
    expect(turn?.answer.answer).toBe(PROPOSAL_NOT_STORED);
    expect(turn?.answer.skill_ids).toEqual(['ontology_proposals']);
    first.unmount();
    renderChat();
    await openChat(user);
    expect(screen.getByText(PROPOSAL_NOT_STORED)).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(secret))).toBeNull();
  });

  it('다른 스킬 답도 표·사실은 저장하지 않고, 화면에 그릴 것만 저장한다', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    await ask(user, '질문');
    await screen.findByTestId('chat-answer');
    const answer = stored()?.[0]?.answer ?? {};
    expect(Object.keys(answer)).not.toContain('tables');
    expect(Object.keys(answer)).not.toContain('facts');
    expect(Object.keys(answer)).not.toContain('navigate');
    expect(answer.links).toHaveLength(1);
    expect(Object.keys(answer)).not.toContain('sources');
    expect(Object.keys(answer)).not.toContain('answer_source_ids');
    expect(answer.warnings).toHaveLength(0); // 개발 환경 경고는 서버가 더 이상 만들지 않는다
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).not.toContain('검토 대기 목록');
  });

  it('"새 대화"는 화면과 저장 기록을 지운다(창은 그대로)', async () => {
    const user = userEvent.setup();
    stubChat(ok(out('found')));
    renderChat();
    await openChat(user);
    const reset = screen.getByRole('button', { name: '새 대화' });
    expect(reset).toBeDisabled();
    await ask(user, '질문');
    await screen.findByTestId('chat-answer');
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).not.toBeNull();
    await user.click(reset);
    expect(answers()).toEqual([]);
    expect(welcome()).toBeVisible(); // 새 대화 뒤에도 환영 메시지가 다시 보인다
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).toBeNull();
    expect(dialog()).toBeVisible();
  });

  it('"새 대화"는 진행 중인 요청의 늦은 답을 버린다', async () => {
    const user = userEvent.setup();
    let release: (r: Response) => void = () => {};
    vi.stubGlobal('fetch', () => new Promise<Response>((res) => { release = res; }));
    renderChat();
    await openChat(user);
    await ask(user, '느린 질문');
    await user.click(screen.getByRole('button', { name: '새 대화' }));
    release(new Response(JSON.stringify(out('found')), { status: 200 }));
    await new Promise((r) => setTimeout(r, 0));
    expect(answers()).toEqual([]);
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).toBeNull();
    // 새 대화 뒤에는 바로 다시 물을 수 있다
    expect(screen.getByRole('textbox', { name: '질문' })).toBeEnabled();
  });
});

describe('서버로 보내는 history', () => {
  it('최근 3턴의 질문·skill_ids·references만 보내고 앞 답 문장은 보내지 않는다', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(out('found')), ok(out('ambiguous')), ok(out('empty')), ok(out('found')), ok(out('navigate')));
    renderChat('/documents');
    await openChat(user);
    const questions = ['질문1', '질문2', '질문3', '질문4', '질문5'];
    for (const [i, q] of questions.entries()) {
      await ask(user, q);
      await vi.waitFor(() => expect(answers()).toHaveLength(i + 1));
    }
    const bodies = chatBodies(calls);
    expect(bodies).toHaveLength(5);
    expect(bodies[0]).toEqual({ question: '질문1' });
    expect(bodies[1]?.history?.map((h) => h.question)).toEqual(['질문1']);
    const fifth = bodies[4] as ChatAskIn;
    expect(fifth.history?.map((h) => h.question)).toEqual(['질문2', '질문3', '질문4']);
    for (const h of fifth.history ?? []) expect(Object.keys(h).sort()).toEqual(['question', 'references', 'skill_ids']);
    expect(fifth.history?.[0]).toEqual({
      question: '질문2', skill_ids: ['parts_list'],
      references: [{ kind: 'part', value: 'P-00000000001' }, { kind: 'part', value: 'P-00000000002' }]
    });
    const wire = JSON.stringify(fifth);
    for (const a of [out('found'), out('ambiguous'), out('empty')]) expect(wire).not.toContain(a.answer);
    expect(wire).not.toContain('검토 대기 목록');
    for (const b of bodies) assertMatches('ChatAskIn', b);
  });
});
