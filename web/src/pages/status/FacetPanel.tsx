// 처리 현황 왼쪽 필터 패널(KAN-114). 접고 펴기와 선택지 그리기만 한다. 고른 값의 뜻과 거르기는 서버가 한다
import { useId, useState, type ReactNode } from 'react';
import { Icon } from '../../components/ui';

const TOGGLE = 'w-8 h-8 shrink-0 rounded-xl flex items-center justify-center text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors';

/** 접을 수 있는 필터 패널. 접으면 펴기 단추만 남는다 */
export function FacetPanel({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(true);
  if (!open) {
    return (
      <div className="shrink-0 p-space-xs border-b md:border-b-0 md:border-r border-surface-container">
        <button type="button" onClick={() => setOpen(true)} aria-expanded={false} aria-label="필터 펴기" title="필터 펴기" className={TOGGLE}>
          <Icon name="last_page" />
        </button>
      </div>
    );
  }
  return (
    <aside aria-label="필터" className="shrink-0 w-full md:w-56 md:overflow-y-auto flex flex-col gap-space-md p-space-md border-b md:border-b-0 md:border-r border-surface-container">
      <div className="flex items-center justify-between gap-space-sm">
        <span className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface-variant">
          <Icon name="filter_list" size={16} />필터
        </span>
        <button type="button" onClick={() => setOpen(false)} aria-expanded aria-label="필터 접기" title="필터 접기" className={TOGGLE}>
          <Icon name="first_page" />
        </button>
      </div>
      {children}
    </aside>
  );
}

export interface FacetOption<V extends string> {
  value: V | null; // null = 전체
  label: string;
  count: number | null; // null = 아직 모름('-')
  dot?: string; // 상태 점 색(tailwind 클래스). 없으면 그리지 않는다
}

/** 하나만 고르는 선택지 묶음. 이름은 legend(묶음 이름)와 각 선택지 글자이고, 개수는 설명으로 붙인다 */
export function FacetRadioGroup<V extends string>({ legend, options, value, onChange }:
  { legend: string; options: FacetOption<V>[]; value: V | null; onChange: (v: V | null) => void }) {
  const id = useId();
  return (
    <fieldset className="flex flex-col gap-0.5 min-w-0">
      <legend className="mb-space-xs font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">{legend}</legend>
      {options.map((o, i) => {
        const checked = o.value === value;
        const countId = `${id}-count-${i}`;
        return (
          <label key={o.value ?? ''}
            className={`flex items-center gap-space-sm px-space-xs py-1 rounded-xl cursor-pointer font-body-md text-body-md transition-colors ${checked ? 'bg-surface-container text-on-surface font-semibold' : 'text-on-surface-variant hover:bg-surface-container-low'}`}>
            <input type="radio" name={id} className="accent-primary" checked={checked} onChange={() => onChange(o.value)}
              aria-label={o.label} aria-describedby={countId} />
            {o.dot && <span aria-hidden="true" className={`w-2 h-2 rounded-full shrink-0 ${o.dot}`} />}
            <span className="truncate">{o.label}</span>
            <span id={countId} className="ml-auto font-tabular-data text-label-md text-outline">{o.count ?? '-'}</span>
          </label>
        );
      })}
    </fieldset>
  );
}
