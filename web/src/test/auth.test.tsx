// 로그인 관문·로그인 화면·사용자 메뉴·검토자 이름 고정(KAN-124). 서버 응답은 계약 스키마(MeView·ApiError)로 검사한다.
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it } from 'vitest';
import { AUTH_BASE } from '../api/auth';
import { listSuppliers } from '../api/client';
import AuthGate, { EXPIRED_NOTICE } from '../components/auth/AuthGate';
import UserMenu, { SidebarUser } from '../components/auth/UserMenu';
import ReviewerNameField from '../components/ReviewerNameField';
import type { MeView } from '../contract.gen';
import { CHAT_STORAGE_KEY } from '../lib/chatHistory';
import { REVIEWER_STORAGE_KEY, useReviewerName } from '../lib/reviewerName';
import { stubApi, type Reply } from './fetchStub';

const KIM: MeView = { username: '김검토', role: 'reviewer' };
const me = (user: MeView): Reply => ({ body: user, def: 'MeView' });
const unauthenticated: Reply = {
  status: 401, body: { error: { code: 'UNAUTHENTICATED', message: '로그인이 필요합니다', details: null } }, def: 'ApiError'
};
const loginFailed: Reply = {
  status: 401, body: { error: { code: 'LOGIN_FAILED', message: '아이디 또는 비밀번호가 맞지 않습니다', details: null } }, def: 'ApiError'
};

function NameProbe() {
  const reviewer = useReviewerName();
  return <ReviewerNameField reviewer={reviewer} />;
}

function Shell() {
  return (
    <div>
      <p>앱 화면</p>
      <UserMenu />
      <NameProbe />
    </div>
  );
}

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

describe('로그인 관문(KAN-124)', () => {
  it('/api/auth는 /api/v1 옆에 있다', () => {
    expect(AUTH_BASE).toBe('/api/auth');
  });

  it('로그인하지 않았으면 앱 대신 로그인 화면을 그리고, 로그인하면 앱을 연다', async () => {
    const user = userEvent.setup();
    const calls = stubApi([
      ['GET', /^\/api\/auth\/me$/, [unauthenticated]],
      ['POST', /^\/api\/auth\/login$/, [loginFailed, me(KIM)]]
    ]);
    render(<AuthGate><Shell /></AuthGate>);
    expect(await screen.findByRole('heading', { name: 'OPMS 로그인' })).toBeInTheDocument();
    expect(screen.queryByText('앱 화면')).toBeNull();
    await user.type(screen.getByLabelText('아이디'), '김검토');
    await user.type(screen.getByLabelText('비밀번호'), 'wrong-password');
    await user.click(screen.getByRole('button', { name: '로그인' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('아이디 또는 비밀번호가 맞지 않습니다');
    expect(screen.getByLabelText('비밀번호')).toHaveValue(''); // 실패하면 비밀번호 칸을 비운다
    await user.type(screen.getByLabelText('비밀번호'), 'correct-password');
    await user.click(screen.getByRole('button', { name: '로그인' }));
    expect(await screen.findByText('앱 화면')).toBeInTheDocument();
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts.at(-1)?.body).toEqual({ username: '김검토', password: 'correct-password' });
  });

  it('로그인했으면 검토자 이름은 로그인 이름으로 고정되고 입력 칸이 없다', async () => {
    localStorage.setItem(REVIEWER_STORAGE_KEY, '예전에 입력한 이름');
    stubApi([['GET', /^\/api\/auth\/me$/, [me(KIM)]]]);
    render(<AuthGate><Shell /></AuthGate>);
    expect(await screen.findByText('앱 화면')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.getByTitle('로그인한 계정 이름으로 기록됩니다')).toHaveTextContent('김검토');
    expect(screen.getByTitle('김검토 · 검토 담당')).toBeInTheDocument();
  });

  it('왼쪽 아래 사용자 카드는 로그인 이름과 역할이고, 관문 밖에서는 예전 글자다', async () => {
    const admin: MeView = { username: '박관리', role: 'admin' };
    stubApi([['GET', /^\/api\/auth\/me$/, [me(admin)]]]);
    const { unmount } = render(<AuthGate><SidebarUser /></AuthGate>);
    expect(await screen.findByTitle('박관리 · 관리자')).toHaveTextContent('박관리관리자');
    unmount();
    render(<SidebarUser />);
    expect(screen.getByTitle('검토자 · PLM 사양검증팀')).toBeInTheDocument();
  });

  it('API가 401을 받으면 로그인 화면으로 돌아가고 이 브라우저의 대화·이름을 지운다', async () => {
    stubApi([
      ['GET', /^\/api\/auth\/me$/, [me(KIM)]],
      ['GET', /^\/suppliers$/, [unauthenticated]]
    ]);
    render(<AuthGate><Shell /></AuthGate>);
    expect(await screen.findByText('앱 화면')).toBeInTheDocument();
    sessionStorage.setItem(CHAT_STORAGE_KEY, '[]');
    localStorage.setItem(REVIEWER_STORAGE_KEY, '남은 이름');
    await act(async () => {
      await listSuppliers().catch(() => null);
    });
    expect(await screen.findByRole('alert')).toHaveTextContent(EXPIRED_NOTICE);
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).toBeNull();
    expect(localStorage.getItem(REVIEWER_STORAGE_KEY)).toBeNull();
  });

  it('로그아웃은 서버 세션을 지우고 로그인 화면으로 간다', async () => {
    const user = userEvent.setup();
    const calls = stubApi([
      ['GET', /^\/api\/auth\/me$/, [me(KIM)]],
      ['POST', /^\/api\/auth\/logout$/, [{ status: 204, body: null }]]
    ]);
    render(<AuthGate><Shell /></AuthGate>);
    await user.click(await screen.findByRole('button', { name: '로그아웃' }));
    expect(await screen.findByRole('heading', { name: 'OPMS 로그인' })).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/api/auth/logout')).toBe(true));
  });

  it('서버에 닿지 못하면 로그인 화면에 연결 실패를 보인다', async () => {
    stubApi([['GET', /^\/api\/auth\/me$/, [{ status: 503, body: { error: { code: 'X', message: '점검 중', details: null } }, def: 'ApiError' }]]]);
    render(<AuthGate><Shell /></AuthGate>);
    expect(await screen.findByRole('alert')).toHaveTextContent('서버에 연결하지 못했습니다');
  });
});
