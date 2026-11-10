// 대시보드 온톨로지 그래프(KAN-128, Neo4j Browser 방식). 원을 끌어 옮기고, 빈 곳을 끌어 화면을 옮기고, 휠·단추로 확대·축소하고,
// 원을 누르면(Enter·Space도) 이어진 원만 진하게 하고 오른쪽 칸에 정보를 보인다. 값은 모두 A-31·A-15 서버 값이다.
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { OntologySchemaView } from '../../contract.gen';
import { Icon } from '../../components/ui';
import { buildModel, classId, layout, neighbors, propId, type GraphNode } from './graphModel';

const HEIGHT = 520;
const ZOOM_MIN = 0.3;
const ZOOM_MAX = 3;
const ZOOM_STEP = 1.2;
const WHEEL_STEP = 1.12;
const FALLBACK_WIDTH = 800; // 크기를 잴 수 없을 때(그리기 전·테스트 환경)
const PAD = 40;

interface View { zoom: number; x: number; y: number }
type Drag = { kind: 'node'; id: string; moved: boolean } | { kind: 'pan'; sx: number; sy: number; moved: boolean };

const short = (t: string, r: number) => {
  const max = Math.max(2, Math.floor((r * 1.9) / 10));
  return t.length > max ? `${t.slice(0, max)}…` : t;
};

export default function OntologyGraph({ schema, parts }: { schema: OntologySchemaView; parts: Map<string, number> }) {
  const model = useMemo(() => buildModel(schema), [schema]);
  const [showProps, setShowProps] = useState(true);
  const [showLabels, setShowLabels] = useState(true);
  const base = useMemo(() => layout(model, showProps), [model, showProps]);
  const [moved, setMoved] = useState<Record<string, { x: number; y: number }>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const [view, setView] = useState<View>({ zoom: 1, x: FALLBACK_WIDTH / 2, y: HEIGHT / 2 });
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<Drag | null>(null);

  const nodes = useMemo(() => base.nodes.map((n) => (moved[n.id] ? { ...n, ...moved[n.id] } : n)), [base, moved]);
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const near = useMemo(() => (selected ? neighbors(base.links, selected) : null), [base, selected]);

  const fit = useCallback(() => {
    const box = svgRef.current?.getBoundingClientRect();
    const w = box && box.width > 0 ? box.width : FALLBACK_WIDTH;
    const h = box && box.height > 0 ? box.height : HEIGHT;
    if (!base.nodes.length) return;
    const xs = base.nodes.flatMap((n) => [n.x - n.r, n.x + n.r]);
    const ys = base.nodes.flatMap((n) => [n.y - n.r, n.y + n.r]);
    const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const zoom = Math.min(2, Math.max(ZOOM_MIN, Math.min((w - PAD) / (maxX - minX || 1), (h - PAD * 1.8) / (maxY - minY || 1))));
    setView({ zoom, x: w / 2 - (zoom * (minX + maxX)) / 2, y: (h + PAD * 0.8) / 2 - (zoom * (minY + maxY)) / 2 });
  }, [base]);
  useEffect(() => { setMoved({}); fit(); }, [fit]);
  useEffect(() => { if (selected && !byId.has(selected)) setSelected(null); }, [byId, selected]);

  // 휠 확대는 기본 동작(화면 스크롤)을 막아야 해서 passive가 아닌 리스너로 단다
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const b = svg.getBoundingClientRect();
      const mx = e.clientX - b.left;
      const my = e.clientY - b.top;
      setView((v) => {
        const zoom = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.zoom * (e.deltaY < 0 ? WHEEL_STEP : 1 / WHEEL_STEP)));
        return { zoom, x: mx - ((mx - v.x) * zoom) / v.zoom, y: my - ((my - v.y) * zoom) / v.zoom };
      });
    };
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, []);

  const zoomBy = (f: number) => setView((v) => ({ ...v, zoom: Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.zoom * f)) }));
  const toWorld = (e: ReactPointerEvent) => {
    const b = svgRef.current?.getBoundingClientRect();
    return { x: (e.clientX - (b?.left ?? 0) - view.x) / view.zoom, y: (e.clientY - (b?.top ?? 0) - view.y) / view.zoom };
  };
  const onDown = (e: ReactPointerEvent<SVGSVGElement>) => {
    const id = (e.target as Element).closest('[data-node]')?.getAttribute('data-node');
    drag.current = id ? { kind: 'node', id, moved: false } : { kind: 'pan', sx: e.clientX - view.x, sy: e.clientY - view.y, moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    if (!d) return;
    d.moved = true;
    if (d.kind === 'pan') setView((v) => ({ ...v, x: e.clientX - d.sx, y: e.clientY - d.sy }));
    else { const p = toWorld(e); setMoved((m) => ({ ...m, [d.id]: p })); }
  };
  const onUp = (e: ReactPointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    drag.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    if (d && !d.moved) setSelected(d.kind === 'node' ? d.id : null);
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_300px] rounded-xl border border-on-surface/[0.07] overflow-hidden bg-panel-head">
      <div className="relative min-w-0" style={{ height: HEIGHT }}>
        <svg ref={svgRef} role="group" aria-label="온톨로지 클래스와 속성 그래프" className="block w-full h-full cursor-grab active:cursor-grabbing touch-none select-none"
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={() => { drag.current = null; }}>
          <g transform={`translate(${view.x},${view.y}) scale(${view.zoom})`}>
            {base.links.map((l) => {
              const a = byId.get(l.source);
              const b = byId.get(l.target);
              if (!a || !b) return null;
              const dx = b.x - a.x;
              const dy = b.y - a.y;
              const d = Math.hypot(dx, dy) || 1;
              const dim = !!selected && l.source !== selected && l.target !== selected;
              const cls = l.kind === 'subclass' ? 'stroke-primary-container' : 'stroke-outline-variant';
              return (
                <g key={`${l.source}>${l.target}`} className={dim ? 'opacity-10' : ''}>
                  <line x1={a.x + (dx / d) * a.r} y1={a.y + (dy / d) * a.r} x2={b.x - (dx / d) * b.r} y2={b.y - (dy / d) * b.r}
                    strokeWidth={l.kind === 'subclass' ? 2 : 1.3} strokeDasharray={l.kind === 'property' && !l.required ? '4 3' : undefined} className={cls} />
                  {showLabels && (
                    <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 3} textAnchor="middle" className="fill-outline" style={{ fontSize: 8.5 }}>
                      {l.kind === 'subclass' ? 'SUBCLASS_OF' : 'HAS_PROPERTY'}
                    </text>
                  )}
                </g>
              );
            })}
            {nodes.map((n) => <NodeMark key={n.id} n={n} selected={selected === n.id} dim={!!near && !near.has(n.id)} onPick={() => setSelected(n.id)} />)}
          </g>
        </svg>
        <div className="absolute top-space-sm left-space-sm right-space-sm flex flex-wrap items-center gap-space-xs pointer-events-none">
          <Pill><span className="w-2.5 h-2.5 rounded-full bg-secondary" />클래스</Pill>
          <Pill><span className="w-2.5 h-2.5 rounded-full bg-primary-container" />리프 클래스</Pill>
          <Pill><span className="w-2.5 h-2.5 rounded-full bg-status-review-soft border border-status-review" />속성</Pill>
          <label className="pointer-events-auto cursor-pointer"><Pill>
            <input type="checkbox" checked={showProps} onChange={(e) => setShowProps(e.target.checked)} className="m-0 accent-primary-container" /> 속성 보이기
          </Pill></label>
          <label className="pointer-events-auto cursor-pointer"><Pill>
            <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} className="m-0 accent-primary-container" /> 관계 이름
          </Pill></label>
        </div>
        <div className="absolute right-space-sm bottom-space-sm flex flex-col gap-1">
          <ZoomButton label="확대" onClick={() => zoomBy(ZOOM_STEP)}>+</ZoomButton>
          <ZoomButton label="축소" onClick={() => zoomBy(1 / ZOOM_STEP)}>−</ZoomButton>
          <ZoomButton label="화면에 맞추기" onClick={fit}><Icon name="fit_screen" size={16} /></ZoomButton>
        </div>
      </div>
      <aside aria-label="고른 원의 정보" aria-live="polite"
        className="bg-surface-container-lowest border-t lg:border-t-0 lg:border-l border-on-surface/[0.07] p-space-md flex flex-col gap-space-sm overflow-y-auto min-w-0 lg:max-h-[520px]">
        <Info schema={schema} parts={parts} selected={selected} onPick={setSelected} />
      </aside>
    </div>
  );
}

function NodeMark({ n, selected, dim, onPick }: { n: GraphNode; selected: boolean; dim: boolean; onPick: () => void }) {
  const fill = n.kind === 'property' ? 'fill-status-review-soft stroke-status-review' : n.leaf ? 'fill-primary-container stroke-primary' : 'fill-secondary stroke-on-secondary-container';
  const text = n.kind === 'property' ? 'fill-on-surface' : 'fill-on-primary';
  return (
    <g data-node={n.id} transform={`translate(${n.x},${n.y})`} tabIndex={0} role="button"
      aria-label={`${n.kind === 'class' ? '클래스' : '속성'} ${n.label} ${n.code}`} aria-pressed={selected}
      className={`cursor-pointer focus:outline-none ${dim ? 'opacity-25' : ''}`}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(); } }}>
      <circle r={n.r} strokeWidth={selected ? 3.5 : 2} className={selected ? `${fill} !stroke-on-surface` : fill} />
      <text textAnchor="middle" dominantBaseline="central" className={`${text} pointer-events-none`} style={{ fontSize: 10, fontWeight: 600 }}>{short(n.label, n.r)}</text>
      <title>{`${n.label} (${n.code})`}</title>
    </g>
  );
}

function Pill({ children }: { children: ReactNode }) {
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

const Chip = ({ children, onClick }: { children: ReactNode; onClick?: () => void }) => {
  const cls = 'inline-flex items-center px-space-xs py-0.5 rounded-lg bg-panel-head font-label-sm text-label-sm text-on-surface';
  return onClick ? <button type="button" onClick={onClick} className={`${cls} hover:bg-surface-container`}>{children}</button> : <span className={cls}>{children}</span>;
};

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-on-surface-variant">{term}</dt>
      <dd className="m-0 min-w-0 break-words">{children}</dd>
    </>
  );
}

function Info({ schema, parts, selected, onPick }:
  { schema: OntologySchemaView; parts: Map<string, number>; selected: string | null; onPick: (id: string) => void }) {
  const cls = selected?.startsWith('c:') ? schema.classes.find((c) => classId(c.code) === selected) : undefined;
  const prop = selected?.startsWith('p:') ? schema.properties.find((p) => propId(p.key) === selected) : undefined;
  const label = (code: string) => schema.classes.find((c) => c.code === code)?.label ?? code;
  const propLabel = (key: string) => schema.properties.find((p) => p.key === key)?.label ?? key;
  const dl = 'grid grid-cols-[max-content_minmax(0,1fr)] gap-x-space-sm gap-y-1 m-0 font-body-sm text-body-sm';
  const h4 = 'm-0 mt-space-xs font-label-md text-label-md text-on-surface-variant';

  if (cls) {
    const kids = schema.classes.filter((c) => c.parent === cls.code);
    const count = parts.get(cls.code);
    return (
      <>
        <h3 className="m-0 font-headline-sm text-headline-sm">{cls.label} <span className="font-label-sm text-label-sm text-outline">Class</span></h3>
        <dl className={dl}>
          <Row term="code"><span className="font-label-md">{cls.code}</span></Row>
          <Row term="정의">{cls.definition || '-'}</Row>
          <Row term="상위">{cls.parent ? <Chip onClick={() => onPick(classId(cls.parent as string))}>{label(cls.parent)}</Chip> : '없음(루트)'}</Row>
          <Row term="하위">{kids.length ? <span className="flex flex-wrap gap-1">{kids.map((k) => <Chip key={k.code} onClick={() => onPick(classId(k.code))}>{k.label}</Chip>)}</span> : '없음(리프)'}</Row>
          <Row term="등록 부품">{count === undefined ? '-' : `${count}개`}</Row>
        </dl>
        {cls.key_properties.length > 0 && (<>
          <h4 className={h4}>핵심 식별 속성(중복 판정)</h4>
          <span className="flex flex-wrap gap-1">{cls.key_properties.map((k) => <Chip key={k.prop} onClick={() => onPick(propId(k.prop))}>{propLabel(k.prop)}</Chip>)}</span>
        </>)}
        <h4 className={h4}>유효 속성 {cls.properties.length}개(상속 포함)</h4>
        {cls.properties.length ? (
          <ul className="m-0 p-0 list-none flex flex-col gap-0.5">
            {cls.properties.map((p) => (
              <li key={p.prop_key}>
                <button type="button" onClick={() => onPick(propId(p.prop_key))}
                  className="w-full flex items-center justify-between gap-space-sm px-space-sm py-1 rounded-xl text-left hover:bg-panel-head font-body-sm text-body-sm">
                  <span className="min-w-0 truncate">{propLabel(p.prop_key)} <span className="text-outline">{p.prop_key}</span></span>
                  <span className={`shrink-0 font-label-sm text-label-sm ${p.required ? 'text-status-review' : 'text-outline'}`}>{p.required ? '필수' : '선택'}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="m-0 font-body-sm text-body-sm text-outline">속성이 없습니다.</p>}
        {cls.leaf && <Link to={`/parts?class=${encodeURIComponent(cls.code)}`} className="font-body-sm text-body-sm text-primary hover:underline">부품 목록에서 이 분류 보기 →</Link>}
      </>
    );
  }
  if (prop) {
    const users = schema.classes.filter((c) => c.properties.some((p) => p.prop_key === prop.key));
    return (
      <>
        <h3 className="m-0 font-headline-sm text-headline-sm">{prop.label} <span className="font-label-sm text-label-sm text-outline">Property</span></h3>
        <dl className={dl}>
          <Row term="key"><span className="font-label-md">{prop.key}</span></Row>
          <Row term="자료형">{prop.datatype}</Row>
          {prop.canonical_unit && <Row term="표준 단위">{prop.canonical_unit}</Row>}
          {prop.scheme && <Row term="개념 체계">{prop.scheme}</Row>}
        </dl>
        <h4 className={h4}>가진 클래스 {users.length}개(상속 포함)</h4>
        <span className="flex flex-wrap gap-1">{users.map((c) => <Chip key={c.code} onClick={() => onPick(classId(c.code))}>{c.label}</Chip>)}</span>
      </>
    );
  }
  return (
    <>
      <h3 className="m-0 font-headline-sm text-headline-sm">그래프 보는 법</h3>
      <p className="m-0 font-body-sm text-body-sm text-on-surface-variant">진한 파랑은 부품이 등록되는 리프 클래스, 남색은 상위 클래스, 주황 테두리는 속성입니다.</p>
      <dl className={dl}>
        <Row term="SUBCLASS_OF">하위 클래스 → 상위 클래스</Row>
        <Row term="HAS_PROPERTY">클래스 → 그 클래스의 속성(상속 포함). 실선은 필수, 점선은 선택</Row>
      </dl>
      <p className="m-0 font-body-sm text-body-sm text-outline">원을 누르면 정보가 여기에 나옵니다.</p>
    </>
  );
}
