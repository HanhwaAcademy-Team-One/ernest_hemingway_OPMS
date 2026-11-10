// 대시보드 온톨로지 그래프(KAN-128)의 원·선과 배치. 원·선은 서버 값(A-31 스키마, A-15 부품 수)을 그대로 옮기기만 한다:
// 클래스 → 상위 클래스(parent), 클래스 → 그 클래스의 유효 속성(A-31 properties, 상속 포함 · 결정 4B).
// 배치(좌표)는 d3-force로 한 번에 계산한다(애니메이션 없이 정해진 횟수만 돌려, 같은 입력이면 같은 좌표).
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type SimulationNodeDatum } from 'd3-force';
import type { ClassNode, OntologySchemaView } from '../../contract.gen';

export type NodeKind = 'class' | 'property';
export interface GraphNode extends SimulationNodeDatum {
  id: string; // 'c:HexBolt' · 'p:threadSize'
  kind: NodeKind;
  code: string;
  label: string;
  leaf: boolean;
  r: number;
  x: number;
  y: number;
}
export type LinkKind = 'subclass' | 'property';
export interface GraphLink {
  source: string;
  target: string;
  kind: LinkKind;
  required: boolean; // 속성 선: 그 클래스에서 필수인가(A-31 required)
}
export interface GraphModel {
  nodes: GraphNode[];
  links: GraphLink[];
}

const CLASS_R = 26;
const LEAF_R = 22;
const PROP_R = 16;
const TICKS = 300; // 배치 계산 횟수. 원 수십 개에서 자리가 충분히 잡히는 값
const SEED_RADIUS = 200;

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
    ...schema.classes.map((c) => ({ id: classId(c.code), kind: 'class' as const, code: c.code, label: c.label, leaf: c.leaf, r: c.leaf ? LEAF_R : CLASS_R, x: 0, y: 0 })),
    ...schema.properties.map((p) => ({ id: propId(p.key), kind: 'property' as const, code: p.key, label: p.label, leaf: false, r: PROP_R, x: 0, y: 0 }))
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

/** 보이는 원만으로 좌표를 계산해 새 배열로 돌려준다(입력은 바꾸지 않는다). 처음 자리는 원 둘레에 고르게 둔다 */
export function layout(model: GraphModel, showProperties: boolean): GraphModel {
  const nodes = model.nodes.filter((n) => showProperties || n.kind === 'class')
    .map((n, i, all) => {
      const a = (2 * Math.PI * i) / Math.max(1, all.length);
      return { ...n, x: Math.cos(a) * SEED_RADIUS, y: Math.sin(a) * SEED_RADIUS, vx: 0, vy: 0 };
    });
  const shown = new Set(nodes.map((n) => n.id));
  const links = model.links.filter((l) => shown.has(l.source) && shown.has(l.target));
  const simLinks = links.map((l) => ({ ...l }));
  forceSimulation(nodes)
    .force('charge', forceManyBody().strength(-260))
    .force('link', forceLink<GraphNode, (typeof simLinks)[number]>(simLinks).id((n) => n.id)
      .distance((l) => (l.kind === 'subclass' ? 90 : 80)).strength((l) => (l.kind === 'subclass' ? 0.7 : 0.15)))
    .force('collide', forceCollide<GraphNode>((n) => n.r + 6))
    .force('x', forceX(0).strength(0.04))
    .force('y', forceY(0).strength(0.04))
    .force('center', forceCenter(0, 0))
    .stop()
    .tick(TICKS);
  return { nodes, links };
}

/** 고른 원과 바로 이어진 원(자신 포함) */
export function neighbors(links: GraphLink[], id: string): Set<string> {
  const out = new Set([id]);
  for (const l of links) {
    if (l.source === id) out.add(l.target);
    if (l.target === id) out.add(l.source);
  }
  return out;
}
