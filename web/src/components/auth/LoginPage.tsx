// 로그인 화면(KAN-124). 공개 가입·비밀번호 찾기는 없다(관리자가 `registry auth`로 계정을 만든다).
// 실패 문장은 서버 값을 그대로 보인다(이름과 비밀번호 중 무엇이 틀렸는지 서버도 알리지 않는다). 비밀번호는 화면 상태에만 있다.
import { useId, useState, type FormEvent } from 'react';
import { login } from '../../api/auth';
import { ApiError } from '../../api/client';
import logoUrl from '../../assets/opms-mark.svg';
import type { MeView } from '../../contract.gen';
import { Icon } from '../ui';

interface Props {
  /** 만료·연결 실패 같은 안내(없으면 null) */
  notice: string | null;
  onLogin: (user: MeView) => void;
}

const inputClass =
  'h-10 px-3 rounded-xl bg-surface-container-lowest border border-slate-line font-body-md text-body-md text-on-surface ' +
  'placeholder:text-outline focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40';

export default function LoginPage({ notice, onLogin }: Props) {
  const id = useId();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !username.trim() || !password) return;
    setBusy(true);
    setError(null);
    try {
      const user = await login({ username: username.trim(), password });
      setPassword('');
      onLogin(user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '로그인하지 못했습니다');
      setPassword('');
    } finally {
      setBusy(false);
    }
  };

  const message = error ?? notice;
  return (
    <main className="min-h-screen flex items-center justify-center px-space-md">
      <form onSubmit={submit} aria-labelledby={`${id}-title`}
        className="w-full max-w-sm flex flex-col gap-space-md p-space-lg rounded-xl bg-glass border border-glass-edge shadow-glass backdrop-blur-xl">
        <div className="flex items-center gap-space-sm">
          <img src={logoUrl} alt="" width={32} height={32} />
          <h1 id={`${id}-title`} className="font-headline-sm text-headline-sm text-on-surface">OPMS 로그인</h1>
        </div>
        {message && (
          <p role="alert" className="flex items-start gap-space-xs px-space-sm py-space-xs rounded-lg bg-status-err-soft text-status-err font-body-sm text-body-sm">
            <Icon name="error" size={16} className="mt-0.5 shrink-0" />
            {message}
          </p>
        )}
        <label className="flex flex-col gap-space-xs font-label-md text-label-md text-on-surface">
          아이디
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required disabled={busy}
            autoFocus className={inputClass} />
        </label>
        <label className="flex flex-col gap-space-xs font-label-md text-label-md text-on-surface">
          비밀번호
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password"
            required disabled={busy} className={inputClass} />
        </label>
        <button type="submit" disabled={busy || !username.trim() || !password}
          className="h-10 rounded-xl bg-primary text-on-primary font-body-md-bold text-body-md-bold hover:bg-primary-container transition-colors disabled:opacity-40">
          {busy ? '확인하는 중…' : '로그인'}
        </button>
        <p className="font-label-sm text-label-sm text-outline">계정은 관리자가 발급합니다.</p>
      </form>
    </main>
  );
}
