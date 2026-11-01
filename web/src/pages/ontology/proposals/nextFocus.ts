// 제안 관계 그래프의 키보드 이동(CR-010 5.3절). 서버가 준 lane·layer·slot·order·간선과 노드 id 꼴(G6)만 읽는 순수 함수다.
// 무엇이 새것인지·허용되는지는 판단하지 않는다.
import type { GraphNodeView, ProposalGraphView } from '../../../contract.gen';
import { LANES, type GraphLane } from './graphText';

/** 그래프 안에서 처리하는 이동 키. Enter·Space(선택)는 컴포넌트가 직접 다룬다 */
export type FocusKey = 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight' | '[' | ']' | 'Home' | 'End' | 'Escape';
export const FOCUS_KEYS: readonly FocusKey[] = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', '[', ']', 'Home', 'End', 'Escape'];

export const isFocusKey = (key: string): key is FocusKey => (FOCUS_KEYS as readonly string[]).includes(key);

const MORE_PREFIX = 'More:';

/** 'More:<부모 id>:<종류>'의 부모 id(G6). more 노드가 아니면 null */
export function moreParentId(id: string): string | null {
  if (!id.startsWith(MORE_PREFIX)) return null;
  const rest = id.slice(MORE_PREFIX.length);
  const cut = rest.lastIndexOf(':');
  return cut > 0 ? rest.slice(0, cut) : null;
}

const byOrder = (a: GraphNodeView, b: GraphNodeView) => a.order - b.order || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
const slotOf = (n: GraphNodeView) => n.slot ?? n.order;
const layerOf = (n: GraphNodeView) => n.layer ?? 0;

/** 차선의 노드(order순) */
export function laneNodes(view: ProposalGraphView, lane: GraphLane): GraphNodeView[] {
  return view.nodes.filter((n) => n.lane === lane).sort(byOrder);
}

/** 노드가 있는 차선(왼쪽 → 오른쪽) */
export function activeLanes(view: ProposalGraphView): GraphLane[] {
  return LANES.filter((lane) => view.nodes.some((n) => n.lane === lane));
}

/** 클래스 차선의 상위: subclass_of 간선(자식 → 부모)의 도착, more 노드는 id의 부모 */
export function parentOf(view: ProposalGraphView, id: string): GraphNodeView | null {
  const ids = new Set(view.nodes.map((n) => n.id));
  const edge = view.edges.find((e) => e.kind === 'subclass_of' && e.source === id && ids.has(e.target));
  const parentId = edge?.target ?? moreParentId(id);
  return view.nodes.find((n) => n.id === parentId && n.lane === 'class') ?? null;
}

/** 클래스 차선에서 보이는 자식(slot순): subclass_of 출발 + 그 부모의 more 노드 */
export function childrenOf(view: ProposalGraphView, id: string): GraphNodeView[] {
  const childIds = new Set(view.edges.filter((e) => e.kind === 'subclass_of' && e.target === id).map((e) => e.source));
  return view.nodes
    .filter((n) => n.lane === 'class' && (childIds.has(n.id) || (n.kind === 'more' && moreParentId(n.id) === id)))
    .sort((a, b) => slotOf(a) - slotOf(b) || byOrder(a, b));
}

/**
 * 노드와 관련된 노드 id(자신 제외): 간선으로 이어진 노드 + 클래스면 유효 속성(effective)의 속성 노드.
 * 강조·차선 간 이동·선택한 노드의 차선 간 간선에 쓴다
 */
export function relatedIds(view: ProposalGraphView, id: string): Set<string> {
  const out = new Set<string>();
  for (const e of view.edges) {
    if (e.source === id) out.add(e.target);
    if (e.target === id) out.add(e.source);
  }
  const node = view.nodes.find((n) => n.id === id);
  for (const p of node?.effective ?? []) out.add(`Property:${p.prop}`);
  const known = new Set(view.nodes.map((n) => n.id));
  for (const r of [...out]) if (!known.has(r) || r === id) out.delete(r);
  return out;
}

/** 처음 선택: 목표 클래스, 없으면 코드순 첫 새 클래스, 그것도 없으면 차선 순서의 첫 노드. 노드가 없으면 null */
export function initialSelection(view: ProposalGraphView): string | null {
  const classes = view.nodes.filter((n) => n.kind === 'class');
  const target = classes.find((n) => n.flags.includes('target'));
  if (target) return target.id;
  const fresh = classes.filter((n) => n.status === 'new').sort((a, b) => (a.code < b.code ? -1 : a.code > b.code ? 1 : 0));
  if (fresh[0]) return fresh[0].id;
  for (const lane of activeLanes(view)) {
    const first = laneNodes(view, lane)[0];
    if (first) return first.id;
  }
  return null;
}

function sameLayer(view: ProposalGraphView, node: GraphNodeView): GraphNodeView[] {
  return view.nodes
    .filter((n) => n.lane === 'class' && layerOf(n) === layerOf(node))
    .sort((a, b) => slotOf(a) - slotOf(b) || byOrder(a, b));
}

function step<T>(items: T[], index: number, delta: number): T | undefined {
  return index < 0 ? undefined : items[index + delta];
}

function otherLane(view: ProposalGraphView, node: GraphNodeView, delta: -1 | 1): string | null {
  const lanes = activeLanes(view);
  const lane = lanes[lanes.indexOf(node.lane) + delta];
  if (!lane) return null;
  const items = laneNodes(view, lane);
  const related = relatedIds(view, node.id);
  return (items.find((n) => related.has(n.id)) ?? items[0])?.id ?? null;
}

/**
 * 키 하나로 옮겨 갈 노드 id. 갈 곳이 없으면 null(초점 그대로).
 * ↑/↓: 클래스 차선은 부모 / 첫 보이는 자식, 옆 차선은 이전 / 다음 항목. ←/→: 같은 layer의 이전 / 다음 slot(옆 차선은 없음).
 * [ / ]: 이전 / 다음 차선에서 이 노드와 관련된 첫 노드(없으면 그 차선의 첫 노드). Home/End: 차선의 첫 / 끝. Esc: 처음 선택(목표 클래스)
 */
export function nextFocus(view: ProposalGraphView, id: string, key: FocusKey): string | null {
  if (key === 'Escape') return initialSelection(view);
  const node = view.nodes.find((n) => n.id === id);
  if (!node) return initialSelection(view);
  const lane = laneNodes(view, node.lane);
  const index = lane.findIndex((n) => n.id === id);
  const isClass = node.lane === 'class';
  let next: GraphNodeView | undefined | null;
  switch (key) {
    case 'ArrowUp':
      next = isClass ? parentOf(view, id) : step(lane, index, -1);
      break;
    case 'ArrowDown':
      next = isClass ? childrenOf(view, id)[0] : step(lane, index, 1);
      break;
    case 'ArrowLeft':
    case 'ArrowRight': {
      if (!isClass) return null;
      const row = sameLayer(view, node);
      next = step(row, row.findIndex((n) => n.id === id), key === 'ArrowLeft' ? -1 : 1);
      break;
    }
    case '[':
    case ']':
      return otherLane(view, node, key === '[' ? -1 : 1);
    case 'Home':
      next = lane[0];
      break;
    case 'End':
      next = lane[lane.length - 1];
      break;
  }
  return next && next.id !== id ? next.id : null;
}
