// 처리 현황 화면 채우기(KAN-123 추가 기능 1). 데스크톱에서 표 패널이 화면 아래(사이드바 아래 끝)까지 채우고 표 행만 패널 안에서 스크롤한다.
// jsdom에는 레이아웃이 없어 실제 높이·스크롤을 잴 수 없으므로 구조와 클래스를 본다:
// 화면 맨 바깥(page-fill)부터 표 감싸개까지 남은 높이를 넘기는 사슬이 끊기지 않고, 스크롤은 표 감싸개에만 있으며, 표 머리는 sticky다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { DocumentPage, DocumentView, ReviewQueuePage } from '../contract.gen';
import StatusPage from '../pages/StatusPage';
import { example, stubApi } from './fetchStub';

const classesOf = (el: Element) => el.className.split(/\s+/);
const doc = example<DocumentView>('DocumentView.spec03_in_review');
const queuePage = example<ReviewQueuePage>('ReviewQueuePage.example');

function renderAt(path: string, docsTotal = 1, queueTotal = queuePage.total) {
  stubApi([
    ['GET', /^\/review-queue/, [{ body: { ...queuePage, total: queueTotal }, def: 'ReviewQueuePage' }]],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
    ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
    ['GET', /^\/documents\?/, [{ body: { items: [doc], total: docsTotal, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' }]]
  ]);
  return render(<MemoryRouter initialEntries={[path]}><StatusPage /></MemoryRouter>);
}

/** 표 감싸개부터 화면 맨 바깥(page-fill)까지 올라가며, 세로 flex 사슬에 남은 높이를 넘기는 클래스가 있는지 본다 */
function expectFillChain(table: HTMLElement, pageRoot: HTMLElement) {
  const wrapper = table.parentElement as HTMLElement;
  expect(classesOf(wrapper)).toEqual(expect.arrayContaining(['md:flex-1', 'md:min-h-0', 'md:overflow-y-auto', 'overflow-x-auto']));
  const column = wrapper.parentElement as HTMLElement; // 표 오른쪽 열(탭·표·쪽 이동)
  expect(classesOf(column)).toEqual(expect.arrayContaining(['flex', 'flex-col', 'flex-1', 'md:min-h-0']));
  const panel = column.parentElement as HTMLElement; // 흰 패널(필터 + 오른쪽 열)
  expect(classesOf(panel)).toEqual(expect.arrayContaining(['md:flex-1', 'overflow-hidden', 'bg-surface-container-lowest']));
  const view = panel.parentElement as HTMLElement; // 보기(검토 대기·문서)
  expect(classesOf(view)).toEqual(expect.arrayContaining(['flex', 'flex-col', 'md:flex-1', 'md:min-h-0']));
  expect(view.parentElement).toBe(pageRoot);
  // 스크롤 상자는 표 감싸개 하나뿐이다(위쪽 사슬은 세로로 스크롤하지 않는다)
  for (const el of [column, panel, view, pageRoot]) {
    expect(classesOf(el).filter((c) => c.includes('overflow-y'))).toEqual([]);
  }
}

describe('처리 현황 화면 채우기 CSS(KAN-123)', () => {
  const css = readFileSync(join(__dirname, '../index.css'), 'utf8');
  const layout = readFileSync(join(__dirname, '../components/Layout.tsx'), 'utf8');

  it('page-fill은 데스크톱에서만 화면 높이에서 위 여백(<main>의 md:pt)과 아래 간격을 뺀 높이다', () => {
    const desktop = css.slice(css.indexOf('@media (min-width: 768px)'));
    expect(desktop).toMatch(/\.page-fill\s*\{\s*height:\s*calc\(100vh - 4\.75rem - var\(--shell-gap\)\);\s*\}/);
    expect(css.slice(0, css.indexOf('@media (min-width: 768px)'))).not.toContain('.page-fill');
    // 4.75rem은 <main>의 데스크톱 위 여백과 같은 값이어야 아래 끝이 사이드바 아래 끝과 맞는다
    expect(layout).toMatch(/<main className="[^"]*\bmd:pt-\[4\.75rem\]/);
  });

  it('page-fill 화면에서만 <main>의 아래 여백을 뺀다(창이 스크롤하지 않게)', () => {
    expect(css).toMatch(/main:has\(> \.page-fill\)\s*\{\s*padding-bottom:\s*0;\s*\}/);
    expect(layout).toMatch(/<main className="[^"]*\bpb-20\b/);
  });
});

describe('처리 현황 화면 채우기 구조(KAN-123)', () => {
  it('문서 보기: 표 행만 패널 안에서 스크롤하고, 표 머리는 sticky, 아래 줄은 챗봇 런처 자리를 비운다', async () => {
    const { container } = renderAt('/documents');
    await screen.findByText(doc.filename);
    const pageRoot = container.firstElementChild as HTMLElement;
    expect(classesOf(pageRoot)).toEqual(expect.arrayContaining(['page-fill', 'flex', 'flex-col', 'md:pb-0']));
    const table = screen.getByRole('table');
    expectFillChain(table, pageRoot);
    expect(classesOf(table.querySelector('thead') as HTMLElement)).toEqual(expect.arrayContaining(['sticky', 'top-0']));
    const footer = screen.getByText(/^표시 중:/).parentElement as HTMLElement;
    expect(classesOf(footer)).toEqual(expect.arrayContaining(['md:pr-24', 'border-t']));
    expect(table.parentElement).not.toContainElement(footer); // 아래 줄은 스크롤 영역 밖에 고정
  });

  it('검토 대기 보기: 같은 사슬로 표 행만 스크롤하고, 쪽 이동은 스크롤 영역 밖에서 런처 자리를 비운다', async () => {
    const { container } = renderAt('/documents?view=queue', 1, queuePage.size + 1);
    const nav = await screen.findByRole('navigation', { name: '쪽 이동' });
    const pageRoot = container.firstElementChild as HTMLElement;
    const table = screen.getByRole('table');
    expectFillChain(table, pageRoot);
    expect(classesOf(table.querySelector('thead') as HTMLElement)).toEqual(expect.arrayContaining(['sticky', 'top-0']));
    expect(classesOf(nav)).toContain('md:pr-24');
    expect(table.parentElement).not.toContainElement(nav);
  });

  it('필터가 길면 필터 칸 안에서 스크롤한다(패널에 잘리지 않게)', async () => {
    renderAt('/documents');
    await screen.findByText(doc.filename);
    const filter = screen.getByRole('complementary', { name: '필터' });
    expect(classesOf(filter)).toContain('md:overflow-y-auto');
    expect(within(filter).getByRole('group', { name: '상태' })).toBeInTheDocument();
  });
});
