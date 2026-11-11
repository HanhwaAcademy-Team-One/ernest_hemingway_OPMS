// 제안 관계 그래프의 원·선과 배치(KAN-133): 노드·선은 A-34 서버 값 그대로이고, 좌표만 힘 기반으로 계산한다. 입력은 계약 예시다.
import { describe, expect, it } from 'vitest';
import { clipToEm, graphFontSize } from '../components/graph/forceLayout';
import type { GraphNodeView, ProposalGraphView } from '../contract.gen';
import { inheritedLinks, linesToDraw, proposalModel } from '../pages/ontology/proposals/graphForce';
import { example } from './fetchStub';

const draft = () => example<ProposalGraphView>('ProposalGraphView.nut_draft');
const stale = () => example<ProposalGraphView>('ProposalGraphView.nut_stale_already_present');

function withClassMore(): ProposalGraphView {
  const view = draft();
  const bolt = view.nodes.find((n) => n.id === 'Class:Bolt') as GraphNodeView;
  const more: GraphNodeView = { ...bolt, id: 'More:Class:Fastener:class', kind: 'more', code: 'more', label: '외 3개', status: 'existing', flags: [], hidden_count: 3, effective: null, findings: [] };
  return { ...view, nodes: [...view.nodes, more] };
}

describe('proposalModel: 서버 값 그대로 + 힘 기반 좌표', () => {
  it('응답의 노드·간선을 모두 옮긴다', () => {
    const view = draft();
    const model = proposalModel(view);
    expect(model.nodes.map((n) => n.id).sort()).toEqual(view.nodes.map((n) => n.id).sort());
    expect(model.links.map((l) => l.id).sort()).toEqual(view.edges.map((e) => e.id).sort());
  });

  it('같은 입력이면 같은 좌표이고 모두 유한하다', () => {
    const coords = (v: ProposalGraphView) => proposalModel(v).nodes.map((n) => [n.id, n.x, n.y]);
    expect(coords(draft())).toEqual(coords(draft()));
    expect(proposalModel(stale()).nodes.every((n) => Number.isFinite(n.x) && Number.isFinite(n.y))).toBe(true);
  });

  it('처음 선택(목표 클래스)을 가운데에 고정한다', () => {
    const target = proposalModel(draft()).nodes.find((n) => n.id === 'Class:HexNut');
    expect(target).toMatchObject({ x: 0, y: 0, fx: 0, fy: 0 });
  });

  it('원끼리 겹치지 않고 모든 원의 크기가 같다', () => {
    for (const view of [draft(), stale(), withClassMore()]) {
      const { nodes } = proposalModel(view);
      expect(new Set(nodes.map((n) => n.r)).size).toBe(1);
      for (const p of nodes) for (const q of nodes) {
        if (p.id < q.id) expect(Math.hypot(p.x - q.x, p.y - q.y), `${p.id} ↔ ${q.id}`).toBeGreaterThan(p.r + q.r);
      }
    }
  });

  it('끝 노드가 없는 간선은 그리지 않고, 접힌 노드는 차선과 관계없이 부모와 보조선으로 잇는다', () => {
    const view = withClassMore();
    const [first] = view.edges;
    if (!first) throw new Error('간선 없음');
    const model = proposalModel({ ...view, edges: [...view.edges, { ...first, id: 'declares:Class:Gone->Property:x', source: 'Class:Gone', target: 'Property:x' }] });
    expect(model.links.find((l) => l.id.includes('Class:Gone'))).toBeUndefined();
    expect(model.links.find((l) => l.kind === 'more')).toMatchObject({ source: 'More:Class:Fastener:class', target: 'Class:Fastener', group: 'class' });
    const concept = proposalModel(stale()).links.find((l) => l.source === 'More:Scheme:Material:concept');
    expect(concept).toMatchObject({ kind: 'more', target: 'Scheme:Material', group: 'concept' });
  });

  it('노드가 없으면 빈 모델이다', () => {
    expect(proposalModel({ ...draft(), nodes: [], edges: [] })).toEqual({ nodes: [], links: [] });
  });
});

describe('그릴 선', () => {
  it('선택한 클래스의 물려받은 속성(declared_at이 다른 클래스)은 보조선으로 더하고 힘에는 넣지 않는다', () => {
    const view = draft();
    const model = proposalModel(view);
    expect(inheritedLinks(view, model.links, 'Class:HexNut').map((l) => l.id).sort()).toEqual([
      'inherited:Class:HexNut->Property:material', 'inherited:Class:HexNut->Property:threadSize'
    ]);
    expect(inheritedLinks(view, model.links, 'Class:Nut')).toEqual([]); // Nut가 직접 선언했다
    expect(model.links.some((l) => l.kind === 'inherited')).toBe(false);
  });

  it('꺼 둔 묶음의 선은 빼고, 클래스 계층은 항상 남는다', () => {
    const view = draft();
    const { links } = proposalModel(view);
    const off = linesToDraw(view, links, 'Class:HexNut', new Set(['property', 'concept', 'term'] as const));
    expect(off.length).toBeGreaterThan(0);
    expect(off.every((l) => l.kind === 'subclass_of')).toBe(true);
  });

  it('같은 두 노드 사이의 선은 관계 이름이 겹치지 않게 순번을 받는다', () => {
    const view = draft();
    const { links } = proposalModel(view);
    const [first] = links;
    if (!first) throw new Error('선 없음');
    const twin = { ...first, id: 'key_property:twin', kind: 'key_property' as const };
    const drawn = linesToDraw(view, [first, twin], null, new Set());
    expect(drawn.map((l) => l.stack)).toEqual([0, 1]);
  });
});

describe('원 안 이름', () => {
  it('폭이 넘치면 전각·반각 폭으로 자르고 말줄임표를 붙인다', () => {
    expect(clipToEm('육각너트', 6)).toBe('육각너트');
    expect(clipToEm('아주아주긴클래스이름', 6)).toBe('아주아주긴…');
    expect(clipToEm('abcdefghijklmn', 6)).toBe('abcdefgh…');
  });

  it('잘린 이름은 원 안에 읽을 수 있는 크기로 들어간다', () => {
    const size = graphFontSize([{ label: clipToEm('아주아주아주아주긴클래스이름', 6), r: 22 }]);
    expect(size).toBeGreaterThan(6);
  });
});
