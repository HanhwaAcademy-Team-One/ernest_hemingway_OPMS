// 부품 속성 검색 화면(CR-005 5.2절, 이슈 #8). 칸은 서버 검색 칸 정의(A-23)로만 그리고, 결과·해석·오류는 서버 값(A-22)을 그대로 보이는지 본다.
// 응답은 계약 예시와 그 변형이고 대역이 계약 스키마로 검사한다. 일치·점수·해석은 백엔드 테스트(test_part_search·test_api)가 본다.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ApiError, ClassNode, PartPage, PartSearchPage, SearchPropertyView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import PartsPage from '../pages/PartsPage';
import { example, stubApi, type Call, type Reply } from './fetchStub';

const material = example<SearchPropertyView>('SearchPropertyView.bolt');
// 라벨은 서버 값이 그대로 보이는지 보려고 일부러 실제와 다르게 둔다(화면 코드에 속성 이름이 없음을 확인)
const FIELDS: SearchPropertyView[] = [
  { prop_key: 'threadSize', label: '대역 나사 규격', datatype: 'string', canonical_unit: null, kinds: ['equals'], key: true, blocking: true, partial: false, options: [] },
  { ...material, label: '대역 재질' },
  { prop_key: 'length', label: '대역 길이', datatype: 'decimal', canonical_unit: 'mm', kinds: ['equals', 'range'], key: true, blocking: false, partial: false, options: [] },
  { prop_key: 'flangeDiameter', label: '대역 플랜지 지름', datatype: 'decimal', canonical_unit: 'mm', kinds: ['equals', 'range'], key: false, blocking: false, partial: true, options: [] }
];
const RESULT = example<PartSearchPage>('PartSearchPage.bolt_m8_stainless');
const SIMILAR = example<PartSearchPage>('PartSearchPage.similar');
const EMPTY_LIST: PartPage = { items: [], total: 0, page: 1, size: 200 };

interface Stubs {
  fields?: Reply;
  search?: Reply[];
  list?: Reply[];
}

function Probe() {
  const loc = useLocation();
  return <output data-testid="loc">{`${loc.pathname}${loc.search}`}</output>;
}

function renderParts(path: string, { fields = { body: FIELDS, def: 'SearchPropertyView[]' }, search = [{ body: RESULT, def: 'PartSearchPage' }], list = [{ body: EMPTY_LIST, def: 'PartPage' }] }: Stubs = {}): Call[] {
  const calls = stubApi([
    ['GET', /^\/classes$/, [{ body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' }]],
    ['GET', /^\/classes\/[^/]+\/search-properties$/, [fields]],
    ['GET', /^\/parts(\?|$)/, list],
    ['POST', /^\/parts\/search$/, search]
  ]);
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

const loc = () => screen.getByTestId('loc').textContent;
const searches = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && c.path === '/parts/search');
const panelToggle = () => screen.getByRole('button', { name: /속성으로 찾기/ });

describe('등록 부품 목록 쪽 넘김(KAN-128)', () => {
  const pageOf = (page: number): PartPage => ({ items: [], total: 60, page, size: 25 });

  it('속성 조건이 없어도 한 쪽보다 많으면 쪽을 넘기고, 쪽 번호는 주소에 남는다', async () => {
    const calls = renderParts('/parts', { list: [{ body: pageOf(1), def: 'PartPage' }, { body: pageOf(2), def: 'PartPage' }] });
    await screen.findByText('1 / 3쪽');
    expect(calls.find((c) => c.path.startsWith('/parts?'))?.path).toBe('/parts?size=25');
    fireEvent.click(screen.getByRole('button', { name: '다음' }));
    expect(await screen.findByText('2 / 3쪽')).toBeInTheDocument();
    expect(loc()).toBe('/parts?page=2');
    expect(calls.at(-1)?.path).toBe('/parts?page=2&size=25');
  });

  it('한 쪽에 다 들어가면 쪽 넘김을 보이지 않는다', async () => {
    const calls = renderParts('/parts');
    await waitFor(() => expect(calls.some((c) => c.path.startsWith('/parts?'))).toBe(true));
    await waitFor(() => expect(screen.getByText('등록 부품 (0건)')).toBeInTheDocument());
    expect(screen.queryByRole('navigation', { name: '검색 결과 쪽' })).toBeNull();
  });

  it('검색어를 바꾸면 1쪽부터 읽는다', async () => {
    const calls = renderParts('/parts?page=2', { list: [{ body: pageOf(2), def: 'PartPage' }] });
    await screen.findByText('2 / 3쪽');
    fireEvent.change(screen.getByRole('searchbox', { name: '부품 검색' }), { target: { value: 'M8' } });
    await waitFor(() => expect(loc()).toBe('/parts?q=M8'));
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/parts?q=M8&size=25'));
  });
});
const M8_URL = '/parts?class=Bolt&c.threadSize=M8&c.material=Stainless&c.length.min=25&c.length.max=35';

describe('속성으로 찾기 패널', () => {
  it("분류가 '전체'면 안내만 보이고 검색 칸 정의(A-23)를 묻지 않는다", async () => {
    const calls = renderParts('/parts');
    const user = userEvent.setup();
    await waitFor(() => expect(calls.some((c) => c.path.startsWith('/parts?'))).toBe(true));
    expect(panelToggle()).toHaveAttribute('aria-expanded', 'false');
    await user.click(panelToggle());
    expect(panelToggle()).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('분류를 고르면 그 분류의 속성으로 찾을 수 있습니다.')).toBeInTheDocument();
    expect(calls.some((c) => c.path.includes('search-properties'))).toBe(false);
    expect(searches(calls)).toHaveLength(0);
  });

  it('칸은 A-23 순서·라벨 그대로, 배지·단위·개념 선택지도 서버 값으로', async () => {
    const calls = renderParts('/parts?class=Bolt');
    const user = userEvent.setup();
    await user.click(panelToggle());
    expect(await screen.findByLabelText('대역 나사 규격')).toBeInTheDocument();
    expect(calls.some((c) => c.path === '/classes/Bolt/search-properties')).toBe(true);
    const labels = [...document.querySelectorAll('form label[for]')].map((l) => l.textContent);
    expect(labels).toEqual(['대역 나사 규격', '대역 재질', '대역 길이', '대역 플랜지 지름']);
    expect(screen.getAllByText('반드시 일치(정확히 같은 값)')).toHaveLength(1);
    expect(screen.getAllByText('핵심')).toHaveLength(3);
    expect(screen.getAllByText('일부 분류')).toHaveLength(1);
    expect(screen.getAllByText('mm')).toHaveLength(2);
    const select = screen.getByRole('combobox', { name: '대역 재질' });
    expect([...within(select).getAllByRole('option')].map((o) => o.textContent)).toEqual([
      '(조건 없음)', '탄소강(강종 미상) · 하위 2종', '스테인리스(강종 미상) · 하위 2종', 'SCM435 (SCM435)', 'SS400 (SS400)',
      'SUS304 (SUS304)', 'SUS316 (SUS316)', 'SWCH10A (SWCH10A)'
    ]);
    expect(within(select).getByRole('option', { name: /스테인리스/ })).toHaveValue('Stainless');
    // 같음 | 범위는 서버 kinds가 둘일 때만
    expect(screen.queryByRole('combobox', { name: '대역 나사 규격 비교' })).toBeNull();
    expect(screen.getByRole('combobox', { name: '대역 길이 비교' })).toHaveValue('equals');
  });

  it('찾기 → 주소에 반영하고 계약 모양의 본문으로 A-22, 결과 칩·메모·일치 칸을 서버 값으로', async () => {
    const calls = renderParts('/parts?class=Bolt&q=M8');
    const user = userEvent.setup();
    await user.click(panelToggle());
    await user.type(await screen.findByLabelText('대역 나사 규격'), 'M8');
    await user.selectOptions(screen.getByRole('combobox', { name: '대역 재질' }), 'Stainless');
    await user.selectOptions(screen.getByRole('combobox', { name: '대역 길이 비교' }), 'range');
    await user.type(screen.getByRole('textbox', { name: '대역 길이 최소' }), '25');
    await user.type(screen.getByRole('textbox', { name: '대역 길이 최대' }), '35');
    await user.click(screen.getByRole('button', { name: '찾기' }));

    await waitFor(() => expect(searches(calls)).toHaveLength(1));
    expect(loc()).toBe(M8_URL); // 속성 검색 중에는 검색어(q)를 쓰지 않아 주소에서도 지운다
    expect(searches(calls)[0]?.body).toEqual({ ...example<object>('PartSearchIn.bolt_m8_stainless'), size: 25 });

    const chips = await screen.findByRole('list', { name: '해석한 검색 조건' });
    expect(within(chips).getByText('나사 규격 = M8')).toBeInTheDocument();
    expect(within(chips).getByText('재질 = SUS304·SUS316')).toBeInTheDocument();
    expect(within(chips).getByText('길이 25~35 mm')).toBeInTheDocument();
    expect(within(chips).getAllByText('반드시 일치')).toHaveLength(1); // 블로킹 조건(나사 규격)만
    expect(within(chips).getByText('범위는 허용오차를 적용하지 않습니다(경계 포함)')).toBeInTheDocument();
    expect(within(chips).getByText('블로킹 속성이라 정규형 값이 정확히 같은 품목만 찾습니다')).toBeInTheDocument();

    const rows = screen.getAllByRole('row').slice(1);
    expect(rows.map((r) => within(r).getAllByRole('cell')[0]?.textContent)).toEqual(['P-00000000001', 'P-00000000003']);
    expect(screen.getByRole('columnheader', { name: '일치' })).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByText('✓ 나사 규격 M8')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText('✓ 길이 25 mm')).toBeInTheDocument();
    expect(screen.queryByText(/%$/)).toBeNull(); // mode=all이면 점수를 보이지 않는다
  });

  it('주소에 조건이 있으면 패널이 열린 채로 입력을 채우고, similar면 점수 백분율과 ✗·값 없음을 보인다', async () => {
    const withMissing: PartSearchPage = {
      ...SIMILAR,
      items: SIMILAR.items.map((h, i) => (i === 1 ? { ...h, matched: h.matched.map((m) => (m.prop_key === 'surfaceTreatment' ? { ...m, hit: null, display: null } : m)) } : h))
    };
    const calls = renderParts('/parts?class=Bolt&c.threadSize=M8&c.length=30&mode=similar', { search: [{ body: withMissing, def: 'PartSearchPage' }] });
    expect(panelToggle()).toHaveAttribute('aria-expanded', 'true');
    await waitFor(() => expect(searches(calls)).toHaveLength(1));
    expect(searches(calls)[0]?.body).toEqual({
      class_code: 'Bolt', mode: 'similar', size: 25,
      criteria: [{ kind: 'equals', prop_key: 'threadSize', value: 'M8' }, { kind: 'equals', prop_key: 'length', value: '30' }]
    });
    expect(await screen.findByLabelText('대역 나사 규격')).toHaveValue('M8');
    expect(screen.getByRole('checkbox', { name: /비슷한 부품도 보기/ })).toBeChecked();
    const rows = screen.getAllByRole('row').slice(1);
    expect(within(rows[0] as HTMLElement).getByText('100%')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText('67%')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText('✗ 길이 25 mm')).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText('– 표면처리 값 없음')).toBeInTheDocument();
  });

  it('검색어 칸은 속성 조건이 있으면 꺼지고 이유를 보인다. 조건 지우기로 다시 켜지고 목록은 A-08', async () => {
    const calls = renderParts(M8_URL);
    const user = userEvent.setup();
    const q = screen.getByRole('searchbox', { name: '부품 검색' });
    expect(q).toBeDisabled();
    expect(q).toHaveAccessibleDescription('속성 조건을 지우면 품번·규격 검색을 쓸 수 있습니다');
    await user.click(await screen.findByRole('button', { name: '조건 지우기' }));
    expect(loc()).toBe('/parts?class=Bolt');
    expect(screen.getByRole('searchbox', { name: '부품 검색' })).toBeEnabled();
    await waitFor(() => expect(calls.at(-1)?.path).toBe('/parts?class=Bolt&size=25'));
    expect(screen.getByLabelText('대역 나사 규격')).toHaveValue('');
    expect(screen.getByRole('combobox', { name: '대역 길이 비교' })).toHaveValue('equals'); // 입력 상태도 처음으로
    expect(screen.queryByRole('textbox', { name: '대역 길이 최소' })).toBeNull();
  });

  it('분류를 바꾸면 조건·방식·쪽을 지우고 A-08로, 칸 정의는 새 분류로 다시 읽는다', async () => {
    const calls = renderParts(`${M8_URL}&mode=similar&page=2`);
    const user = userEvent.setup();
    await waitFor(() => expect(searches(calls)).toHaveLength(1));
    await user.click(await screen.findByRole('button', { name: /^육각볼트/ }));
    expect(loc()).toBe('/parts?class=HexBolt');
    await waitFor(() => expect(calls.some((c) => c.path === '/classes/HexBolt/search-properties')).toBe(true));
    await waitFor(() => expect(calls.some((c) => c.path === '/parts?class=HexBolt&size=25')).toBe(true));
    expect(searches(calls)).toHaveLength(1);
    expect(await screen.findByLabelText('대역 나사 규격')).toHaveValue('');
    await user.click(screen.getByRole('button', { name: /^전체/ }));
    expect(loc()).toBe('/parts');
  });

  it('쪽 넘김은 서버 total·page·size로, 다음을 누르면 page=2로 다시 묻는다', async () => {
    const first: PartSearchPage = { ...RESULT, total: 45, size: 20, page: 1 };
    const second: PartSearchPage = { ...RESULT, total: 45, size: 20, page: 2 };
    const calls = renderParts(M8_URL, { search: [{ body: first, def: 'PartSearchPage' }, { body: second, def: 'PartSearchPage' }] });
    const user = userEvent.setup();
    const pager = await screen.findByRole('navigation', { name: '검색 결과 쪽' });
    expect(within(pager).getByText('1 / 3쪽')).toBeInTheDocument();
    expect(within(pager).getByRole('button', { name: /이전/ })).toBeDisabled();
    await user.click(within(pager).getByRole('button', { name: /다음/ }));
    expect(loc()).toBe(`${M8_URL}&page=2`);
    await waitFor(() => expect(searches(calls)).toHaveLength(2));
    expect(searches(calls)[1]?.body).toMatchObject({ page: 2 });
    expect(await within(pager).findByText('2 / 3쪽')).toBeInTheDocument();
  });
});

describe('검색 오류는 서버 문장으로', () => {
  it('INVALID_CRITERIA: prop_key가 칸에 있으면 그 칸에(aria-invalid·aria-describedby), 없으면 칸 목록 위에', async () => {
    const invalid = example<ApiError>('ApiError.invalid_criteria');
    renderParts('/parts?class=Bolt&c.headStyle=x&c.length.min=40&c.length.max=30', { search: [{ status: 422, body: invalid, def: 'ApiError' }] });
    const banners = await screen.findAllByRole('alert');
    expect(banners.some((b) => b.textContent?.includes('검색 조건을 해석할 수 없습니다'))).toBe(true);
    const min = await screen.findByRole('textbox', { name: '대역 길이 최소' });
    await waitFor(() => expect(min).toHaveAttribute('aria-invalid', 'true'));
    expect(min).toHaveAccessibleDescription('길이의 최소값이 최대값보다 큽니다');
    expect(screen.getByRole('textbox', { name: '대역 길이 최대' })).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('대역 나사 규격')).not.toHaveAttribute('aria-invalid');
    expect(screen.getByText('이 분류에서 찾을 수 없는 속성입니다(headStyle)').closest('[role="alert"]')).not.toBeNull();
    expect(screen.getByText('목록을 불러오지 못했습니다. 위의 오류를 확인하세요.')).toBeInTheDocument();
  });

  it('SEARCH_TOO_BROAD: 서버 message를 배너로', async () => {
    const broad = example<ApiError>('ApiError.search_too_broad');
    renderParts('/parts?class=Bolt&c.length=30', { search: [{ status: 422, body: broad, def: 'ApiError' }] });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(broad.error.message);
    expect(alert).toHaveTextContent('422 SEARCH_TOO_BROAD');
  });

  it('검색 칸 정의(A-23)가 실패하면 패널 안에 서버 message', async () => {
    const notFound: ApiError = { error: { code: 'CLASS_NOT_FOUND', message: '분류를 찾을 수 없습니다', details: { class_code: 'Bolt' } } };
    renderParts('/parts?class=Bolt', { fields: { status: 404, body: notFound, def: 'ApiError' } });
    const user = userEvent.setup();
    await user.click(panelToggle());
    expect(await screen.findByRole('alert')).toHaveTextContent('분류를 찾을 수 없습니다');
    expect(screen.queryByRole('button', { name: '찾기' })).toBeNull();
  });
});
