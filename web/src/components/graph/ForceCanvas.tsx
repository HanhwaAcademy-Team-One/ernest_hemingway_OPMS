// 힘 기반 그래프의 공용 캔버스(KAN-128 대시보드에서 뽑음, KAN-133). 원을 끌면 다른 원이 밀려나고(d3-force), 놓은 원은 그 자리에 고정된다.
// 빈 곳을 끌어 화면을 옮기고, 휠·단추로 확대·축소한다. 노드와 선의 모양은 부르는 화면이 그린다.
// 확대 배율·화면 위치·고정한 노드는 그래프마다 따로 가진다.
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react';
import { Icon } from '../ui';
import { liveSimulation, type ForceLink, type ForceNode, type ForceTuning, type LiveSimulation } from './forceLayout';

const DEFAULT_HEIGHT = 520;
const ZOOM_MIN = 0.3;
const ZOOM_MAX = 3;
const ZOOM_STEP = 1.2;
const WHEEL_STEP = 1.12;
const FALLBACK_WIDTH = 800; // 크기를 잴 수 없을 때(그리기 전·테스트 환경)
const PAD = 40;
const DRAG_HEAT = 0.3; // 끄는 동안의 시뮬레이션 활성도(alpha). 클수록 다른 원이 크게 움직인다

interface Camera { zoom: number; x: number; y: number }
type Drag = { kind: 'node'; id: string; moved: boolean } | { kind: 'pan'; sx: number; sy: number; moved: boolean };

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

export interface ForceCanvasProps<N extends ForceNode, L extends ForceLink> {
  /** settle로 자리를 잡은 노드. 시뮬레이션이 이 객체의 좌표를 직접 바꾼다 */
  nodes: N[];
  links: L[];
  /** 렌더마다 새로 만들지 않는 값을 넘긴다(바뀌면 시뮬레이션을 다시 만든다) */
  tuning: ForceTuning<L>;
  label: string;
  describedBy?: string;
  /** 노드의 g 요소에서 id를 담은 속성 이름 */
  nodeAttr?: string;
  height?: number;
  defs?: ReactNode;
  renderLinks: (byId: ReadonlyMap<string, N>, zoom: number) => ReactNode;
  renderNodes: (zoom: number) => ReactNode;
  /** 끌지 않고 누른 노드의 id, 빈 곳이면 null */
  onTap: (id: string | null) => void;
  /** 그래프 위쪽에 띄우는 범례·체크박스 */
  overlay?: ReactNode;
}

export default function ForceCanvas<N extends ForceNode, L extends ForceLink>({
  nodes, links, tuning, label, describedBy, nodeAttr = 'data-node', height = DEFAULT_HEIGHT, defs, renderLinks, renderNodes, onTap, overlay
}: ForceCanvasProps<N, L>) {
  const [camera, setCamera] = useState<Camera>({ zoom: 1, x: FALLBACK_WIDTH / 2, y: height / 2 });
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<Drag | null>(null);
  const [, redraw] = useState(0);
  const sim = useRef<LiveSimulation<N> | null>(null);

  useEffect(() => {
    const live = liveSimulation(nodes, links, tuning);
    live.on('tick', () => redraw((n) => n + 1));
    sim.current = live;
    return () => { live.stop(); sim.current = null; };
  }, [nodes, links, tuning]);
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);

  const fit = useCallback(() => {
    const box = svgRef.current?.getBoundingClientRect();
    const w = box && box.width > 0 ? box.width : FALLBACK_WIDTH;
    const h = box && box.height > 0 ? box.height : height;
    if (!nodes.length) return;
    const xs = nodes.flatMap((n) => [n.x - n.r, n.x + n.r]);
    const ys = nodes.flatMap((n) => [n.y - n.r, n.y + n.r]);
    const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const zoom = Math.min(2, Math.max(ZOOM_MIN, Math.min((w - PAD) / (maxX - minX || 1), (h - PAD * 1.8) / (maxY - minY || 1))));
    setCamera({ zoom, x: w / 2 - (zoom * (minX + maxX)) / 2, y: (h + PAD * 0.8) / 2 - (zoom * (minY + maxY)) / 2 });
  }, [nodes, height]);
  useEffect(() => { fit(); }, [fit]);

  // 휠 확대는 기본 동작(화면 스크롤)을 막아야 해서 passive가 아닌 리스너로 단다
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const b = svg.getBoundingClientRect();
      const mx = e.clientX - b.left;
      const my = e.clientY - b.top;
      setCamera((v) => {
        const zoom = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.zoom * (e.deltaY < 0 ? WHEEL_STEP : 1 / WHEEL_STEP)));
        return { zoom, x: mx - ((mx - v.x) * zoom) / v.zoom, y: my - ((my - v.y) * zoom) / v.zoom };
      });
    };
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, []);

  const zoomBy = (f: number) => setCamera((v) => ({ ...v, zoom: Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.zoom * f)) }));
  const toWorld = (e: ReactPointerEvent) => {
    const b = svgRef.current?.getBoundingClientRect();
    return { x: (e.clientX - (b?.left ?? 0) - camera.x) / camera.zoom, y: (e.clientY - (b?.top ?? 0) - camera.y) / camera.zoom };
  };
  const onDown = (e: ReactPointerEvent<SVGSVGElement>) => {
    const id = (e.target as Element).closest(`[${nodeAttr}]`)?.getAttribute(nodeAttr);
    drag.current = id ? { kind: 'node', id, moved: false } : { kind: 'pan', sx: e.clientX - camera.x, sy: e.clientY - camera.y, moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    if (!d) return;
    const started = !d.moved;
    d.moved = true;
    if (d.kind === 'pan') { setCamera((v) => ({ ...v, x: e.clientX - d.sx, y: e.clientY - d.sy })); return; }
    const node = byId.get(d.id);
    if (!node) return;
    const p = toWorld(e);
    Object.assign(node, { x: p.x, y: p.y, fx: p.x, fy: p.y }); // fx·fy: 끄는 원의 자리를 고정해 다른 원만 움직이게 한다
    if (started && !reducedMotion()) sim.current?.alpha(DRAG_HEAT).alphaTarget(DRAG_HEAT).restart();
    redraw((n) => n + 1);
  };
  const cool = () => { sim.current?.alphaTarget(0); }; // 천천히 멈춘다. 놓은 원은 fx·fy가 남아 그 자리에 머문다
  const onUp = (e: ReactPointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    drag.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    if (d && !d.moved) onTap(d.kind === 'node' ? d.id : null);
    if (d?.kind === 'node' && d.moved) cool();
  };

  return (
    <div className="relative min-w-0" style={{ height }}>
      <svg ref={svgRef} role="group" aria-label={label} aria-describedby={describedBy} className="block w-full h-full cursor-grab active:cursor-grabbing touch-none select-none"
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={() => { drag.current = null; cool(); }}>
        {defs && <defs>{defs}</defs>}
        <g transform={`translate(${camera.x},${camera.y}) scale(${camera.zoom})`}>
          {renderLinks(byId, camera.zoom)}
          {renderNodes(camera.zoom)}
        </g>
      </svg>
      {overlay && <div className="absolute top-space-sm left-space-sm right-space-sm flex flex-wrap items-center gap-space-xs pointer-events-none">{overlay}</div>}
      <div className="absolute right-space-sm bottom-space-sm flex flex-col gap-1">
        <ZoomButton label="확대" onClick={() => zoomBy(ZOOM_STEP)}>+</ZoomButton>
        <ZoomButton label="축소" onClick={() => zoomBy(1 / ZOOM_STEP)}>−</ZoomButton>
        <ZoomButton label="화면에 맞추기" onClick={fit}><Icon name="fit_screen" size={16} /></ZoomButton>
      </div>
    </div>
  );
}

/** 그래프 위에 띄우는 범례·체크박스 한 칸 */
export function GraphPill({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 h-[26px] px-2.5 rounded-full border border-glass-edge bg-white/85 shadow-hl font-label-sm text-label-sm text-on-surface pointer-events-auto">
      {children}
    </span>
  );
}

function ZoomButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} onClick={onClick}
      className="w-8 h-8 rounded-xl border border-slate-line/60 bg-white/85 shadow-hl flex items-center justify-center text-on-surface hover:bg-white">
      {children}
    </button>
  );
}
