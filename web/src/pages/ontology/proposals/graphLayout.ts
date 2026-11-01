// 제안 관계 그래프의 픽셀 배치(CR-010 5.2절, G11). 칸(layer·slot·order)은 서버가 정하고, 여기서는 상수를 곱하고
// 차선 시작점을 더하기만 한다. 같은 입력이면 같은 좌표다(입력 배열 순서와도 무관하다).
import type { ProposalGraphView } from '../../../contract.gen';
import { activeLanes, moreParentId, relatedIds } from './nextFocus';
import type { GraphEdgeKind, GraphLane, GraphStatus } from './graphText';

export interface GraphConsts {
  /** 클래스 칸(slot 하나 × layer 하나) */
  classCellW: number;
  classCellH: number;
  /** 클래스 상자(칸 가운데) */
  classBoxW: number;
  classBoxH: number;
  /** 옆 차선 항목과 항목 사이 간격(차선 맨 위 여백도 이 값) */
  itemW: number;
  itemH: number;
  itemGap: number;
  /** 차선 사이 간격 */
  laneGap: number;
  /** 그림 바깥 여백과 차선 제목 높이 */
  pad: number;
  header: number;
  /** 같은 차선 안 옆 간선(체계 소속·상위 개념)이 상자 왼쪽으로 꺾어 나가는 폭 */
  elbow: number;
}

export const GRAPH_CONSTS: GraphConsts = {
  classCellW: 168, classCellH: 88, classBoxW: 148, classBoxH: 44,
  itemW: 220, itemH: 32, itemGap: 8, laneGap: 48, pad: 16, header: 28, elbow: 12
};

export interface LaneBox {
  lane: GraphLane;
  x: number;
  w: number;
}

export interface NodeBox {
  id: string;
  lane: GraphLane;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** 'more'는 클래스 차선의 접힌 노드와 부모를 잇는 보조선(서버 간선이 아니다), 'inherited'는 선택 클래스의 물려받은 속성 */
export type DrawnEdgeKind = GraphEdgeKind | 'more' | 'inherited';

export interface EdgePath {
  id: string;
  d: string;
  kind: DrawnEdgeKind;
  status: GraphStatus;
  source: string;
  target: string;
  /** 차선을 넘는 간선. 선택한 노드에 걸린 것만 그린다 */
  cross: boolean;
}

export interface GraphLayout {
  width: number;
  height: number;
  lanes: LaneBox[];
  nodes: NodeBox[];
  edges: EdgePath[];
}

const cx = (b: NodeBox) => b.x + b.w / 2;
const cy = (b: NodeBox) => b.y + b.h / 2;

/** 클래스 트리 꺾은선: 자식 위 가운데 → 가운데 높이 → 부모 아래 가운데(M x y V m H x2 V y2) */
export function treePath(child: NodeBox, parent: NodeBox): string {
  const y1 = child.y;
  const y2 = parent.y + parent.h;
  return `M ${cx(child)} ${y1} V ${(y1 + y2) / 2} H ${cx(parent)} V ${y2}`;
}

/** 같은 옆 차선 안: 왼쪽으로 꺾어 나갔다 들어온다 */
function sidePath(a: NodeBox, b: NodeBox, elbow: number): string {
  return `M ${a.x} ${cy(a)} H ${a.x - elbow} V ${cy(b)} H ${b.x}`;
}

/** 차선을 넘는 3차 베지어: 왼쪽 상자의 오른쪽 가운데 → 오른쪽 상자의 왼쪽 가운데 */
function crossPath(a: NodeBox, b: NodeBox): string {
  const [l, r] = a.x <= b.x ? [a, b] : [b, a];
  const x1 = l.x + l.w;
  const y1 = cy(l);
  const x2 = r.x;
  const y2 = cy(r);
  const dx = Math.max(24, (x2 - x1) / 2);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

function edgePath(a: NodeBox, b: NodeBox, consts: GraphConsts): string {
  if (a.lane !== b.lane) return crossPath(a, b);
  if (a.lane === 'class') return treePath(a, b);
  return sidePath(a, b, consts.elbow);
}

/** 서버 값(칸·간선)으로 상자와 선 경로를 정한다. 끝 노드가 없는 간선은 그리지 않는다 */
export function graphLayout(view: ProposalGraphView, consts: GraphConsts = GRAPH_CONSTS): GraphLayout {
  const top = consts.pad + consts.header;
  const lanes: LaneBox[] = [];
  let x = consts.pad;
  let bottom = top;
  const classNodes = view.nodes.filter((n) => n.lane === 'class');
  for (const lane of activeLanes(view)) {
    let w = consts.itemW;
    if (lane === 'class') {
      const maxSlot = Math.max(...classNodes.map((n) => n.slot ?? 0));
      const maxLayer = Math.max(...classNodes.map((n) => n.layer ?? 0));
      w = (maxSlot + 1) * consts.classCellW;
      bottom = Math.max(bottom, top + (maxLayer + 1) * consts.classCellH);
    } else {
      const maxOrder = Math.max(...view.nodes.filter((n) => n.lane === lane).map((n) => n.order));
      bottom = Math.max(bottom, top + consts.itemGap + (maxOrder + 1) * (consts.itemH + consts.itemGap));
    }
    lanes.push({ lane, x, w });
    x += w + consts.laneGap;
  }
  const laneX = new Map(lanes.map((l) => [l.lane, l.x]));
  const nodes: NodeBox[] = view.nodes.map((n) => {
    const left = laneX.get(n.lane) ?? consts.pad;
    if (n.lane === 'class') {
      return {
        id: n.id, lane: n.lane,
        x: left + (n.slot ?? 0) * consts.classCellW + (consts.classCellW - consts.classBoxW) / 2,
        y: top + (n.layer ?? 0) * consts.classCellH + (consts.classCellH - consts.classBoxH) / 2,
        w: consts.classBoxW, h: consts.classBoxH
      };
    }
    return {
      id: n.id, lane: n.lane, x: left, y: top + consts.itemGap + n.order * (consts.itemH + consts.itemGap),
      w: consts.itemW, h: consts.itemH
    };
  });
  const box = new Map(nodes.map((b) => [b.id, b]));
  const edges: EdgePath[] = [];
  for (const e of view.edges) {
    const a = box.get(e.source);
    const b = box.get(e.target);
    if (!a || !b) continue;
    edges.push({ id: e.id, d: edgePath(a, b, consts), kind: e.kind, status: e.status, source: e.source, target: e.target, cross: a.lane !== b.lane });
  }
  edges.push(...moreLinks(view, box));
  const width = lanes.length ? x - consts.laneGap + consts.pad : consts.pad * 2;
  return { width, height: bottom + consts.pad, lanes, nodes, edges };
}

/** 클래스 차선의 more 노드('More:<부모 id>:<종류>')를 부모와 잇는 보조선 */
function moreLinks(view: ProposalGraphView, box: Map<string, NodeBox>): EdgePath[] {
  const out: EdgePath[] = [];
  for (const n of view.nodes) {
    if (n.kind !== 'more' || n.lane !== 'class') continue;
    const parentId = moreParentId(n.id);
    const a = box.get(n.id);
    const b = parentId === null ? undefined : box.get(parentId);
    if (!a || !b || parentId === null || b.lane !== 'class') continue;
    out.push({ id: `more:${n.id}->${parentId}`, d: treePath(a, b), kind: 'more', status: 'existing', source: n.id, target: parentId, cross: false });
  }
  return out;
}

/**
 * 실제로 그릴 선: 같은 차선 안의 선은 모두, 차선을 넘는 선은 선택한 노드에 걸린 것만(5.2절).
 * 선택한 클래스의 유효 속성 중 다른 클래스에서 선언한 것(declared_at, 서버 값)은 '물려받음' 점선으로 잇는다
 */
export function edgesToDraw(view: ProposalGraphView, layout: GraphLayout, selectedId: string | null): EdgePath[] {
  const drawn = layout.edges.filter((e) => !e.cross || (selectedId !== null && (e.source === selectedId || e.target === selectedId)));
  const node = view.nodes.find((n) => n.id === selectedId);
  if (!node?.effective) return drawn;
  const box = new Map(layout.nodes.map((b) => [b.id, b]));
  const from = box.get(node.id);
  const linked = new Set(drawn.filter((e) => e.source === node.id || e.target === node.id).flatMap((e) => [e.source, e.target]));
  const related = relatedIds(view, node.id);
  for (const p of node.effective) {
    const targetId = `Property:${p.prop}`;
    const to = box.get(targetId);
    if (!from || !to || p.declared_at === node.code || linked.has(targetId) || !related.has(targetId)) continue;
    drawn.push({ id: `inherited:${node.id}->${targetId}`, d: crossPath(from, to), kind: 'inherited', status: 'existing', source: node.id, target: targetId, cross: true });
  }
  return drawn;
}
