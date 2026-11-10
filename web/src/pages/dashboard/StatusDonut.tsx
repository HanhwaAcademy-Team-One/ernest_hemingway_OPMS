// 상태 비율 도넛(KAN-128). 서버가 준 상태별 건수(A-39)를 그대로 비율로 그린다. 0건인 상태는 조각이 없다.
// 조각에 마우스를 올리면(키보드 초점도) 마우스 옆에 상태·건수·비율이 뜨고, 누르면(Enter·Space도) 그 상태의 목록으로 간다.
// 목록 화면이 필터로 받지 않는 상태(to가 null)는 눌러도 가지 않는다.
import { useState, type KeyboardEvent, type MouseEvent } from 'react';
import { useNavigate } from 'react-router-dom';

export interface DonutSlice {
  key: string;
  label: string;
  count: number;
  stroke: string; // Tailwind stroke-* 클래스(토큰 색)
  to: string | null; // 누르면 갈 주소. null이면 가지 않는다
}

const R = 62;
const C = 2 * Math.PI * R;
const WIDTH = 22;
const pct = (n: number, total: number) => (total ? (n / total) * 100 : 0);

interface Tip { slice: DonutSlice; x: number; y: number }

export default function StatusDonut({ title, source, slices, total, centerLabel, linkName }:
  { title: string; source: string; slices: DonutSlice[]; total: number; centerLabel: string; linkName: string }) {
  const navigate = useNavigate();
  const [tip, setTip] = useState<Tip | null>(null);
  let offset = 0;
  const arcs = slices.filter((s) => s.count > 0).map((s) => {
    const len = (C * s.count) / total;
    const arc = { slice: s, len, offset };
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
        <svg width={190} height={190} viewBox="0 0 168 168" role="group" aria-label={`${title} 비율`} className="block max-w-full h-auto">
          <circle cx={84} cy={84} r={R} fill="none" strokeWidth={WIDTH} className="stroke-surface-container" />
          {arcs.map(({ slice, len, offset: off }) => (
            <circle key={slice.key} cx={84} cy={84} r={R} fill="none" strokeWidth={WIDTH}
              strokeDasharray={`${len} ${C - len}`} strokeDashoffset={-off} transform="rotate(-90 84 84)"
              className={`${slice.stroke} ${slice.to ? 'cursor-pointer' : ''} transition-[stroke-width] hover:[stroke-width:28] focus:[stroke-width:28] focus:outline-none`}
              tabIndex={0} role={slice.to ? 'link' : 'img'} aria-label={slice.to ? `${describe(slice)}, ${linkName}에서 보기` : describe(slice)}
              onMouseMove={(e) => at(slice, e)} onMouseLeave={() => setTip(null)}
              onFocus={() => setTip({ slice, x: 150, y: 10 })} onBlur={() => setTip(null)}
              onClick={() => go(slice)} onKeyDown={onKey(slice)} />
          ))}
          <text x={84} y={82} textAnchor="middle" className="fill-on-surface font-label-md" style={{ fontSize: 26, fontWeight: 700 }}>{total}</text>
          <text x={84} y={102} textAnchor="middle" className="fill-outline" style={{ fontSize: 12 }}>{centerLabel}</text>
        </svg>
        {tip && (
          <div role="tooltip" className="pointer-events-none absolute z-10 px-space-sm py-space-xs rounded-xl bg-on-surface text-on-primary shadow-float font-body-sm text-body-sm whitespace-nowrap"
            style={{ left: tip.x, top: tip.y }}>
            <div>{tip.slice.label}</div>
            <div><b>{tip.slice.count}건</b> · <b>{pct(tip.slice.count, total).toFixed(1)}%</b></div>
            {tip.slice.to && <div className="opacity-70 font-label-sm text-label-sm">눌러서 {linkName}에서 보기</div>}
          </div>
        )}
      </div>
      <figcaption className="flex flex-col items-center gap-0.5 text-center">
        <span className="font-body-md-bold text-body-md-bold text-on-surface">{title}</span>
        <span className="font-label-sm text-label-sm text-outline">{source}</span>
      </figcaption>
    </figure>
  );
}
