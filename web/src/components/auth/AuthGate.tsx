// 로그인 관문(KAN-124). 앱 전체를 감싼다(main.tsx). 처음에 A-me로 로그인 여부를 묻고, 로그인하지 않았으면 앱 대신 로그인 화면을 그린다.
// 주소는 바꾸지 않으므로 로그인하면 보던 화면이 그대로 열린다. API가 401을 받으면(세션 만료·로그아웃·계정 꺼짐) 로그인 화면으로 돌아간다.
// 로그아웃·만료 때 이 브라우저에 남은 챗봇 대화(sessionStorage)와 예전 검토자 이름(localStorage)을 지운다(여럿이 쓰는 발표 PC).
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { fetchMe, logout as apiLogout } from '../../api/auth';
import { ApiError } from '../../api/client';
import type { MeView } from '../../contract.gen';
import { onUnauthenticated } from '../../lib/authEvents';
import { clearTurns } from '../../lib/chatHistory';
import { saveReviewerName } from '../../lib/reviewerName';
import { AuthContext, type AuthValue } from './AuthContext';
import LoginPage from './LoginPage';

type State = { kind: 'loading' } | { kind: 'anonymous'; notice: string | null } | { kind: 'user'; user: MeView };

export const EXPIRED_NOTICE = '로그인이 끝났습니다. 다시 로그인해 주세요';
export const OFFLINE_NOTICE = '서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요';

function forgetBrowserState(): void {
  clearTurns();
  saveReviewerName('');
}

export default function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>({ kind: 'loading' });

  useEffect(() => {
    let alive = true;
    fetchMe()
      .then((user) => alive && setState({ kind: 'user', user }))
      .catch((e: unknown) => {
        if (!alive) return;
        const offline = !(e instanceof ApiError) || e.status !== 401;
        setState({ kind: 'anonymous', notice: offline ? OFFLINE_NOTICE : null });
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(
    () =>
      onUnauthenticated(() => {
        forgetBrowserState();
        setState((s) => (s.kind === 'user' ? { kind: 'anonymous', notice: EXPIRED_NOTICE } : s));
      }),
    []
  );

  const logout = useCallback(async () => {
    try {
      await apiLogout();
    } catch {
      /* 서버에 닿지 못해도 이 화면은 로그아웃한다(세션은 만료로 끝난다) */
    }
    forgetBrowserState();
    setState({ kind: 'anonymous', notice: null });
  }, []);

  const value = useMemo<AuthValue | null>(() => (state.kind === 'user' ? { user: state.user, logout } : null), [state, logout]);

  if (state.kind === 'loading') {
    return (
      <div role="status" className="min-h-screen flex items-center justify-center font-body-md text-body-md text-on-surface-variant">
        로그인 상태를 확인하는 중…
      </div>
    );
  }
  if (state.kind === 'anonymous') {
    return <LoginPage notice={state.notice} onLogin={(user) => setState({ kind: 'user', user })} />;
  }
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
