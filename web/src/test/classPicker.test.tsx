// 분류 필터(CR-005 CF1~CF6, 이슈 #14): 분류가 많아도 빠른 버튼 6개 + 트리 패널로 고르고, 선택이 늘 보이고, 긴 라벨은 잘리고 title로 보이는지 본다.
// 분류 트리·부품 수는 A-15 응답(대역, 계약 스키마로 검사)을 그대로 쓴다. 화면은 순서만 정하고 판단하지 않는다.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import App from '../App';
import type { ApiError, ClassNode, PartPage } from '../contract.gen';
import { QUICK_CLASS_COUNT, filterTree, findPath, topClasses } from '../components/ClassPicker';
import { ToastProvider } from '../components/ui';
import PartsPage from '../pages/PartsPage';
import { stubApi, type Call, type Reply } from './fetchStub';

const leaf = (code: string, label: string, part_count: number): ClassNode => ({ code, label, leaf: true, part_count, children: [] });
const group = (code: string, label: string, children: ClassNode[]): ClassNode => ({
  code, label, leaf: false, part_count: children.reduce((s, c) => s + c.part_count, 0), children
});

const LONG = '아주 긴 이름을 가진 특수 체결 부품 분류';
// 리프 20개: Leaf01~Leaf18(부품 수 = 번호) + HexBolt(15, Leaf15와 동점) + HexFlangeBolt(1)
const others = Array.from({ length: 18 }, (_, i) => {
  const n = i + 1;
  return leaf(`Leaf${String(n).padStart(2, '0')}`, `${LONG} ${n}`, n);
});
const BOLT = group('Bolt', '볼트', [leaf('HexBolt', '육각볼트', 15), leaf('HexFlangeBolt', '육각플랜지볼트', 1)]);
const TREE: ClassNode[] = [group('MechanicalPart', '기계 부품', [group('Fastener', '체결 부품', [BOLT]), group('Misc', '기타 부품', others)])];

const PAGE: PartPage = {
  items: [{
    part_no: 'P-00000000001', label: 'M8 육각볼트', class_code: 'Leaf03', class_label: `${LONG} 3`,
    path_labels: ['기계 부품', '기타 부품', `${LONG} 3`], created_at: '2026-10-01T00:00:00+00:00'
  }],
  total: 1, page: 1, size: 200
};
const SERVER_ERROR: ApiError = { error: { code: 'INTERNAL', message: '서버 오류', details: {} } };

function Probe() {
  const loc = useLocation();
  return <output data-testid="loc">{`${loc.pathname}${loc.search}`}</output>;
}

function stubParts(classes: Reply = { body: TREE, def: 'ClassNode[]' }): Call[] {
  return stubApi([
    ['GET', /^\/parts(\?|$)/, [{ body: PAGE, def: 'PartPage' }]],
    ['GET', /^\/classes$/, [classes]]
  ]);
}

function renderParts(path: string, classes?: Reply): Call[] {
  const calls = stubParts(classes);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/parts" element={<><PartsPage /><Probe /></>} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
  return calls;
}

/** 필터 막대의 버튼(aria-pressed가 있는 것: '전체' + 빠른 버튼)의 title 순서 */
const quickTitles = () => screen.getAllByRole('button')
  .filter((b) => b.hasAttribute('aria-pressed'))
  .map((b) => b.getAttribute('title'));

const moreButton = () => screen.findByRole('button', { name: /분류 더보기/ });
const loc = () => screen.getByTestId('loc').textContent;

describe('공용 순수 함수', () => {
  it('topClasses: 리프만, 부품 수 내림차순, 동점이면 라벨 한국어 순서, n개', () => {
    const top = topClasses(TREE, QUICK_CLASS_COUNT);
    expect(QUICK_CLASS_COUNT).toBe(6);
    expect(top.map((c) => c.code)).toEqual(['Leaf18', 'Leaf17', 'Leaf16', 'Leaf15', 'HexBolt', 'Leaf14']);
    expect(topClasses(TREE, 0)).toEqual([]);
    expect(topClasses([], 6)).toEqual([]);
  });

  it('findPath: 뿌리부터 그 노드까지, 없으면 null', () => {
    expect(findPath(TREE, 'HexBolt')?.map((n) => n.code)).toEqual(['MechanicalPart', 'Fastener', 'Bolt', 'HexBolt']);
    expect(findPath(TREE, 'MechanicalPart')?.map((n) => n.code)).toEqual(['MechanicalPart']);
    expect(findPath(TREE, 'Nope')).toBeNull();
  });

  it('filterTree: 라벨·코드 부분 일치(대소문자 무시), 조상 유지, 맞은 노드는 하위를 남김, 빈 글은 그대로', () => {
    const byLabel = filterTree(TREE, '플랜지');
    expect(byLabel.map((n) => n.code)).toEqual(['MechanicalPart']);
    expect(byLabel[0]?.children.map((n) => n.code)).toEqual(['Fastener']);
    expect(byLabel[0]?.children[0]?.children[0]?.children.map((n) => n.code)).toEqual(['HexFlangeBolt']);
    const byCode = filterTree(TREE, 'hexbolt');
    expect(byCode[0]?.children[0]?.children[0]?.children.map((n) => n.code)).toEqual(['HexBolt']);
    const parent = filterTree(TREE, '볼트');
    expect(parent[0]?.children[0]?.children[0]?.children.map((n) => n.code)).toEqual(['HexBolt', 'HexFlangeBolt']);
    expect(filterTree(TREE, '   ')).toBe(TREE);
    expect(filterTree(TREE, '없는분류')).toEqual([]);
  });
});

describe('부품 목록의 분류 필터 막대', () => {
  it('리프 20개면 전체 + 빠른 버튼 6개(부품 수 순서) + 분류 더보기, 줄바꿈 막대', async () => {
    renderParts('/parts');
    const more = await moreButton();
    expect(quickTitles()).toEqual(['전체', `${LONG} 18`, `${LONG} 17`, `${LONG} 16`, `${LONG} 15`, '육각볼트', `${LONG} 14`]);
    expect(screen.getByRole('button', { name: /^전체/ })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /^전체/ })).toHaveTextContent('187');
    expect(more).toHaveAttribute('aria-expanded', 'false');
    expect(more).toHaveAttribute('aria-controls', 'class-tree-panel');
    const bar = more.parentElement as HTMLElement;
    expect(bar.className).toContain('flex-wrap');
    expect(bar.className).not.toContain('overflow-x-auto');
  });

  it('긴 라벨은 잘리고(truncate·max-w) 전체 이름은 title', async () => {
    renderParts('/parts');
    await moreButton();
    const btn = screen.getByTitle(`${LONG} 18`);
    const label = within(btn).getByText(`${LONG} 18`);
    expect(label.className).toContain('truncate');
    expect(label.className).toContain('max-w-[10rem]');
  });

  it('표의 분류 칸은 잘리고 title에 분류 경로', async () => {
    renderParts('/parts');
    const cell = await screen.findByTitle(`기계 부품 › 기타 부품 › ${LONG} 3`);
    expect(cell).toHaveTextContent(`${LONG} 3`);
    expect(cell.className).toContain('truncate');
    expect(cell.className).toContain('max-w-[10rem]');
  });

  it('빠른 버튼에 있는 분류를 고르면 그 버튼이 눌리고 활성 칩은 없다', async () => {
    const calls = renderParts('/parts');
    const user = userEvent.setup();
    await moreButton();
    await user.click(screen.getByTitle('육각볼트'));
    expect(loc()).toBe('/parts?class=HexBolt');
    expect(screen.getByTitle('육각볼트')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('button', { name: '분류 선택 해제' })).toBeNull();
    await waitFor(() => expect(calls.some((c) => c.path.includes('class=HexBolt'))).toBe(true));
  });

  it('선택한 분류가 빠른 버튼에 없으면 활성 칩(라벨·title), ×로 전체', async () => {
    const calls = renderParts('/parts?class=Leaf02');
    const user = userEvent.setup();
    await moreButton();
    const clear = screen.getByRole('button', { name: '분류 선택 해제' });
    const chip = clear.parentElement as HTMLElement;
    const label = within(chip).getByTitle(`${LONG} 2`);
    expect(label.className).toContain('truncate');
    expect(chip).toHaveTextContent('2');
    expect(quickTitles()).not.toContain(`${LONG} 2`);
    expect(screen.getByRole('button', { name: /^전체/ })).toHaveAttribute('aria-pressed', 'false');
    await user.click(clear);
    expect(loc()).toBe('/parts');
    expect(screen.queryByRole('button', { name: '분류 선택 해제' })).toBeNull();
    expect(screen.getByRole('button', { name: /^전체/ })).toHaveAttribute('aria-pressed', 'true');
    await waitFor(() => expect(calls.filter((c) => c.path.startsWith('/parts')).at(-1)?.path).not.toContain('class='));
  });

  it('상위 분류(트리 패널)를 고르면 ?class=Bolt, 칩으로 보이고 패널은 닫혀 포커스가 트리거로', async () => {
    const calls = renderParts('/parts');
    const user = userEvent.setup();
    const more = await moreButton();
    await user.click(more);
    const panel = screen.getByRole('dialog', { name: '분류 선택' });
    expect(more).toHaveAttribute('aria-expanded', 'true');
    expect(panel).toHaveAttribute('id', 'class-tree-panel');
    expect(within(panel).getByRole('searchbox', { name: '분류 거르기' })).toHaveFocus();
    // 뿌리만 펼쳐져 있다. 체결 부품 → 볼트 순서로 펼친다
    expect(within(panel).queryByText('볼트')).toBeNull();
    await user.click(within(panel).getByRole('button', { name: '체결 부품 하위 분류 펼치기' }));
    const boltRow = within(panel).getByText('볼트').closest('button') as HTMLElement;
    expect(boltRow).toHaveTextContent('Bolt');
    expect(boltRow).toHaveTextContent('16');
    await user.click(boltRow);
    expect(loc()).toBe('/parts?class=Bolt');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(more).toHaveFocus();
    expect(within(screen.getByRole('button', { name: '분류 선택 해제' }).parentElement as HTMLElement).getByTitle('볼트')).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.path.includes('class=Bolt'))).toBe(true));
  });

  it('패널을 열면 선택한 분류의 경로가 펼쳐지고 그 줄이 aria-current', async () => {
    renderParts('/parts?class=HexFlangeBolt');
    const user = userEvent.setup();
    await user.click(await moreButton());
    const panel = screen.getByRole('dialog', { name: '분류 선택' });
    const row = within(panel).getByText('육각플랜지볼트').closest('button') as HTMLElement;
    expect(row).toHaveAttribute('aria-current', 'true');
    expect(row.className).toContain('bg-primary/10');
    expect(within(panel).getByText('육각볼트').closest('button')).not.toHaveAttribute('aria-current');
    // 선택 경로가 아닌 가지(기타 부품)는 접혀 있다
    expect(within(panel).queryByText(`${LONG} 1`)).toBeNull();
    // 하위 목록은 점선 왼쪽 선으로 들여쓴다
    expect((row.closest('ul') as HTMLElement).className).toContain('border-dotted');
  });

  it('Esc로 닫고 포커스를 트리거로', async () => {
    renderParts('/parts');
    const user = userEvent.setup();
    const more = await moreButton();
    await user.click(more);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(more).toHaveFocus();
    expect(more).toHaveAttribute('aria-expanded', 'false');
  });

  it('바깥을 누르면 닫히고, 패널 안을 누르면 닫히지 않는다', async () => {
    renderParts('/parts');
    const user = userEvent.setup();
    const more = await moreButton();
    await user.click(more);
    const panel = screen.getByRole('dialog');
    fireEvent.mouseDown(panel);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(more).toHaveFocus();
  });

  it('거르기는 맞은 분류와 조상만 보이고(펼친 채로), 없으면 안내', async () => {
    renderParts('/parts');
    const user = userEvent.setup();
    await user.click(await moreButton());
    const panel = screen.getByRole('dialog');
    await user.type(within(panel).getByRole('searchbox', { name: '분류 거르기' }), '플랜지');
    expect(within(panel).getByText('육각플랜지볼트')).toBeInTheDocument();
    expect(within(panel).getByText('볼트')).toBeInTheDocument();
    expect(within(panel).getByText('기계 부품')).toBeInTheDocument();
    expect(within(panel).queryByText('육각볼트')).toBeNull();
    expect(within(panel).queryByText('기타 부품')).toBeNull();
    await user.clear(within(panel).getByRole('searchbox'));
    await user.type(within(panel).getByRole('searchbox'), '없는분류');
    expect(within(panel).getByText('맞는 분류가 없습니다.')).toBeInTheDocument();
  });

  it('A-15가 실패하면 전체만 보인다(빠른 버튼·분류 더보기 없음)', async () => {
    const calls = renderParts('/parts', { status: 500, body: SERVER_ERROR, def: 'ApiError' });
    await waitFor(() => expect(calls.some((c) => c.path === '/classes')).toBe(true));
    await screen.findByText('M8 육각볼트');
    expect(quickTitles()).toEqual(['전체']);
    expect(screen.getByRole('button', { name: /^전체/ })).toHaveTextContent('-');
    expect(screen.queryByRole('button', { name: /분류 더보기/ })).toBeNull();
  });
});

describe('사이드바의 등록 부품 하위 목록(CF5)', () => {
  function renderShell(path: string) {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
    stubApi([
      ['GET', /^\/documents/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'DocumentPage' }]],
      ['GET', /^\/classes$/, [{ body: TREE, def: 'ClassNode[]' }]],
      ['GET', /^\/parts(\?|$)/, [{ body: PAGE, def: 'PartPage' }]],
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]
    ]);
    render(
      <MemoryRouter initialEntries={[path]}>
        <App />
        <Probe />
      </MemoryRouter>
    );
  }

  it('전체 부품 + 빠른 목록 6개 + 모든 분류…, 누르면 부품 화면에서 트리 패널이 열린다', async () => {
    renderShell('/upload');
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: '등록 부품 목록' })); // 부품 화면 밖에서는 하위 목록이 접혀 있다
    const subtree = document.getElementById('parts-subtree') as HTMLElement;
    const all = await within(subtree).findByRole('link', { name: '모든 분류…' });
    const links = within(subtree).getAllByRole('link');
    expect(links.slice(0, -1).map((a) => a.querySelector('span')?.textContent)).toEqual([
      '전체 부품', `${LONG} 18`, `${LONG} 17`, `${LONG} 16`, `${LONG} 15`, '육각볼트', `${LONG} 14`
    ]);
    expect(links.at(-1)).toBe(all);
    expect(within(subtree).getByTitle(`${LONG} 18`).className).toContain('truncate');
    expect(within(subtree).queryByText(`${LONG} 2`)).toBeNull();
    await user.click(all);
    expect(await screen.findByRole('dialog', { name: '분류 선택' })).toBeInTheDocument();
    expect(loc()).toBe('/parts');
  });

  it('부품 화면에 있을 때 모든 분류…를 눌러도 패널이 열리고, 닫은 뒤 다시 눌러도 열린다', async () => {
    renderShell('/parts?class=HexBolt');
    const user = userEvent.setup();
    const subtree = document.getElementById('parts-subtree') as HTMLElement;
    await screen.findByRole('button', { name: /분류 더보기/ });
    await user.click(await within(subtree).findByRole('link', { name: '모든 분류…' }));
    expect(await screen.findByRole('dialog', { name: '분류 선택' })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    await user.click(within(subtree).getByRole('link', { name: '모든 분류…' }));
    expect(await screen.findByRole('dialog', { name: '분류 선택' })).toBeInTheDocument();
  });
});
