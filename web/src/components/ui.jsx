import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';

export const STAGE_LABELS = { upload: '업로드', parse: '파싱', extract: '속성 추출', map: '온톨로지 매핑', validate: '검증' };
export const STAGE_ORDER = ['upload', 'parse', 'extract', 'map', 'validate'];

// 사이드바·필터에서 쓰는 분류 코드 ↔ API의 category 값
export const CATEGORIES = [
  { code: 'ALL', label: '전체 카탈로그', short: '전체' },
  { code: 'PUMP', label: '펌프 (Pump)', short: '펌프', api: '펌프' },
  { code: 'VALVE', label: '밸브 (Valve)', short: '밸브', api: '밸브' },
  { code: 'MOTOR', label: '전동기 (Motor)', short: '전동기', api: '전동기' },
  { code: 'REDUCER', label: '감속기 (Reducer)', short: '감속기', api: '감속기' }
];

export function Icon({ name, className = '', size = 18 }) {
  return <span className={`material-symbols-outlined shrink-0 ${className}`} style={{ fontSize: size }} aria-hidden="true">{name}</span>;
}

const STATUS = {
  uploaded: ['업로드됨', 'bg-status-proc-soft text-status-proc', 'bg-status-proc'],
  processing: ['처리 중', 'bg-status-proc-soft text-status-proc', 'bg-status-proc'],
  review: ['검토 대기', 'bg-status-review-soft text-status-review', 'bg-status-review'],
  failed: ['실패', 'bg-status-err-soft text-status-err', 'bg-status-err'],
  rejected: ['반려', 'bg-status-err-soft text-status-err', 'bg-status-err'],
  registered: ['등록 완료', 'bg-status-ok-soft text-status-ok', 'bg-status-ok']
};

export function StatusChip({ status }) {
  const [label, cls, dot] = STATUS[status] || [status, 'bg-surface-container text-on-surface-variant', 'bg-outline'];
  return (
    <span className={`inline-flex items-center gap-1 px-space-xs py-0.5 rounded font-label-sm text-label-sm font-semibold whitespace-nowrap ${cls}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${dot}`} />
      {label}
    </span>
  );
}

const BAR = { done: 'bg-status-ok', running: 'bg-primary animate-pulse', failed: 'bg-status-err', waiting: 'bg-surface-container' };

export function StageBar({ stages, status }) {
  const done = stages.filter((s) => s.state === 'done').length;
  const last = status === 'review' ? 'bg-status-review' : null;
  return (
    <div className="grid grid-cols-5 gap-1 w-full h-2" aria-label={`처리 단계 ${done}/5`}>
      {stages.map((s, i) => (
        <div key={s.name} className={`rounded-sm ${i === 4 && last && s.state === 'done' ? last : BAR[s.state]}`}
          title={`${STAGE_LABELS[s.name]}: ${{ done: '완료', running: '진행 중', failed: '실패', waiting: '대기' }[s.state]}`} />
      ))}
    </div>
  );
}

export function PageHeader({ tag, title, sub, eyebrow, children }) {
  return (
    <div className="flex flex-col md:flex-row md:items-center justify-between gap-space-md bg-surface-container-lowest p-space-lg rounded-xl shadow-sm">
      <div className="flex flex-col gap-space-xs min-w-0">
        <div className="flex items-center gap-space-sm flex-wrap">
          <span className="px-space-xs py-0.5 rounded bg-primary text-on-primary font-label-sm text-label-sm">{tag}</span>
          {eyebrow && <span className="font-label-md text-label-md text-on-surface-variant tracking-wider uppercase">{eyebrow}</span>}
        </div>
        <h1 className="font-headline-lg text-headline-lg text-on-surface tracking-tight">{title}</h1>
        {sub && <p className="font-body-md text-body-md text-on-surface-variant max-w-2xl">{sub}</p>}
      </div>
      {children && <div className="flex items-center gap-space-sm flex-wrap self-start md:self-center">{children}</div>}
    </div>
  );
}

const BTN = {
  primary: 'bg-primary text-on-primary hover:bg-primary-container font-body-md-bold text-body-md-bold shadow-sm',
  secondary: 'bg-surface-container-lowest text-on-surface-variant hover:text-on-surface hover:bg-surface-container font-body-md text-body-md shadow-sm',
  soft: 'bg-surface-container text-on-surface hover:bg-surface-container-high font-body-sm text-body-sm shadow-sm',
  danger: 'bg-status-err-soft text-status-err hover:bg-status-err hover:text-on-error font-body-md-bold text-body-md-bold shadow-sm'
};
export const btnClass = (variant = 'secondary', extra = '') =>
  `inline-flex items-center justify-center gap-space-xs h-8 px-space-md rounded transition-colors disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:bg-primary ${BTN[variant]} ${extra}`;

export function Button({ variant, icon, children, className = '', ...rest }) {
  return (
    <button type="button" className={btnClass(variant, className)} {...rest}>
      {icon && <Icon name={icon} size={16} />}
      {children}
    </button>
  );
}

export function Modal({ icon, iconClass = 'text-primary', title, children, footer, onClose }) {
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.querySelector('select, textarea, input, button')?.focus();
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[60] bg-slate-ink/40 backdrop-blur-sm flex items-center justify-center p-space-md"
      onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-md rounded-xl bg-surface-container-lowest shadow-xl flex flex-col overflow-hidden">
        <div className="p-space-lg flex flex-col gap-space-md">
          <div className={`flex items-center gap-space-sm ${iconClass}`}>
            <Icon name={icon} size={28} />
            <h2 className="font-headline-sm text-headline-sm text-on-surface">{title}</h2>
          </div>
          {children}
        </div>
        <div className="flex items-center justify-end gap-space-sm p-space-md bg-surface">{footer}</div>
      </div>
    </div>
  );
}

export function ErrorBanner({ error }) {
  if (!error) return null;
  return (
    <div role="alert" className="p-space-md rounded-lg bg-status-err-soft flex items-start gap-space-sm">
      <Icon name="error" className="text-status-err" size={20} />
      <div className="flex flex-col">
        <span className="font-body-md-bold text-body-md-bold text-status-err">{error.message}</span>
        {error.code && <span className="font-label-sm text-label-sm text-on-surface-variant">{error.status} {error.code}</span>}
      </div>
    </div>
  );
}

const ToastContext = createContext(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }) {
  const [msg, setMsg] = useState(null);
  const timer = useRef();
  const show = useCallback((m) => {
    setMsg(m);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setMsg(null), 2800);
  }, []);
  return (
    <ToastContext.Provider value={show}>
      {children}
      {msg && (
        <div role="status" className="fixed bottom-20 right-4 md:right-8 z-[70] bg-inverse-surface text-inverse-on-surface px-space-md py-space-sm rounded-lg shadow-xl flex items-center gap-space-sm">
          <Icon name="check_circle" className="text-status-ok" size={20} />
          <span className="font-body-md text-body-md">{msg}</span>
        </div>
      )}
    </ToastContext.Provider>
  );
}

// 주기 조회. 화면이 보이는 동안만 돈다.
export function usePolling(fn, ms, enabled = true) {
  const saved = useRef(fn);
  saved.current = fn;
  useEffect(() => {
    if (!enabled) return;
    const id = setInterval(() => saved.current(), ms);
    return () => clearInterval(id);
  }, [ms, enabled]);
}

export const formatDate = (iso) => {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

export const formatSize = (bytes) =>
  bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.ceil(bytes / 1024))} KB`;
