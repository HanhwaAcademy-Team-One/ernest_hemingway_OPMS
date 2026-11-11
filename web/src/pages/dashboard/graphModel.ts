// 대시보드 온톨로지 그래프(KAN-128)의 원·선과 배치. 원·선은 서버 값(A-31 스키마, A-15 부품 수)을 그대로 옮기기만 한다:
// 클래스 → 상위 클래스(parent), 클래스 → 그 클래스의 유효 속성(A-31 properties, 상속 포함 · 결정 4B).
// 첫 배치는 d3-force로 한 번에 계산한다(정해진 횟수만 돌려 같은 입력이면 같은 좌표). 노드를 끄는 동안에는 같은 힘으로
// 시뮬레이션을 돌려 다른 노드가 밀려나고 당겨진다(liveSimulation).
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type Simulation, type SimulationNodeDatum } from 'd3-force';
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

const NODE_R = 22; // 모든 노드의 반지름
const TICKS = 300; // 배치 계산 횟수. 원 수십 개에서 자리가 충분히 잡히는 값
const SEED_RADIUS = 200;

export type LiveSimulation = Simulation<GraphNode, undefined>;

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

/** 노드끼리 밀어내는 힘, 선으로 이어진 노드를 당기는 힘, 겹침 방지, 가운데로 모으는 힘. d3가 links를 바꾸므로 사본을 넘긴다 */
function withForces(nodes: GraphNode[], links: GraphLink[]): LiveSimulation {
  const simLinks = links.map((l) => ({ ...l }));
  return forceSimulation(nodes)
    .force('charge', forceManyBody().strength(-260))
    .force('link', forceLink<GraphNode, (typeof simLinks)[number]>(simLinks).id((n) => n.id)
      .distance((l) => (l.kind === 'subclass' ? 90 : 80)).strength((l) => (l.kind === 'subclass' ? 0.7 : 0.15)))
    .force('collide', forceCollide<GraphNode>((n) => n.r + 6))
    .force('x', forceX(0).strength(0.04))
    .force('y', forceY(0).strength(0.04))
    .force('center', forceCenter(0, 0));
}

/** 끄는 동안 쓰는 시뮬레이션. model.nodes의 좌표를 직접 바꾼다. 멈춘 채로 돌려주고, 끌기를 시작할 때 restart한다.
 *  center는 뺀다(있으면 노드 하나를 끌 때 나머지 전체가 반대로 미끄러진다) */
export function liveSimulation(model: GraphModel): LiveSimulation {
  return withForces(model.nodes, model.links).force('center', null).alpha(0).stop();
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
  withForces(nodes, links).stop().tick(TICKS);
  return { nodes, links };
}

const LABEL_SHOW_EM = 4; // 이 폭(한글 4글자)의 이름이 LABEL_SHOW_PX로 보이는 배율부터 모든 노드의 글자를 함께 보인다
const LABEL_SHOW_PX = 8;
const LABEL_MAX_PX = 14; // 확대해도 화면에서 이보다 커지지 않는다
const LABEL_INSET = 2; // 노드 테두리 안쪽 여백
const LINE_EM = 1.2; // 글자 높이(글꼴 크기 대비)
const WIDE_CHAR = /[\u1100-\u11ff\u3000-\u9fff\uac00-\ud7a3\uff00-\uffef]/; // 한글·한자 등 전각 글자

/** 글자 폭(글꼴 크기 대비). 캔버스로 재지 않고 넉넉하게 어림한다: 전각 글자 1, 그 밖 0.62 */
const labelEm = (label: string) => Array.from(label).reduce((sum, ch) => sum + (WIDE_CHAR.test(ch) ? 1 : 0.62), 0);

/** 글자 상자의 모서리가 원 안에 드는 가장 큰 글꼴 크기 */
const fitSize = (widthEm: number, r: number) => (r - LABEL_INSET) / Math.hypot(widthEm / 2, LINE_EM / 2);

/** 그래프 전체가 함께 쓰는 글꼴 크기(그래프 좌표): 가장 긴 이름도 한 줄로 노드 안에 들어가는 값. 이름은 나누지 않는다(뜻이 손상된다) */
export function graphFontSize(nodes: Pick<GraphNode, 'label' | 'r'>[]): number {
  return Math.min(...nodes.map((n) => fitSize(labelEm(n.label), n.r)));
}

/** 이 배율에서 그릴 글꼴 크기(그래프 좌표). 모든 노드가 같은 값을 쓰고 같은 배율에서 함께 나타난다. 확대에 맞춰 커지다가 상한에서 멈춘다 */
export function labelFontSize(base: number, r: number, zoom: number): number | null {
  if (fitSize(LABEL_SHOW_EM, r) * zoom < LABEL_SHOW_PX) return null;
  return Math.min(base, LABEL_MAX_PX / zoom);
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
