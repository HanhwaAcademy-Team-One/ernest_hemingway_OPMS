// 머리의 로그인 사용자 표시와 로그아웃(KAN-124). 관문(AuthGate) 밖에서는 아무것도 그리지 않는다.
import { useState } from 'react';
import type { MeView } from '../../contract.gen';
import { Icon } from '../ui';
import { useAuth } from './AuthContext';

export const roleLabel = (role: MeView['role']): string => (role === 'admin' ? '관리자' : '검토 담당');

export default function UserMenu() {
  const auth = useAuth();
  const [busy, setBusy] = useState(false);
  if (!auth) return null;
  const { user, logout } = auth;
  return (
    <div className="flex items-center gap-space-xs min-w-0">
      <span className="hidden sm:flex items-center gap-1 font-label-md text-label-md text-on-surface min-w-0" title={`${user.username} · ${roleLabel(user.role)}`}>
        <Icon name="account_circle" size={18} className="text-on-surface-variant" />
        <span className="truncate max-w-[10rem]">{user.username}</span>
        <span className="text-outline">· {roleLabel(user.role)}</span>
      </span>
      <button type="button" disabled={busy} aria-label="로그아웃" title="로그아웃"
        onClick={() => {
          setBusy(true);
          void logout();
        }}
        className="w-8 h-8 rounded-xl flex items-center justify-center text-on-surface-variant hover:bg-surface-container disabled:opacity-40">
        <Icon name="logout" size={18} />
      </button>
    </div>
  );
}

/** 왼쪽 아래 사용자 카드(KAN-124). 로그인했으면 로그인 이름과 역할, 관문 밖(로그인 없이 그린 화면·시험)은 예전 고정 글자다 */
export function SidebarUser() {
  const auth = useAuth();
  // 관문 밖의 예전 글자는 화면 문구다(요청에 싣는 검토자 이름이 아니다. reviewerName.test의 상수 검사를 지킨다)
  const title = auth ? `${auth.user.username} · ${roleLabel(auth.user.role)}` : '검토자 · PLM 사양검증팀';
  return (
    <div className="flex items-center gap-space-sm min-w-0" title={title}>
      <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center shrink-0"><Icon name="person" className="text-on-primary" /></div>
      <div className="sb-label flex flex-col min-w-0">
        <span className="font-body-md-bold text-body-md-bold text-on-surface truncate">{auth ? auth.user.username : <>검토자</>}</span>
        <span className="font-label-sm text-label-sm text-on-surface-variant truncate">{auth ? roleLabel(auth.user.role) : <>PLM 사양검증팀</>}</span>
      </div>
    </div>
  );
}
