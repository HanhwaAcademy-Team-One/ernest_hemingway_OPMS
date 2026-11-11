// 제안 관계 그래프의 키보드 이동과 문구(CR-010 5.2·5.3절). 키보드 이동(nextFocus)은 서버가 준 lane·layer·slot·order·간선만 읽는다.
// 입력은 계약 예시(contracts/examples)다. 배치는 graphForce.test.ts가 본다.
import { describe, expect, it } from 'vitest';
import type { GraphNodeView, ProposalGraphView } from '../contract.gen';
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
