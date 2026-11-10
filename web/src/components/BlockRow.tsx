// 파싱 블록 한 줄. 근거 패널(강조·오류 표시)과 분할 확인 화면(공통 표시)이 같은 모양으로 쓴다.
// 블록 텍스트는 문서 텍스트라 React 텍스트 노드로만 그린다(원칙 16).
import type { BlockView } from '../contract.gen';
import { COMMON_BG, ERROR_BG, position } from '../lib/blocks';
import { CommonBadge } from './CandidateTag';

interface Props {
  block: BlockView;
  common?: boolean; // 여러 부품 문서의 공통 블록(서버 값)
  hover?: boolean; // 속성 행에서 올린 블록
  error?: boolean; // 오류가 있는 속성의 근거 위치
  onHover?: (id: string | null) => void;
}

export default function BlockRow({ block, common = false, hover = false, error = false, onHover }: Props) {
  const tone = hover
    ? 'bg-doc-highlight text-slate-ink'
    : error ? `${ERROR_BG} text-on-surface`
      : common ? COMMON_BG
        : `text-on-surface${onHover ? ' hover:bg-surface-container' : ''}`;
  return (
    <div data-block={block.block_id} onMouseEnter={onHover && (() => onHover(block.block_id))} onMouseLeave={onHover && (() => onHover(null))}
      className={`p-1.5 rounded-lg transition-colors flex items-baseline gap-space-sm font-label-md text-label-md leading-relaxed ${tone}`}>
      <span className={`font-tabular-data text-[10px] w-14 shrink-0 truncate ${error ? 'text-status-err font-bold' : 'text-outline'}`}>{position(block)}</span>
      <div className="flex flex-col gap-0.5 min-w-0 flex-1">
        <span className="break-words whitespace-pre-wrap">{block.text}</span>
        {common && <span className="self-start"><CommonBadge /></span>}
        {error && <span className="font-body-sm text-body-sm text-status-err font-medium">※ 오류가 있는 속성의 근거 위치입니다</span>}
      </div>
    </div>
  );
}
