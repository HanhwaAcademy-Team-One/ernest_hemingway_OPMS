// 제안 관계 그래프의 원·선과 배치(KAN-133). 노드·선·상태는 A-34 서버 값을 옮기기만 하고, 좌표는 공용 forceLayout이 계산한다.
// 같은 입력이면 같은 좌표다. 처음 선택(목표 클래스)을 가운데에 고정한다.
import type { ProposalGraphView } from '../../../contract.gen';
import { clipToEm, graphFontSize, settle, type ForceLink, type ForceNode, type ForceTuning } from '../../../components/graph/forceLayout';
import { initialSelection, moreParentId, relatedIds } from './nextFocus';
import type { GraphEdgeKind, GraphLane, GraphStatus } from './graphText';

/** 'more'는 접힌 노드와 부모를 잇는 보조선(서버 간선이 아니다), 'inherited'는 선택 클래스의 물려받은 속성 */
export type DrawnEdgeKind = GraphEdgeKind | 'more' | 'inherited';

export interface ProposalNode extends ForceNode {
  label: string; // 원 안에 그릴 이름. 전체는 title과 상세 패널에 있다
}

export interface ProposalLink extends ForceLink {
  id: string;
  kind: DrawnEdgeKind;
  status: GraphStatus;
  group: GraphLane; // 체크박스로 끄는 묶음
}

/** 같은 두 노드 사이의 몇 번째 선인가. 관계 이름이 겹치지 않게 한다 */
export interface DrawnLine extends ProposalLink {
  stack: number;
}

export interface ProposalModel {
  nodes: ProposalNode[];
  links: ProposalLink[];
}

const NODE_R = 22; // 모든 노드의 반지름(대시보드와 같다)
const LABEL_MAX_EM = 6; // 원 안 이름의 최대 폭. LLM 문자열이 길어도 전체 글자가 읽을 수 있는 크기로 남는다

const GROUP_OF_EDGE: Record<GraphEdgeKind, GraphLane> = {
  subclass_of: 'class', declares: 'property', key_property: 'property', distinguished_by: 'property',
  uses_scheme: 'concept', in_scheme: 'concept', broader: 'concept', labels: 'term', collides_with: 'term'
};

/** 선 종류별 [길이, 당기는 세기]. 계층·소속은 강하게, 클래스와 속성 사이는 약하게 당긴다 */
const LINK_FORCE: Record<DrawnEdgeKind, readonly [number, number]> = {
  subclass_of: [90, 0.7], more: [70, 0.7], in_scheme: [70, 0.6], broader: [70, 0.6], labels: [80, 0.5], uses_scheme: [90, 0.4],
  declares: [110, 0.2], key_property: [110, 0.2], distinguished_by: [110, 0.2], collides_with: [110, 0.2], inherited: [110, 0]
};

export const PROPOSAL_TUNING: ForceTuning<ProposalLink> = {
  charge: -320, collidePad: 14, center: false, // 글자 표식이 원 위에 붙어 대시보드보다 넓게 벌린다
  distance: (l) => LINK_FORCE[l.kind][0],
  strength: (l) => LINK_FORCE[l.kind][1]
};

/** 접힌 노드를 부모와 잇는 보조선. id 꼴 'More:<부모 id>:<종류>'에서 부모를 읽는다 */
function moreLinks(view: ProposalGraphView, known: Set<string>): ProposalLink[] {
  const out: ProposalLink[] = [];
  for (const n of view.nodes) {
    const parentId = n.kind === 'more' ? moreParentId(n.id) : null;
    if (parentId === null || !known.has(parentId)) continue;
    out.push({ id: `more:${n.id}->${parentId}`, source: n.id, target: parentId, kind: 'more', status: 'existing', group: n.lane });
  }
  return out;
}

/** A-34 → 원·선과 좌표. 끝 노드가 없는 간선은 그리지 않는다 */
export function proposalModel(view: ProposalGraphView): ProposalModel {
  const known = new Set(view.nodes.map((n) => n.id));
  const links: ProposalLink[] = view.edges
    .filter((e) => known.has(e.source) && known.has(e.target))
    .map((e) => ({ id: e.id, source: e.source, target: e.target, kind: e.kind, status: e.status, group: GROUP_OF_EDGE[e.kind] }));
  links.push(...moreLinks(view, known));
  const nodes: ProposalNode[] = view.nodes.map((n) => ({ id: n.id, r: NODE_R, x: 0, y: 0, label: clipToEm(n.label, LABEL_MAX_EM) }));
  return { nodes: settle(nodes, links, PROPOSAL_TUNING, initialSelection(view)), links };
}

export const proposalFontSize = (model: ProposalModel) => graphFontSize(model.nodes);

/** 선택한 클래스의 유효 속성 중 다른 클래스에서 선언한 것(declared_at, 서버 값). 힘에는 넣지 않아 선택을 바꿔도 노드가 움직이지 않는다 */
export function inheritedLinks(view: ProposalGraphView, links: ProposalLink[], selectedId: string | null): ProposalLink[] {
  const node = view.nodes.find((n) => n.id === selectedId);
  if (!node?.effective) return [];
  const linked = new Set(links.filter((l) => l.source === node.id || l.target === node.id).flatMap((l) => [l.source, l.target]));
  const related = relatedIds(view, node.id);
  return node.effective
    .map((p) => ({ p, targetId: `Property:${p.prop}` }))
    .filter(({ p, targetId }) => p.declared_at !== node.code && !linked.has(targetId) && related.has(targetId))
    .map(({ targetId }) => ({ id: `inherited:${node.id}->${targetId}`, source: node.id, target: targetId, kind: 'inherited' as const, status: 'existing' as const, group: 'property' as const }));
}

/** 실제로 그릴 선: 꺼 둔 묶음을 뺀 전부 + 선택 클래스의 물려받은 속성 */
export function linesToDraw(view: ProposalGraphView, links: ProposalLink[], selectedId: string | null, off: ReadonlySet<GraphLane>): DrawnLine[] {
  const seen = new Map<string, number>();
  return [...links, ...inheritedLinks(view, links, selectedId)]
    .filter((l) => !off.has(l.group))
    .map((l) => {
      const pair = [l.source, l.target].sort().join('|');
      const stack = seen.get(pair) ?? 0;
      seen.set(pair, stack + 1);
      return { ...l, stack };
    });
}
