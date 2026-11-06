// 한 문서에서 나온 여러 후보 중 이 검토 건의 자리(CR-012). 문서 현황·검토 대기·검토 화면·묶음 창이 같은 모양으로 쓴다.
// candidate는 서버가 후보 2개 이상일 때만 채운다. null이면 아무것도 그리지 않는다('후보 1/1'을 만들지 않는다).
// 표시 이름은 문서 텍스트라 React 텍스트 노드로만 그린다(원칙 16).
import type { CandidateInfo } from '../contract.gen';

/** 공통 블록의 바탕색. 검토 화면 원문 패널과 분할 확인 화면이 같게 쓴다 */
export const COMMON_BG = 'bg-slate-sunk text-on-surface-variant';

/** '후보 n/N · 표시 이름'. showLabel을 끄면 '후보 n/N'만 */
export default function CandidateTag({ candidate, showLabel = true }: { candidate: CandidateInfo | null; showLabel?: boolean }) {
  if (!candidate) return null;
  const text = `후보 ${candidate.candidate_no}/${candidate.candidate_count}${showLabel && candidate.label ? ` · ${candidate.label}` : ''}`;
  return (
    <span title={text} className="inline-flex items-center px-1.5 py-0.5 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm font-semibold max-w-xs">
      <span className="truncate">{text}</span>
    </span>
  );
}

/** 공통 블록 표시 */
export function CommonBadge() {
  return <span className="px-1 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm font-semibold whitespace-nowrap">공통</span>;
}
