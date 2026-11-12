// 검토 에이전트 칸 둘(KAN-128 2차, A-41): 시기별 자동 승인 비율(선)과 현재 성능(전체 누적). 숫자·비율은 서버 값을 그대로 그린다.
// 비율이 null이면(분모 0) 점을 찍지 않고 선을 끊는다.
import { useEffect, useState, type MouseEvent } from 'react';
import { getAgentStats } from '../../api/client';
import { ErrorBanner, Icon, asError, type ShownError } from '../../components/ui';
import type { AgentCurrentStats, AgentStatsView, AgentTrendPoint } from '../../contract.gen';
import { CHART_TITLE, FIGURE, LEGEND, PANEL, PANEL_HEAD, PANEL_TITLE, Segment } from './panelStyle';

type Unit = 'weekly' | 'monthly';

const VIEW_W = 560;
const VIEW_H = 230;
const LEFT = 40;
const RIGHT = 548;
const TOP = 18;
const BOTTOM = 196;
const TICKS = [0, 25, 50, 75, 100];

const percent = (rate: number) => `${Math.round(rate * 100)}%`;

/** 'YYYY-MM-DD' → 축 이름. 날짜 계산 없이 서버 값을 글자로만 옮긴다(시간대 영향을 받지 않게) */
export function periodLabel(start: string, unit: Unit): string {
  const [, month, day] = start.split('-');
  return unit === 'weekly' ? `${Number(month)}/${Number(day)}` : `${Number(month)}월`;
}

interface Segmented { x: number; y: number }

/** 비율이 있는 점끼리 이어진 구간들(null에서 선을 끊는다) */
function segments(points: (Segmented | null)[]): Segmented[][] {
  const out: Segmented[][] = [];
  let run: Segmented[] = [];
  for (const p of points) {
    if (p) run.push(p);
    else if (run.length) { out.push(run); run = []; }
  }
  if (run.length) out.push(run);
  return out;
}

interface Tip { i: number; x: number; y: number }

function TrendChart({ points, unit }: { points: AgentTrendPoint[]; unit: Unit }) {
  const [tip, setTip] = useState<Tip | null>(null);
  const width = RIGHT - LEFT;
  const height = BOTTOM - TOP;
  const xAt = (i: number) => (points.length === 1 ? LEFT + width / 2 : LEFT + (width * i) / (points.length - 1));
  const yAt = (pct: number) => BOTTOM - (height * pct) / 100;
  const step = points.length > 1 ? width / (points.length - 1) : width;
  const placed = points.map((p, i) => (p.auto_approval_rate === null ? null : { x: xAt(i), y: yAt(p.auto_approval_rate * 100) }));
  const runs = segments(placed);
  const at = (i: number, e: MouseEvent<SVGRectElement>) => {
    const box = e.currentTarget.ownerSVGElement?.parentElement?.getBoundingClientRect();
    setTip({ i, x: e.clientX - (box?.left ?? 0) + 14, y: e.clientY - (box?.top ?? 0) + 14 });
  };
  const name = (p: AgentTrendPoint) => `${periodLabel(p.period_start, unit)}${unit === 'weekly' ? ' 주' : ''}`;
  const shown = tip ? points[tip.i] : undefined;

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${VIEW_W} ${VIEW_H}`} role="group" aria-label="기간별 자동 승인 비율 선그래프" className="block w-full h-auto overflow-visible">
        {TICKS.map((v) => (
          <g key={v}>
            <line x1={LEFT} x2={RIGHT} y1={yAt(v)} y2={yAt(v)} strokeWidth={1} strokeDasharray={v === 0 ? undefined : "3 4"} className={v === 0 ? "stroke-slate-line" : "stroke-outline-variant/70"} />
            <text x={LEFT - 8} y={yAt(v) + 4} textAnchor="end" className="fill-outline font-body-sm tabular-nums" style={{ fontSize: 11 }}>{v}%</text>
          </g>
        ))}
        {points.map((p, i) => <text key={p.period_start} x={xAt(i)} y={BOTTOM + 18} textAnchor="middle" className="fill-outline font-body-sm tabular-nums" style={{ fontSize: 11 }}>{periodLabel(p.period_start, unit)}</text>)}
        {tip && <line x1={xAt(tip.i)} x2={xAt(tip.i)} y1={TOP} y2={BOTTOM} strokeWidth={1} className="stroke-outline" />}
        {runs.map((run) => {
          const first = run[0] as Segmented;
          const last = run[run.length - 1] as Segmented;
          const line = run.map((p, n) => `${n ? 'L' : 'M'}${p.x},${p.y}`).join('');
          return (
            <g key={first.x}>
              <path d={`${line}L${last.x},${BOTTOM}L${first.x},${BOTTOM}Z`} className="fill-primary-container/10" />
              <path d={line} fill="none" strokeWidth={2.5} strokeLinejoin="round" strokeLinecap="round" className="stroke-primary-container" />
            </g>
          );
        })}
        {points.map((p, i) => {
          const place = placed[i];
          if (!place || p.auto_approval_rate === null) return null;
          return (
            <g key={p.period_start}>
              <circle cx={place.x} cy={place.y} r={3.5} strokeWidth={2} className="fill-surface-container-lowest stroke-primary-container" />
              <text x={place.x} y={place.y - 10} textAnchor="middle" className="fill-on-surface font-body-sm tabular-nums" style={{ fontSize: 11, fontWeight: 600 }}>{percent(p.auto_approval_rate)}</text>
            </g>
          );
        })}
        {points.map((p, i) => (
          <rect key={p.period_start} x={xAt(i) - step / 2} y={TOP} width={step} height={height} fill="transparent" tabIndex={0} role="img"
            className="cursor-crosshair focus:outline-none"
            aria-label={p.auto_approval_rate === null ? `${name(p)} 판정 없음` : `${name(p)} 자동 승인 ${percent(p.auto_approval_rate)}, 판정 ${p.judged}건 중 에이전트 승인 ${p.agent_approved}건`}
            onMouseMove={(e) => at(i, e)} onMouseLeave={() => setTip(null)}
            onFocus={() => setTip({ i, x: 60, y: 20 })} onBlur={() => setTip(null)} />
        ))}
      </svg>
      {tip && shown && (
        <div role="tooltip" className="pointer-events-none absolute z-10 px-space-sm py-space-xs rounded-xl bg-on-surface text-on-primary shadow-float font-body-sm text-body-sm whitespace-nowrap"
          style={{ left: tip.x, top: tip.y }}>
          <div>{name(shown)}</div>
          <div>자동 승인 <b className="font-label-md tabular-nums">{shown.auto_approval_rate === null ? '-' : percent(shown.auto_approval_rate)}</b></div>
          <div>에이전트 승인 {shown.agent_approved} / 판정 {shown.judged}건</div>
        </div>
      )}
    </div>
  );
}

type StackItem = [label: string, count: number, bar: string];

function Stack({ title, items }: { title: string; items: StackItem[] }) {
  const all = items.reduce((s, [, n]) => s + n, 0);
  return (
    <div className="flex flex-col gap-1.5">
      <span className={CHART_TITLE}>{title}</span>
      <div className="flex h-3 rounded-full overflow-hidden bg-panel-head gap-px" aria-hidden="true">
        {items.filter(([, n]) => n > 0).map(([label, n, bar]) => <span key={label} title={`${label} ${n}건`} className={`block h-full ${bar}`} style={{ width: `${(n / all) * 100}%` }} />)}
      </div>
      <ul className={LEGEND}>
        {items.map(([label, n, bar]) => (
          <li key={label} className="inline-flex items-center gap-1.5">
            <i className={`inline-block w-2.5 h-2.5 rounded-full ${bar}`} />{label} <b className={FIGURE}>{n}</b>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Kpi({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="flex flex-col gap-0.5 min-w-0 px-3.5 py-3 rounded-xl bg-panel-head">
      <span className="font-body-md text-body-md text-on-surface-variant">{label}</span>
      <span className="font-headline-lg text-headline-lg text-on-surface tabular-nums">{value}</span>
      <span className="font-body-sm text-body-sm text-outline">{sub}</span>
    </div>
  );
}

function Current({ c }: { c: AgentCurrentStats }) {
  const approved = c.judged_new + c.judged_link;
  return (
    <>
      <div className="grid grid-cols-2 gap-2.5">
        <Kpi label="자동 승인 비율" value={c.auto_approval_rate === null ? '-' : percent(c.auto_approval_rate)} sub={`에이전트 승인 ${approved} / 판정 ${c.judged_total}건`} />
        <Kpi label="일치율" value={c.match_rate === null ? '-' : `${(c.match_rate * 100).toFixed(1)}%`} sub={`일치 ${c.match} / (일치 ${c.match} + 심각한 불일치 ${c.serious_mismatch})`} />
      </div>
      <Stack title="판정 나눔" items={[['신규 판정', c.judged_new, 'bg-status-ok'], ['연결 판정', c.judged_link, 'bg-primary-container'], ['사람 검토 판정', c.judged_human, 'bg-status-review']]} />
      <Stack title="에이전트 승인 판정 vs 담당자 첫 결정" items={[['일치', c.match, 'bg-status-ok'], ['심각한 불일치', c.serious_mismatch, 'bg-status-err'], ['참고', c.note, 'bg-outline-variant'], ['자동 등록', c.auto_registered, 'bg-status-proc'], ['결정 전', c.approved_pending, 'bg-surface-container']]} />
      <Stack title="사람 검토 판정의 결과" items={[['사람 검토 맞음', c.human_ok, 'bg-status-review'], ['놓친 후보', c.missed, 'bg-status-review/50'], ['결정 전', c.human_pending, 'bg-surface-container']]} />
    </>
  );
}

export default function AgentPanels({ refreshKey }: { refreshKey: number }) {
  const [unit, setUnit] = useState<Unit>('weekly');
  const [data, setData] = useState<AgentStatsView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    getAgentStats() // A-41
      .then((v) => { if (live) setData(v); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [refreshKey]);

  return (
    <>
      <section aria-labelledby="dash-trend" className={PANEL}>
        <header className={PANEL_HEAD}>
          <h2 id="dash-trend" className={PANEL_TITLE}><Icon name="monitoring" className="text-primary-container" />검토 에이전트 · 시기별 성능</h2>
          <Segment label="묶는 단위" value={unit} onChange={setUnit} options={[['weekly', '주별'], ['monthly', '월별']]} />
        </header>
        <div className="p-space-md flex flex-col gap-space-md">
          <ErrorBanner error={error} />
          {data && (<>
            <span className="inline-flex items-center gap-1.5 font-body-sm text-body-sm text-on-surface-variant">
              <i className="inline-block w-3.5 border-t-[2.5px] border-primary-container" />자동 승인 비율
            </span>
            <TrendChart points={data[unit]} unit={unit} />
          </>)}
        </div>
      </section>
      <section aria-labelledby="dash-agent" className={PANEL}>
        <header className={PANEL_HEAD}>
          <h2 id="dash-agent" className={PANEL_TITLE}><Icon name="smart_toy" className="text-primary-container" />검토 에이전트 · 현재 성능</h2>
        </header>
        <div className="p-space-md flex flex-col gap-space-md">
          <ErrorBanner error={error} />
          {data && <Current c={data.current} />}
        </div>
      </section>
    </>
  );
}
