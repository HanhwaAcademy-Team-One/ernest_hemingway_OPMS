// 머리의 로그인 사용자 표시와 로그아웃(KAN-124). 관문(AuthGate) 밖에서는 아무것도 그리지 않는다.
import { useState } from 'react';
import type { MeView } from '../../contract.gen';
import { Icon } from '../ui';
import { useAuth } from './AuthContext';

const roleLabel = (role: MeView['role']): string => (role === 'admin' ? '관리자' : '검토 담당');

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
