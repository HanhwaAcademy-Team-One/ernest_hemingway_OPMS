// 제안 관계 그래프 컴포넌트(CR-010 C10-3): 서버 값(A-34 계약 예시)만 그리는지, 상태가 색 말고도 모양·글자로 구별되는지,
// 키보드(roving tabindex·nextFocus·Enter·Esc), 표 보기의 같은 내용, 신뢰할 수 없는 문자열을 텍스트로만 그리는지,
// 브라우저 저장소가 실패해도 그려지는지 본다. 화면 판단(허용 조치 계산)은 하지 않는다.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ProposalGraphView } from '../contract.gen';
import { NodeDetail } from '../pages/ontology/proposals/NodeDetail';
import { ProposalGraph } from '../pages/ontology/proposals/ProposalGraph';
import { GRAPH_VIEW_STORAGE_KEY } from '../pages/ontology/proposals/graphProps';
import { assertMatches } from './schema';
import { example } from './fetchStub';

const EXAMPLES = ['nut_draft', 'nut_stale_already_present', 'nut_invalid_overlay', 'nut_accepted_history'] as const;
const graphOf = (name: (typeof EXAMPLES)[number]): ProposalGraphView => {
  const view = example<ProposalGraphView>(`ProposalGraphView.${name}`);
  assertMatches('ProposalGraphView', view);
  return view;
};

function mobile(matches: boolean) {
  vi.stubGlobal('matchMedia', () => ({ matches, addEventListener: () => {}, removeEventListener: () => {} }));
}

/** 페이지(C10-4)처럼 선택을 들고 그래프와 상세를 함께 그린다 */
function Harness({ view, initial = null, onSelect }: { view: ProposalGraphView; initial?: string | null; onSelect?: (id: string) => void }) {
  const [selected, setSelected] = useState<string | null>(initial);
  const node = view.nodes.find((n) => n.id === selected) ?? null;
  return (
    <>
      <ProposalGraph view={view} selectedId={selected} onSelect={(id) => { onSelect?.(id); setSelected(id); }} />
      <NodeDetail view={view} node={node} />
    </>
  );
}

const nodeEl = (id: string) => {
  const el = document.querySelector<SVGGElement>(`[data-node-id="${CSS.escape(id)}"]`);
  if (!el) throw new Error(`노드 ${id} 없음`);
  return el;
};
const nodeShape = (id: string) => nodeEl(id).querySelector('circle[data-shape]') as SVGCircleElement;
const marks = (id: string) => [...nodeEl(id).querySelectorAll('[data-mark]')].map((m) => m.getAttribute('data-mark'));
const detail = () => screen.getByRole('region', { name: '노드 상세' });
const focusables = () => [...document.querySelectorAll('[data-node-id]')].filter((n) => n.getAttribute('tabindex') === '0');

beforeEach(() => {
  localStorage.clear();
  mobile(false);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('그래프 그리기(서버 값)', () => {
  it.each(EXAMPLES)('%s: 노드 수 = 응답 노드 수, 처음 선택은 목표 클래스이고 onSelect로 알린다', (name) => {
    const view = graphOf(name);
    const onSelect = vi.fn();
    render(<Harness view={view} onSelect={onSelect} />);
    expect(document.querySelectorAll('svg [data-node-id]')).toHaveLength(view.nodes.length);
    expect(onSelect).toHaveBeenCalledWith('Class:HexNut');
    expect(nodeEl('Class:HexNut')).toHaveAttribute('aria-pressed', 'true');
    expect(within(detail()).getByRole('heading', { name: '육각너트' })).toBeInTheDocument();
  });

  it('선택을 받으면 처음 선택을 따로 알리지 않는다', () => {
    const onSelect = vi.fn();
    render(<Harness view={graphOf('nut_draft')} initial="Class:Nut" onSelect={onSelect} />);
    expect(onSelect).not.toHaveBeenCalled();
    expect(nodeEl('Class:Nut')).toHaveAttribute('aria-pressed', 'true');
  });

  it('새 = 점선 테두리 + \'새\', 기존 = 표식 없는 실선, 목표는 \'목표\' 표식', () => {
    render(<Harness view={graphOf('nut_draft')} />);
    expect(marks('Class:HexNut')).toEqual(['새', '목표']);
    expect(nodeShape('Class:HexNut')).toHaveAttribute('stroke-dasharray', '5 3');
    expect(marks('Property:nutHeight')).toEqual(['새']);
    expect(marks('Class:Bolt')).toEqual([]);
    expect(nodeShape('Class:Bolt')).not.toHaveAttribute('stroke-dasharray');
    expect(nodeEl('Class:HexNut')).toHaveAccessibleName('새 클래스 육각너트(HexNut), 상위 너트, 목표');
  });

  it('stale: 영향(changed)·이미 있음(already_present)·접힌 노드(more)를 모양과 글자로 구별한다', () => {
    render(<Harness view={graphOf('nut_stale_already_present')} />);
    expect(marks('Class:Bolt')).toEqual(['영향']);
    expect(nodeShape('Class:Bolt')).toHaveAttribute('stroke-width', '2');
    expect(marks('Property:nutHeight')).toEqual(['이미 있음']);
    expect(nodeEl('Property:nutHeight').querySelector('[data-finding="error"]')).toHaveTextContent('1');
    expect(nodeEl('Property:nutHeight')).toHaveAccessibleName('기존 속성 너트 높이(nutHeight), 이미 있음, 오류 1건');
    const more = nodeEl('More:Scheme:Material:concept');
    expect(more).toHaveTextContent('외 1개');
    expect(nodeShape('More:Scheme:Material:concept')).toHaveAttribute('stroke-dasharray', '1.5 3');
    // 고르면 상세에 접힌 수
    act(() => more.dispatchEvent(new MouseEvent('click', { bubbles: true })));
    expect(within(detail()).getByText('1개(그래프 상한으로 접었습니다)')).toBeInTheDocument();
  });

  it('덮어 그리기(invalid): 띠 문구, 노드 검사 표식(오류 원·경고 마름모), 노드에 붙지 않은 검사 결과', () => {
    render(<Harness view={graphOf('nut_invalid_overlay')} />);
    expect(screen.getByText(/가상으로 적용하면 컴파일에 실패합니다/)).toBeInTheDocument();
    expect(nodeEl('Class:HexNut').querySelector('circle[data-finding], [data-finding="error"] circle')).not.toBeNull();
    expect(nodeEl('Class:Nut').querySelector('[data-finding="warning"] polygon')).not.toBeNull();
    const outside = screen.getByRole('region', { name: '노드에 붙지 않은 검사 결과' });
    expect(within(outside).getByText('가상 적용 컴파일 실패(1건)')).toBeInTheDocument();
    expect(within(outside).getByText('현재 기준')).toBeInTheDocument();
    // 상세: 유효 속성이 일부임을 알리고 검사 출처를 글로 보인다
    expect(within(detail()).getByText(/일부만 보입니다|일부\)/)).toBeInTheDocument();
    expect(within(detail()).getByText('부모 클래스의 핵심 속성을 다시 정의할 수 없다')).toBeInTheDocument();
  });

  it('컴파일 실패 띠: 서버 검사 결과(compile·lint 오류)의 이유를 띠 안에 보인다', () => {
    render(<Harness view={graphOf('nut_invalid_overlay')} />);
    const note = screen.getByText(/가상으로 적용하면 컴파일에 실패합니다/).closest('[role="note"]') as HTMLElement;
    expect(within(note).getByText(/아래 검사 결과에서 이유를 확인하세요/)).toBeInTheDocument();
    const reasons = within(note).getByRole('list', { name: '컴파일 실패 이유' });
    // 노드에 붙지 않은 항목(target 없음)과 노드에 붙은 항목(target 있음)을 함께 모으고, 같은 항목은 한 번이다
    expect(within(reasons).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'compile가상 적용 컴파일 실패(1건)', 'compileClass:HexNut부모 클래스의 핵심 속성을 다시 정의할 수 없다']);
  });

  it('컴파일 실패 띠: L5 같은 lint 오류 문장(사람이 할 일 포함)을 서버가 준 그대로 텍스트로 그린다', () => {
    const view = graphOf('nut_invalid_overlay');
    const hint = '같은 부모의 기존 클래스와 구별되는 구분 속성이 필요합니다. 구분 속성을 추가해 제안을 다시 만드세요';
    const l5 = { source: 'check_basis', severity: 'error', code: 'lint:L5', target: 'Class:HexNut', message: `<b>x</b> 구분 속성이 없다. ${hint}` } as const;
    render(<Harness view={{ ...view, findings: [], nodes: view.nodes.map((n) => (n.id === 'Class:HexNut' ? { ...n, findings: [l5] } : n)) }} />);
    const note = screen.getByText(/가상으로 적용하면 컴파일에 실패합니다/).closest('[role="note"]') as HTMLElement;
    expect(within(note).getByText(`<b>x</b> 구분 속성이 없다. ${hint}`)).toBeInTheDocument();
    expect(within(note).getByText('lint:L5')).toBeInTheDocument();
    expect(note.querySelector('b')).toBeNull();
  });

  it('컴파일 실패 띠: 이유가 되는 검사 결과가 없으면 기존 문구만 보이고, 경고·다른 코드는 이유로 모으지 않는다', () => {
    const view = graphOf('nut_invalid_overlay');
    const other = { source: 'check_basis', severity: 'warning', code: 'lint:W2', target: null, message: '정의가 비어 있다' } as const;
    const text = { source: 'check_basis', severity: 'error', code: 'text_rejected', target: null, message: '길이 초과' } as const;
    render(<Harness view={{ ...view, findings: [other, text], nodes: view.nodes.map((n) => ({ ...n, findings: [] })) }} />);
    const note = screen.getByText(/가상으로 적용하면 컴파일에 실패합니다/).closest('[role="note"]') as HTMLElement;
    expect(note).toHaveTextContent('제안을 현재 규칙에 가상으로 적용하면 컴파일에 실패합니다. 현재 규칙 위에 제안 본문을 덮어 그렸고, 유효 속성은 일부만 보입니다.');
    expect(within(note).queryByText(/이유를 확인하세요/)).toBeNull();
    expect(within(note).queryByRole('list')).toBeNull();
  });

  it('컴파일에 성공한 제안은 컴파일 실패 띠가 없다', () => {
    render(<Harness view={graphOf('nut_draft')} />);
    expect(screen.queryByText(/가상으로 적용하면 컴파일에 실패합니다/)).toBeNull();
  });

  it('truncated면 상한 띠를 보인다', () => {
    render(<Harness view={{ ...graphOf('nut_draft'), truncated: true }} />);
    expect(screen.getByText(/그래프 상한을 넘었습니다/)).toBeInTheDocument();
  });

  it('A-34의 선을 선택과 관계없이 모두 그리고, 물려받은 속성 선은 고른 클래스만 그린다', () => {
    const view = graphOf('nut_draft');
    render(<Harness view={view} />);
    const edgeIds = () => [...document.querySelectorAll('[data-edge-id]')].map((e) => e.getAttribute('data-edge-id'));
    for (const e of view.edges) expect(edgeIds()).toContain(e.id);
    expect(document.querySelectorAll('[data-edge-kind="inherited"]')).toHaveLength(2);
    act(() => nodeEl('Class:Nut').dispatchEvent(new MouseEvent('click', { bubbles: true })));
    for (const e of view.edges) expect(edgeIds()).toContain(e.id);
    expect(document.querySelectorAll('[data-edge-kind="inherited"]')).toHaveLength(0);
  });

  it('체크박스로 속성·개념·표기 선과 관계 이름을 끄고 켠다. 노드는 그대로다', async () => {
    const view = graphOf('nut_draft');
    render(<Harness view={view} />);
    const graph = screen.getByRole('group', { name: '제안 관계 그래프' });
    const kinds = () => new Set([...document.querySelectorAll('[data-edge-kind]')].map((e) => e.getAttribute('data-edge-kind')));
    expect(kinds()).toContain('declares');
    await userEvent.click(screen.getByRole('checkbox', { name: '속성 선' }));
    expect(kinds()).not.toContain('declares');
    expect(kinds()).not.toContain('inherited');
    expect(kinds()).toContain('subclass_of');
    expect(document.querySelectorAll('svg [data-node-id]')).toHaveLength(view.nodes.length);
    await userEvent.click(screen.getByRole('checkbox', { name: '속성 선' }));
    expect(kinds()).toContain('declares');
    expect(within(graph).getAllByText('상위 클래스').length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole('checkbox', { name: '관계 이름' }));
    expect(within(graph).queryByText('상위 클래스')).toBeNull();
  });

  it('상태는 테두리, 종류는 색으로 구별한다', () => {
    render(<Harness view={graphOf('nut_draft')} />);
    expect(nodeShape('Class:Bolt').getAttribute('class')).toContain('stroke-slate-line');
    expect(nodeShape('Class:HexNut').getAttribute('class')).toContain('stroke-primary');
    expect(nodeShape('Property:nutHeight').getAttribute('class')).toContain('fill-status-review-soft');
    expect(nodeShape('Class:HexNut').getAttribute('class')).not.toBe(nodeShape('Term:육각너트').getAttribute('class'));
  });

  it('고른 노드에 테두리 고리가 있고, 빈 곳을 눌러도 선택은 그대로다', () => {
    render(<Harness view={graphOf('nut_draft')} />);
    expect(nodeEl('Class:HexNut').querySelector('[data-selected-ring]')).not.toBeNull();
    expect(nodeEl('Class:Nut').querySelector('[data-selected-ring]')).toBeNull();
    const svg = screen.getByRole('group', { name: '제안 관계 그래프' });
    fireEvent.pointerDown(svg, { pointerId: 1 });
    fireEvent.pointerUp(svg, { pointerId: 1 });
    expect(nodeEl('Class:HexNut')).toHaveAttribute('aria-pressed', 'true');
  });

  it('끌지 않고 노드를 누르면 고르고, 끌어서 놓으면 고르지 않는다', () => {
    render(<Harness view={graphOf('nut_draft')} />);
    fireEvent.pointerDown(nodeEl('Class:Nut'), { pointerId: 1 });
    fireEvent.pointerUp(nodeEl('Class:Nut'), { pointerId: 1 });
    expect(nodeEl('Class:Nut')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.pointerDown(nodeEl('Class:Bolt'), { pointerId: 1 });
    fireEvent.pointerMove(nodeEl('Class:Bolt'), { pointerId: 1, clientX: 30, clientY: 30 });
    fireEvent.pointerUp(nodeEl('Class:Bolt'), { pointerId: 1 });
    expect(nodeEl('Class:Bolt')).toHaveAttribute('aria-pressed', 'false');
    expect(nodeEl('Class:Nut')).toHaveAttribute('aria-pressed', 'true');
  });

  it('그래프 아래에 범례 상자가 없다(KAN-114). 상태는 노드의 표식 글자로 보인다', () => {
    render(<Harness view={graphOf('nut_draft')} />);
    expect(screen.queryByRole('region', { name: '그래프 범례' })).toBeNull();
    expect(screen.queryByText('범례')).toBeNull();
    expect(nodeEl('Class:HexNut')).toHaveTextContent('목표');
  });

  it('노드 상세는 aria-live이고, 고른 노드가 없으면 안내 문구다', () => {
    render(<NodeDetail view={graphOf('nut_draft')} node={null} />);
    expect(detail()).toHaveAttribute('aria-live', 'polite');
    expect(detail()).toHaveTextContent('노드를 고르면 상세가 보입니다');
  });
});

describe('키보드', () => {
  it('roving tabindex: 초점 가능한 노드는 선택 노드 하나이고 초점 테두리가 보인다', async () => {
    render(<Harness view={graphOf('nut_draft')} />);
    expect(focusables()).toEqual([nodeEl('Class:HexNut')]);
    // 보기 전환·맞춤 단추 다음의 첫 Tab 정지점이 선택 노드다
    for (let i = 0; i < 5 && !document.activeElement?.hasAttribute('data-node-id'); i += 1) await userEvent.tab();
    expect(document.activeElement).toBe(nodeEl('Class:HexNut'));
    expect(nodeEl('Class:HexNut').querySelector('[data-focus-ring]')).not.toBeNull();
    await userEvent.tab();
    expect(document.activeElement?.hasAttribute('data-node-id')).toBe(false); // 다음 Tab은 그래프 밖
    expect(document.querySelector('[data-focus-ring]')).toBeNull();
    expect(screen.getByRole('group', { name: '제안 관계 그래프' })).toHaveAccessibleDescription(/Enter나 Space로 고릅니다/);
  });

  it('↑ 부모 · ↓ 자식 · ←/→ 형제 · [ ] 차선 · Home/End, 이동은 초점만 옮기고 Enter로 고른다', async () => {
    render(<Harness view={graphOf('nut_draft')} />);
    act(() => nodeEl('Class:HexNut').focus());
    const at = () => document.activeElement?.getAttribute('data-node-id');
    await userEvent.keyboard('{ArrowUp}');
    expect(at()).toBe('Class:Nut');
    expect(focusables()).toEqual([nodeEl('Class:Nut')]);
    expect(nodeEl('Class:HexNut')).toHaveAttribute('aria-pressed', 'true'); // 선택은 그대로
    await userEvent.keyboard('{ArrowLeft}');
    expect(at()).toBe('Class:Bolt');
    await userEvent.keyboard('{ArrowRight}');
    expect(at()).toBe('Class:Nut');
    await userEvent.keyboard('{ArrowDown}');
    expect(at()).toBe('Class:HexNut');
    await userEvent.keyboard(']');
    expect(at()).toBe('Property:threadSize');
    await userEvent.keyboard('{End}');
    expect(at()).toBe('Property:nutHeight');
    await userEvent.keyboard('[[');
    expect(at()).toBe('Class:HexNut');
    await userEvent.keyboard('{Home}');
    expect(at()).toBe('Class:MechanicalPart');
    await userEvent.keyboard('{Enter}');
    expect(nodeEl('Class:MechanicalPart')).toHaveAttribute('aria-pressed', 'true');
    expect(nodeEl('Class:HexNut')).toHaveAttribute('aria-pressed', 'false');
    expect(within(detail()).getByRole('heading', { name: '기계 부품' })).toBeInTheDocument();
  });

  it('Space로 고르고 Esc는 목표 클래스를 고른다', async () => {
    render(<Harness view={graphOf('nut_draft')} />);
    act(() => nodeEl('Class:HexNut').focus());
    await userEvent.keyboard(']{ArrowDown} ');
    expect(nodeEl('Property:material')).toHaveAttribute('aria-pressed', 'true');
    expect(within(detail()).getByRole('heading', { name: '재질' })).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(document.activeElement).toBe(nodeEl('Class:HexNut'));
    expect(nodeEl('Class:HexNut')).toHaveAttribute('aria-pressed', 'true');
  });
});

describe('유효 속성 표의 고정 값 칸(CR-NEXT)', () => {
  it('서버가 준 고정 값을 글자로 보이고 없으면 하이픈이다(판단하지 않는다)', () => {
    const view = graphOf('nut_draft');
    const node = view.nodes.find((n) => n.id === 'Class:HexNut');
    if (!node?.effective) throw new Error('예시에 HexNut 유효 속성이 없다');
    node.effective = node.effective.map((p, i) => ({ ...p, fixed: i === 0 ? '<b>Hex</b>' : null }));
    render(<Harness view={view} initial="Class:HexNut" />);
    const table = within(detail()).getByRole('table', { name: '유효 속성' });
    expect(within(table).getByRole('columnheader', { name: '고정 값' })).toBeInTheDocument();
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(node.effective.length);
    expect(within(rows[0] as HTMLElement).getByText('<b>Hex</b>')).toBeInTheDocument();
    expect(table.querySelector('b')).toBeNull();
    expect(within(rows[1] as HTMLElement).getAllByRole('cell')[1]).toHaveTextContent('-');
  });
});

describe('표 보기', () => {
  it('전환하면 같은 노드·간선 수의 표이고, 선택을 저장소에 기억한다', async () => {
    const view = graphOf('nut_stale_already_present');
    render(<Harness view={view} />);
    await userEvent.click(screen.getByRole('button', { name: /^표$/ }));
    expect(document.querySelector('svg[role="group"]')).toBeNull();
    expect(document.querySelectorAll('[data-node-row]')).toHaveLength(view.nodes.length);
    expect(document.querySelectorAll('[data-edge-row]')).toHaveLength(view.edges.length);
    expect(localStorage.getItem(GRAPH_VIEW_STORAGE_KEY)).toBe('table');
    // 같은 표식이 글자로 있다
    const row = document.querySelector('[data-node-row="Property:nutHeight"]') as HTMLElement;
    expect(within(row).getAllByText('이미 있음').length).toBeGreaterThan(0);
    expect(within(row).getByText('오류 1건')).toBeInTheDocument();
    const moreRow = document.querySelector('[data-node-row="More:Scheme:Material:concept"]') as HTMLElement;
    expect(moreRow).toHaveTextContent('외 1개');
    // 선택 클래스의 유효 속성 표
    expect(screen.getByRole('table', { name: /선택한 클래스 육각너트\(HexNut\)의 유효 속성/ })).toBeInTheDocument();
    await userEvent.click(within(document.querySelector('[data-node-row="Class:Nut"]') as HTMLElement).getByRole('button', { name: '너트' }));
    expect(within(document.querySelector('[data-node-row="Class:Nut"]') as HTMLElement).getByRole('button', { name: '너트' })).toHaveAttribute('aria-pressed', 'true');
    expect(within(detail()).getByRole('heading', { name: '너트' })).toBeInTheDocument();
  });

  it('저장된 선택(표)을 다음에 연 화면이 따른다', () => {
    localStorage.setItem(GRAPH_VIEW_STORAGE_KEY, 'table');
    render(<Harness view={graphOf('nut_draft')} />);
    expect(screen.getByRole('button', { name: /^표$/ })).toHaveAttribute('aria-pressed', 'true');
    expect(document.querySelector('svg[role="group"]')).toBeNull();
  });

  it('768px 미만이고 저장값이 없으면 표가 기본이다', () => {
    mobile(true);
    render(<Harness view={graphOf('nut_draft')} />);
    expect(document.querySelectorAll('[data-node-row]')).toHaveLength(graphOf('nut_draft').nodes.length);
  });

  it('브라우저 저장소가 읽기·쓰기 모두 throw해도 그리고 전환한다', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied'); });
    render(<Harness view={graphOf('nut_draft')} />);
    expect(document.querySelectorAll('svg [data-node-id]')).toHaveLength(graphOf('nut_draft').nodes.length);
    await userEvent.click(screen.getByRole('button', { name: /^표$/ }));
    expect(document.querySelectorAll('[data-node-row]')).toHaveLength(graphOf('nut_draft').nodes.length);
  });
});

describe('신뢰할 수 없는 문자열', () => {
  const HOSTILE = '<img src=x onerror=alert(1)>';

  it('라벨·정의·인용·검사 문장을 글자 그대로 그리고 요소로 해석하지 않는다(그래프·표·상세)', async () => {
    const base = graphOf('nut_draft');
    const view: ProposalGraphView = {
      ...base,
      nodes: base.nodes.map((n) => (n.id === 'Class:HexNut'
        ? { ...n, label: HOSTILE, definition: HOSTILE, quote: { block_id: 'b2', quote: HOSTILE },
            findings: [{ source: 'check_basis', severity: 'warning', code: 'lint:W1', target: n.id, message: HOSTILE }] }
        : n))
    };
    const { container } = render(<Harness view={view} />);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('foreignObject')).toBeNull();
    expect(nodeEl('Class:HexNut').querySelector('title')?.textContent).toBe(`${HOSTILE} (HexNut)`);
    expect(nodeEl('Class:HexNut').querySelector('text')?.textContent).toBe('<img src…');
    expect(within(detail()).getByRole('heading', { name: HOSTILE })).toBeInTheDocument();
    expect(within(detail()).getAllByText(HOSTILE).length).toBeGreaterThanOrEqual(3);
    await userEvent.click(screen.getByRole('button', { name: /^표$/ }));
    expect(container.querySelector('img')).toBeNull();
    expect(within(document.querySelector('[data-node-row="Class:HexNut"]') as HTMLElement).getByRole('button', { name: HOSTILE })).toBeInTheDocument();
  });

  it('그래프 소스에 foreignObject·dangerouslySetInnerHTML·innerHTML이 없다', () => {
    const dir = join(__dirname, '../pages/ontology/proposals');
    for (const file of readdirSync(dir)) {
      const text = readFileSync(join(dir, file), 'utf8');
      for (const banned of ['foreignObject', 'dangerouslySetInnerHTML', 'innerHTML']) {
        expect(text.includes(banned), `${file}: ${banned}`).toBe(false);
      }
    }
  });
});
