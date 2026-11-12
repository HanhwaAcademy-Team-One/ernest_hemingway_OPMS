// 대시보드 칸의 공통 모양(KAN-128). 흰 패널·머리 줄·기간 선택 탭을 칸마다 같게 한다.

export const PANEL = 'shrink-0 flex flex-col min-w-0 bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass';
export const PANEL_HEAD = 'flex flex-wrap items-center justify-between gap-space-sm px-space-md py-space-sm border-b border-on-surface/[0.07]';
export const PANEL_TITLE = 'm-0 flex items-center gap-space-xs font-headline-sm text-headline-sm text-on-surface';
export const PANEL_NOTE = 'font-label-sm text-label-sm text-outline';

/** 패널 안의 기간·단위 선택 탭(3단계 세그먼트 탭과 같은 모양) */
export function Segment<T extends string>({ label, options, value, onChange }:
  { label: string; options: [value: T, text: string][]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="inline-flex gap-0.5 rounded-seg bg-panel-head p-[3px]">
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)}
          className={`h-6 px-2.5 rounded-seg-item font-label-sm text-label-sm transition-colors ${value === v ? 'bg-surface-container-lowest text-on-surface font-semibold shadow-seg' : 'text-on-surface-variant hover:text-on-surface'}`}>
          {text}
        </button>
      ))}
    </div>
  );
}
