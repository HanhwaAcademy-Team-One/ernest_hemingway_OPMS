// 대시보드(KAN-128 1차). 서버는 fetch 대역이다: 응답은 계약 예시(StatusCountsView.default, OntologyVersionPage.two_versions,
// OntologySchemaView.small, ClassNode.tree)를 스키마 검사해 그대로 준다. 화면은 숫자·순서를 다시 정하지 않고 그리기만 한다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { OntologySchemaView, StatusCountsView } from '../contract.gen';
import DashboardPage from '../pages/DashboardPage';
import { buildModel, layout } from '../pages/dashboard/graphModel';
import { renderApp } from './appStub';
import { example, stubApi, type Reply } from './fetchStub';

const COUNTS = example<StatusCountsView>('StatusCountsView.default');
const SCHEMA = example<OntologySchemaView>('OntologySchemaView.small');

function Where() {
  const l = useLocation();
  return <output aria-label="현재 주소">{l.pathname + l.search}</output>;
}

function renderDashboard(over: { counts?: Reply[]; versions?: Reply[] } = {}) {
  const calls = stubApi([
    ['GET', /^\/stats\/status-counts$/, over.counts ?? [{ body: COUNTS, def: 'StatusCountsView' }]],
    ['GET', /^\/ontology\/versions$/, over.versions ?? [{ body: example('OntologyVersionPage.two_versions'), def: 'OntologyVersionPage' }]],
    ['GET', /^\/ontology\/versions\/[^/]+\/schema$/, [{ body: SCHEMA, def: 'OntologySchemaView' }]],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]]
  ]);
  render(
    <MemoryRouter initialEntries={['/dashboard']}>
      <Routes>
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>
  );
  return calls;
}

const docDonut = () => screen.findByRole('group', { name: '문서 상태 비율' });
const proposalDonut = () => screen.findByRole('group', { name: '온톨로지 제안 상태 비율' });

describe('상태 비율(A-39)', () => {
  it('두 도넛의 가운데에 서버 total을, 조각 이름에 건수·비율을 보인다', async () => {
    renderDashboard();
    const docs = await docDonut();
    expect(within(docs).getByText(String(COUNTS.documents.total))).toBeInTheDocument();
    expect(within(docs).getByRole('link', { name: '등록 완료 31건 54.4%, 처리 현황에서 보기' })).toBeInTheDocument();
    const props = await proposalDonut();
    expect(within(props).getByText(String(COUNTS.proposals.total))).toBeInTheDocument();
    expect(within(props).getByRole('link', { name: /^판단 대기 3건/ })).toBeInTheDocument();
  });

  it('0건인 상태는 조각을 그리지 않는다', async () => {
    renderDashboard();
    const props = await proposalDonut();
    expect(within(props).queryByRole('link', { name: /^생성 대기 / })).toBeNull();
    expect(within(props).queryByRole('img', { name: /^생성 대기 / })).toBeNull();
  });

  it('조각을 누르면 그 상태 필터의 목록으로 간다(문서·제안)', async () => {
    renderDashboard();
    fireEvent.click(within(await docDonut()).getByRole('link', { name: /^등록 완료 / }));
    expect(screen.getByRole('status', { name: '현재 주소' })).toHaveTextContent('/documents?status=registered');
  });

  it('제안 조각은 Enter로도 간다', async () => {
    renderDashboard();
    fireEvent.keyDown(within(await proposalDonut()).getByRole('link', { name: /^판단 대기 / }), { key: 'Enter' });
    expect(screen.getByRole('status', { name: '현재 주소' })).toHaveTextContent('/ontology/proposals?status=draft');
  });

  it('목록 화면이 필터로 받지 않는 상태는 눌러도 가지 않는다(문서 보류·제안 반영됨)', async () => {
    renderDashboard();
    const hold = within(await docDonut()).getByRole('img', { name: /^보류\(평가\) 1건/ });
    fireEvent.click(hold);
    const applied = within(await proposalDonut()).getByRole('img', { name: /^새 규칙에 반영됨 6건/ });
    fireEvent.click(applied);
    expect(screen.queryByRole('status', { name: '현재 주소' })).toBeNull();
  });

  it('조각에 마우스를 올리면 상태·건수·비율 풍선이 뜨고 떼면 사라진다', async () => {
    renderDashboard();
    const slice = within(await docDonut()).getByRole('link', { name: /^검토 대기 / });
    fireEvent.mouseMove(slice, { clientX: 10, clientY: 10 });
    const tip = screen.getByRole('tooltip');
    expect(tip).toHaveTextContent('검토 대기');
    expect(tip).toHaveTextContent('7건');
    expect(tip).toHaveTextContent('12.3%');
    fireEvent.mouseLeave(slice);
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('A-39가 실패하면 오류를 보이고, 그래프는 따로 그린다', async () => {
    renderDashboard({ counts: [{ status: 503, body: { error: { code: 'ONTOLOGY_BUSY', message: '잠시 뒤 다시 시도하세요', details: null } }, def: 'ApiError' }] });
    expect(await screen.findByRole('alert')).toHaveTextContent('잠시 뒤 다시 시도하세요');
    expect(await screen.findByRole('button', { name: '클래스 육각볼트 HexBolt' })).toBeInTheDocument();
  });

  it('새로고침은 상태별 건수를 다시 읽고, 마지막 갱신 시각을 보인다', async () => {
    const calls = renderDashboard();
    await docDonut();
    expect(screen.getByText(/^마지막 갱신 /)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '새로고침' }));
    await waitFor(() => expect(calls.filter((c) => c.path === '/stats/status-counts')).toHaveLength(2));
  });
});

describe('온톨로지 그래프(A-29 현재 버전 → A-31, A-15)', () => {
  it('현재 버전의 스키마를 읽고 클래스·속성을 원으로 그린다', async () => {
    const calls = renderDashboard();
    expect(await screen.findByRole('button', { name: '클래스 육각볼트 HexBolt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '속성 나사 규격 threadSize' })).toBeInTheDocument();
    expect(calls.some((c) => c.path === '/ontology/versions/0.4.0/schema')).toBe(true); // current=true인 버전
  });

  it('클래스→상위는 SUBCLASS_OF, 클래스→속성은 상속까지 HAS_PROPERTY로 잇는다(결정 4B)', async () => {
    renderDashboard();
    const graph = await screen.findByRole('group', { name: '온톨로지 클래스와 속성 그래프' });
    await within(graph).findByRole('button', { name: '클래스 육각볼트 HexBolt' });
    expect(within(graph).getAllByText('SUBCLASS_OF')).toHaveLength(2); // Bolt→MechanicalPart, HexBolt→Bolt
    expect(within(graph).getAllByText('HAS_PROPERTY')).toHaveLength(4); // Bolt·HexBolt × length·threadSize
  });

  it('원을 고르면 오른쪽 칸에 클래스 정보가 나오고, 속성을 누르면 속성 정보로 바뀐다', async () => {
    renderDashboard();
    fireEvent.keyDown(await screen.findByRole('button', { name: '클래스 육각볼트 HexBolt' }), { key: 'Enter' });
    const info = screen.getByRole('complementary', { name: '고른 원의 정보' });
    expect(within(info).getByRole('heading', { name: /육각볼트/ })).toBeInTheDocument();
    expect(within(info).getByText('유효 속성 2개(상속 포함)')).toBeInTheDocument();
    expect(within(info).getByRole('link', { name: /부품 목록에서 이 분류 보기/ })).toHaveAttribute('href', '/parts?class=HexBolt');
    fireEvent.click(within(info).getByRole('button', { name: /나사 규격 threadSize/ }));
    expect(within(info).getByRole('heading', { name: /나사 규격/ })).toBeInTheDocument();
    expect(within(info).getByText('가진 클래스 2개(상속 포함)')).toBeInTheDocument();
  });

  it("'속성 보이기'를 끄면 속성 원과 HAS_PROPERTY 선이 사라진다", async () => {
    renderDashboard();
    await screen.findByRole('button', { name: '속성 나사 규격 threadSize' });
    fireEvent.click(screen.getByRole('checkbox', { name: '속성 보이기' }));
    const graph = screen.getByRole('group', { name: '온톨로지 클래스와 속성 그래프' });
    expect(within(graph).queryByRole('button', { name: '속성 나사 규격 threadSize' })).toBeNull();
    expect(within(graph).queryByText('HAS_PROPERTY')).toBeNull();
    expect(within(graph).getAllByText('SUBCLASS_OF')).toHaveLength(2);
    expect(screen.getByRole('button', { name: '클래스 육각볼트 HexBolt' })).toBeInTheDocument();
  });

  it('현재 버전이 없으면(sync 전) 안내를 보이고 스키마를 읽지 않는다', async () => {
    const calls = renderDashboard({ versions: [{ body: { items: [], total: 0, page: 1, size: 20 }, def: 'OntologyVersionPage' }] });
    expect(await screen.findByText(/아직 반영된 온톨로지 버전이 없습니다/)).toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith('/schema'))).toBe(false);
  });
});

describe('그래프 원·선과 배치(graphModel)', () => {
  it('같은 입력이면 같은 좌표이고, 속성을 숨기면 속성 원·선이 빠진다', () => {
    const model = buildModel(SCHEMA);
    const a = layout(model, true);
    const b = layout(model, true);
    expect(a.nodes.map((n) => [n.id, n.x, n.y])).toEqual(b.nodes.map((n) => [n.id, n.x, n.y]));
    expect(a.nodes.every((n) => Number.isFinite(n.x) && Number.isFinite(n.y))).toBe(true);
    const classesOnly = layout(model, false);
    expect(classesOnly.nodes.every((n) => n.kind === 'class')).toBe(true);
    expect(classesOnly.links.every((l) => l.kind === 'subclass')).toBe(true);
  });

  it('원끼리 겹치지 않게 놓는다', () => {
    const { nodes } = layout(buildModel(SCHEMA), true);
    for (const p of nodes) for (const q of nodes) {
      if (p.id < q.id) expect(Math.hypot(p.x - q.x, p.y - q.y)).toBeGreaterThan(p.r + q.r);
    }
  });
});

describe('첫 화면·메뉴·스크롤 영역', () => {
  it('첫 화면(/)은 대시보드이고, 사이드바 맨 위 메뉴가 대시보드다', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
    renderApp('/');
    expect(await screen.findByRole('heading', { name: '대시보드', level: 1 })).toBeInTheDocument();
    const aside = screen.getByRole('complementary', { name: '주 메뉴' });
    const first = within(aside).getAllByRole('link')[0];
    expect(first).toHaveAccessibleName('대시보드');
    expect(first).toHaveAttribute('href', '/dashboard');
  });

  it('그래프 칸들만 영역 안에서 스크롤하고(처리 현황과 같은 page-fill), 칸은 줄어들지 않는다', async () => {
    renderDashboard();
    const region = await screen.findByRole('region', { name: '대시보드 그래프 영역' });
    for (const c of ['md:flex-1', 'md:min-h-0', 'md:overflow-y-auto', 'md:rounded-panel']) expect(region).toHaveClass(c);
    expect(region.parentElement).toHaveClass('page-fill');
    for (const panel of Array.from(region.children)) expect(panel).toHaveClass('shrink-0'); // 세로 flex에서 0 높이로 눌리지 않게
    // page-fill 높이식은 처리 현황과 같은 CSS 한 곳(index.css)에 있다
    const css = readFileSync(join(__dirname, '../index.css'), 'utf8');
    expect(css).toMatch(/\.page-fill \{ height: calc\(100vh - 4\.75rem - var\(--shell-gap\)\); \}/);
  });
});
