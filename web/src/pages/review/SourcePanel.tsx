import { useState } from 'react';
import { downloadDocumentSource } from '../../api/client';
import type { BlockView, DocumentView } from '../../contract.gen';
import { COMMON_BG, CommonBadge } from '../../components/CandidateTag';
import { DownloadButton, Icon } from '../../components/ui';
import SourceText, { ERROR_BG } from './SourceText';

export const position = (b: BlockView) => (b.sheet ? `${b.sheet}!${b.cell ?? ''}` : b.page ? `p${b.page}·${b.block_id}` : b.block_id);
const groupOf = (b: BlockView) => (b.sheet ? `SHEET ${b.sheet}` : b.page ? `PAGE ${String(b.page).padStart(2, '0')}` : '원문');
const groups = (blocks: BlockView[]) => [...new Set(blocks.map(groupOf))];

type Tab = 'parsed' | 'text';
const TABS: [Tab, string][] = [['parsed', '파싱 결과'], ['text', '원문']];

/** 근거 패널. 파싱 결과 블록을 보이고 속성의 block_id로 근거 줄을 강조한다.
 *  CR-006: 텍스트 원본(document.source_kind === 'text')이면 '원문' 탭(A-25), 원본이 보관됐으면 내려받기(A-24).
 *  탭·버튼은 서버 값 source_kind로만 정한다 */
export default function SourcePanel({ document, blocks, hover, errorBlocks, onHover }:
  { document: DocumentView; blocks: BlockView[]; hover: string | null; errorBlocks: Set<string>; onHover: (id: string | null) => void }) {
  const [tab, setTab] = useState<Tab>('parsed');
  const [textOpened, setTextOpened] = useState(false); // 처음 열 때만 A-25를 부르고, 탭을 오가도 다시 부르지 않는다
  const hasText = document.source_kind === 'text';
  const common = new Set(document.candidate?.common_block_ids ?? []); // 여러 부품 문서의 공통 블록(서버 값)을 흐리게 그린다
  const open = (t: Tab) => {
    setTab(t);
    if (t === 'text') setTextOpened(true);
  };
  return (
    <div className="lg:col-span-5 flex flex-col gap-space-sm">
      <div className="flex items-center justify-between gap-space-sm px-space-sm">
        <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface min-w-0">
          <Icon name="document_scanner" className="text-primary" />
          {hasText ? (
            <div role="tablist" aria-label="근거 보기" className="inline-flex rounded bg-surface-container p-0.5">
              {TABS.map(([t, label]) => (
                <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => open(t)}
                  className={`h-6 px-space-sm rounded-sm font-body-sm text-body-sm transition-colors ${tab === t ? 'bg-surface-container-lowest text-on-surface font-semibold shadow-sm' : 'text-on-surface-variant hover:text-on-surface'}`}>
                  {label}
                </button>
              ))}
            </div>
          ) : <span>원문 (파싱 결과)</span>}
        </div>
        <div className="flex items-center gap-space-xs">
          <span className="px-1.5 py-0.5 rounded bg-surface-container font-label-sm text-label-sm text-on-surface-variant">블록 {blocks.length}개</span>
          {document.source_kind !== null && (
            <DownloadButton label="원본 내려받기" fetcher={() => downloadDocumentSource(document.doc_id)} />
          )}
        </div>
      </div>
      <div className="rounded-xl bg-slate-sunk p-space-md flex flex-col gap-space-md shadow-sm max-h-[780px] overflow-y-auto border-[1.5px] border-dashed border-slate-line">
        {hasText && textOpened && (
          <div hidden={tab !== 'text'}>
            <SourceText docId={document.doc_id} hover={hover} errorBlocks={errorBlocks} />
          </div>
        )}
        {tab === 'parsed' && groups(blocks).map((g) => {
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
                  const isErr = errorBlocks.has(b.block_id); // 다른 블록을 강조해도 오류 위치 문구·바탕색은 남긴다
                  const isCommon = common.has(b.block_id);
                  return (
                    <div key={b.block_id} data-block={b.block_id} onMouseEnter={() => onHover(b.block_id)} onMouseLeave={() => onHover(null)}
                      className={`p-1.5 rounded transition-colors flex items-baseline gap-space-sm ${isHover ? 'bg-doc-highlight text-slate-ink' : isErr ? ERROR_BG : isCommon ? COMMON_BG : 'hover:bg-surface-container'}`}>
                      <span className={`font-tabular-data text-[10px] w-14 shrink-0 truncate ${isErr ? 'text-status-err font-bold' : 'text-outline'}`}>{position(b)}</span>
                      <div className="flex flex-col gap-0.5 min-w-0">
                        <span className="break-words">{b.text}</span>
                        {isCommon && <span className="self-start"><CommonBadge /></span>}
                        {isErr && <span className="font-body-sm text-body-sm text-status-err font-medium">※ 오류가 있는 속성의 근거 위치입니다</span>}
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
