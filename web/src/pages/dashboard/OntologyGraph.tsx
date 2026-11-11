// 대시보드 온톨로지 그래프(KAN-128, Neo4j Browser 방식). 끌기·이동·확대는 공용 ForceCanvas가 맡는다.
// 원을 누르면(Enter·Space도) 이어진 원만 진하게 하고 오른쪽 칸에 정보를 보인다. 값은 모두 A-31·A-15 서버 값이다.
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { OntologySchemaView } from '../../contract.gen';
import ForceCanvas, { GraphPill } from '../../components/graph/ForceCanvas';
import { GRAPH_TUNING, buildModel, classId, graphFontSize, labelFontSize, layout, neighbors, propId, type GraphNode } from './graphModel';

const EMPTY_INFO = '그래프의 노드를 누르면 여기에 정보가 나옵니다.';

export default function OntologyGraph({ schema, parts }: { schema: OntologySchemaView; parts: Map<string, number> }) {
  const model = useMemo(() => buildModel(schema), [schema]);
  const baseFont = useMemo(() => graphFontSize(model.nodes), [model]); // 속성을 숨겨도 글자 크기가 바뀌지 않게 전체 노드로 정한다
  const [showProps, setShowProps] = useState(true);
  const [showLabels, setShowLabels] = useState(true);
  const base = useMemo(() => layout(model, showProps), [model, showProps]);
  const [selected, setSelected] = useState<string | null>(null);
  const near = useMemo(() => (selected ? neighbors(base.links, selected) : null), [base, selected]);
  useEffect(() => { if (selected && !base.nodes.some((n) => n.id === selected)) setSelected(null); }, [base, selected]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_300px] rounded-xl border border-on-surface/[0.07] overflow-hidden bg-panel-head">
      <ForceCanvas nodes={base.nodes} links={base.links} tuning={GRAPH_TUNING} label="온톨로지 클래스와 속성 그래프" onTap={setSelected}
        renderLinks={(byId) => base.links.map((l) => {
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
        renderNodes={(zoom) => base.nodes.map((n) => <NodeMark key={n.id} n={n} fontSize={labelFontSize(baseFont, n.r, zoom)} selected={selected === n.id} dim={!!near && !near.has(n.id)} onPick={() => setSelected(n.id)} />)}
        overlay={<>
          <GraphPill><span className="w-2.5 h-2.5 rounded-full bg-primary-fixed border border-primary-container/30" />클래스</GraphPill>
          <GraphPill><span className="w-2.5 h-2.5 rounded-full bg-primary-fixed-dim border border-primary-container/50" />리프 클래스</GraphPill>
          <GraphPill><span className="w-2.5 h-2.5 rounded-full bg-status-review-soft border border-status-review/40" />속성</GraphPill>
          <label className="pointer-events-auto cursor-pointer"><GraphPill>
            <input type="checkbox" checked={showProps} onChange={(e) => setShowProps(e.target.checked)} className="m-0 accent-primary-container" /> 속성 보이기
          </GraphPill></label>
          <label className="pointer-events-auto cursor-pointer"><GraphPill>
            <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} className="m-0 accent-primary-container" /> 관계 이름
          </GraphPill></label>
        </>} />
      <aside aria-label="고른 원의 정보" aria-live="polite"
        className="bg-surface-container-lowest border-t lg:border-t-0 lg:border-l border-on-surface/[0.07] p-space-md flex flex-col gap-space-sm overflow-y-auto min-w-0 lg:max-h-[520px]">
        <Info schema={schema} parts={parts} selected={selected} onPick={setSelected} />
      </aside>
    </div>
  );
}

function NodeMark({ n, fontSize, selected, dim, onPick }: { n: GraphNode; fontSize: number | null; selected: boolean; dim: boolean; onPick: () => void }) {
  const fill = n.kind === 'property' ? 'fill-status-review-soft stroke-status-review/40' : n.leaf ? 'fill-primary-fixed-dim stroke-primary-container/50' : 'fill-primary-fixed stroke-primary-container/30';
  return (
    <g data-node={n.id} transform={`translate(${n.x},${n.y})`} tabIndex={0} role="button"
      aria-label={`${n.kind === 'class' ? '클래스' : '속성'} ${n.label} ${n.code}`} aria-pressed={selected}
      className={`cursor-pointer focus:outline-none ${dim ? 'opacity-25' : ''}`}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(); } }}>
      <circle r={n.r} strokeWidth={1.5} className={selected ? `${fill} !stroke-on-surface` : fill} />
      {/* fontSize가 null이면 숨긴다. 이름은 title(마우스)과 정보 칸에서 볼 수 있다 */}
      {fontSize !== null && (
        <text textAnchor="middle" dominantBaseline="central" className="fill-on-surface pointer-events-none" style={{ fontSize, fontWeight: 600 }}>{n.label}</text>
      )}
      <title>{`${n.label} (${n.code})`}</title>
    </g>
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
        <h4 className={h4}>유효 속성 {cls.properties.length}개</h4>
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
        <h4 className={h4}>가진 클래스 {users.length}개</h4>
        <span className="flex flex-wrap gap-1">{users.map((c) => <Chip key={c.code} onClick={() => onPick(classId(c.code))}>{c.label}</Chip>)}</span>
      </>
    );
  }
  // 아무것도 고르지 않았을 때는 안내 한 줄만 둔다(원 색의 범례는 그래프 위 알약에 있다)
  return <p className="m-0 font-body-sm text-body-sm text-on-surface-variant">{EMPTY_INFO}</p>;
}
