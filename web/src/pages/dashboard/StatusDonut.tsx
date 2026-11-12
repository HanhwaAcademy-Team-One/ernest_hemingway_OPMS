// 상태 비율 도넛(KAN-128). 서버가 준 상태별 건수(A-39)를 그대로 비율로 그린다. 0건인 상태는 조각이 없다.
// 조각에 마우스를 올리면(키보드 초점도) 마우스 옆에 상태·건수·비율이 뜨고, 누르면(Enter·Space도) 그 상태의 목록으로 간다.
// 목록 화면이 필터로 받지 않는 상태(to가 null)는 눌러도 가지 않는다.
import { useState, type KeyboardEvent, type MouseEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { CHART_TITLE, FIGURE, LEGEND } from './panelStyle';

export interface DonutSlice {
  key: string;
  label: string;
  count: number;
  stroke: string; // Tailwind stroke-* 클래스(토큰 색)
  to: string | null; // 누르면 갈 주소. null이면 가지 않는다
}

// 고리는 얇게(14, 올리면 18) 두고 조각 사이에 작은 틈(GAP)을 둔다. 굵은 고리는 선 그래프·막대보다 훨씬 무겁게 보였다
const R = 66;
const C = 2 * Math.PI * R;
const WIDTH = 14; // 올린 조각은 hover·focus 클래스에서 18
const GAP = 2.5;
const pct = (n: number, total: number) => (total ? (n / total) * 100 : 0);

interface Tip { slice: DonutSlice; x: number; y: number }

export default function StatusDonut({ title, slices, total, centerLabel, linkName }:
  { title: string; slices: DonutSlice[]; total: number; centerLabel: string; linkName: string }) {
  const navigate = useNavigate();
  const [tip, setTip] = useState<Tip | null>(null);
  let offset = 0;
  const shown = slices.filter((s) => s.count > 0);
  const gap = shown.length > 1 ? GAP : 0;
  const arcs = shown.map((s) => {
    const len = (C * s.count) / total;
    const arc = { slice: s, len: Math.max(len - gap, 0.5), offset: offset + gap / 2 };
    offset += len;
    return arc;
  });
  const at = (slice: DonutSlice, e: MouseEvent<SVGCircleElement>) => {
    const box = e.currentTarget.ownerSVGElement?.parentElement?.getBoundingClientRect();
    setTip({ slice, x: e.clientX - (box?.left ?? 0) + 14, y: e.clientY - (box?.top ?? 0) + 14 });
  };
  const go = (s: DonutSlice) => { if (s.to) navigate(s.to); };
  const onKey = (s: DonutSlice) => (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(s); }
  };
  const describe = (s: DonutSlice) => `${s.label} ${s.count}건 ${pct(s.count, total).toFixed(1)}%`;

  return (
    <figure className="m-0 flex flex-col items-center gap-space-sm min-w-0 px-space-sm pt-space-sm pb-space-sm rounded-xl bg-panel-head">
      <div className="relative">
        <svg width={176} height={176} viewBox="0 0 168 168" role="group" aria-label={`${title} 비율`} className="block max-w-full h-auto">
          <circle cx={84} cy={84} r={R} fill="none" strokeWidth={WIDTH} className="stroke-surface-container" />
          {arcs.map(({ slice, len, offset: off }) => (
            <circle key={slice.key} cx={84} cy={84} r={R} fill="none" strokeWidth={WIDTH}
              strokeDasharray={`${len} ${C - len}`} strokeDashoffset={-off} transform="rotate(-90 84 84)"
              className={`${slice.stroke} ${slice.to ? 'cursor-pointer' : ''} transition-[stroke-width] hover:[stroke-width:18] focus:[stroke-width:18] focus:outline-none`}
              tabIndex={0} role={slice.to ? 'link' : 'img'} aria-label={slice.to ? `${describe(slice)}, ${linkName}에서 보기` : describe(slice)}
              onMouseMove={(e) => at(slice, e)} onMouseLeave={() => setTip(null)}
              onFocus={() => setTip({ slice, x: 150, y: 10 })} onBlur={() => setTip(null)}
              onClick={() => go(slice)} onKeyDown={onKey(slice)} />
          ))}
          <text x={84} y={84} textAnchor="middle" className="fill-on-surface font-headline-lg tabular-nums" style={{ fontSize: 28, fontWeight: 700 }}>{total}</text>
          <text x={84} y={103} textAnchor="middle" className="fill-outline font-body-sm" style={{ fontSize: 12 }}>{centerLabel}</text>
        </svg>
        {tip && (
          <div role="tooltip" className="pointer-events-none absolute z-10 px-space-sm py-space-xs rounded-xl bg-on-surface text-on-primary shadow-float font-body-sm text-body-sm whitespace-nowrap"
            style={{ left: tip.x, top: tip.y }}>
            <div>{tip.slice.label}</div>
            <div><b className="font-label-md tabular-nums">{tip.slice.count}건</b> · <b className="font-label-md tabular-nums">{pct(tip.slice.count, total).toFixed(1)}%</b></div>
            {tip.slice.to && <div className="opacity-70">눌러서 {linkName}에서 보기</div>}
          </div>
        )}
      </div>
      <figcaption className={`text-center ${CHART_TITLE}`}>{title}</figcaption>
      {/* 범례: 막대 그래프와 같은 모양(점 + 이름 + 값). 점은 조각과 같은 stroke 토큰 색의 작은 원이다 */}
      <ul aria-label={`${title} 범례`} className={`justify-center ${LEGEND}`}>
        {shown.map((s) => (
          <li key={s.key} className="inline-flex items-center gap-1.5">
            <svg width={10} height={10} viewBox="0 0 10 10" aria-hidden="true"><circle cx={5} cy={5} r={2.5} fill="none" strokeWidth={5} className={s.stroke} /></svg>
            {s.label} <b className={FIGURE}>{s.count}</b>
          </li>
        ))}
      </ul>
    </figure>
  );
}
