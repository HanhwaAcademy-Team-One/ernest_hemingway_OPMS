// 검토 화면 근거 패널의 '원문' 탭(CR-006). 보관된 텍스트 원본(A-25)을 줄 번호와 함께 글자 그대로 보인다.
// 원문은 신뢰할 수 없는 입력이라 React 텍스트 노드로만 그린다(HTML로 해석하지 않는다).
// 블록 → 줄 범위는 서버 값 locations만 쓴다. 화면은 위치를 계산하지 않는다.
import { useEffect, useRef, useState } from 'react';
import { getSourceText } from '../../api/client';
import type { SourceLineRange, SourceTextView } from '../../contract.gen';
import { ErrorBanner, asError, type ShownError } from '../../components/ui';

const inRange = (n: number, r: SourceLineRange | undefined) => !!r && n >= r.line_start && n <= r.line_end;
/** 오류가 있는 속성의 근거 위치. 속성 표의 오류 행과 같은 바탕색이고, 다른 근거를 강조하는 중에도 남는다.
 *  오류 위치 자체를 강조하면 다른 강조와 같은 노랑이 된다 */
export const ERROR_BG = 'bg-status-err-soft/40';

/** 마운트될 때 A-25를 한 번 부른다. hover는 속성 행에서 올린 block_id */
export default function SourceText({ docId, hover, errorBlocks }: { docId: string; hover: string | null; errorBlocks: Set<string> }) {
  const [view, setView] = useState<SourceTextView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    setView(null);
    setError(null);
    getSourceText(docId).then( // A-25
      (v) => { if (alive) setView(v); },
      (e: unknown) => { if (alive) setError(asError(e)); }
    );
    return () => { alive = false; };
  }, [docId]);

  const hoverRange = hover ? view?.locations[hover] : undefined;
  const errorRanges = [...errorBlocks].map((id) => view?.locations[id]).filter((r): r is SourceLineRange => !!r);

  useEffect(() => {
    if (!hoverRange) return;
    const line = box.current?.querySelector<HTMLElement>(`[data-line="${hoverRange.line_start}"]`);
    line?.scrollIntoView?.({ block: 'nearest' });
  }, [hoverRange]);

  if (error) return <ErrorBanner error={error} />;
  if (!view) return <p className="font-body-sm text-body-sm text-on-surface-variant p-space-sm">원문을 불러오는 중…</p>;

  return (
    <div className="flex flex-col gap-space-xs">
      <div className="flex items-center justify-between gap-space-sm px-space-xs">
        <span className="font-label-sm text-label-sm text-outline truncate">{view.filename} · {view.encoding} · {view.lines.length}줄</span>
        {hover && !hoverRange && (
          <span className="font-body-sm text-body-sm text-on-surface-variant">이 블록의 원문 위치를 확인하지 못했습니다</span>
        )}
      </div>
      <div ref={box} className="rounded-lg bg-surface-container-lowest shadow-sm p-space-sm flex flex-col font-label-md text-label-md text-on-surface">
        {view.lines.map((text, i) => {
          const n = i + 1;
          const isHover = inRange(n, hoverRange);
          const isErr = errorRanges.some((r) => inRange(n, r)); // 다른 줄을 강조해도 오류 위치는 남긴다
          return (
            <div key={n} data-line={n} data-highlight={isHover || undefined}
              className={`flex items-baseline gap-space-sm px-1 rounded-sm ${isHover ? 'bg-doc-highlight text-slate-ink' : isErr ? ERROR_BG : ''}`}>
              <span className="font-tabular-data text-[10px] w-8 shrink-0 text-right text-outline select-none">{n}</span>
              <span className="whitespace-pre-wrap break-words min-w-0 min-h-[1em]">{text}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
