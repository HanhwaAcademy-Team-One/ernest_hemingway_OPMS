// 제안 관계 그래프의 순수 함수(CR-010 5.2·5.3절): 배치(graphLayout·edgesToDraw)는 서버 칸에 상수를 곱하기만 하고,
// 키보드 이동(nextFocus)은 서버가 준 lane·layer·slot·order·간선만 읽는다. 입력은 계약 예시(contracts/examples)다.
import { describe, expect, it } from 'vitest';
import type { GraphNodeView, ProposalGraphView } from '../contract.gen';
import { GRAPH_CONSTS, edgesToDraw, graphLayout, type NodeBox } from '../pages/ontology/proposals/graphLayout';
import {
  childrenOf, initialSelection, moreParentId, nextFocus, parentOf, relatedIds
} from '../pages/ontology/proposals/nextFocus';
import { clip, nodeAriaLabel } from '../pages/ontology/proposals/graphText';
import { example } from './fetchStub';

const draft = () => example<ProposalGraphView>('ProposalGraphView.nut_draft');
const stale = () => example<ProposalGraphView>('ProposalGraphView.nut_stale_already_present');

const node = (view: ProposalGraphView, id: string): GraphNodeView => {
  const n = view.nodes.find((x) => x.id === id);
  if (!n) throw new Error(`노드 ${id} 없음`);
  return n;
};
const boxOf = (boxes: NodeBox[], id: string): NodeBox => {
  const b = boxes.find((x) => x.id === id);
  if (!b) throw new Error(`상자 ${id} 없음`);
  return b;
};

/** 클래스 차선에 접힌 형제(more) 노드를 하나 더한 보기(서버 id 꼴 'More:<부모 id>:<종류>') */
function withClassMore(): ProposalGraphView {
  const view = draft();
  const more: GraphNodeView = {
    ...node(view, 'Class:Bolt'), id: 'More:Class:Fastener:class', kind: 'more', code: 'more', label: '외 3개', status: 'existing',
    layer: 2, slot: 2, order: 5, flags: [], hidden_count: 3, effective: null, findings: []
  };
  const nodes = [...view.nodes];
  nodes.splice(5, 0, more);
  return { ...view, nodes };
}

describe('graphLayout: 서버 칸 × 상수', () => {
  const { pad, header, classCellW, classCellH, classBoxW, classBoxH, itemW, itemH, itemGap, laneGap } = GRAPH_CONSTS;
  const top = pad + header;

  it('클래스 상자는 slot·layer에, 옆 차선 항목은 order에 상수를 곱한 자리다', () => {
    const layout = graphLayout(draft());
    expect(boxOf(layout.nodes, 'Class:HexNut')).toEqual({
      id: 'Class:HexNut', lane: 'class', x: pad + 1 * classCellW + (classCellW - classBoxW) / 2,
      y: top + 3 * classCellH + (classCellH - classBoxH) / 2, w: classBoxW, h: classBoxH
    });
    expect(boxOf(layout.nodes, 'Class:Fastener').x).toBe(pad + 0.5 * classCellW + (classCellW - classBoxW) / 2);
    const propX = pad + 2 * classCellW + laneGap;
    expect(boxOf(layout.nodes, 'Property:material')).toEqual({
      id: 'Property:material', lane: 'property', x: propX, y: top + itemGap + 1 * (itemH + itemGap), w: itemW, h: itemH
    });
  });

  it('차선은 클래스 → 속성 → 개념 → 표기 순서로 왼쪽부터 놓이고, viewBox가 모든 상자를 담는다', () => {
    const layout = graphLayout(draft());
    expect(layout.lanes.map((l) => l.lane)).toEqual(['class', 'property', 'concept', 'term']);
    const xs = layout.lanes.map((l) => l.x);
    expect([...xs].sort((a, b) => a - b)).toEqual(xs);
    for (const [a, b] of layout.lanes.slice(1).map((l, i) => [layout.lanes[i], l] as const)) {
      expect(b.x).toBe((a?.x ?? 0) + (a?.w ?? 0) + laneGap);
    }
    const last = layout.lanes[layout.lanes.length - 1];
    expect(layout.width).toBe((last?.x ?? 0) + itemW + pad);
    // 클래스 차선 4층(layer 0~3)이 가장 높다
    expect(layout.height).toBe(top + 4 * classCellH + pad);
    for (const b of layout.nodes) {
      expect(b.x).toBeGreaterThanOrEqual(0);
      expect(b.y).toBeGreaterThanOrEqual(top);
      expect(b.x + b.w).toBeLessThanOrEqual(layout.width);
      expect(b.y + b.h).toBeLessThanOrEqual(layout.height);
    }
  });

  it('상자끼리 겹치지 않는다(접힌 노드가 있는 stale 예시 포함)', () => {
    for (const view of [draft(), stale(), withClassMore()]) {
      const boxes = graphLayout(view).nodes;
      for (let i = 0; i < boxes.length; i += 1) {
        for (let j = i + 1; j < boxes.length; j += 1) {
          const a = boxes[i] as NodeBox;
          const b = boxes[j] as NodeBox;
          const overlap = a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
          expect(overlap, `${a.id} ↔ ${b.id}`).toBe(false);
        }
      }
    }
  });

  it('같은 입력은 같은 좌표다. 노드·간선 배열 순서를 섞어도 상자 자리는 같다', () => {
    const view = draft();
    expect(graphLayout(view)).toEqual(graphLayout(draft()));
    const shuffled = { ...view, nodes: [...view.nodes].reverse(), edges: [...view.edges].reverse() };
    const byId = (l: ReturnType<typeof graphLayout>) => Object.fromEntries(l.nodes.map((b) => [b.id, b]));
    expect(byId(graphLayout(shuffled))).toEqual(byId(graphLayout(view)));
    const paths = (l: ReturnType<typeof graphLayout>) => Object.fromEntries(l.edges.map((e) => [e.id, e.d]));
    expect(paths(graphLayout(shuffled))).toEqual(paths(graphLayout(view)));
  });

  it('subclass_of는 자식 위 가운데 → 가운데 높이 → 부모 아래 가운데 꺾은선이다', () => {
    const edges = graphLayout(draft()).edges;
    const d = (id: string) => edges.find((e) => e.id === id)?.d;
    // HexNut(slot 1, layer 3) → Nut(slot 1, layer 2): 곧은 세로선
    expect(d('subclass_of:Class:HexNut->Class:Nut')).toBe('M 268 330 V 308 H 268 V 286');
    // Nut(slot 1, layer 2) → Fastener(slot 0.5, layer 1)
    expect(d('subclass_of:Class:Nut->Class:Fastener')).toBe('M 268 242 V 220 H 184 V 198');
  });

  it('차선을 넘는 간선만 cross이고, 그 간선은 선택한 노드에 걸린 것만 그린다', () => {
    const view = draft();
    const layout = graphLayout(view);
    const cross = (id: string) => layout.edges.find((e) => e.id === id)?.cross;
    expect(cross('declares:Class:Nut->Property:threadSize')).toBe(true);
    expect(cross('subclass_of:Class:Nut->Class:Fastener')).toBe(false);
    expect(cross('in_scheme:Concept:SUS304->Scheme:Material')).toBe(false);

    const none = edgesToDraw(view, layout, null).map((e) => e.id);
    expect(none.every((id) => !layout.edges.find((e) => e.id === id)?.cross)).toBe(true);
    expect(none).toContain('in_scheme:Concept:SUS304->Scheme:Material');

    const nut = edgesToDraw(view, layout, 'Class:Nut').map((e) => e.id);
    expect(nut).toContain('declares:Class:Nut->Property:threadSize');
    expect(nut).not.toContain('declares:Class:HexNut->Property:nutHeight');
    expect(nut.filter((id) => id.startsWith('inherited:'))).toEqual([]); // Nut가 직접 선언했다
  });

  it('선택 클래스의 유효 속성 중 다른 클래스가 선언한 것(declared_at)은 물려받음 점선으로 잇는다', () => {
    const view = draft();
    const drawn = edgesToDraw(view, graphLayout(view), 'Class:HexNut');
    const ids = drawn.map((e) => e.id);
    expect(ids).toContain('declares:Class:HexNut->Property:nutHeight');
    expect(ids).toContain('labels:Term:육각너트->Class:HexNut');
    expect(ids.filter((id) => id.startsWith('inherited:')).sort()).toEqual([
      'inherited:Class:HexNut->Property:material', 'inherited:Class:HexNut->Property:threadSize'
    ]);
  });

  it('끝 노드가 없는 간선은 그리지 않고, 클래스 차선의 more 노드는 부모와 보조선으로 잇는다', () => {
    const view = withClassMore();
    const [first] = view.edges;
    if (!first) throw new Error('간선 없음');
    const layout = graphLayout({ ...view, edges: [...view.edges, { ...first, id: 'declares:Class:Gone->Property:x', source: 'Class:Gone', target: 'Property:x' }] });
    expect(layout.edges.find((e) => e.id.includes('Class:Gone'))).toBeUndefined();
    const link = layout.edges.find((e) => e.kind === 'more');
    expect(link).toMatchObject({ source: 'More:Class:Fastener:class', target: 'Class:Fastener', cross: false });
  });

  it('노드가 없으면 빈 그림이다', () => {
    const layout = graphLayout({ ...draft(), nodes: [], edges: [] });
    expect(layout).toEqual({ width: 2 * pad, height: top + pad, lanes: [], nodes: [], edges: [] });
  });
});

describe('nextFocus: 서버 칸·간선만 읽는 이동', () => {
  const view = draft();

  it('↑ 부모, ↓ 첫 보이는 자식, 맨 위·맨 아래에서는 그대로(null)', () => {
    expect(nextFocus(view, 'Class:HexNut', 'ArrowUp')).toBe('Class:Nut');
    expect(nextFocus(view, 'Class:Nut', 'ArrowDown')).toBe('Class:HexNut');
    expect(nextFocus(view, 'Class:Fastener', 'ArrowDown')).toBe('Class:Bolt'); // slot이 가장 작은 자식
    expect(nextFocus(view, 'Class:MechanicalPart', 'ArrowUp')).toBeNull();
    expect(nextFocus(view, 'Class:HexNut', 'ArrowDown')).toBeNull();
  });

  it('←/→는 같은 layer의 이전·다음 slot, 옆 차선에서는 움직이지 않는다', () => {
    expect(nextFocus(view, 'Class:Nut', 'ArrowLeft')).toBe('Class:Bolt');
    expect(nextFocus(view, 'Class:Bolt', 'ArrowRight')).toBe('Class:Nut');
    expect(nextFocus(view, 'Class:Bolt', 'ArrowLeft')).toBeNull();
    expect(nextFocus(view, 'Property:material', 'ArrowRight')).toBeNull();
  });

  it('옆 차선의 ↑/↓는 이전·다음 항목, Home/End는 차선의 처음·끝', () => {
    expect(nextFocus(view, 'Property:threadSize', 'ArrowDown')).toBe('Property:material');
    expect(nextFocus(view, 'Property:material', 'ArrowUp')).toBe('Property:threadSize');
    expect(nextFocus(view, 'Property:threadSize', 'ArrowUp')).toBeNull();
    expect(nextFocus(view, 'Property:threadSize', 'End')).toBe('Property:nutHeight');
    expect(nextFocus(view, 'Concept:SUS316', 'Home')).toBe('Scheme:Material');
    expect(nextFocus(view, 'Class:HexNut', 'Home')).toBe('Class:MechanicalPart');
    expect(nextFocus(view, 'Class:Fastener', 'End')).toBe('Class:HexNut');
  });

  it('[ / ]는 이전·다음 차선에서 관련된 첫 노드, 관련이 없으면 그 차선의 첫 노드', () => {
    // HexNut의 유효 속성 셋 중 order가 가장 앞
    expect(nextFocus(view, 'Class:HexNut', ']')).toBe('Property:threadSize');
    expect(nextFocus(view, 'Property:nutHeight', '[')).toBe('Class:HexNut');
    expect(nextFocus(view, 'Property:material', ']')).toBe('Scheme:Material');
    expect(nextFocus(view, 'Property:threadSize', ']')).toBe('Scheme:Material'); // 관련 없음 → 첫 노드
    expect(nextFocus(view, 'Term:육각너트', '[')).toBe('Scheme:Material');
    expect(nextFocus(view, 'Term:육각너트', ']')).toBeNull();
    expect(nextFocus(view, 'Class:Nut', '[')).toBeNull();
  });

  it('Esc와 처음 선택은 목표 클래스, 없으면 코드순 첫 새 클래스', () => {
    expect(nextFocus(view, 'Concept:SUS304', 'Escape')).toBe('Class:HexNut');
    expect(initialSelection(view)).toBe('Class:HexNut');
    const noTarget = { ...view, nodes: view.nodes.map((n) => ({ ...n, flags: n.flags.filter((f) => f !== 'target') })) };
    expect(initialSelection(noTarget)).toBe('Class:HexNut'); // HexNut < Nut(코드순)
    const noNew = { ...noTarget, nodes: noTarget.nodes.map((n) => ({ ...n, status: 'existing' as const })) };
    expect(initialSelection(noNew)).toBe('Class:MechanicalPart');
    expect(initialSelection({ ...view, nodes: [] })).toBeNull();
  });

  it('클래스 차선의 more 노드는 id의 부모로 오르내리고 같은 layer에서 옆으로 간다', () => {
    const more = withClassMore();
    expect(moreParentId('More:Class:Fastener:class')).toBe('Class:Fastener');
    expect(moreParentId('Class:Fastener')).toBeNull();
    expect(parentOf(more, 'More:Class:Fastener:class')?.id).toBe('Class:Fastener');
    expect(childrenOf(more, 'Class:Fastener').map((n) => n.id)).toEqual(['Class:Bolt', 'Class:Nut', 'More:Class:Fastener:class']);
    expect(nextFocus(more, 'Class:Nut', 'ArrowRight')).toBe('More:Class:Fastener:class');
    expect(nextFocus(more, 'More:Class:Fastener:class', 'ArrowUp')).toBe('Class:Fastener');
  });

  it('관련 노드는 간선의 반대편과 유효 속성이다(자신 제외, 없는 노드 제외)', () => {
    expect([...relatedIds(view, 'Class:HexNut')].sort()).toEqual([
      'Class:Nut', 'Property:material', 'Property:nutHeight', 'Property:threadSize', 'Term:육각너트'
    ]);
    expect([...relatedIds(stale(), 'Scheme:Material')].sort()).toEqual(['Concept:SUS304', 'Concept:SUS316', 'Property:material']);
  });
});

describe('문구', () => {
  it('라벨은 글자 수로 자르고 말줄임표를 붙인다(코드 포인트 기준)', () => {
    expect(clip('육각너트', 10)).toBe('육각너트');
    expect(clip('아주아주아주긴클래스이름', 5)).toBe('아주아주…');
    expect(Array.from(clip('😀😀😀😀', 3))).toHaveLength(3);
  });

  it('aria-label은 상태·종류·라벨(코드)·상위·표식·검사 건수다', () => {
    const view = example<ProposalGraphView>('ProposalGraphView.nut_invalid_overlay');
    expect(nodeAriaLabel(node(view, 'Class:Nut'), '체결 부품')).toBe('새 클래스 너트(Nut), 상위 체결 부품, 경고 1건');
    expect(nodeAriaLabel(node(view, 'Class:HexNut'), '너트')).toBe('새 클래스 육각너트(HexNut), 상위 너트, 목표, 오류 1건');
    const s = stale();
    expect(nodeAriaLabel(node(s, 'Property:nutHeight'), null)).toBe('기존 속성 너트 높이(nutHeight), 이미 있음, 오류 1건');
    expect(nodeAriaLabel(node(s, 'More:Scheme:Material:concept'), null)).toBe('접힌 항목 외 1개(1개 숨김)');
  });
});
