// 대시보드(KAN-128). 서버는 fetch 대역이다: 응답은 계약 예시(StatusCountsView.default, RejectReasonStatsView.all, AgentStatsView.default,
// OntologyVersionPage.two_versions, OntologySchemaView.small, ClassNode.tree)를 스키마 검사해 그대로 준다. 화면은 숫자·순서를 다시 정하지 않고 그리기만 한다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { AgentStatsView, OntologySchemaView, RejectReasonStatsView, StatusCountsView } from '../contract.gen';
import DashboardPage from '../pages/DashboardPage';
import { periodLabel } from '../pages/dashboard/AgentPanels';
import { buildModel, graphFontSize, labelFontSize, layout, liveSimulation, type GraphNode } from '../pages/dashboard/graphModel';
import { renderApp } from './appStub';
import { example, stubApi, type Reply } from './fetchStub';

const COUNTS = example<StatusCountsView>('StatusCountsView.default');
const SCHEMA = example<OntologySchemaView>('OntologySchemaView.small');
const REJECTS = example<RejectReasonStatsView>('RejectReasonStatsView.all');
const AGENT = example<AgentStatsView>('AgentStatsView.default');

function Where() {
  const l = useLocation();
  return <output aria-label="현재 주소">{l.pathname + l.search}</output>;
}

function renderDashboard(over: { counts?: Reply[]; versions?: Reply[]; rejects?: Reply[]; agent?: Reply[] } = {}) {
  const calls = stubApi([
    ['GET', /^\/stats\/status-counts$/, over.counts ?? [{ body: COUNTS, def: 'StatusCountsView' }]],
    ['GET', /^\/stats\/reject-reasons/, over.rejects ?? [{ body: REJECTS, def: 'RejectReasonStatsView' }]],
    ['GET', /^\/stats\/agent$/, over.agent ?? [{ body: AGENT, def: 'AgentStatsView' }]],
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

const panel = (name: string) => screen.findByRole('region', { name });
const busy = (message: string): Reply[] => [{ status: 503, body: { error: { code: 'BUSY', message, details: null } }, def: 'ApiError' }];

describe('반려 사유 비율(A-40)', () => {
  it('사유 이름(반려 창 문구)·건수·비율과 총수를 서버 값으로 보인다', async () => {
    renderDashboard();
    const p = within(await panel('반려 사유 비율'));
    expect(await p.findByText('핵심 속성은 같지만 다른 부품')).toBeInTheDocument();
    expect(p.getByText('핵심 속성은 같지만 다른 부품').closest('li')).toHaveTextContent('4건 44%');
    expect(p.getByText('기타').closest('li')).toHaveTextContent('0건 0%');
    expect(p.getByText('기타').closest('li')).toHaveClass('min-h-[30px]'); // 사유 코드를 지워도 막대 간격을 유지한다
    expect(p.getByText(String(REJECTS.total))).toBeInTheDocument();
  });

  it("'최근 N일'은 서버 값으로 이름을 붙이고, 누르면 period=recent로 다시 읽는다", async () => {
    const calls = renderDashboard();
    fireEvent.click(await within(await panel('반려 사유 비율')).findByRole('button', { name: '최근 30일' }));
    await waitFor(() => expect(calls.some((c) => c.path === '/stats/reject-reasons?period=recent')).toBe(true));
    expect(calls.find((c) => c.path.startsWith('/stats/reject-reasons'))?.path).toBe('/stats/reject-reasons?period=all');
  });

  it('사유를 읽을 수 없는 옛 기록은 따로 알린다', async () => {
    renderDashboard({ rejects: [{ body: { ...REJECTS, unknown: 2, total: REJECTS.total + 2 }, def: 'RejectReasonStatsView' }] });
    expect(await within(await panel('반려 사유 비율')).findByText(/읽을 수 없는 옛 기록 2건/)).toBeInTheDocument();
  });

  it('실패해도 다른 칸은 그린다', async () => {
    renderDashboard({ rejects: busy('반려 집계 실패') });
    expect(await within(await panel('반려 사유 비율')).findByRole('alert')).toHaveTextContent('반려 집계 실패');
    expect(await within(await panel('검토 에이전트 · 현재 성능')).findByText('39%')).toBeInTheDocument();
  });
});

describe('검토 에이전트(A-41)', () => {
  const trend = async () => within(await within(await panel('검토 에이전트 · 시기별 성능')).findByRole('group', { name: '기간별 자동 승인 비율 선그래프' }));

  it('주별 점에 서버 비율을 보이고, 판정이 없는 기간은 점 없이 판정 없음으로 둔다', async () => {
    renderDashboard();
    const g = await trend();
    expect(g.getByRole('img', { name: '11/3 주 자동 승인 80%, 판정 5건 중 에이전트 승인 4건' })).toBeInTheDocument();
    expect(g.getByRole('img', { name: '10/27 주 판정 없음' })).toBeInTheDocument();
    expect(g.getByText('80%')).toBeInTheDocument();
    expect(g.getByText('40%')).toBeInTheDocument();
  });

  it('판정이 없는 기간에서 선을 끊는다', async () => {
    const points = (rates: (number | null)[]) => rates.map((r, i) => ({ period_start: `2026-11-0${i + 1}`, judged: r === null ? 0 : 4, agent_approved: r === null ? 0 : r * 4, auto_approval_rate: r }));
    renderDashboard({ agent: [{ body: { ...AGENT, weekly: points([0.5, 0.25, null, 0.75, 1]) }, def: 'AgentStatsView' }] });
    const svg = (await trend()).getByRole('img', { name: /^11\/1 주/ }).closest('svg') as SVGSVGElement;
    expect(svg.querySelectorAll('path[fill="none"]')).toHaveLength(2); // [0.5, 0.25]와 [0.75, 1] 두 구간
  });

  it('월별로 바꾸면 다시 요청하지 않고 월별 점을 그린다', async () => {
    const calls = renderDashboard();
    await trend();
    fireEvent.click(screen.getByRole('button', { name: '월별' }));
    expect((await trend()).getByRole('img', { name: '11월 자동 승인 80%, 판정 5건 중 에이전트 승인 4건' })).toBeInTheDocument();
    expect(calls.filter((c) => c.path === '/stats/agent')).toHaveLength(1);
  });

  it('점에 마우스를 올리면 기간·비율·건수 풍선이 뜬다', async () => {
    renderDashboard();
    const point = (await trend()).getByRole('img', { name: /^11\/3 주/ });
    fireEvent.mouseMove(point, { clientX: 5, clientY: 5 });
    const tip = screen.getByRole('tooltip');
    expect(tip).toHaveTextContent('11/3 주');
    expect(tip).toHaveTextContent('자동 승인 80%');
    expect(tip).toHaveTextContent('에이전트 승인 4 / 판정 5건');
    fireEvent.mouseLeave(point);
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  // 설명글은 사용자 검토로 정리했다(규칙 버전 표시 포함). 칸 이름·범례·건수만 둔다
  it('정리한 설명글이 다시 나오지 않는다', async () => {
    renderDashboard();
    await trend();
    await within(await panel('검토 에이전트 · 현재 성능')).findByText('39%');
    await within(await panel('반려 사유 비율')).findByText('기타');
    await docDonut();
    await screen.findByText('그래프의 노드를 누르면 여기에 정보가 나옵니다.');
    for (const text of [/마우스를 올리면/, /A-11/, /A-33/, /마지막 반려 기준/, /KEY_PROPERTY_GAP/, /에이전트 승인 ÷ 판정/, /규칙 v1/, /첫 라운드 검토 건/, /현재 버전/, /그래프 보는 법/, /상속 포함/]) {
      expect(screen.queryByText(text)).toBeNull();
    }
  });

  it('현재 성능의 카드와 막대 범례를 서버 값으로 보인다', async () => {
    renderDashboard();
    const p = within(await panel('검토 에이전트 · 현재 성능'));
    expect(await p.findByText('39%')).toBeInTheDocument();
    expect(p.getByText('91.7%')).toBeInTheDocument();
    expect(p.getByText('에이전트 승인 14 / 판정 36건')).toBeInTheDocument();
    expect(p.getByText('일치 11 / (일치 11 + 심각한 불일치 1)')).toBeInTheDocument();
    expect(p.getByText('놓친 후보').closest('li')).toHaveTextContent('놓친 후보 2');
    expect(p.getByText('심각한 불일치').closest('li')).toHaveTextContent('심각한 불일치 1');
  });

  it('비교 대상이 없으면 일치율은 -로 둔다(자동 등록만 있는 경우)', async () => {
    renderDashboard({ agent: [{ body: { ...AGENT, current: { ...AGENT.current, match: 0, serious_mismatch: 0, match_rate: null } }, def: 'AgentStatsView' }] });
    const p = within(await panel('검토 에이전트 · 현재 성능'));
    expect((await p.findByText('일치율')).parentElement).toHaveTextContent('일치율-');
  });

  it('실패하면 두 칸에 오류를 보이고, 상태 비율은 그린다', async () => {
    renderDashboard({ agent: busy('에이전트 집계 실패') });
    expect(await within(await panel('검토 에이전트 · 시기별 성능')).findByRole('alert')).toHaveTextContent('에이전트 집계 실패');
    expect(within(await panel('검토 에이전트 · 현재 성능')).getByRole('alert')).toHaveTextContent('에이전트 집계 실패');
    expect(await docDonut()).toBeInTheDocument();
  });

  it('새로고침은 반려 사유와 에이전트 통계도 다시 읽는다', async () => {
    const calls = renderDashboard();
    await trend();
    await waitFor(() => expect(calls.some((c) => c.path.startsWith('/stats/reject-reasons'))).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: '새로고침' }));
    await waitFor(() => expect(calls.filter((c) => c.path === '/stats/agent')).toHaveLength(2));
    await waitFor(() => expect(calls.filter((c) => c.path.startsWith('/stats/reject-reasons'))).toHaveLength(2));
  });

  it('기간 이름은 서버 날짜를 글자로만 옮긴다', () => {
    expect(periodLabel('2026-11-03', 'weekly')).toBe('11/3');
    expect(periodLabel('2026-01-01', 'monthly')).toBe('1월');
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

  it('축소하면 노드 글자가 사라지고, 확대하면 이름 전체가 보인다', async () => {
    renderDashboard();
    const node = await screen.findByRole('button', { name: '클래스 육각볼트 HexBolt' });
    for (let i = 0; i < 10; i++) fireEvent.click(screen.getByRole('button', { name: '축소' }));
    expect(node.querySelector('text')).toBeNull();
    for (let i = 0; i < 10; i++) fireEvent.click(screen.getByRole('button', { name: '확대' }));
    expect(node.querySelector('text')).toHaveTextContent(/^육각볼트$/);
    expect(node.querySelector('tspan')).toBeNull(); // 이름을 나누지 않는다
    const sizes = screen.getAllByRole('button', { name: /^(클래스|속성) / }).map((b) => b.querySelector('text')?.style.fontSize);
    expect(new Set(sizes).size).toBe(1); // 모든 노드의 글자 크기가 같다
  });

  it('아무것도 고르지 않으면 정보 칸에 안내 한 줄만 있고, 범례는 그래프 위에 있다', async () => {
    renderDashboard();
    await screen.findByRole('button', { name: '클래스 육각볼트 HexBolt' });
    const info = screen.getByRole('complementary', { name: '고른 원의 정보' });
    expect(info).toHaveTextContent(/^그래프의 노드를 누르면 여기에 정보가 나옵니다\.$/);
    for (const name of ['클래스', '리프 클래스', '속성']) expect(screen.getByText(name)).toBeInTheDocument();
  });

  it('원을 고르면 오른쪽 칸에 클래스 정보가 나오고, 속성을 누르면 속성 정보로 바뀐다', async () => {
    renderDashboard();
    fireEvent.keyDown(await screen.findByRole('button', { name: '클래스 육각볼트 HexBolt' }), { key: 'Enter' });
    const info = screen.getByRole('complementary', { name: '고른 원의 정보' });
    expect(within(info).getByRole('heading', { name: /육각볼트/ })).toBeInTheDocument();
    expect(within(info).getByText('유효 속성 2개')).toBeInTheDocument();
    expect(within(info).getByRole('link', { name: /부품 목록에서 이 분류 보기/ })).toHaveAttribute('href', '/parts?class=HexBolt');
    fireEvent.click(within(info).getByRole('button', { name: /나사 규격 threadSize/ }));
    expect(within(info).getByRole('heading', { name: /나사 규격/ })).toBeInTheDocument();
    expect(within(info).getByText('가진 클래스 2개')).toBeInTheDocument();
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

describe('노드 글자(graphFontSize·labelFontSize)', () => {
  const R = 22;
  const LONG = '육각플랜지볼트'; // 지금 온톨로지에서 가장 긴 이름
  const base = graphFontSize(['볼트', '육각볼트', LONG].map((label) => ({ label, r: R })));

  it('가장 긴 이름도 한 줄로 노드 안에 들어가는 크기를 전체가 함께 쓴다', () => {
    expect(Math.hypot((Array.from(LONG).length * base) / 2, (1.2 * base) / 2)).toBeLessThanOrEqual(R - 2 + 1e-9);
    expect(base).toBe(graphFontSize([{ label: LONG, r: R }]));
  });

  it('모든 노드가 같은 배율에서 함께 나타난다', () => {
    expect(labelFontSize(base, R, 0.8)).toBeNull();
    expect(labelFontSize(base, R, 0.9)).toBe(base);
  });

  it('확대하면 화면 글자가 커지다가 상한에서 멈춘다', () => {
    const px = (zoom: number) => (labelFontSize(base, R, zoom) as number) * zoom;
    expect(px(1)).toBeLessThan(px(1.5));
    expect(px(3)).toBe(14);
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

  it('끄는 노드를 다른 노드 쪽으로 옮기면 그 노드가 밀려나고, 끄는 노드는 그 자리에 있다', () => {
    const model = layout(buildModel(SCHEMA), true);
    const sim = liveSimulation(model);
    const [dragged, other] = model.nodes as [GraphNode, GraphNode, ...GraphNode[]];
    const before = { x: other.x, y: other.y };
    const pin = { x: other.x + 1, y: other.y + 1 };
    Object.assign(dragged, { ...pin, fx: pin.x, fy: pin.y });
    sim.alpha(0.3).tick(60);
    expect(Math.hypot(other.x - before.x, other.y - before.y)).toBeGreaterThan(10);
    expect([dragged.x, dragged.y]).toEqual([pin.x, pin.y]);
    expect(Math.hypot(other.x - dragged.x, other.y - dragged.y)).toBeGreaterThan(other.r);
  });

  it('놓아서 고정된 노드는 다른 노드를 끌어도 그 자리에 있다', () => {
    const model = layout(buildModel(SCHEMA), true);
    const sim = liveSimulation(model);
    const [first, second] = model.nodes as [GraphNode, GraphNode, ...GraphNode[]];
    Object.assign(first, { fx: first.x, fy: first.y }); // 첫 노드를 끌었다가 놓음(fx·fy가 남는다)
    const before = [first.x, first.y];
    Object.assign(second, { x: first.x + 1, y: first.y + 1, fx: first.x + 1, fy: first.y + 1 }); // 다른 노드를 그 옆으로 끎
    sim.alpha(0.3).tick(60);
    expect([first.x, first.y]).toEqual(before);
  });

  it('끄는 동안 끄는 노드 말고는 모든 노드가 힘을 받는다', () => {
    const model = layout(buildModel(SCHEMA), true);
    const sim = liveSimulation(model);
    const [dragged, ...others] = model.nodes as [GraphNode, ...GraphNode[]];
    const before = others.map((n) => [n.x, n.y] as const);
    Object.assign(dragged, { x: dragged.x + 60, y: dragged.y + 60, fx: dragged.x + 60, fy: dragged.y + 60 });
    sim.alpha(0.3).tick(30);
    others.forEach((n, i) => expect(Math.hypot(n.x - (before[i] as readonly [number, number])[0], n.y - (before[i] as readonly [number, number])[1])).toBeGreaterThan(0));
  });

  it('끌기 전에는 시뮬레이션이 좌표를 바꾸지 않는다', () => {
    const model = layout(buildModel(SCHEMA), true);
    const before = model.nodes.map((n) => [n.x, n.y]);
    const sim = liveSimulation(model);
    expect(sim.alpha()).toBe(0);
    expect(model.nodes.map((n) => [n.x, n.y])).toEqual(before);
  });

  it('모든 노드의 크기가 같다', () => {
    const { nodes } = buildModel(SCHEMA);
    expect(new Set(nodes.map((n) => n.r)).size).toBe(1);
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
    for (const row of Array.from(region.children)) expect(row).toHaveClass('shrink-0'); // 세로 flex에서 0 높이로 눌리지 않게
    expect(region.children).toHaveLength(3); // [상태 비율 | 반려 사유], [시기별 | 현재 성능], 온톨로지 그래프
    // page-fill 높이식은 처리 현황과 같은 CSS 한 곳(index.css)에 있다
    const css = readFileSync(join(__dirname, '../index.css'), 'utf8');
    expect(css).toMatch(/\.page-fill \{ height: calc\(100vh - 4\.75rem - var\(--shell-gap\)\); \}/);
  });
});
