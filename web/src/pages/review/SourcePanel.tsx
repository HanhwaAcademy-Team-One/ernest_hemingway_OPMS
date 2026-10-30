import type { BlockView } from '../../contract.gen';
import { Icon } from '../../components/ui';

const position = (b: BlockView) => (b.sheet ? `${b.sheet}!${b.cell ?? ''}` : b.page ? `p${b.page}·${b.block_id}` : b.block_id);
const groupOf = (b: BlockView) => (b.sheet ? `SHEET ${b.sheet}` : b.page ? `PAGE ${String(b.page).padStart(2, '0')}` : '원문');

/** 원문 블록(parse 결과). 속성의 block_id로 근거 줄을 강조한다 */
export default function SourcePanel({ blocks, hover, errorBlocks, onHover }:
  { blocks: BlockView[]; hover: string | null; errorBlocks: Set<string>; onHover: (id: string | null) => void }) {
  const groups = [...new Set(blocks.map(groupOf))];
  return (
    <div className="lg:col-span-5 flex flex-col gap-space-sm">
      <div className="flex items-center justify-between px-space-sm">
        <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
          <Icon name="document_scanner" className="text-primary" /><span>원문 (파싱 결과)</span>
        </div>
        <span className="px-1.5 py-0.5 rounded bg-surface-container font-label-sm text-label-sm text-on-surface-variant">블록 {blocks.length}개</span>
      </div>
      <div className="rounded-xl bg-slate-sunk p-space-md flex flex-col gap-space-md shadow-sm max-h-[780px] overflow-y-auto border-[1.5px] border-dashed border-slate-line">
        {groups.map((g) => {
          const rows = blocks.filter((b) => groupOf(b) === g);
          return (
            <article key={g} className="p-space-md rounded-lg bg-surface-container-lowest shadow-sm flex flex-col gap-space-sm">
              <header className="flex items-center justify-between pb-space-xs border-b border-surface-container">
                <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider font-semibold">{g}</span>
                <span className="font-label-sm text-label-sm text-outline">{position(rows[0] as BlockView)} - {position(rows[rows.length - 1] as BlockView)}</span>
              </header>
              <div className="flex flex-col font-label-md text-label-md text-on-surface leading-relaxed gap-1">
                {rows.map((b) => {
                  const isHover = hover === b.block_id;
                  const isErr = !hover && errorBlocks.has(b.block_id);
                  return (
                    <div key={b.block_id} data-block={b.block_id} onMouseEnter={() => onHover(b.block_id)} onMouseLeave={() => onHover(null)}
                      className={`p-1.5 rounded transition-colors flex items-baseline gap-space-sm ${isHover ? 'bg-doc-highlight text-slate-ink' : isErr ? 'bg-doc-highlight/70 text-slate-ink' : 'hover:bg-surface-container'}`}>
                      <span className={`font-tabular-data text-[10px] w-14 shrink-0 truncate ${isErr ? 'text-status-review font-bold' : 'text-outline'}`}>{position(b)}</span>
                      <div className="flex flex-col gap-0.5 min-w-0">
                        <span className="break-words">{b.text}</span>
                        {isErr && <span className="font-body-sm text-body-sm text-status-review font-medium">※ 오류가 있는 속성의 근거 위치입니다</span>}
                      </div>
                    </div>
                  );
                })}
              </div>
            </article>
          );
        })}
      </div>
    </div>
  );
}
