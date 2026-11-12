// 대시보드 칸의 공통 모양(KAN-128). 흰 패널·머리 줄·기간 선택 탭·범례·값 글꼴을 칸마다 같게 한다.
// 글꼴 규칙: 한글 이름·설명은 Inter(font-body-*, 다른 화면의 탭·표와 같다), 숫자·코드만 JetBrains Mono(font-label-md, tabular-nums).
// 모노체에 한글을 쓰면 자간(0.02~0.04em)까지 붙어 글자가 벌어져 보이므로 이름에는 쓰지 않는다.

export const PANEL = 'shrink-0 flex flex-col min-w-0 bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass';
// min-h: 기간 탭이 있는 칸과 없는 칸이 한 줄에 나란히 놓여도 머리 높이(와 구분선)가 같다
export const PANEL_HEAD = 'flex flex-wrap items-center justify-between gap-space-sm min-h-[52px] px-space-md py-space-sm border-b border-on-surface/[0.07]';
export const PANEL_TITLE = 'm-0 flex items-center gap-space-xs font-headline-sm text-headline-sm text-on-surface';
export const PANEL_NOTE = 'font-body-sm text-body-sm text-outline';
/** 그래프 이름(작은 제목) */
export const CHART_TITLE = 'font-body-md text-body-md font-medium text-on-surface';
/** 범례 줄(점 + 이름 + 값) */
export const LEGEND = 'm-0 p-0 list-none flex flex-wrap gap-x-3.5 gap-y-1 font-body-sm text-body-sm text-on-surface-variant';
/** 범례·표의 숫자 */
export const FIGURE = 'font-label-md text-label-md font-medium tabular-nums text-on-surface';

/** 패널 안의 기간·단위 선택 탭(3단계 세그먼트 탭과 같은 모양) */
export function Segment<T extends string>({ label, options, value, onChange }:
  { label: string; options: [value: T, text: string][]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="inline-flex gap-0.5 rounded-seg bg-panel-head p-[3px]">
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)}
          className={`h-6 px-2.5 rounded-seg-item font-body-sm text-body-sm transition-colors ${value === v ? 'bg-surface-container-lowest text-on-surface font-semibold shadow-seg' : 'text-on-surface-variant hover:text-on-surface'}`}>
          {text}
        </button>
      ))}
    </div>
  );
}
