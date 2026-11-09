// 제안 관계 그래프(CR-010 5.2·5.3절). A-34 응답(ProposalGraphView)을 직접 그린 SVG로 보이고, 같은 내용을 표로도 보인다.
// 노드·간선·상태·배치 칸(layer·slot·order)은 서버 값이고 여기서는 상수를 곱해 그리기만 한다(graphLayout). 판단하지 않는다.
// 문자열은 SVG <text>·<title>과 HTML 텍스트 노드로만 그린다(X6). 키보드: roving tabindex + nextFocus(순수 함수).
// 그래프·표 선택은 브라우저 저장소(GRAPH_VIEW_STORAGE_KEY)에 둔다. 읽기·쓰기 모두 try/catch이고 없으면 768px 미만에서 표가 기본이다.
import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { GraphNodeView, ProposalGraphView } from '../../../contract.gen';
import { Icon } from '../../../components/ui';
import { GraphLegend } from './GraphLegend';
import { GraphTable } from './GraphTable';
import { FindingList } from './NodeDetail';
import { GRAPH_VIEW_STORAGE_KEY, type GraphViewMode, type ProposalGraphProps } from './graphProps';
import { GRAPH_CONSTS, edgesToDraw, graphLayout, type EdgePath, type NodeBox } from './graphLayout';
import { FindingMarks, Pills, edgeStroke, nodePills, nodeStroke } from './graphParts';
import { LANE_TEXT, clip, compileReasons, countFindings, nodeAriaLabel } from './graphText';
import { initialSelection, isFocusKey, nextFocus, parentOf, relatedIds } from './nextFocus';

const MOBILE_QUERY = '(max-width: 767.98px)';
/** 라벨 자르기(글자 수). 클래스 상자 148px, 옆 차선 항목 220px 기준 */
const CLIP = { classLabel: 10, classCode: 19, itemLabel: 9, itemCode: 11 } as const;
/** 차선 제목의 글자 기준선(바깥 여백 + 제목 높이의 가운데) */
const HEADER_Y = GRAPH_CONSTS.pad + GRAPH_CONSTS.header / 2 + 4;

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

const TOGGLE_ON = 'bg-primary text-on-primary';
const TOGGLE_OFF = 'bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container';
const TOGGLE = 'inline-flex items-center gap-space-xs h-8 px-space-md font-body-sm text-body-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary';

function Toolbar({ mode, onMode }: { mode: GraphViewMode; onMode: (m: GraphViewMode) => void }) {
  return (
    <div role="group" aria-label="보기 방식" className="inline-flex self-start rounded border border-slate-line overflow-hidden">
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
    <div role="note" className="flex flex-col gap-space-xs p-space-sm rounded bg-status-err-soft text-status-err font-body-sm text-body-sm">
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
        <p role="note" className="flex items-start gap-space-xs p-space-sm rounded bg-status-review-soft text-status-review font-body-sm text-body-sm">
          <Icon name="warning" size={16} />
          노드·간선 수가 그래프 상한을 넘었습니다. 기존 문맥은 모두 접었고, 새·변경·충돌·조상 노드와 그 관계는 모두 남겼습니다.
        </p>
      )}
      {!view.basis.virtual_compiled && <CompileFailure view={view} />}
      {view.findings.length > 0 && (
        <section aria-label="노드에 붙지 않은 검사 결과" className="flex flex-col gap-space-xs p-space-sm rounded border border-slate-line bg-surface-container-lowest">
          <h3 className="font-body-md-bold text-body-md-bold text-on-surface">노드에 붙지 않은 검사 결과</h3>
          <FindingList findings={view.findings} />
        </section>
      )}
    </>
  );
}

interface NodeShapeProps {
  node: GraphNodeView;
  box: NodeBox;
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

function NodeShape({ node, box, selected, related, dimmed, focusable, focused, ariaLabel, register, onSelect, onKey, onFocusNode }: NodeShapeProps) {
  const stroke = nodeStroke(node);
  const isClass = node.lane === 'class';
  const isMore = node.kind === 'more';
  const fill = selected ? 'fill-status-proc-soft' : node.kind === 'scheme' || isMore ? 'fill-slate-sunk' : 'fill-slate-paper';
  const emphasis = selected || related ? 1 : 0;
  return (
    <g ref={(el) => register(node.id, el)} role="button" tabIndex={focusable ? 0 : -1} aria-pressed={selected} aria-label={ariaLabel}
      data-node-id={node.id} data-status={node.status} className="cursor-pointer outline-none"
      onClick={() => onSelect(node.id)} onKeyDown={(e) => onKey(node.id, e)}
      onFocus={() => onFocusNode(node.id)} onBlur={() => onFocusNode(null)}>
      <title>{`${node.label} (${node.code})`}</title>
      {focused && (
        <rect data-focus-ring="" x={box.x - 4} y={box.y - 4} width={box.w + 8} height={box.h + 8} rx={6}
          className="fill-none stroke-primary" strokeWidth={2} />
      )}
      <rect x={box.x} y={box.y} width={box.w} height={box.h} rx={4} className={`${fill} ${stroke.className}`}
        fillOpacity={dimmed ? 0.45 : 1} strokeWidth={stroke.width + emphasis} strokeDasharray={stroke.dash} />
      {isMore ? (
        <text x={box.x + box.w / 2} y={box.y + box.h / 2 + 4} textAnchor="middle" className="fill-on-surface-variant font-body-sm" fontSize={12}>
          {clip(node.label, isClass ? CLIP.classLabel : CLIP.itemLabel + CLIP.itemCode)}
        </text>
      ) : isClass ? (
        <>
          <text x={box.x + 8} y={box.y + 19} className="fill-on-surface font-body-md" fontSize={13} fontWeight={selected ? 600 : 400}>{clip(node.label, CLIP.classLabel)}</text>
          <text x={box.x + 8} y={box.y + 35} className="fill-on-surface-variant font-label-sm" fontSize={11}>{clip(node.code, CLIP.classCode)}</text>
        </>
      ) : (
        <>
          <text x={box.x + 8} y={box.y + 20} className="fill-on-surface font-body-md" fontSize={13} fontWeight={node.kind === 'scheme' || selected ? 600 : 400}>
            {clip(node.label, CLIP.itemLabel)}
          </text>
          <text x={box.x + box.w - 8} y={box.y + 20} textAnchor="end" className="fill-on-surface-variant font-label-sm" fontSize={11}>{clip(node.code, CLIP.itemCode)}</text>
        </>
      )}
      <Pills pills={nodePills(node)} x={box.x + 6} y={box.y - 7} />
      <FindingMarks counts={countFindings(node.findings)} right={box.x + box.w + 4} y={box.y} />
    </g>
  );
}

function EdgeLine({ edge, marker }: { edge: EdgePath; marker: string }) {
  const s = edgeStroke(edge.kind, edge.status);
  return (
    <path d={edge.d} data-edge-id={edge.id} data-edge-kind={edge.kind} fill="none" className={s.className}
      strokeWidth={s.width} strokeDasharray={s.dash} markerEnd={edge.kind === 'subclass_of' ? `url(#${marker})` : undefined} />
  );
}

function GraphSvg({ view, selected, onSelect }: { view: ProposalGraphView; selected: string | null; onSelect: (id: string) => void }) {
  const layout = useMemo(() => graphLayout(view), [view]);
  const drawn = useMemo(() => edgesToDraw(view, layout, selected), [view, layout, selected]);
  const related = useMemo(() => (selected ? relatedIds(view, selected) : new Set<string>()), [view, selected]);
  const nodes = useMemo(() => new Map(view.nodes.map((n) => [n.id, n])), [view]);
  const [cursor, setCursor] = useState(selected);
  const [prevSelected, setPrevSelected] = useState(selected);
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [fit, setFit] = useState(false);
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

  return (
    <div className="flex flex-col gap-space-sm">
      <div className="flex justify-end">
        <button type="button" aria-pressed={fit} onClick={() => setFit((v) => !v)}
          className={`${TOGGLE} rounded border border-slate-line ${fit ? TOGGLE_ON : TOGGLE_OFF}`}>
          <Icon name="fit_screen" size={16} />맞춤
        </button>
      </div>
      <p id={hintId} className="sr-only">
        화살표 키로 노드 사이를 옮기고 Enter나 Space로 고릅니다. 위·아래는 상위·하위(옆 차선은 이전·다음), 왼쪽·오른쪽은 같은 층의 이웃,
        대괄호는 이전·다음 차선, Home·End는 차선의 처음·끝, Esc는 목표 클래스입니다.
      </p>
      <div className="overflow-auto rounded-xl border border-slate-line bg-slate-bg">
        <svg role="group" aria-label="제안 관계 그래프" aria-describedby={hintId} viewBox={`0 0 ${layout.width} ${layout.height}`}
          width={fit ? '100%' : layout.width} height={fit ? undefined : layout.height} preserveAspectRatio="xMinYMin meet"
          className="block font-body-md">
          <defs>
            <marker id={marker} viewBox="0 0 8 8" refX={4} refY={4} markerWidth={7} markerHeight={7} orient="auto-start-reverse">
              <path d="M 0 0 L 8 4 L 0 8 z" className="fill-outline" />
            </marker>
          </defs>
          {layout.lanes.map((l) => (
            <text key={l.lane} x={l.x} y={HEADER_Y} className="fill-on-surface-variant font-label-sm" fontSize={11} fontWeight={600}>
              {LANE_TEXT[l.lane]}
            </text>
          ))}
          <g aria-hidden="true">
            {drawn.map((e) => <EdgeLine key={e.id} edge={e} marker={marker} />)}
          </g>
          {layout.nodes.map((box) => {
            const node = nodes.get(box.id);
            if (!node) return null;
            const parent = node.lane === 'class' ? parentOf(view, node.id) : null;
            return (
              <NodeShape key={box.id} node={node} box={box} selected={node.id === selected} related={related.has(node.id)}
                dimmed={selected !== null && node.id !== selected && !related.has(node.id)} focusable={node.id === tabStop}
                focused={node.id === focusedId} ariaLabel={nodeAriaLabel(node, parent?.label ?? null)}
                register={register} onSelect={choose} onKey={onKey} onFocusNode={setFocusedId} />
            );
          })}
        </svg>
      </div>
      <GraphLegend />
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
