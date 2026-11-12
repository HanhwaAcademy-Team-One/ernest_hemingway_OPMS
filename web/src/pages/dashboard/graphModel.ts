// 대시보드 온톨로지 그래프(KAN-128)의 원·선과 배치. 원·선은 서버 값(A-31 스키마, A-15 부품 수)을 그대로 옮기기만 한다:
// 클래스 → 상위 클래스(parent), 클래스 → 그 클래스의 유효 속성(A-31 properties, 상속 포함 · 결정 4B).
// 좌표·글자 크기 계산은 공용 forceLayout이 하고, 여기서는 이 그래프의 원·선과 힘의 세기만 정한다.
import type { ClassNode, OntologySchemaView } from '../../contract.gen';
import { liveSimulation as live, settle, type ForceLink, type ForceNode, type ForceTuning, type LiveSimulation as Live } from '../../components/graph/forceLayout';

export { graphFontSize, labelFontSize, neighbors } from '../../components/graph/forceLayout';

export type NodeKind = 'class' | 'property';
export interface GraphNode extends ForceNode {
  // id: 'c:HexBolt' · 'p:threadSize'
  kind: NodeKind;
  code: string;
  label: string;
  leaf: boolean;
}
export type LinkKind = 'subclass' | 'property';
export interface GraphLink extends ForceLink {
  kind: LinkKind;
  required: boolean; // 속성 선: 그 클래스에서 필수인가(A-31 required)
}
export interface GraphModel {
  nodes: GraphNode[];
  links: GraphLink[];
}

const NODE_R = 22; // 모든 노드의 반지름

export type LiveSimulation = Live<GraphNode>;

/** 이 그래프의 힘의 세기. 반발력(charge)이 약하면 클래스·속성 원이 한가운데 뭉쳐 겹쳐 보이므로 크게 둔다(-260 → -1500, 화면 맞춤의 최소 배율 0.3 안에 드는 값).
 *  distance·strength는 그대로라 이어진 원끼리는 같은 거리를 지키고, 이어지지 않은 덩어리만 더 벌어진다 */
export const GRAPH_TUNING: ForceTuning<GraphLink> = {
  charge: -1500, collidePad: 12, center: true,
  distance: (l) => (l.kind === 'subclass' ? 90 : 80),
  strength: (l) => (l.kind === 'subclass' ? 0.7 : 0.15)
};

export const classId = (code: string) => `c:${code}`;
export const propId = (key: string) => `p:${key}`;

/** A-15 트리 → 코드별 부품 수 */
export function partCounts(tree: ClassNode[]): Map<string, number> {
  const out = new Map<string, number>();
  const walk = (n: ClassNode) => { out.set(n.code, n.part_count); n.children.forEach(walk); };
  tree.forEach(walk);
  return out;
}

/** 스키마 → 원·선. 좌표는 아직 없다(layout이 채운다) */
export function buildModel(schema: OntologySchemaView): GraphModel {
  const nodes: GraphNode[] = [
    ...schema.classes.map((c) => ({ id: classId(c.code), kind: 'class' as const, code: c.code, label: c.label, leaf: c.leaf, r: NODE_R, x: 0, y: 0 })),
    ...schema.properties.map((p) => ({ id: propId(p.key), kind: 'property' as const, code: p.key, label: p.label, leaf: false, r: NODE_R, x: 0, y: 0 }))
  ];
  const known = new Set(nodes.map((n) => n.id));
  const links: GraphLink[] = [];
  for (const c of schema.classes) {
    if (c.parent && known.has(classId(c.parent))) links.push({ source: classId(c.code), target: classId(c.parent), kind: 'subclass', required: true });
    for (const p of c.properties) {
      if (known.has(propId(p.prop_key))) links.push({ source: classId(c.code), target: propId(p.prop_key), kind: 'property', required: p.required });
    }
  }
  return { nodes, links };
}

/** 끄는 동안 쓰는 시뮬레이션. model.nodes의 좌표를 직접 바꾼다 */
export function liveSimulation(model: GraphModel): LiveSimulation {
  return live(model.nodes, model.links, GRAPH_TUNING);
}

/** 보이는 원만으로 좌표를 계산해 새 배열로 돌려준다(입력은 바꾸지 않는다) */
export function layout(model: GraphModel, showProperties: boolean): GraphModel {
  const shownNodes = model.nodes.filter((n) => showProperties || n.kind === 'class');
  const shown = new Set(shownNodes.map((n) => n.id));
  const links = model.links.filter((l) => shown.has(l.source) && shown.has(l.target));
  return { nodes: settle(shownNodes, links, GRAPH_TUNING), links };
}
