import { createContext, useCallback, useContext, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react';
import type { DocumentView, PropertyView, StageView } from '../contract.gen';

type DocStatus = DocumentView['status'];
type PipelineStage = StageView['name'];

// 단계 순서는 PRD 9.2절: 분류(map_class)가 추출보다 먼저이고, 검토·등록이 있다
export const STAGE_ORDER: PipelineStage[] = ['upload', 'parse', 'map_class', 'extract', 'validate', 'dedupe', 'review', 'register'];
export const STAGE_LABELS: Record<PipelineStage, string> = {
  upload: '업로드', parse: '파싱', map_class: '분류', extract: '속성 추출',
  validate: '정규화·검증', dedupe: '중복 판정', review: '담당자 검토', register: '등록'
};

export function Icon({ name, className = '', size = 18 }: { name: string; className?: string; size?: number }) {
  return <span className={`material-symbols-outlined shrink-0 ${className}`} style={{ fontSize: size }} aria-hidden="true">{name}</span>;
}

const STATUS: Record<DocStatus, [label: string, chip: string, dot: string]> = {
  uploaded: ['업로드됨', 'bg-status-proc-soft text-status-proc', 'bg-status-proc'],
  processing: ['처리 중', 'bg-status-proc-soft text-status-proc', 'bg-status-proc'],
  in_review: ['검토 대기', 'bg-status-review-soft text-status-review', 'bg-status-review'],
  needs_review: ['보류(평가)', 'bg-status-review-soft text-status-review', 'bg-status-review'],
  failed: ['실패', 'bg-status-err-soft text-status-err', 'bg-status-err'],
  rejected: ['반려', 'bg-status-err-soft text-status-err', 'bg-status-err'],
  registered: ['등록 완료', 'bg-status-ok-soft text-status-ok', 'bg-status-ok']
};

export function StatusChip({ status }: { status: DocStatus }) {
  const [label, cls, dot] = STATUS[status];
  return (
    <span className={`inline-flex items-center gap-1 px-space-xs py-0.5 rounded font-label-sm text-label-sm font-semibold whitespace-nowrap ${cls}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${dot}`} />
      {label}
    </span>
  );
}

const BAR: Record<StageView['state'], string> = {
  done: 'bg-status-ok', running: 'bg-primary animate-pulse', failed: 'bg-status-err', waiting: 'bg-surface-container'
};
const STATE_LABEL: Record<StageView['state'], string> = { done: '완료', running: '진행 중', failed: '실패', waiting: '대기' };

export function StageBar({ stages, status }: { stages: StageView[]; status: DocStatus }) {
  const done = stages.filter((s) => s.state === 'done').length;
  return (
    <div className="grid grid-cols-8 gap-1 w-full h-2" aria-label={`처리 단계 ${done}/${stages.length}`}>
      {stages.map((s) => {
        // 사람을 기다리는 검토 단계는 진행 중 대신 검토 색으로
        const waitingHuman = s.name === 'review' && s.state === 'running' && status === 'in_review';
        return (
          <div key={s.name} className={`rounded-sm ${waitingHuman ? 'bg-status-review' : BAR[s.state]}`}
            title={`${STAGE_LABELS[s.name]}: ${waitingHuman ? '담당자 대기' : STATE_LABEL[s.state]}`} />
        );
      })}
    </div>
  );
}

export function PageHeader({ tag, title, sub, eyebrow, children }: { tag?: string; title: string; sub?: string; eyebrow?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col md:flex-row md:items-center justify-between gap-space-md bg-surface-container-lowest p-space-lg rounded-xl shadow-sm">
      <div className="flex flex-col gap-space-xs min-w-0">
        {(tag || eyebrow) && (
          <div className="flex items-center gap-space-sm flex-wrap">
            {tag && <span className="px-space-xs py-0.5 rounded bg-primary text-on-primary font-label-sm text-label-sm">{tag}</span>}
            {eyebrow && <span className="font-label-md text-label-md text-on-surface-variant tracking-wider uppercase">{eyebrow}</span>}
          </div>
        )}
        <h1 className="font-headline-lg text-headline-lg text-on-surface tracking-tight">{title}</h1>
        {sub && <p className="font-body-md text-body-md text-on-surface-variant max-w-2xl">{sub}</p>}
      </div>
      {children && <div className="flex items-center gap-space-sm flex-wrap self-start md:self-center">{children}</div>}
    </div>
  );
}

type Variant = 'primary' | 'secondary' | 'soft' | 'danger';
const BTN: Record<Variant, string> = {
  primary: 'bg-primary text-on-primary hover:bg-primary-container font-body-md-bold text-body-md-bold shadow-sm',
  secondary: 'bg-surface-container-lowest text-on-surface-variant hover:text-on-surface hover:bg-surface-container font-body-md text-body-md shadow-sm',
  soft: 'bg-surface-container text-on-surface hover:bg-surface-container-high font-body-sm text-body-sm shadow-sm',
  danger: 'bg-status-err-soft text-status-err hover:bg-status-err hover:text-on-error font-body-md-bold text-body-md-bold shadow-sm'
};
export const btnClass = (variant: Variant = 'secondary', extra = '') =>
  `inline-flex items-center justify-center gap-space-xs h-8 px-space-md rounded transition-colors disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:bg-primary ${BTN[variant]} ${extra}`;

/** 거르기·정렬 선택 상자의 모양(처리 현황 '상태', 검토 대기 필터). 한곳에 두어 화면마다 같게 한다 */
export const selectClass = (extra = '') =>
  `h-8 px-2 rounded border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary ${extra}`;

export function Button({ variant, icon, children, className = '', ...rest }:
  { variant?: Variant; icon?: string } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className={btnClass(variant, className)} {...rest}>
      {icon && <Icon name={icon} size={16} />}
      {children}
    </button>
  );
}

/** 확인 창. wide면 넓고(목록을 담는 창, KAN-114 업로드) 화면보다 길면 본문만 스크롤한다 */
export function Modal({ icon, iconClass = 'text-primary', title, children, footer, onClose, wide = false }:
  { icon: string; iconClass?: string; title: string; children: ReactNode; footer: ReactNode; onClose: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('select, textarea, input, button')?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[60] bg-slate-ink/40 backdrop-blur-sm flex items-center justify-center p-space-md"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title}
        className={`w-full rounded-xl bg-surface-container-lowest shadow-xl flex flex-col overflow-hidden ${wide ? 'max-w-5xl max-h-full' : 'max-w-md'}`}>
        <div className={`p-space-lg flex flex-col gap-space-md ${wide ? 'min-h-0 overflow-y-auto' : ''}`}>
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

export interface ShownError {
  message: string;
  status?: number;
  code?: string | undefined;
}

export function ErrorBanner({ error }: { error: ShownError | null }) {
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

/** catch로 받은 값을 화면에 보일 오류로 바꾼다 */
export const asError = (e: unknown): ShownError => (e instanceof Error ? (e as ShownError) : { message: String(e) });

type Tone = 'ok' | 'warn' | 'error';
type Toast = (message: string, tone?: Tone) => void;
const ToastContext = createContext<Toast>(() => {});
export const useToast = () => useContext(ToastContext);
const TOAST_ICON: Record<Tone, [string, string]> = {
  ok: ['check_circle', 'text-status-ok'], warn: ['warning', 'text-status-review'], error: ['error', 'text-status-err']
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<{ text: string; tone: Tone } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const show = useCallback<Toast>((text, tone = 'ok') => {
    setMsg({ text, tone });
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setMsg(null), tone === 'ok' ? 2800 : 6000);
  }, []);
  return (
    <ToastContext.Provider value={show}>
      {children}
      {msg && (
        <div role="status" className="fixed bottom-20 right-4 md:right-8 z-[70] max-w-md bg-inverse-surface text-inverse-on-surface px-space-md py-space-sm rounded-lg shadow-xl flex items-center gap-space-sm">
          <Icon name={TOAST_ICON[msg.tone][0]} className={TOAST_ICON[msg.tone][1]} size={20} />
          <span className="font-body-md text-body-md">{msg.text}</span>
        </div>
      )}
    </ToastContext.Provider>
  );
}

/** 받은 Blob을 파일로 저장한다(오브젝트 URL + 임시 <a download>, 바로 해제). 이름은 서버가 준 filename을 쓴다(CR-006) */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/** 원본 내려받기 아이콘 버튼(CR-006). fetcher는 api/client의 내려받기 함수다.
 *  실패(404 SOURCE_MISSING·429 DOWNLOAD_BUSY 등)는 서버 문장을 토스트로 그대로 보인다 */
export function DownloadButton({ label, fetcher, className = '' }:
  { label: string; fetcher: () => Promise<{ blob: Blob; filename: string }>; className?: string }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  async function run() {
    setBusy(true);
    try {
      const { blob, filename } = await fetcher();
      saveBlob(blob, filename);
    } catch (e) {
      toast(asError(e).message, 'error');
    } finally {
      setBusy(false);
    }
  }
  return (
    <button type="button" title={label} aria-label={label} disabled={busy} onClick={() => void run()}
      className={`inline-flex items-center justify-center w-7 h-7 rounded text-on-surface-variant hover:text-primary hover:bg-surface-container transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${className}`}>
      <Icon name={busy ? 'progress_activity' : 'download'} size={16} className={busy ? 'animate-spin' : ''} />
    </button>
  );
}

// 주기 조회. 화면이 보이는 동안만 돈다.
export function usePolling(fn: () => void, ms: number, enabled = true) {
  const saved = useRef(fn);
  saved.current = fn;
  useEffect(() => {
    if (!enabled) return;
    const id = setInterval(() => saved.current(), ms);
    return () => clearInterval(id);
  }, [ms, enabled]);
}

export const formatDate = (iso: string) => {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

export const formatSize = (bytes: number) =>
  bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.ceil(bytes / 1024))} KB`;

/** 속성 표시값. value가 null이면 원문(raw_value)을 보인다(9절). 개념은 라벨, 숫자는 단위를 붙인다 */
export function displayValue(p: PropertyView): string {
  if (p.value === null) return p.raw_value ?? '';
  if (p.datatype === 'concept') return p.allowed.find((a) => a.code === p.value)?.label ?? String(p.value);
  return p.unit ? `${p.value} ${p.unit}` : String(p.value);
}

/** 편집 칸의 초기값. 서버에 보낼 문자열 형식("30 mm", 개념은 코드) */
export function editableValue(p: PropertyView): string {
  if (p.value === null) return p.datatype === 'concept' ? '' : (p.raw_value ?? '');
  return p.unit ? `${p.value} ${p.unit}` : String(p.value);
}
