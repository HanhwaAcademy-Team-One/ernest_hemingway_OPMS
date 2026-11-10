import { Link } from 'react-router-dom';
import type { DraftView, DuplicateView } from '../../contract.gen';
import { Icon } from '../../components/ui';
import { partPath } from '../../lib/paths';
import { hasConfirmed, hasConflicts, propByKey, type Choice } from './types';

const fmt = (v: string | number | null) => (v === null ? '—' : String(v));

interface Props {
  draft: DraftView;
  choice: Choice;
  acceptConflicts: boolean;
  disabled: boolean;
  onChoice: (c: Choice) => void;
  onAcceptConflicts: (v: boolean) => void;
  onReject: () => void;
}

/** 중복 후보와 선택지: 기존 품번에 연결 / 신규 등록 / 반려(D5). confirmed가 있으면 신규 등록은 비활성 */
export default function DuplicatePanel({ draft, choice, acceptConflicts, disabled, onChoice, onAcceptConflicts, onReject }: Props) {
  const confirmed = hasConfirmed(draft);
  const props = propByKey(draft);
  const selected = (d: DuplicateView) => choice.kind === 'link' && choice.partNo === d.part_no;

  return (
    <section className="rounded-panel bg-surface-container-lowest p-space-md border border-glass-edge shadow-glass flex flex-col gap-space-md" aria-label="중복 후보">
      <div className="flex items-center gap-space-sm">
        <span className="w-7 h-7 rounded-full bg-status-review/15 flex items-center justify-center text-status-review"><Icon name="find_replace" /></span>
        <div className="flex flex-col">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">중복 후보 {draft.duplicates.length}건</span>
          <span className="font-label-sm text-label-sm text-on-surface-variant">
            {draft.duplicates.length ? '이름이 아니라 정규화된 핵심 속성으로 찾은 기존 품번입니다' : '기존 품번 중 비슷한 것이 없습니다. 승인하면 신규 품번이 발급됩니다'}
          </span>
        </div>
      </div>

      {draft.duplicates.map((d) => (
        <div key={d.part_no} className={`p-space-md rounded-lg flex flex-col gap-space-sm ${selected(d) ? 'bg-surface-container ring-[1.5px] ring-primary' : 'bg-surface-container-low'}`}>
          <label className="flex items-start justify-between gap-space-sm cursor-pointer">
            <span className="flex items-start gap-space-sm min-w-0">
              <input type="radio" name="dup-choice" aria-label={`${d.part_no}에 연결`} checked={selected(d)} disabled={disabled}
                onChange={() => onChoice({ kind: 'link', partNo: d.part_no })} className="w-4 h-4 mt-0.5 accent-primary" />
              <span className="flex flex-col min-w-0">
                <span className="font-body-md-bold text-body-md-bold text-on-surface">기존 품번에 연결 · <Link to={partPath(d.part_no)} className="font-tabular-data text-secondary underline whitespace-nowrap">{d.part_no}</Link></span>
                <span className="font-label-sm text-label-sm text-on-surface-variant truncate">{d.label}</span>
                {d.via === 'supplier_part_no' && (
                  <span className="font-label-sm text-label-sm text-status-proc">
                    {d.supplier_part_source === 'document' ? '문서에서 읽은 협력사 품번으로 찾음' : '입력한 협력사 품번으로 찾음'}
                  </span>
                )}
              </span>
            </span>
            <span className="flex flex-col items-end gap-0.5 shrink-0">
              <span className={`px-2 py-0.5 rounded-lg font-label-sm text-label-sm font-bold ${d.verdict === 'confirmed' ? 'bg-status-err-soft text-status-err' : 'bg-status-review-soft text-status-review'}`}>
                {d.verdict === 'confirmed' ? '확정 중복' : '중복 의심'} {Math.round(d.score * 100)}%
              </span>
              {d.capped && <span className="font-label-sm text-[10px] text-outline">불완전한 값이 있어 의심까지만</span>}
              {d.class_capped && <span className="font-label-sm text-[10px] text-outline">다른 종류(클래스)라 의심까지만</span>}
            </span>
          </label>
          <div className="overflow-x-auto">
            <table className="w-full font-label-md text-label-md">
              <thead>
                <tr className="text-outline font-label-sm text-label-sm">
                  <th className="text-left font-normal py-0.5">핵심 속성</th><th className="text-right font-normal">이 문서</th><th className="text-right font-normal whitespace-nowrap">{d.part_no}</th><th className="w-6" />
                </tr>
              </thead>
              <tbody>
                {Object.entries(d.key_values).map(([key, kv]) => {
                  const m = d.matched[key];
                  const conflict = key in d.conflicts;
                  return (
                    <tr key={key} className="border-t border-surface-container">
                      <td className="py-0.5 text-on-surface-variant">{props.get(key)?.label ?? key}</td>
                      <td className={`text-right font-tabular-data ${conflict ? 'text-primary font-semibold' : ''}`}>{fmt(kv.doc)}</td>
                      <td className={`text-right font-tabular-data ${conflict ? 'text-secondary font-semibold' : ''}`}>{fmt(kv.part)}</td>
                      <td className="text-right">
                        <Icon name={m === null || m === undefined ? 'remove' : m ? 'check' : 'close'} size={14}
                          className={m === null || m === undefined ? 'text-outline' : m ? 'text-status-ok' : 'text-status-err'} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {selected(d) && hasConflicts(d) && (
            <label className="flex items-center gap-space-xs font-body-sm text-body-sm text-status-err">
              <input type="checkbox" checked={acceptConflicts} disabled={disabled} onChange={(e) => onAcceptConflicts(e.target.checked)} className="w-4 h-4 accent-primary" />
              핵심 속성 차이({Object.keys(d.conflicts).join(', ')})를 확인했고 이 품번에 연결합니다
            </label>
          )}
        </div>
      ))}

      <div className="flex flex-col sm:flex-row items-stretch gap-space-md pt-space-xs">
        <label className={`flex-1 flex items-center gap-space-sm p-space-sm rounded-xl transition-colors ${confirmed ? 'opacity-50 cursor-not-allowed bg-surface' : 'cursor-pointer'} ${choice.kind === 'new' ? 'bg-surface-container ring-[1.5px] ring-primary' : 'bg-surface hover:bg-surface-container'}`}>
          <input type="radio" name="dup-choice" aria-label="신규 등록" checked={choice.kind === 'new'} disabled={disabled || confirmed}
            onChange={() => onChoice({ kind: 'new' })} className="w-4 h-4 accent-primary" />
          <span className="flex flex-col">
            <span className="font-body-md-bold text-body-md-bold text-on-surface">신규 등록</span>
            <span className="font-label-sm text-label-sm text-on-surface-variant">
              {confirmed ? '확정 중복 후보가 있어 신규 등록할 수 없습니다. 연결하거나 반려하세요' : '새 품번을 발급합니다'}
            </span>
          </span>
        </label>
        <button type="button" onClick={onReject} disabled={disabled}
          className="flex-1 flex items-center gap-space-sm p-space-sm rounded-xl bg-surface hover:bg-status-err-soft text-left transition-colors disabled:opacity-40">
          <Icon name="block" className="text-status-err" />
          <span className="flex flex-col">
            <span className="font-body-md-bold text-body-md-bold text-on-surface">반려</span>
            <span className="font-label-sm text-label-sm text-on-surface-variant">핵심 속성은 같지만 다른 부품이면 반려하고 사유를 남깁니다</span>
          </span>
        </button>
      </div>
    </section>
  );
}
