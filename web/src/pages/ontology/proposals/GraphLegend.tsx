// 제안 관계 그래프의 범례(CR-010 5.2절). 그래프와 같은 조각(graphParts)으로 상자·선·표식을 그려 모양과 글자로 뜻을 보인다.
import { FindingMarks, Pills, edgeStroke, nodePills, nodeStroke } from './graphParts';
import type { GraphNodeView } from '../../../contract.gen';

type Sample = Pick<GraphNodeView, 'kind' | 'status' | 'flags'>;

const NODE_SAMPLES: { key: string; sample: Sample; text: string }[] = [
  { key: 'new', sample: { kind: 'class', status: 'new', flags: [] }, text: "새 요소(점선 테두리, '새' 표식)" },
  { key: 'changed', sample: { kind: 'class', status: 'changed', flags: [] }, text: "제안 때문에 바뀌는 기존 요소(굵은 테두리, '영향' 표식)" },
  { key: 'existing', sample: { kind: 'class', status: 'existing', flags: [] }, text: '기존 문맥(가는 실선)' },
  { key: 'present', sample: { kind: 'property', status: 'existing', flags: ['already_present'] }, text: "제안했지만 이미 있는 코드('이미 있음' 표식)" },
  { key: 'collision', sample: { kind: 'term', status: 'existing', flags: ['collision'] }, text: "표기 충돌('충돌' 표식)" },
  { key: 'target', sample: { kind: 'class', status: 'new', flags: ['target'] }, text: "목표 클래스('목표' 표식)" },
  { key: 'more', sample: { kind: 'more', status: 'existing', flags: [] }, text: "접힌 기존 항목(점 테두리, '외 n개')" }
];

const LINE_SAMPLES: { key: string; dash: string | undefined; className: string; width: number; text: string }[] = [
  { key: 'new', ...edgeStroke('declares', 'new'), text: '새 관계(점선)' },
  { key: 'changed', ...edgeStroke('key_property', 'changed'), text: '영향받는 관계(굵은 실선)' },
  { key: 'existing', ...edgeStroke('subclass_of', 'existing'), text: '기존 관계(실선)' },
  { key: 'inherited', ...edgeStroke('inherited', 'existing'), text: '물려받은 속성·접힌 항목(점)' }
];

function NodeSample({ sample }: { sample: Sample }) {
  const s = nodeStroke(sample);
  return (
    <svg width={64} height={30} viewBox="0 0 64 30" aria-hidden="true" className="shrink-0">
      <rect x={2} y={9} width={58} height={18} rx={3} className={`fill-slate-paper ${s.className}`} strokeWidth={s.width} strokeDasharray={s.dash} />
      <Pills pills={nodePills(sample)} x={5} y={2} />
    </svg>
  );
}

/** 그래프 범례. 모양·선·검사 표식의 뜻을 글로 함께 적는다 */
export function GraphLegend() {
  return (
    <section aria-label="그래프 범례" className="flex flex-col gap-space-sm p-space-md rounded-xl bg-surface-container-lowest border border-slate-line">
      <h3 className="font-body-md-bold text-body-md-bold text-on-surface">범례</h3>
      <ul className="grid grid-cols-1 md:grid-cols-2 gap-x-space-lg gap-y-space-xs font-body-sm text-body-sm text-on-surface">
        {NODE_SAMPLES.map(({ key, sample, text }) => (
          <li key={`node-${key}`} className="flex items-center gap-space-sm"><NodeSample sample={sample} /><span>{text}</span></li>
        ))}
        {LINE_SAMPLES.map(({ key, dash, className, width, text }) => (
          <li key={`line-${key}`} className="flex items-center gap-space-sm">
            <svg width={64} height={30} viewBox="0 0 64 30" aria-hidden="true" className="shrink-0">
              <path d="M 2 15 H 60" fill="none" className={className} strokeWidth={width} strokeDasharray={dash} />
            </svg>
            <span>{text}</span>
          </li>
        ))}
        <li className="flex items-center gap-space-sm">
          <svg width={64} height={30} viewBox="0 0 64 30" aria-hidden="true" className="shrink-0">
            <FindingMarks counts={{ errors: 1, warnings: 0 }} right={40} y={15} />
          </svg>
          <span>검사 오류 건수(원)</span>
        </li>
        <li className="flex items-center gap-space-sm">
          <svg width={64} height={30} viewBox="0 0 64 30" aria-hidden="true" className="shrink-0">
            <FindingMarks counts={{ errors: 0, warnings: 1 }} right={40} y={15} />
          </svg>
          <span>검사 경고 건수(마름모)</span>
        </li>
      </ul>
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        차선을 넘는 관계(속성·개념·표기)는 고른 노드에 걸린 것만 곡선으로 그립니다. 같은 내용은 표 보기에서도 볼 수 있습니다.
      </p>
    </section>
  );
}

export default GraphLegend;
