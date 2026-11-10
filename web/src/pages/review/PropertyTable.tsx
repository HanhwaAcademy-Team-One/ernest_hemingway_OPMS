import type { PropertyView } from '../../contract.gen';
import { Icon, displayValue } from '../../components/ui';
import type { FieldState } from './types';

const STATUS: Record<PropertyView['status'], [icon: string, cls: string, text: string]> = {
  ok: ['check_circle', 'text-status-ok', '통과'],
  warning: ['warning', 'text-status-review', '경고'],
  error: ['error', 'text-status-err font-semibold', '오류']
};
const FIELD: Record<Exclude<FieldState, 'none'>, [text: string, cls: string]> = {
  typing: ['입력 중', 'bg-status-proc-soft text-status-proc'],
  saved: ['저장됨 · 반영 전', 'bg-status-review-soft text-status-review'],
  applied: ['반영됨', 'bg-status-ok-soft text-status-ok']
};
const PRESENCE: Record<PropertyView['presence'], string> = { stated: '원문에 있음', stated_none: '해당 없음 명시', not_found: '원문에 없음' };
/** 사람 값(override)은 원문 여부 대신 검토자가 정했음을 보인다: 비우면 '검토자가 비움', 값을 넣으면 '검토자 입력'(D24).
 *  사람 값의 presence(stated)는 '사람이 값을 정함'이지 '원문에 있음'이 아니다. 서버 값(source·presence)만 본다 */
function presenceLabel(p: PropertyView): string {
  if (p.source !== 'override') return PRESENCE[p.presence];
  return p.presence === 'not_found' ? '검토자가 비움' : '검토자 입력';
}

function ConfidenceChip({ value, human }: { value: number; human: boolean }) {
  if (human) return <span className="px-1.5 py-0.5 rounded-lg bg-status-ok-soft font-tabular-data text-label-sm text-status-ok">담당자</span>;
  const pct = Math.round(value * 100);
  const cls = pct >= 90 ? 'bg-status-ok-soft text-status-ok' : pct >= 60 ? 'bg-status-review-soft text-status-review' : 'bg-status-err-soft text-status-err';
  return <span className={`px-1.5 py-0.5 rounded-lg font-tabular-data text-label-sm font-medium ${cls}`}>{pct}%</span>;
}

interface Props {
  properties: PropertyView[];
  values: Record<string, string>;
  fieldState: (key: string) => FieldState;
  editable: boolean;
  onChange: (key: string, value: string) => void;
  onHover: (blockId: string | null) => void;
}

export default function PropertyTable({ properties, values, fieldState, editable, onChange, onHover }: Props) {
  const errors = properties.filter((p) => p.status === 'error').length;
  return (
    <div className="flex flex-col gap-space-sm">
      <div className="flex items-center justify-between px-space-sm flex-wrap gap-space-xs">
        <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
          <Icon name="table_chart" className="text-primary" /><span>추출 속성 검증</span>
        </div>
        <span className="font-label-sm text-label-sm text-on-surface-variant">{properties.length}개 속성 ({properties.length - errors} 통과 / {errors} 오류)</span>
      </div>
      <div className="rounded-panel bg-surface-container-lowest border border-glass-edge shadow-glass overflow-x-auto">
        <div className="min-w-[720px]">
          <div className="grid grid-cols-12 bg-slate-sunk px-space-md py-space-sm font-label-sm text-label-sm text-on-surface-variant font-semibold">
            <div className="col-span-3">속성명 / 키</div>
            <div className="col-span-4">값 (값과 단위를 한 칸에)</div>
            <div className="col-span-2">원문 근거</div>
            <div className="col-span-1 text-center">신뢰도</div>
            <div className="col-span-2 text-right">검증</div>
          </div>
          <div className="flex flex-col divide-y divide-surface-container font-body-md text-body-md">
            {properties.map((p) => {
              const [icon, cls, text] = STATUS[p.status];
              const state = fieldState(p.prop_key);
              const err = p.status === 'error';
              const hint = p.value === null && p.raw_value ? `원문: ${p.raw_value}` : p.canonical_unit ? `예: 30 ${p.canonical_unit}` : '';
              const inputCls = `w-full h-8 px-2 rounded-xl border-0 shadow-sm focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-60 ${err ? 'bg-surface-container-lowest ring-[1.5px] ring-status-err' : 'bg-surface focus:bg-surface-container-lowest'}`;
              return (
                <div key={p.prop_key} onMouseEnter={() => onHover(p.block_id)} onMouseLeave={() => onHover(null)} onFocus={() => onHover(p.block_id)}
                  className={`grid grid-cols-12 items-center px-space-md py-2 gap-y-1 transition-colors ${err ? 'bg-status-err-soft/40' : 'hover:bg-surface'}`}>
                  <div className="col-span-3 flex flex-col min-w-0">
                    <span className={`font-body-md-bold text-body-md-bold flex items-center gap-0.5 ${err ? 'text-status-err' : ''}`}>
                      {p.label}{p.required && <span className="text-status-err font-bold">*</span>}
                    </span>
                    <span className={`font-label-sm text-label-sm truncate ${err ? 'text-status-err/70' : 'text-outline'}`}>{p.prop_key} · {p.datatype}{p.canonical_unit ? ` (${p.canonical_unit})` : ''}</span>
                  </div>
                  <div className="col-span-4 pr-space-sm flex flex-col gap-0.5">
                    {p.datatype === 'concept' ? (
                      <select id={`v-${p.prop_key}`} aria-label={`${p.label} 값`} disabled={!editable} value={values[p.prop_key] ?? ''}
                        onChange={(e) => onChange(p.prop_key, e.target.value)} className={`${inputCls} font-body-md text-body-md`}>
                        <option value="">{p.raw_value && p.value === null ? `선택 필요 (원문: ${p.raw_value})` : '선택 안 함'}</option>
                        {p.candidates?.length ? (
                          <optgroup label="후보">
                            {p.allowed.filter((a) => p.candidates?.includes(a.code)).map((a) => <option key={`c-${a.code}`} value={a.code}>{a.label}</option>)}
                          </optgroup>
                        ) : null}
                        <optgroup label="선택 가능한 값">
                          {p.allowed.filter((a) => !p.candidates?.includes(a.code)).map((a) => <option key={a.code} value={a.code}>{a.label}</option>)}
                        </optgroup>
                      </select>
                    ) : (
                      <input id={`v-${p.prop_key}`} aria-label={`${p.label} 값`} disabled={!editable} value={values[p.prop_key] ?? ''}
                        onChange={(e) => onChange(p.prop_key, e.target.value)} placeholder={p.required ? `입력 필수 ${hint && `· ${hint}`}` : hint}
                        className={`${inputCls} ${p.datatype === 'decimal' ? 'font-tabular-data text-label-md' : 'font-body-md text-body-md'} text-on-surface placeholder:text-outline`} />
                    )}
                    <div className="flex items-center gap-space-xs flex-wrap min-h-[14px]">
                      {state !== 'none' && <span className={`px-1 rounded-lg font-label-sm text-[10px] ${FIELD[state][1]}`}>{FIELD[state][0]}</span>}
                      {p.candidates?.length ? <span className="font-label-sm text-[10px] text-status-review">모호: {p.candidates.join(' · ')}</span> : null}
                      {state === 'none' && p.value !== null && <span className="font-label-sm text-[10px] text-outline">현재 {displayValue(p)}</span>}
                    </div>
                  </div>
                  <div className="col-span-2 flex flex-col min-w-0" title={p.raw_text ?? ''}>
                    <span className="font-label-sm text-label-sm text-on-surface truncate">{p.raw_text ?? '-'}</span>
                    <span className="font-label-sm text-[10px] text-outline">{presenceLabel(p)} · {p.methods.join('→')}</span>
                  </div>
                  <div className="col-span-1 text-center"><ConfidenceChip value={p.confidence} human={p.source === 'override'} /></div>
                  <div className={`col-span-2 flex items-center justify-end gap-1 font-label-md text-label-md text-right ${cls}`}>
                    <Icon name={icon} size={16} /><span>{text}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
