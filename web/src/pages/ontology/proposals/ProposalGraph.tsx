// 제안 관계 그래프(CR-010 5.2·5.3절, KAN-133). A-34 응답(ProposalGraphView)을 대시보드와 같은 힘 기반 SVG로 보이고, 같은 내용을 표로도 보인다.
// 노드·간선·상태·검사 결과는 서버 값이고, 화면은 좌표만 계산한다(graphForce). 판단하지 않는다.
// 문자열은 SVG <text>·<title>과 HTML 텍스트 노드로만 그린다(X6). 키보드: roving tabindex + nextFocus(순수 함수).
// 그래프·표 선택은 브라우저 저장소(GRAPH_VIEW_STORAGE_KEY)에 둔다. 읽기·쓰기 모두 try/catch이고 없으면 768px 미만에서 표가 기본이다.
import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { GraphNodeView, ProposalGraphView } from '../../../contract.gen';
import { Icon } from '../../../components/ui';
import ForceCanvas, { GraphPill } from '../../../components/graph/ForceCanvas';
import { labelFontSize } from '../../../components/graph/forceLayout';
import { GraphTable } from './GraphTable';
import { FindingList } from './NodeDetail';
import { GRAPH_VIEW_STORAGE_KEY, type GraphViewMode, type ProposalGraphProps } from './graphProps';
import { PROPOSAL_TUNING, linesToDraw, proposalFontSize, proposalModel, type DrawnLine, type ProposalNode } from './graphForce';
import { FindingMarks, Pills, edgeStroke, nodeFill, nodePills, nodeStroke, pillsWidth, PILL_H, type NodeFillKey } from './graphParts';
import { EDGE_TEXT, compileReasons, countFindings, nodeAriaLabel, type GraphLane } from './graphText';
import { initialSelection, isFocusKey, nextFocus, parentOf, relatedIds } from './nextFocus';

const MOBILE_QUERY = '(max-width: 767.98px)';
const EDGE_NAME_PX = 8.5;
const EDGE_NAME_GAP = 9; // 같은 두 노드 사이의 관계 이름 줄 간격
const DIMMED = 0.45; // 선택과 관계없는 노드·선의 진하기. 전체 구조가 읽히도록 약하게만 흐린다

const LEGEND: readonly [NodeFillKey, string][] = [['class', '클래스'], ['leaf', '리프 클래스'], ['property', '속성'], ['scheme', '개념 체계'], ['concept', '개념'], ['term', '표기']];
const LINE_TOGGLES: readonly [GraphLane, string][] = [['property', '속성 선'], ['concept', '개념 선'], ['term', '표기 선']];

function readMode(): GraphViewMode {
  try {
    const saved = localStorage.getItem(GRAPH_VIEW_STORAGE_KEY);
    if (saved === 'graph' || saved === 'table') return saved;
  } catch { /* 저장소를 못 읽으면 기본값 */ }
  try {
    if (typeof window.matchMedia === 'function' && window.matchMedia(MOBILE_QUERY).matches) return 'table';
  } catch { /* 질의를 못 하면 그래프 */ }
  return 'graph';
}

function saveMode(mode: GraphViewMode): void {
  try { localStorage.setItem(GRAPH_VIEW_STORAGE_KEY, mode); } catch { /* 저장 못 해도 동작에는 지장 없음 */ }
}

const TOGGLE_ON = 'bg-primary-container text-on-primary';
const TOGGLE_OFF = 'bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container';
const TOGGLE = 'inline-flex items-center gap-space-xs h-8 px-space-md font-body-sm text-body-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary';

function Toolbar({ mode, onMode }: { mode: GraphViewMode; onMode: (m: GraphViewMode) => void }) {
  return (
    <div role="group" aria-label="보기 방식" className="inline-flex self-start rounded-xl border border-slate-line overflow-hidden">
      <button type="button" aria-pressed={mode === 'graph'} className={`${TOGGLE} ${mode === 'graph' ? TOGGLE_ON : TOGGLE_OFF}`} onClick={() => onMode('graph')}>
        <Icon name="account_tree" size={16} />그래프
      </button>
      <button type="button" aria-pressed={mode === 'table'} className={`${TOGGLE} ${mode === 'table' ? TOGGLE_ON : TOGGLE_OFF} border-l border-slate-line`} onClick={() => onMode('table')}>
        <Icon name="table_rows" size={16} />표
      </button>
    </div>
  );
}

/** 가상 적용 컴파일 실패 띠. 이유는 서버 검사 결과(compile·lint 오류)의 문장을 텍스트로만 그린다. 이유가 없으면 기존 문구만 보인다 */
function CompileFailure({ view }: { view: ProposalGraphView }) {
  const reasons = useMemo(() => compileReasons(view), [view]);
  return (
    <div role="note" className="flex flex-col gap-space-xs p-space-sm rounded-xl bg-status-err-soft text-status-err font-body-sm text-body-sm">
      <p className="flex items-start gap-space-xs">
        <Icon name="error" size={16} />
        제안을 현재 규칙에 가상으로 적용하면 컴파일에 실패합니다. 현재 규칙 위에 제안 본문을 덮어 그렸고, 유효 속성은 일부만 보입니다.
        {reasons.length > 0 && ' 아래 검사 결과에서 이유를 확인하세요.'}
      </p>
      {reasons.length > 0 && (
        <ul aria-label="컴파일 실패 이유" className="flex flex-col gap-space-xs pl-space-lg">
          {reasons.map((f, i) => (
            <li key={`${f.code}:${f.target ?? ''}:${i}`} className="flex flex-wrap items-baseline gap-space-xs">
              <span className="font-label-sm text-label-sm">{f.code}</span>
              {f.target !== null && <span className="font-label-sm text-label-sm">{f.target}</span>}
              <span className="break-words">{f.message}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Banners({ view }: { view: ProposalGraphView }) {
  return (
    <>
      {view.truncated && (
        <p role="note" className="flex items-start gap-space-xs p-space-sm rounded-xl bg-status-review-soft text-status-review font-body-sm text-body-sm">
          <Icon name="warning" size={16} />
          노드·간선 수가 그래프 상한을 넘었습니다. 기존 문맥은 모두 접었고, 새·변경·충돌·조상 노드와 그 관계는 모두 남겼습니다.
        </p>
      )}
      {!view.basis.virtual_compiled && <CompileFailure view={view} />}
      {view.findings.length > 0 && (
        <section aria-label="노드에 붙지 않은 검사 결과" className="flex flex-col gap-space-xs p-space-sm rounded-xl border border-slate-line bg-surface-container-lowest">
          <h3 className="font-body-md-bold text-body-md-bold text-on-surface">노드에 붙지 않은 검사 결과</h3>
          <FindingList findings={view.findings} />
        </section>
      )}
    </>
  );
}

interface NodeShapeProps {
  node: GraphNodeView;
  at: ProposalNode;
  fontSize: number | null;
  zoom: number;
  selected: boolean;
  related: boolean;
  dimmed: boolean;
  focusable: boolean;
  focused: boolean;
  ariaLabel: string;
  register: (id: string, el: SVGGElement | null) => void;
  onSelect: (id: string) => void;
  onKey: (id: string, e: KeyboardEvent<SVGGElement>) => void;
  onFocusNode: (id: string | null) => void;
}

const FIND_OFFSET = 0.72; // 검사 점의 자리(반지름 대비, 오른쪽 위)

function NodeShape({ node, at, fontSize, zoom, selected, related, dimmed, focusable, focused, ariaLabel, register, onSelect, onKey, onFocusNode }: NodeShapeProps) {
  const stroke = nodeStroke(node);
  const emphasis = selected || related ? 1 : 0;
  const pills = nodePills(node);
  const markScale = Math.min(1, 1 / zoom); // 확대해도 표식은 화면에서 커지지 않는다
  return (
    // onClick은 끌기 없이 눌렀을 때의 보조 경로다(보조 기술이 pointer 이벤트 없이 click만 보낸다). 평소 누름은 ForceCanvas의 onTap이 받는다
    <g ref={(el) => register(node.id, el)} role="button" tabIndex={focusable ? 0 : -1} aria-pressed={selected} aria-label={ariaLabel}
      data-node-id={node.id} data-status={node.status} transform={`translate(${at.x},${at.y})`} className="cursor-pointer outline-none"
      onClick={() => onSelect(node.id)} onKeyDown={(e) => onKey(node.id, e)}
      onFocus={() => onFocusNode(node.id)} onBlur={() => onFocusNode(null)}>
      <title>{`${node.label} (${node.code})`}</title>
      {focused && <circle data-focus-ring="" r={at.r + 8} className="fill-none stroke-primary" strokeWidth={2} />}
      {selected && <circle data-selected-ring="" r={at.r + 4} className="fill-none stroke-on-surface" strokeWidth={1.5} />}
      <circle data-shape="" r={at.r} className={`${nodeFill(node)} ${stroke.className}`}
        fillOpacity={dimmed ? DIMMED : 1} strokeWidth={stroke.width + emphasis} strokeDasharray={stroke.dash} />
      {fontSize !== null && (
        <text textAnchor="middle" dominantBaseline="central" className="fill-on-surface pointer-events-none" fillOpacity={dimmed ? DIMMED : 1} style={{ fontSize, fontWeight: 600 }}>{at.label}</text>
      )}
      <g transform={`translate(0,${-at.r}) scale(${markScale})`}>
        <Pills pills={pills} x={-pillsWidth(pills) / 2} y={-PILL_H - 3} />
      </g>
      <g transform={`translate(${at.r * FIND_OFFSET},${-at.r * FIND_OFFSET}) scale(${markScale})`}>
        <FindingMarks counts={countFindings(node.findings)} right={8} y={0} />
      </g>
    </g>
  );
}

function EdgeLine({ line, a, b, marker, showName, dimmed }: { line: DrawnLine; a: ProposalNode; b: ProposalNode; marker: string; showName: boolean; dimmed: boolean }) {
  const s = edgeStroke(line.kind, line.status);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const d = Math.hypot(dx, dy) || 1;
  const name = line.kind === 'more' || line.kind === 'inherited' ? null : EDGE_TEXT[line.kind];
  return (
    <g opacity={dimmed ? DIMMED : 1}>
      <line x1={a.x + (dx / d) * a.r} y1={a.y + (dy / d) * a.r} x2={b.x - (dx / d) * b.r} y2={b.y - (dy / d) * b.r}
        data-edge-id={line.id} data-edge-kind={line.kind} className={s.className} strokeWidth={s.width} strokeDasharray={s.dash}
        markerEnd={line.kind === 'subclass_of' ? `url(#${marker})` : undefined} />
      {showName && name !== null && (
        <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 3 - line.stack * EDGE_NAME_GAP} textAnchor="middle" className="fill-outline" style={{ fontSize: EDGE_NAME_PX }}>{name}</text>
      )}
    </g>
  );
}

function GraphSvg({ view, selected, onSelect }: { view: ProposalGraphView; selected: string | null; onSelect: (id: string) => void }) {
  const model = useMemo(() => proposalModel(view), [view]);
  const baseFont = useMemo(() => proposalFontSize(model), [model]);
  const nodes = useMemo(() => new Map(view.nodes.map((n) => [n.id, n])), [view]);
  const [off, setOff] = useState<ReadonlySet<GraphLane>>(() => new Set());
  const [showNames, setShowNames] = useState(true);
  const lines = useMemo(() => linesToDraw(view, model.links, selected, off), [view, model, selected, off]);
  const related = useMemo(() => (selected ? relatedIds(view, selected) : new Set<string>()), [view, selected]);
  const [cursor, setCursor] = useState(selected);
  const [prevSelected, setPrevSelected] = useState(selected);
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const refs = useRef(new Map<string, SVGGElement>());
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const marker = `${uid}-arrow`;
  const hintId = `${uid}-hint`;
  // 선택이 바뀌면 초점 대상(roving tabindex)도 따라간다
  if (selected !== prevSelected) {
    setPrevSelected(selected);
    setCursor(selected);
  }
  const tabStop = cursor !== null && nodes.has(cursor) ? cursor : selected;

  const register = useCallback((id: string, el: SVGGElement | null) => {
    if (el) refs.current.set(id, el);
    else refs.current.delete(id);
  }, []);
  const moveTo = useCallback((id: string) => {
    setCursor(id);
    refs.current.get(id)?.focus();
  }, []);
  const choose = useCallback((id: string) => { setCursor(id); onSelect(id); }, [onSelect]);
  const onKey = useCallback((id: string, e: KeyboardEvent<SVGGElement>) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      choose(id);
      return;
    }
    if (!isFocusKey(e.key)) return;
    e.preventDefault();
    const next = nextFocus(view, id, e.key);
    if (e.key === 'Escape' && next !== null) {
      onSelect(next);
      moveTo(next);
      return;
    }
    if (next !== null) moveTo(next);
  }, [view, choose, moveTo, onSelect]);
  const toggleLine = (lane: GraphLane) => setOff((now) => {
    const next = new Set(now);
    if (!next.delete(lane)) next.add(lane);
    return next;
  });

  return (
    <div className="flex flex-col gap-space-sm">
      <p id={hintId} className="sr-only">
        화살표 키로 노드 사이를 옮기고 Enter나 Space로 고릅니다. 위·아래는 상위·하위(옆 차선은 이전·다음), 왼쪽·오른쪽은 같은 층의 이웃,
        대괄호는 이전·다음 차선, Home·End는 차선의 처음·끝, Esc는 목표 클래스입니다.
      </p>
      <div className="rounded-xl border border-on-surface/[0.07] overflow-hidden bg-panel-head">
        <ForceCanvas nodes={model.nodes} links={model.links} tuning={PROPOSAL_TUNING} label="제안 관계 그래프" describedBy={hintId} nodeAttr="data-node-id"
          onTap={(id) => { if (id !== null) choose(id); }}
          defs={(
            <marker id={marker} viewBox="0 0 8 8" refX={8} refY={4} markerWidth={7} markerHeight={7} orient="auto-start-reverse">
              <path d="M 0 0 L 8 4 L 0 8 z" className="fill-outline" />
            </marker>
          )}
          renderLinks={(byId) => (
            <g>
              {lines.map((l) => {
                const a = byId.get(l.source);
                const b = byId.get(l.target);
                if (!a || !b) return null;
                const touches = selected === null || l.source === selected || l.target === selected;
                return <EdgeLine key={l.id} line={l} a={a} b={b} marker={marker} showName={showNames} dimmed={!touches} />;
              })}
            </g>
          )}
          renderNodes={(zoom) => model.nodes.map((at) => {
            const node = nodes.get(at.id);
            if (!node) return null;
            const parent = node.lane === 'class' ? parentOf(view, node.id) : null;
            return (
              <NodeShape key={at.id} node={node} at={at} fontSize={labelFontSize(baseFont, at.r, zoom)} zoom={zoom} selected={node.id === selected} related={related.has(node.id)}
                dimmed={selected !== null && node.id !== selected && !related.has(node.id)} focusable={node.id === tabStop}
                focused={node.id === focusedId} ariaLabel={nodeAriaLabel(node, parent?.label ?? null)}
                register={register} onSelect={choose} onKey={onKey} onFocusNode={setFocusedId} />
            );
          })}
          overlay={<>
            {LEGEND.map(([key, text]) => (
              <GraphPill key={key}><svg aria-hidden="true" width={10} height={10}><circle cx={5} cy={5} r={4.5} className={`${nodeFill(key)} stroke-outline-variant`} /></svg>{text}</GraphPill>
            ))}
            {LINE_TOGGLES.map(([lane, text]) => (
              <label key={lane} className="pointer-events-auto cursor-pointer"><GraphPill>
                <input type="checkbox" checked={!off.has(lane)} onChange={() => toggleLine(lane)} className="m-0 accent-primary-container" /> {text}
              </GraphPill></label>
            ))}
            <label className="pointer-events-auto cursor-pointer"><GraphPill>
              <input type="checkbox" checked={showNames} onChange={(e) => setShowNames(e.target.checked)} className="m-0 accent-primary-container" /> 관계 이름
            </GraphPill></label>
          </>} />
      </div>
    </div>
  );
}

/** 관계 그래프 + 표 보기 전환. selectedId가 null이면 처음 선택을 정해 onSelect로 알린다 */
export function ProposalGraph({ view, selectedId, onSelect }: ProposalGraphProps) {
  const [mode, setMode] = useState<GraphViewMode>(readMode);
  const valid = selectedId !== null && view.nodes.some((n) => n.id === selectedId);
  const initial = useMemo(() => initialSelection(view), [view]);
  const selected = valid ? selectedId : initial;

  useEffect(() => {
    if (!valid && initial !== null) onSelect(initial);
  }, [valid, initial, onSelect]);

  const changeMode = (m: GraphViewMode) => { setMode(m); saveMode(m); };
  return (
    <div className="flex flex-col gap-space-md min-w-0">
      <Toolbar mode={mode} onMode={changeMode} />
      <Banners view={view} />
      {mode === 'graph'
        ? <GraphSvg view={view} selected={selected} onSelect={onSelect} />
        : <GraphTable view={view} selectedId={selected} onSelect={onSelect} />}
    </div>
  );
}

export default ProposalGraph;
