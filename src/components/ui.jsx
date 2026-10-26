import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';

export const STAGE_LABELS = { upload: '업로드', parse: '파싱', extract: '속성 추출', map: '온톨로지 매핑', validate: '검증' };

const STATUS = {
  uploaded: ['업로드됨', 'c-proc'],
  processing: ['처리 중', 'c-proc'],
  review: ['검토 대기', 'c-review'],
  failed: ['실패', 'c-fail'],
  rejected: ['반려', 'c-fail'],
  registered: ['등록 완료', 'c-ok']
};

export function StatusChip({ status }) {
  const [label, cls] = STATUS[status] || [status, ''];
  return <span className={`chip ${cls}`}>{label}</span>;
}

export function StageBar({ stages }) {
  return (
    <div className="steps" aria-label="처리 단계">
      {stages.map((s) => (
        <b key={s.name} className={s.state} title={`${STAGE_LABELS[s.name]}: ${s.state}`} />
      ))}
    </div>
  );
}

export function ScreenHeader({ id, title, sub, children }) {
  return (
    <div className="sh">
      <div>
        <h3><span className="sid">{id}</span>{title}</h3>
        {sub && <p className="sub">{sub}</p>}
      </div>
      {children && <div className="btns">{children}</div>}
    </div>
  );
}

export function Modal({ title, children, onClose }) {
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.querySelector('button, select, textarea, input')?.focus();
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="scrim" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title} ref={ref}>
        <h4>{title}</h4>
        {children}
      </div>
    </div>
  );
}

export function ErrorBanner({ error }) {
  if (!error) return null;
  return (
    <div className="banner err" role="alert">
      <strong>{error.message}</strong>
      {error.code && <span className="hint mono">{error.status} {error.code}</span>}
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
    timer.current = setTimeout(() => setMsg(null), 2600);
  }, []);
  return (
    <ToastContext.Provider value={show}>
      {children}
      {msg && <div className="toast" role="status">{msg}</div>}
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
