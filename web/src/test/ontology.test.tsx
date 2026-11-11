// 온톨로지 스키마 버전 화면(CR-007 5절, A-29~A-32). 응답은 계약 예시를 그대로 쓰고, 판정(content_equal·bump_sufficient·introduced 등)은
// 서버 값을 바꿔 넣어 문구만 확인한다. 화면은 판단하지 않는다.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { diffOntologyVersions, getOntologySchema, getOntologyVersion, listOntologyVersions } from '../api/client';
import App from '../App';
import ChangeTable from '../pages/ontology/ChangeTable';
import type { OntologyDiffView, OntologySchemaView, OntologyVersionPage, OntologyVersionView } from '../contract.gen';
import { example, stubApi, type Call, type Reply } from './fetchStub';

const versions = () => example<OntologyVersionPage>('OntologyVersionPage.two_versions');
const versionView = (name = 'v0_4_0') => example<OntologyVersionView>(`OntologyVersionView.${name}`);
const schemaView = () => example<OntologySchemaView>('OntologySchemaView.small');
const diffView = (name = 'v0_3_0_to_v0_4_0') => example<OntologyDiffView>(`OntologyDiffView.${name}`);

const ok = (body: unknown, def: Reply['def']): Reply => ({ body, def });
const fail = (status: number, code: string, message: string, details: Record<string, unknown> | null = null): Reply =>
  ({ status, body: { error: { code, message, details } }, def: 'ApiError' });

interface Replies {
  list?: Reply[];
  version?: Reply[];
  schema?: Reply[];
  diff?: Reply[];
}

/** 앱 전체(App + Layout)를 그린다. 메뉴 숫자(A-11·A-15)와 온톨로지 경로(A-29~A-32)를 대역이 준다 */
function renderAt(path: string, r: Replies = {}): Call[] {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
  const calls = stubApi([
    ['GET', /^\/documents/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'DocumentPage' }]],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
    ['GET', /^\/ontology\/versions(\?.*)?$/, r.list ?? [ok(versions(), 'OntologyVersionPage')]],
    ['GET', /^\/ontology\/versions\/[^/]+\/schema$/, r.schema ?? [ok(schemaView(), 'OntologySchemaView')]],
    ['GET', /^\/ontology\/versions\/[^/]+\/diff\/[^/]+$/, r.diff ?? [ok(diffView(), 'OntologyDiffView')]],
    ['GET', /^\/ontology\/versions\/[^/]+$/, r.version ?? [ok(versionView(), 'OntologyVersionView')]]
  ]);
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>
  );
  return calls;
}

const ontologyCalls = (calls: Call[], re: RegExp) => calls.filter((c) => re.test(c.path)).map((c) => c.path);
const rows = () => screen.getAllByTestId('version-row');
/** 판정 문구(아이콘 글자는 빼고 문장만) */
const verdictTexts = async () => (await screen.findAllByTestId('verdict')).map((v) => v.lastElementChild?.textContent);

describe('변경 표(ChangeTable, CR-010에서 떼어 냄)', () => {
  it('절별 개수 없이도 서버 변경을 그대로 그리고 종류 단추로 표시만 거른다(제안 화면 형식)', async () => {
    const d = diffView();
    render(<ChangeTable changes={d.changes} total={d.total_changes} truncated={false} />);
    expect(screen.getAllByTestId('change-row')).toHaveLength(d.changes.length);
    expect(screen.queryByLabelText('절별 개수')).toBeNull();
    const kinds = within(screen.getByLabelText('종류'));
    await userEvent.click(kinds.getByRole('button', { name: '추가' }));
    expect(screen.queryAllByTestId('change-row')).toHaveLength(d.changes.filter((c) => c.kind === 'added').length);
  });

  it('잘린 목록이면 서버 total로 "n건 중 m건"을 보인다', () => {
    const d = diffView();
    render(<ChangeTable changes={d.changes.slice(0, 1)} total={d.total_changes + 5} truncated />);
    expect(screen.getByRole('status')).toHaveTextContent(`변경 ${d.total_changes + 5}건 중 1건만 보입니다`);
  });
});

describe('메뉴와 클라이언트 함수', () => {
  it('사이드바의 온톨로지 구역에서 스키마 버전으로 가고 머리말 경로에 이름이 보인다', async () => {
    const calls = renderAt('/documents');
    const nav = screen.getByRole('navigation', { name: '온톨로지' });
    await userEvent.click(within(nav).getByRole('link', { name: '스키마 버전' }));
    expect(await screen.findByRole('heading', { name: '스키마 버전' })).toBeInTheDocument();
    await waitFor(() => expect(ontologyCalls(calls, /^\/ontology/)).toEqual(['/ontology/versions?page=1&size=25']));
    expect(within(nav).getByRole('link', { name: '스키마 버전' })).toHaveAttribute('aria-current', 'page');
    expect(document.querySelector('header')).toHaveTextContent('스키마 버전');
  });

  it('A-29~A-32 경로를 계약대로 보내고 경로 조각을 인코딩한다', async () => {
    const calls = stubApi([
      ['GET', /^\/ontology\/versions(\?.*)?$/, [ok(versions(), 'OntologyVersionPage')]],
      ['GET', /\/schema$/, [ok(schemaView(), 'OntologySchemaView')]],
      ['GET', /\/diff\//, [ok(diffView(), 'OntologyDiffView')]],
      ['GET', /^\/ontology\/versions\/[^/]+$/, [ok(versionView(), 'OntologyVersionView')]]
    ]);
    await listOntologyVersions();
    await listOntologyVersions({ page: 2, size: 10 });
    await getOntologyVersion('1.0.0 a/b');
    await getOntologySchema('0.3.0');
    await diffOntologyVersions('0.3.0', '0/4');
    expect(calls.map((c) => c.path)).toEqual([
      '/ontology/versions', '/ontology/versions?page=2&size=10', '/ontology/versions/1.0.0%20a%2Fb',
      '/ontology/versions/0.3.0/schema', '/ontology/versions/0.3.0/diff/0%2F4'
    ]);
  });
});

describe('버전 목록(A-29)', () => {
  it('두 줄을 그리고 현재 배지와 이전과 비교 링크는 서버 값(current·previous_version)대로다', async () => {
    renderAt('/ontology/versions');
    await screen.findByText('0.3.0', { selector: 'a' });
    const [first, second] = rows();
    expect(within(first as HTMLElement).getByText('현재')).toBeInTheDocument();
    expect(within(second as HTMLElement).queryByText('현재')).toBeNull();
    expect(within(first as HTMLElement).getByRole('link', { name: '이전과 비교' })).toHaveAttribute('href', '/ontology/versions/0.3.0/diff/0.4.0');
    expect(within(second as HTMLElement).queryByRole('link', { name: '이전과 비교' })).toBeNull();
    expect(within(first as HTMLElement).getByRole('link', { name: '0.4.0' })).toHaveAttribute('href', '/ontology/versions/0.4.0');
    expect(within(first as HTMLElement).getByTitle('4418d2e')).toHaveTextContent('4418d2e');
  });

  it('git 커밋은 앞 7자만 보이고 전체는 title에, git_dirty면 dirty 배지', async () => {
    const page = versions();
    page.items = page.items.map((v, i) => (i === 0 ? { ...v, git_commit: '4418d2e9f0a1b2c3', git_dirty: true } : v));
    renderAt('/ontology/versions', { list: [ok(page, 'OntologyVersionPage')] });
    const cell = await screen.findByTitle('4418d2e9f0a1b2c3');
    expect(cell).toHaveTextContent(/^4418d2e$/);
    expect(within(rows()[0] as HTMLElement).getByText('dirty')).toBeInTheDocument();
    expect(within(rows()[1] as HTMLElement).queryByText('dirty')).toBeNull();
  });

  it('비교 막대는 둘 다 골라야 활성이고 고른 두 버전의 비교 화면으로 간다', async () => {
    const calls = renderAt('/ontology/versions');
    await screen.findAllByTestId('version-row');
    const go = screen.getByRole('button', { name: '비교' });
    expect(go).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('기준 버전'), '0.4.0');
    expect(go).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('대상 버전'), '0.3.0');
    expect(go).toBeEnabled();
    await userEvent.click(go);
    expect(await screen.findByRole('heading', { name: '0.4.0 → 0.3.0' })).toBeInTheDocument();
    await waitFor(() => expect(ontologyCalls(calls, /\/diff\//)).toEqual(['/ontology/versions/0.4.0/diff/0.3.0']));
  });

  it('빈 목록이면 sync 안내 문구를 보인다', async () => {
    renderAt('/ontology/versions', { list: [ok({ items: [], total: 0, page: 1, size: 20 }, 'OntologyVersionPage')] });
    expect(await screen.findByText(/기록된 온톨로지 버전이 없습니다/)).toHaveTextContent('registry ontology sync');
    expect(screen.getByRole('button', { name: '비교' })).toBeDisabled();
  });

  it('페이지 이동은 total·page·size로 하고 다음 쪽을 다시 묻는다', async () => {
    const page = { ...versions(), total: 45 };
    const calls = renderAt('/ontology/versions', { list: [ok(page, 'OntologyVersionPage'), ok({ ...page, page: 2 }, 'OntologyVersionPage')] });
    expect(await screen.findByText('총 45개 · 1 / 3 쪽')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '이전' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: '다음' }));
    expect(await screen.findByText('총 45개 · 2 / 3 쪽')).toBeInTheDocument();
    expect(ontologyCalls(calls, /^\/ontology/)).toEqual(['/ontology/versions?page=1&size=25', '/ontology/versions?page=2&size=25']);
  });

  it('쪽을 넘겨도 고른 기준·대상이 선택 상자에 그대로 보이고, 비교는 보이는 그 값으로 간다', async () => {
    const first = { ...versions(), total: 21, size: 20 };
    const one = first.items[0] as OntologyVersionPage['items'][number];
    const second: OntologyVersionPage = { items: [{ ...one, version: '0.1.0', current: false, previous_version: null }], total: 21, page: 2, size: 20 };
    renderAt('/ontology/versions', { list: [ok(first, 'OntologyVersionPage'), ok(second, 'OntologyVersionPage')] });
    await screen.findAllByTestId('version-row');
    await userEvent.selectOptions(screen.getByLabelText('기준 버전'), '0.3.0');
    await userEvent.selectOptions(screen.getByLabelText('대상 버전'), '0.4.0');
    await userEvent.click(screen.getByRole('button', { name: '다음' }));
    expect(await screen.findByRole('link', { name: '0.1.0' })).toBeInTheDocument();
    const shown = (label: string) => {
      const select = screen.getByLabelText(label) as HTMLSelectElement;
      return select.options[select.selectedIndex]?.text;
    };
    expect(shown('기준 버전')).toBe('0.3.0');
    expect(shown('대상 버전')).toBe('0.4.0');
    await userEvent.click(screen.getByRole('button', { name: '비교' }));
    expect(await screen.findByRole('heading', { name: '0.3.0 → 0.4.0' })).toBeInTheDocument();
  });

  it('목록 오류는 서버 문장을 ErrorBanner로 보인다', async () => {
    renderAt('/ontology/versions', { list: [fail(422, 'INVALID_REQUEST', '요청 형식이 맞지 않습니다')] });
    expect(await screen.findByRole('alert')).toHaveTextContent('요청 형식이 맞지 않습니다');
  });
});

describe('버전 상세(A-30)', () => {
  it('개수 카드 여덟과 연결 제안을 보인다. 기록 버전이 이 버전이고 introduced=true면 별도 문구가 없다', async () => {
    renderAt('/ontology/versions/0.4.0');
    expect(await screen.findByTestId('count-classes')).toHaveTextContent('7');
    expect(screen.getByTestId('count-terms')).toHaveTextContent('18');
    expect(screen.getAllByTestId(/^count-/)).toHaveLength(8);
    const item = screen.getByTestId('proposal');
    expect(item).toHaveTextContent('HexNut');
    expect(item).toHaveTextContent('Class:Nut');
    expect(within(item).getByRole('link', { name: '검토 건 rv-0008' })).toHaveAttribute('href', '/review/01JBX8V4Y6A8C0E2G4J6M8P0RF');
    expect(item).not.toHaveTextContent('늦게 표시됨');
    expect(item).not.toHaveTextContent('도입 버전 확인 불가');
    expect(screen.getByRole('link', { name: '이전 버전과 비교' })).toHaveAttribute('href', '/ontology/versions/0.3.0/diff/0.4.0');
  });

  it('늦게 표시된 제안(late_mark)은 기록 버전과 함께 늦게 표시됨을 보인다', async () => {
    renderAt('/ontology/versions/0.4.0', { version: [ok(versionView('late_mark'), 'OntologyVersionView')] });
    expect(await screen.findByText('늦게 표시됨(기록 0.5.0)')).toBeInTheDocument();
  });

  it('introduced=false면 기록 버전과 실제 도입 버전이 다르다고 보인다', async () => {
    const v = versionView();
    v.proposals = v.proposals.map((p) => ({ ...p, introduced: false }));
    renderAt('/ontology/versions/0.4.0', { version: [ok(v, 'OntologyVersionView')] });
    expect(await screen.findByText('기록 버전과 실제 도입 버전이 다름')).toBeInTheDocument();
  });

  it('제안이 없으면 연결된 제안 없음', async () => {
    renderAt('/ontology/versions/0.4.0', { version: [ok({ ...versionView(), proposals: [] }, 'OntologyVersionView')] });
    expect(await screen.findByText('연결된 제안 없음')).toBeInTheDocument();
  });

  it('읽을 수 없는 스냅샷(unreadable)은 고정 문구·컴파일러 두 값·git 커밋만 보이고 개수·스키마 탭은 없다', async () => {
    const calls = renderAt('/ontology/versions/0.4.0', { version: [ok(versionView('unreadable'), 'OntologyVersionView')] });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('이 서버의 컴파일러 형식으로 읽을 수 없는 스냅샷입니다');
    expect(alert).toHaveTextContent('스냅샷 컴파일러 0 · 이 서버의 컴파일러 1');
    expect(alert).toHaveTextContent('4418d2e');
    expect(screen.queryByRole('tab', { name: '스키마' })).toBeNull();
    expect(screen.queryAllByTestId(/^count-/)).toHaveLength(0);
    expect(screen.getByText('도입 버전 확인 불가')).toBeInTheDocument();
    expect(ontologyCalls(calls, /\/schema$/)).toEqual([]);
  });

  it('hash_mismatch는 해시 문구를 보인다', async () => {
    const v: OntologyVersionView = { ...versionView('unreadable'), snapshot_problem: 'hash_mismatch' };
    renderAt('/ontology/versions/0.4.0', { version: [ok(v, 'OntologyVersionView')] });
    expect(await screen.findByRole('alert')).toHaveTextContent('스냅샷 내용이 기록된 해시와 다릅니다');
  });

  it('없는 버전(404)은 서버 문장을 ErrorBanner로 보인다', async () => {
    const message = '온톨로지 버전 9.9.9가 없습니다';
    renderAt('/ontology/versions/9.9.9', { version: [fail(404, 'ONTOLOGY_VERSION_NOT_FOUND', message, { version: '9.9.9' })] });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(message);
    expect(alert).toHaveTextContent('404 ONTOLOGY_VERSION_NOT_FOUND');
  });
});

describe('스키마 열람(A-31)', () => {
  async function openSchema(r: Replies = {}): Promise<Call[]> {
    const calls = renderAt('/ontology/versions/0.3.0', r);
    await userEvent.click(await screen.findByRole('tab', { name: '스키마' }));
    await screen.findAllByTestId('class-row');
    return calls;
  }

  it('스키마 탭을 처음 열 때만 A-31을 부른다', async () => {
    const calls = await openSchema();
    await userEvent.click(screen.getByRole('tab', { name: '요약' }));
    await userEvent.click(screen.getByRole('tab', { name: '스키마' }));
    await screen.findAllByTestId('class-row');
    expect(ontologyCalls(calls, /\/schema$/)).toEqual(['/ontology/versions/0.3.0/schema']);
  });

  it('클래스는 서버 순서대로 depth만큼 들여쓰고, 펼치면 유효 제약·핵심 속성 표와 원본 제약을 보인다', async () => {
    await openSchema();
    const classRows = screen.getAllByTestId('class-row');
    expect(classRows.map((r) => r.dataset.depth)).toEqual(['0', '1', '2']);
    expect(classRows.map((r) => r.style.paddingLeft)).toEqual(['0rem', '1.25rem', '2.5rem']);
    const hex = classRows[2] as HTMLElement;
    const toggle = within(hex).getByRole('button', { expanded: false });
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const tables = within(hex).getAllByRole('table');
    expect(tables).toHaveLength(2);
    expect(within(tables[0] as HTMLElement).getAllByRole('row')).toHaveLength(3); // 머리 + length·threadSize
    expect(tables[0]).toHaveTextContent('out_of_range: error');
    // 고정 값 칸(CR-NEXT): 고정이 없는 속성은 '-'
    expect(within(tables[0] as HTMLElement).getByRole('columnheader', { name: '고정 값' })).toBeInTheDocument();
    const fixedCells = within(tables[0] as HTMLElement).getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell')[2]?.textContent);
    expect(fixedCells).toEqual(['-', '-']);
    expect(tables[1]).toHaveTextContent('0.5 (absolute)');
    expect(hex).toHaveTextContent('headShape');
    expect(hex).toHaveTextContent('R-001');
    expect(hex).toHaveTextContent('머리가 육각인 볼트');
  });

  it('표기·등급 기본값 탭과 글자 거르기(표시만)', async () => {
    await openSchema();
    await userEvent.type(screen.getByLabelText('클래스 거르기'), 'hex');
    expect(screen.getAllByTestId('class-row')).toHaveLength(1);
    await userEvent.click(screen.getByRole('tab', { name: '표기' }));
    const panel = () => screen.getByRole('tabpanel');
    expect(panel()).toHaveTextContent('육각볼트');
    expect(panel()).toHaveTextContent('class:HexBolt');
    await userEvent.type(screen.getByLabelText('표기 거르기'), '육각');
    expect(within(panel()).getAllByRole('row')).toHaveLength(2);
    await userEvent.click(screen.getByRole('tab', { name: '등급 기본값' }));
    expect(panel()).toHaveTextContent('missing_required');
    expect(panel()).toHaveTextContent('error');
    await userEvent.click(screen.getByRole('tab', { name: '클래스' }));
    expect(screen.getByLabelText('클래스 거르기')).toHaveValue('hex');
  });

  it('속성·규칙의 JSON 필드는 텍스트로 보인다', async () => {
    await openSchema();
    await userEvent.click(screen.getByRole('tab', { name: '규칙' }));
    expect(screen.getByRole('tabpanel')).toHaveTextContent('{"max":300,"min":1,"prop":"length"}');
    await userEvent.click(screen.getByRole('tab', { name: '속성' }));
    expect(screen.getByRole('tabpanel')).toHaveTextContent('^M[0-9]+$');
  });

  it('고정 값은 서버 값 그대로 텍스트로만 그린다(<b>Hex</b>가 글자로 보인다)', async () => {
    const s = schemaView();
    s.classes = s.classes.map((c) => ({ ...c, properties: c.properties.map((p) => (p.prop_key === 'length' ? { ...p, fixed: '<b>Hex</b>' } : p)) }));
    await openSchema({ schema: [ok(s, 'OntologySchemaView')] });
    const hex = screen.getAllByTestId('class-row')[2] as HTMLElement;
    await userEvent.click(within(hex).getByRole('button', { expanded: false }));
    expect(within(hex).getByText('<b>Hex</b>')).toBeInTheDocument();
    expect(hex.querySelector('b')).toBeNull();
  });

  it('A-31이 409면 서버 문장을 ErrorBanner로 보인다', async () => {
    const message = '온톨로지 버전 0.3.0의 스냅샷을 이 서버가 읽을 수 없습니다. 관리자가 git 커밋 4418d2e의 원본으로 확인해야 합니다';
    renderAt('/ontology/versions/0.3.0', { schema: [fail(409, 'SNAPSHOT_UNREADABLE', message)] });
    await userEvent.click(await screen.findByRole('tab', { name: '스키마' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('라벨은 텍스트로만 그린다(<b>x</b>가 글자로 보인다)', async () => {
    const s = schemaView();
    s.classes = s.classes.map((c, i) => (i === 0 ? { ...c, label: '<b>x</b>' } : c));
    await openSchema({ schema: [ok(s, 'OntologySchemaView')] });
    expect(screen.getByText('<b>x</b>')).toBeInTheDocument();
    expect(screen.getByRole('tabpanel').querySelector('b')).toBeNull();
  });
});

describe('버전 비교(A-32)', () => {
  it('변경 표와 절 칩(표기 절 포함)을 보이고 칩·종류로 표시를 거른다', async () => {
    renderAt('/ontology/versions/0.3.0/diff/0.4.0');
    expect(await screen.findAllByTestId('change-row')).toHaveLength(4);
    const chips = screen.getByLabelText('절별 개수');
    expect(within(chips).getByRole('button', { name: '클래스 +2 −0 ~1' })).toBeInTheDocument();
    await userEvent.click(within(chips).getByRole('button', { name: '표기 +1 −0 ~0' }));
    expect(screen.getAllByTestId('change-row')).toHaveLength(1);
    expect(screen.getByTestId('change-row')).toHaveAttribute('title', 'Term:육각너트');
    await userEvent.click(within(chips).getByRole('button', { name: '표기 +1 −0 ~0' }));
    await userEvent.click(within(screen.getByLabelText('종류')).getByRole('button', { name: '변경' }));
    const [row] = screen.getAllByTestId('change-row');
    expect(screen.getAllByTestId('change-row')).toHaveLength(1);
    expect(row).toHaveTextContent('sibling_markers');
    expect(row).toHaveTextContent('["nutHeight"]');
    expect(within(row as HTMLElement).getByText('patch')).toBeInTheDocument();
    expect(within(row as HTMLElement).getByText('변경')).toBeInTheDocument();
    expect(screen.queryAllByTestId('verdict')).toHaveLength(0);
    expect(screen.getAllByTestId('proposal')).toHaveLength(1);
  });

  it('추가된 항목의 전 값(null)은 -로 보인다', async () => {
    renderAt('/ontology/versions/0.3.0/diff/0.4.0');
    const [first] = await screen.findAllByTestId('change-row');
    const cells = within(first as HTMLElement).getAllByRole('cell');
    expect(cells[5]).toHaveTextContent(/^-$/);
    expect(cells[6]).toHaveTextContent('{"label":"너트","parent":"Fastener"}');
  });

  it('변경 0건인데 내용이 다르면(hidden_difference) 숨은 차이와 컴파일러 형식 문구를 보인다', async () => {
    renderAt('/ontology/versions/0.3.0/diff/0.4.0', { diff: [ok(diffView('hidden_difference'), 'OntologyDiffView')] });
    const texts = await verdictTexts();
    expect(texts).toEqual([
      '비교 항목에 나타나지 않는 차이가 있습니다(컴파일러 형식 차이일 수 있습니다)',
      '두 스냅샷의 컴파일러 형식이 다릅니다(기준 1, 대상 2)'
    ]);
    expect(screen.getByText('연결된 제안 없음')).toBeInTheDocument();
  });

  it('content_equal이면 내용이 같다는 문구만', async () => {
    const d: OntologyDiffView = { ...diffView('hidden_difference'), content_equal: true, compiler_mismatch: false };
    renderAt('/ontology/versions/0.4.0/diff/0.4.0', { diff: [ok(d, 'OntologyDiffView')] });
    const texts = await verdictTexts();
    expect(texts).toEqual(['두 버전의 내용이 같습니다']);
  });

  it('bump_sufficient=false·actual_bump=lower 문구는 서버 값대로', async () => {
    const d: OntologyDiffView = { ...diffView(), bump_sufficient: false, actual_bump: 'lower' };
    renderAt('/ontology/versions/0.4.0/diff/0.3.0', { diff: [ok(d, 'OntologyDiffView')] });
    const texts = await verdictTexts();
    expect(texts).toEqual(['실제 올림이 필요한 수준보다 낮습니다', '위 버전에서 아래 버전으로 보는 비교입니다']);
  });

  it('truncated면 전체 중 몇 건만 보이는지 알린다', async () => {
    renderAt('/ontology/versions/0.3.0/diff/0.4.0', { diff: [ok(diffView('truncated'), 'OntologyDiffView')] });
    expect(await screen.findByText('변경 3건 중 2건만 보입니다')).toBeInTheDocument();
    expect(screen.getAllByTestId('change-row')).toHaveLength(2);
  });

  it('맞바꾸기는 두 값을 바꾼 비교를 다시 묻는다', async () => {
    const calls = renderAt('/ontology/versions/0.3.0/diff/0.4.0');
    await screen.findAllByTestId('change-row');
    await userEvent.click(screen.getByRole('button', { name: '맞바꾸기' }));
    expect(await screen.findByRole('heading', { name: '0.4.0 → 0.3.0' })).toBeInTheDocument();
    await waitFor(() => expect(ontologyCalls(calls, /\/diff\//)).toEqual([
      '/ontology/versions/0.3.0/diff/0.4.0', '/ontology/versions/0.4.0/diff/0.3.0'
    ]));
  });

  it.each([
    [404, 'ONTOLOGY_VERSION_NOT_FOUND', '온톨로지 버전 9.9.9가 없습니다'],
    [409, 'SNAPSHOT_UNREADABLE', '온톨로지 버전 0.3.0의 스냅샷을 이 서버가 읽을 수 없습니다. 관리자가 git 커밋 4418d2e의 원본으로 확인해야 합니다'],
    [503, 'ONTOLOGY_BUSY', '온톨로지 버전을 읽는 요청이 많습니다. 잠시 뒤 다시 시도하세요']
  ])('%i %s는 서버 문장을 ErrorBanner로 보인다', async (status, code, message) => {
    const calls = renderAt('/ontology/versions/0.3.0/diff/9.9.9', { diff: [fail(status, code, message)] });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(message);
    expect(alert).toHaveTextContent(`${status} ${code}`);
    expect(ontologyCalls(calls, /\/diff\//)).toHaveLength(1); // 자동 재시도 없음
  });
});
