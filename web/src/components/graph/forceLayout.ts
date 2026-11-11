// 힘 기반 그래프의 공용 계산(KAN-128 대시보드에서 뽑음, KAN-133). 화면마다 노드·선의 뜻은 다르고, 여기서는 좌표와 글자 크기만 계산한다.
// 첫 배치는 d3-force로 한 번에 계산한다(정해진 횟수만 돌려 같은 입력이면 같은 좌표). 노드를 끄는 동안에는 같은 힘으로
// 시뮬레이션을 돌려 다른 노드가 밀려나고 당겨진다(liveSimulation).
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type Simulation, type SimulationNodeDatum } from 'd3-force';

export interface ForceNode extends SimulationNodeDatum {
  id: string;
  r: number;
  x: number;
  y: number;
}

export interface ForceLink {
  source: string;
  target: string;
}

/** 화면마다 다른 힘의 세기 */
export interface ForceTuning<L extends ForceLink> {
  charge: number; // 노드끼리 밀어내는 힘(음수)
  collidePad: number; // 겹침 방지에 더하는 여백
  center: boolean; // 첫 배치에서 무게 중심을 가운데로 옮길지(가운데에 고정한 노드가 있으면 끈다)
  distance: (link: L) => number;
  strength: (link: L) => number;
}

export type LiveSimulation<N extends ForceNode> = Simulation<N, undefined>;

const TICKS = 300; // 배치 계산 횟수. 원 수십 개에서 자리가 충분히 잡히는 값
const SEED_RADIUS = 200;

/** 노드끼리 밀어내는 힘, 선으로 이어진 노드를 당기는 힘, 겹침 방지, 가운데로 모으는 힘. d3가 links를 바꾸므로 사본을 넘긴다 */
function withForces<N extends ForceNode, L extends ForceLink>(nodes: N[], links: L[], tuning: ForceTuning<L>): LiveSimulation<N> {
  const simLinks = links.map((l) => ({ ...l }));
  const sim = forceSimulation(nodes)
    .force('charge', forceManyBody().strength(tuning.charge))
    .force('link', forceLink<N, L>(simLinks).id((n) => n.id).distance((l) => tuning.distance(l)).strength((l) => tuning.strength(l)))
    .force('collide', forceCollide<N>((n) => n.r + tuning.collidePad))
    .force('x', forceX(0).strength(0.04))
    .force('y', forceY(0).strength(0.04));
  return tuning.center ? sim.force('center', forceCenter(0, 0)) : sim;
}

/** 끄는 동안 쓰는 시뮬레이션. nodes의 좌표를 직접 바꾼다. 멈춘 채로 돌려주고, 끌기를 시작할 때 restart한다.
 *  center는 뺀다(있으면 노드 하나를 끌 때 나머지 전체가 반대로 미끄러진다) */
export function liveSimulation<N extends ForceNode, L extends ForceLink>(nodes: N[], links: L[], tuning: ForceTuning<L>): LiveSimulation<N> {
  return withForces(nodes, links, tuning).force('center', null).alpha(0).stop();
}

/** 좌표를 계산해 새 배열로 돌려준다(입력은 바꾸지 않는다). 처음 자리는 원 둘레에 고르게 둔다. pinId 노드는 가운데에 고정한다 */
export function settle<N extends ForceNode, L extends ForceLink>(nodes: N[], links: L[], tuning: ForceTuning<L>, pinId: string | null = null): N[] {
  const placed = nodes.map((n, i, all) => {
    if (n.id === pinId) return { ...n, x: 0, y: 0, fx: 0, fy: 0, vx: 0, vy: 0 };
    const a = (2 * Math.PI * i) / Math.max(1, all.length);
    return { ...n, x: Math.cos(a) * SEED_RADIUS, y: Math.sin(a) * SEED_RADIUS, vx: 0, vy: 0 };
  });
  withForces(placed, links, tuning).stop().tick(TICKS);
  return placed;
}

const LABEL_SHOW_EM = 4; // 이 폭(한글 4글자)의 이름이 LABEL_SHOW_PX로 보이는 배율부터 모든 노드의 글자를 함께 보인다
const LABEL_SHOW_PX = 8;
const LABEL_MAX_PX = 14; // 확대해도 화면에서 이보다 커지지 않는다
const LABEL_INSET = 2; // 노드 테두리 안쪽 여백
const LINE_EM = 1.2; // 글자 높이(글꼴 크기 대비)
const NARROW_EM = 0.62;
const WIDE_CHAR = /[\u1100-\u11ff\u3000-\u9fff\uac00-\ud7a3\uff00-\uffef]/; // 한글·한자 등 전각 글자

/** 글자 하나의 폭(글꼴 크기 대비). 캔버스로 재지 않고 넉넉하게 어림한다: 전각 글자 1, 그 밖 0.62 */
const charEm = (ch: string) => (WIDE_CHAR.test(ch) ? 1 : NARROW_EM);
const labelEm = (label: string) => Array.from(label).reduce((sum, ch) => sum + charEm(ch), 0);

/** 글자 폭 기준으로 잘라 '…'를 붙인다. 전체 이름은 부르는 화면이 title·상세로 보인다 */
export function clipToEm(label: string, maxEm: number): string {
  if (labelEm(label) <= maxEm) return label;
  let used = 1; // '…'의 폭
  let out = '';
  for (const ch of Array.from(label)) {
    used += charEm(ch);
    if (used > maxEm) break;
    out += ch;
  }
  return `${out}…`;
}

/** 글자 상자의 모서리가 원 안에 드는 가장 큰 글꼴 크기 */
const fitSize = (widthEm: number, r: number) => (r - LABEL_INSET) / Math.hypot(widthEm / 2, LINE_EM / 2);

/** 그래프 전체가 함께 쓰는 글꼴 크기(그래프 좌표): 가장 긴 이름도 한 줄로 노드 안에 들어가는 값. 이름은 나누지 않는다(뜻이 손상된다) */
export function graphFontSize(nodes: { label: string; r: number }[]): number {
  return Math.min(...nodes.map((n) => fitSize(labelEm(n.label), n.r)));
}

/** 이 배율에서 그릴 글꼴 크기(그래프 좌표). 모든 노드가 같은 값을 쓰고 같은 배율에서 함께 나타난다. 확대에 맞춰 커지다가 상한에서 멈춘다 */
export function labelFontSize(base: number, r: number, zoom: number): number | null {
  if (fitSize(LABEL_SHOW_EM, r) * zoom < LABEL_SHOW_PX) return null;
  return Math.min(base, LABEL_MAX_PX / zoom);
}

/** 고른 원과 바로 이어진 원(자신 포함) */
export function neighbors(links: ForceLink[], id: string): Set<string> {
  const out = new Set([id]);
  for (const l of links) {
    if (l.source === id) out.add(l.target);
    if (l.target === id) out.add(l.source);
  }
  return out;
}
