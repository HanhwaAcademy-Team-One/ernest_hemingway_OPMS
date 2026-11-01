// 제안 관계 그래프의 SVG 조각(상자 모양·표식·검사 점·선 모양). 그래프(ProposalGraph)와 범례(GraphLegend)가 함께 쓴다.
// 상태는 색만으로 구별하지 않는다: 테두리 모양(점선·실선·굵기)과 글자 표식('새'·'영향'·'이미 있음'·'충돌')을 함께 쓴다(5.2절).
// 문자열은 SVG <text>·<title> 텍스트 노드로만 그린다(X6).
import type { GraphNodeView } from '../../../contract.gen';
import type { DrawnEdgeKind } from './graphLayout';
import { FLAG_TEXT, STATUS_MARK, type FindingCount, type GraphStatus } from './graphText';

/** 테두리 점선 꼴(SVG stroke-dasharray). 새 = 점선(dashed), 접힘·물려받음 = 점(dotted) */
export const DASHED = '5 3';
export const DOTTED = '1.5 3';

export interface StrokeStyle {
  className: string;
  width: number;
  dash: string | undefined;
}

/** 노드 테두리: already_present가 상태보다 먼저, 그다음 more, 상태(new·changed·existing) */
export function nodeStroke(node: Pick<GraphNodeView, 'kind' | 'status' | 'flags'>): StrokeStyle {
  if (node.flags.includes('already_present')) return { className: 'stroke-status-err', width: 2, dash: undefined };
  if (node.kind === 'more') return { className: 'stroke-outline', width: 1, dash: DOTTED };
  if (node.status === 'new') return { className: 'stroke-primary', width: 1.5, dash: DASHED };
  if (node.status === 'changed') return { className: 'stroke-status-review', width: 2, dash: undefined };
  return { className: 'stroke-slate-line', width: 1, dash: undefined };
}

/** 선 모양: 새 = 점선, 영향 = 굵은 실선, 기존 = 실선, 물려받음·접힘 보조선 = 점 */
export function edgeStroke(kind: DrawnEdgeKind, status: GraphStatus): StrokeStyle {
  if (kind === 'inherited' || kind === 'more') return { className: 'stroke-outline', width: 1, dash: DOTTED };
  if (status === 'new') return { className: 'stroke-primary', width: 1.5, dash: DASHED };
  if (status === 'changed') return { className: 'stroke-status-review', width: 2, dash: undefined };
  return { className: 'stroke-outline', width: 1, dash: undefined };
}

type PillTone = 'new' | 'changed' | 'present' | 'collision' | 'target';
const PILL: Record<PillTone, [box: string, text: string]> = {
  new: ['fill-primary stroke-primary', 'fill-on-primary'],
  changed: ['fill-status-review-soft stroke-status-review', 'fill-status-review'],
  present: ['fill-status-err stroke-status-err', 'fill-on-error'],
  collision: ['fill-status-err-soft stroke-status-err', 'fill-status-err'],
  target: ['fill-slate-ink stroke-slate-ink', 'fill-on-primary']
};

export interface PillSpec {
  tone: PillTone;
  text: string;
}

/** 상자 위 표식(왼쪽부터): 상태, 이미 있음, 충돌, 목표 */
export function nodePills(node: Pick<GraphNodeView, 'status' | 'flags'>): PillSpec[] {
  const out: PillSpec[] = [];
  const mark = STATUS_MARK[node.status];
  if (mark) out.push({ tone: node.status === 'new' ? 'new' : 'changed', text: mark });
  if (node.flags.includes('already_present')) out.push({ tone: 'present', text: FLAG_TEXT.already_present });
  if (node.flags.includes('collision')) out.push({ tone: 'collision', text: FLAG_TEXT.collision });
  if (node.flags.includes('target')) out.push({ tone: 'target', text: FLAG_TEXT.target });
  return out;
}

const PILL_H = 14;
const pillWidth = (text: string) => Array.from(text).length * 11 + 8;

/** 표식 줄. (x, y)는 첫 표식의 왼쪽 위 */
export function Pills({ pills, x, y }: { pills: PillSpec[]; x: number; y: number }) {
  let left = x;
  return (
    <g aria-hidden="true">
      {pills.map((p) => {
        const w = pillWidth(p.text);
        const at = left;
        left += w + 3;
        const [box, text] = PILL[p.tone];
        return (
          <g key={p.text} data-mark={p.text}>
            <rect x={at} y={y} width={w} height={PILL_H} rx={3} className={box} strokeWidth={1} />
            <text x={at + w / 2} y={y + 10.5} textAnchor="middle" className={`${text} font-body-sm`} fontSize={10} fontWeight={600}>{p.text}</text>
          </g>
        );
      })}
    </g>
  );
}

/** 검사 결과 표식(오른쪽 위 끝 기준): 오류 = 원, 경고 = 마름모, 안의 숫자는 건수 */
export function FindingMarks({ counts, right, y }: { counts: FindingCount; right: number; y: number }) {
  const marks: { kind: 'error' | 'warning'; n: number }[] = [];
  if (counts.warnings) marks.push({ kind: 'warning', n: counts.warnings });
  if (counts.errors) marks.push({ kind: 'error', n: counts.errors });
  return (
    <g aria-hidden="true">
      {marks.map((m, i) => {
        const c = right - 8 - i * 20;
        const mid = y;
        return m.kind === 'error' ? (
          <g key="error" data-finding="error">
            <circle cx={c} cy={mid} r={8} className="fill-status-err stroke-slate-paper" strokeWidth={1.5} />
            <text x={c} y={mid + 3.5} textAnchor="middle" className="fill-on-error font-label-sm" fontSize={10} fontWeight={700}>{m.n}</text>
          </g>
        ) : (
          <g key="warning" data-finding="warning">
            <polygon points={`${c},${mid - 9} ${c + 9},${mid} ${c},${mid + 9} ${c - 9},${mid}`} className="fill-status-review stroke-slate-paper" strokeWidth={1.5} />
            <text x={c} y={mid + 3.5} textAnchor="middle" className="fill-on-primary font-label-sm" fontSize={10} fontWeight={700}>{m.n}</text>
          </g>
        );
      })}
    </g>
  );
}
