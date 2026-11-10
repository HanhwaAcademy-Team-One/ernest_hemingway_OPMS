// 답의 표. 셀 값은 텍스트로만 그리고, 셀마다 출처 배지를 붙인다.
import type { ChatCell, ChatSource, ChatTable as ChatTableData } from '../../contract.gen';
import { SourceBadges } from './ChatSourceBadges';

export function cellText(v: ChatCell['value']): string {
  if (v === null) return '-';
  if (typeof v === 'boolean') return v ? '예' : '아니오';
  return String(v);
}

export function CellValue({ cell, sources }: { cell: ChatCell | undefined; sources: readonly ChatSource[] }) {
  if (!cell) return <span className="text-outline">-</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-space-xs gap-y-0.5">
      <span className={typeof cell.value === 'number' ? 'font-tabular-data text-tabular-data' : ''}>{cellText(cell.value)}</span>
      <SourceBadges ids={cell.source_ids} sources={sources} />
    </span>
  );
}

export function ChatTable({ table, sources }: { table: ChatTableData; sources: readonly ChatSource[] }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-line/60">
      <table className="w-full border-collapse text-left">
        <caption className="text-left px-space-sm py-space-xs bg-slate-sunk font-body-md-bold text-body-md-bold text-on-surface">{table.title}</caption>
        <thead>
          <tr className="bg-panel-head border-b border-slate-line">
            {table.columns.map((c) => (
              <th key={c} scope="col" className="px-space-sm py-space-xs font-label-sm text-label-sm text-on-surface-variant uppercase whitespace-nowrap">{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, i) => (
            <tr key={i} className="border-b border-slate-line/40 last:border-b-0">
              {table.columns.map((c) => (
                <td key={c} className="px-space-sm py-space-xs font-body-sm text-body-sm text-on-surface align-top">
                  <CellValue cell={row[c]} sources={sources} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {table.truncated && <p className="px-space-sm py-space-xs bg-status-review-soft font-body-sm text-body-sm text-status-review">일부 행만 표시했습니다.</p>}
    </div>
  );
}
