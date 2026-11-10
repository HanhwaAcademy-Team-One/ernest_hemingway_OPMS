// 챗봇 화면 컨텍스트(KAN-130): 경로 → 컨텍스트 변환, 계약과의 일치, 질문 시점 경로로 보내기, 저장하지 않기, 안내 줄.
// 서버는 fetch 대역이다. 판단(승인 가능 여부 등)은 서버 값만 쓰므로 이 시험은 보내는 본문과 안내 문구만 본다.
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useNavigate } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ChatDock from '../components/chat/ChatDock';
import {
  CHAT_CONTEXT_FORMATS, CHAT_CONTEXT_ID_MAX, CHAT_CONTEXT_LABELS, chatContextFromLocation, withChatContext
} from '../components/chat/chatContext';
import { CHAT_CONTEXT_HINT } from '../components/chat/ChatWindow';
import type { ChatAskIn, ChatAskOut } from '../contract.gen';
import { CHAT_STORAGE_KEY } from '../lib/chatHistory';
import { example, stubApi, type Call, type Reply } from './fetchStub';
import { assertMatches } from './schema';
import schema from '../../../contracts/registry_api.schema.json';

const ULID = '01JBX3K7Q2M4V8N6R1T5Y9W0ZC';
const ULID2 = '01JC1A4K5N7Q9S1V3X5Z7B9D1F';
const UNSEEN = '01JQ7ZK3Q4M5N6P7R8S9T0V1W2';

describe('경로 → 화면 컨텍스트', () => {
  it.each([
    ['/review/' + ULID, '', { screen: 'review', id: ULID }],
    ['/review/rv-0003', '', { screen: 'review', id: 'rv-0003' }],
    ['/documents/' + ULID + '/split', '', { screen: 'document_split', id: ULID }],
    ['/documents/doc-0009/split', '', { screen: 'document_split', id: 'doc-0009' }],
    ['/documents/' + ULID + '/failure', '', { screen: 'document', id: ULID }],
    ['/parts/P-00000000001', '', { screen: 'part', id: 'P-00000000001' }],
    ['/parts/B-10234', '', { screen: 'part', id: 'B-10234' }],
    ['/ontology/versions/0.4.0', '', { screen: 'ontology_version', id: '0.4.0' }],
    ['/ontology/proposals/' + ULID, '', { screen: 'ontology_proposal', id: ULID }]
  ])('%s → 대상이 있는 상세 화면', (pathname, search, expected) => {
    expect(chatContextFromLocation(pathname, search)).toEqual(expected);
  });

  it('실패 화면은 쿼리의 검토 건이 올바르면 그 검토 건이다(여러 후보 문서에서 어느 건인지)', () => {
    expect(chatContextFromLocation(`/documents/${ULID}/failure`, `?review=${ULID2}`)).toEqual({ screen: 'review', id: ULID2 });
    expect(chatContextFromLocation(`/documents/${ULID}/failure`, '?review=bad id')).toEqual({ screen: 'document', id: ULID });
  });

  it.each([
    '/', '/documents', '/review', '/parts', '/upload', '/ontology/versions', '/ontology/proposals', '/products',
    '/ontology/versions/0.3.0/diff/0.4.0', '/documents/' + ULID, '/nowhere'
  ])('%s → 목록·알 수 없는 화면은 컨텍스트가 없다', (pathname) => {
    expect(chatContextFromLocation(pathname)).toBeNull();
  });

  it.each([
    '/review/OTHER', '/review/' + ULID.toLowerCase(), '/review/doc-0003', '/documents/rv-0003/split',
    '/ontology/versions/v1', '/ontology/versions/1.2', '/ontology/proposals/rv-0003',
    '/parts/' + 'A'.repeat(CHAT_CONTEXT_ID_MAX + 1), '/parts/B%2F1', '/parts/%ED%95%9C%EA%B8%80', '/parts/a%20b'
  ])('%s → 계약 형식에 맞지 않는 id는 보내지 않는다(서버 422를 부르지 않게)', (pathname) => {
    expect(chatContextFromLocation(pathname)).toBeNull();
  });

  it('withChatContext는 컨텍스트가 없으면 본문 모양을 그대로 둔다', () => {
    const body: ChatAskIn = { question: '질문' };
    expect(withChatContext(body, null)).toBe(body);
    expect(withChatContext(body, { screen: 'part', id: 'P-1' })).toEqual({ question: '질문', context: { screen: 'part', id: 'P-1' } });
  });
});

describe('계약과 같다', () => {
  const def = schema.$defs.ChatContextIn;

  it('화면 종류와 id 상한·문자 종류가 계약 스키마와 같다', () => {
    expect(Object.keys(CHAT_CONTEXT_LABELS).sort()).toEqual([...def.properties.screen.enum].sort());
    expect(Object.keys(CHAT_CONTEXT_FORMATS).sort()).toEqual([...def.properties.screen.enum].sort());
    expect(def.properties.id.maxLength).toBe(CHAT_CONTEXT_ID_MAX);
    expect(new RegExp(def.properties.id.pattern).test('P-00000000001')).toBe(true);
  });

  it('웹이 만드는 컨텍스트는 모두 계약 스키마(ChatAskIn)를 통과한다', () => {
    const paths = [`/review/${ULID}`, '/review/rv-0003', `/documents/${ULID}/split`, '/parts/B-10234', '/ontology/versions/0.4.0', `/ontology/proposals/${ULID}`];
    for (const p of paths) {
      const context = chatContextFromLocation(p);
      expect(context, p).not.toBeNull();
      assertMatches('ChatAskIn', { question: '이 건 왜 반려야?', context });
    }
  });

  it('계약 예시(ChatAskIn.with_context)의 컨텍스트를 웹이 같은 경로에서 만든다', () => {
    const ask = example<ChatAskIn>('ChatAskIn.with_context');
    assertMatches('ChatAskIn', ask);
    expect(ask.context).toBeTruthy();
    expect(chatContextFromLocation(`/review/${ask.context?.id}`)).toEqual(ask.context);
  });
});

// ---------------------------------------------------------------- 화면(ChatDock)

const FOUND = (): ChatAskOut => example<ChatAskOut>('ChatAskOut.found');
const ok = (a: ChatAskOut): Reply => ({ body: a, def: 'ChatAskOut' });

function GoTo({ to }: { to: string }) {
  const navigate = useNavigate();
  return <button type="button" onClick={() => navigate(to)}>이동 {to}</button>;
}

/** 챗봇과 경로를 바꾸는 단추를 그린다(화면 이동은 단추로 흉내) */
function renderChat(start: string, ...moves: string[]) {
  return render(
    <MemoryRouter initialEntries={[start]}>
      {moves.map((m) => <GoTo key={m} to={m} />)}
      <ChatDock />
    </MemoryRouter>
  );
}

function stubChat(...replies: Reply[]): Call[] {
  return stubApi([['POST', /^\/chat\/ask$/, replies]]);
}
const bodies = (calls: Call[]) => calls.filter((c) => c.path === '/chat/ask').map((c) => c.body as ChatAskIn);
const input = () => screen.getByRole('textbox', { name: '질문' });

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe('질문에 화면 컨텍스트를 싣는다', () => {
  it('검토 화면에서 열고 물으면 본문에 그 화면의 대상이 실린다', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(FOUND()));
    renderChat(`/review/${ULID}`);
    await user.click(screen.getByRole('button', { name: '다랑이 열기' }));
    await user.type(input(), '지금 보는 건이 왜 반려야?{Enter}');
    await screen.findByTestId('chat-answer');
    expect(bodies(calls)).toEqual([{ question: '지금 보는 건이 왜 반려야?', context: { screen: 'review', id: ULID } }]);
  });

  it('입력창 위에 지금 보는 화면 안내가 보인다(화면 종류 이름만, 판단 없음)', async () => {
    const user = userEvent.setup();
    stubChat();
    renderChat(`/review/${ULID}`);
    await user.click(screen.getByRole('button', { name: '다랑이 열기' }));
    expect(screen.getByTestId('chat-context')).toHaveTextContent(`지금 보는 화면: ${CHAT_CONTEXT_LABELS.review} · ${CHAT_CONTEXT_HINT}`);
  });

  it('목록 화면이나 형식이 맞지 않는 경로에서는 컨텍스트도 안내도 없다(본문은 옛 모양 그대로)', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(FOUND()));
    renderChat('/review/OTHER');
    await user.click(screen.getByRole('button', { name: '다랑이 열기' }));
    expect(screen.queryByTestId('chat-context')).toBeNull();
    await user.type(input(), '검토 대기 알려줘{Enter}');
    await screen.findByTestId('chat-answer');
    expect(bodies(calls)).toEqual([{ question: '검토 대기 알려줘' }]);
  });

  it('화면이 바뀌면 다음 질문은 질문하는 시점의 경로를 쓴다(창과 대화는 유지)', async () => {
    const user = userEvent.setup();
    const calls = stubChat(ok(FOUND()), ok(FOUND()), ok(FOUND()));
    renderChat(`/review/${ULID}`, '/documents', '/parts/P-00000000001');
    await user.click(screen.getByRole('button', { name: '다랑이 열기' }));
    await user.type(input(), '질문1{Enter}');
    await screen.findAllByTestId('chat-answer');
    await user.click(screen.getByRole('button', { name: '이동 /documents' }));
    expect(screen.queryByTestId('chat-context')).toBeNull();
    await user.type(input(), '질문2{Enter}');
    await vi.waitFor(() => expect(bodies(calls)).toHaveLength(2));
    await user.click(screen.getByRole('button', { name: '이동 /parts/P-00000000001' }));
    expect(screen.getByTestId('chat-context')).toHaveTextContent(CHAT_CONTEXT_LABELS.part);
    await user.type(input(), '질문3{Enter}');
    await vi.waitFor(() => expect(bodies(calls)).toHaveLength(3));
    expect(bodies(calls).map((b) => b.context ?? null)).toEqual([
      { screen: 'review', id: ULID }, null, { screen: 'part', id: 'P-00000000001' }
    ]);
    expect(bodies(calls)[2]?.history?.map((h) => h.question)).toEqual(['질문1', '질문2']); // 이어 묻기 기록은 그대로다
  });

  it('컨텍스트는 sessionStorage에 저장하지 않는다', async () => {
    const user = userEvent.setup();
    stubChat(ok(FOUND()));
    renderChat(`/review/${UNSEEN}`); // 서버 예시 답의 참조값과 겹치지 않는 id
    await user.click(screen.getByRole('button', { name: '다랑이 열기' }));
    await user.type(input(), '이 건 왜 반려야?{Enter}');
    await screen.findByTestId('chat-answer');
    const stored = sessionStorage.getItem(CHAT_STORAGE_KEY) ?? '';
    expect(stored).toContain('이 건 왜 반려야?');
    expect(stored).not.toContain(UNSEEN);
    expect(stored).not.toContain('"context"');
  });
});
