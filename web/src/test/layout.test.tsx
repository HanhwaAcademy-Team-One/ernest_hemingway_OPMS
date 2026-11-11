// 사이드바 자체 스크롤(BUG-005). jsdom에는 레이아웃이 없어 실제 높이·스크롤을 잴 수 없으므로
// 구조와 클래스를 본다: 사이드바는 화면 높이에 고정되고, 가운데 메뉴 영역만 따로 스크롤하고, 본문은 문서 스크롤 그대로다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import App from '../App';
import { renderApp } from './appStub';
import { example, stubApi, type Reply } from './fetchStub';

const classesOf = (el: Element) => el.className.split(/\s+/);

describe('사이드바 스크롤(BUG-005)', () => {
  it('사이드바는 화면 높이에 고정되고 바깥 상자는 스크롤하지 않는다', async () => {
    renderApp('/upload');
    const aside = await screen.findByRole('complementary', { name: '주 메뉴' });
    expect(classesOf(aside)).toEqual(expect.arrayContaining(['fixed', 'top-0', 'h-full', 'flex', 'flex-col', 'overflow-hidden']));
    expect(classesOf(aside)).not.toContain('overflow-y-auto');
  });

  it('메뉴 영역만 세로로 스크롤하고, 줄어들 수 있게 조상까지 min-h-0이다', async () => {
    renderApp('/upload');
    const aside = await screen.findByRole('complementary', { name: '주 메뉴' });
    // 분류 트리를 펼친 뒤(가장 긴 상태)에도 아래 메뉴가 같은 스크롤 영역 안에 있어야 한다
    await userEvent.click(screen.getByRole('button', { name: '등록 부품 목록' }));
    const allClasses = await screen.findByRole('link', { name: /모든 분류/ });
    const menu = aside.querySelector('#app-sidebar-menu') as HTMLElement;
    expect(menu).not.toBeNull();
    expect(classesOf(menu)).toEqual(expect.arrayContaining(['sb-scroll', 'flex-1', 'min-h-0', 'overflow-y-auto', 'overflow-x-hidden', 'overscroll-contain']));
    for (const item of [
      screen.getByRole('link', { name: /처리 현황/ }),
      screen.getByRole('button', { name: '등록 부품 목록' }),
      allClasses,
      screen.getByRole('link', { name: '스키마 버전' }),
      screen.getByRole('link', { name: '온톨로지 제안' }) // CR-010: 맨 아래 메뉴도 같은 스크롤 영역 안
    ]) expect(menu).toContainElement(item);
    // 메뉴와 사이드바 사이의 상자도 flex 열 + min-h-0이어야 메뉴가 화면 높이 안으로 줄어든다
    for (let el = menu.parentElement; el && el !== aside; el = el.parentElement) {
      expect(classesOf(el)).toEqual(expect.arrayContaining(['flex', 'flex-col', 'flex-1', 'min-h-0']));
    }
  });

  it('브랜드 줄(접기 단추)과 아래 상태 줄은 스크롤 영역 밖에 고정된다', async () => {
    renderApp('/upload');
    const aside = await screen.findByRole('complementary', { name: '주 메뉴' });
    const menu = aside.querySelector('#app-sidebar-menu') as HTMLElement;
    const brand = aside.querySelector('.sb-brand') as HTMLElement;
    const footer = (aside.querySelector('.sb-user') as HTMLElement).parentElement as HTMLElement;
    expect(menu).not.toContainElement(screen.getByRole('button', { name: '사이드바 접기' }));
    for (const el of [brand, footer]) {
      expect(menu).not.toContainElement(el);
      expect(classesOf(el)).toContain('shrink-0');
    }
  });

  it('본문은 문서 스크롤 그대로다(본문에 스크롤 상자를 만들지 않아 페이지 안 sticky가 그대로 동작한다)', async () => {
    renderApp('/upload');
    const main = await screen.findByRole('main');
    expect(classesOf(main).filter((c) => c.startsWith('overflow') || c.startsWith('h-'))).toEqual([]);
    expect(screen.getByRole('complementary', { name: '주 메뉴' })).not.toContainElement(main);
  });

  it('전역 CSS가 스크롤 막대를 지워도 메뉴 영역에는 막대를 보인다', () => {
    const css = readFileSync(join(__dirname, '../index.css'), 'utf8');
    expect(css).toMatch(/::-webkit-scrollbar\s*\{\s*display:\s*none;/);
    expect(css).toMatch(/\.sb-scroll\s*\{[^}]*scrollbar-width:\s*thin;/);
    expect(css).toMatch(/\.sb-scroll::-webkit-scrollbar\s*\{[^}]*display:\s*block;/);
  });
});

describe('사이드바 메뉴 숫자', () => {
  it('처리 중·검토 대기 수는 A-11 한 쪽이 아니라 상태별 서버 total이고, 처리 현황 메뉴에 함께 보인다(KAN-114)', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
    const pageOf = (total: number): Reply => ({ body: { items: [], total, page: 1, size: 1 }, def: 'DocumentPage' });
    stubApi([
      ['GET', /^\/documents\?.*status=processing/, [pageOf(230)]],
      ['GET', /^\/documents\?.*status=in_review/, [pageOf(450)]],
      ['GET', /^\/documents/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'DocumentPage' }]],
      ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
      ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]
    ]);
    render(<MemoryRouter initialEntries={['/upload']}><App /></MemoryRouter>);
    expect(await screen.findByRole('link', { name: '처리 현황, 처리중 230건, 대기 450건' })).toBeInTheDocument();
  });

  it('0인 수는 보이지 않는다', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
    const pageOf = (total: number): Reply => ({ body: { items: [], total, page: 1, size: 1 }, def: 'DocumentPage' });
    stubApi([
      ['GET', /^\/documents\?.*status=processing/, [pageOf(0)]],
      ['GET', /^\/documents\?.*status=in_review/, [pageOf(3)]],
      ['GET', /^\/documents/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'DocumentPage' }]],
      ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]]
    ]);
    render(<MemoryRouter initialEntries={['/documents']}><App /></MemoryRouter>);
    expect(await screen.findByRole('link', { name: '처리 현황, 대기 3건' })).toBeInTheDocument();
  });
});

// 업로드·검토 대기 메뉴는 처리 현황 안으로 들어갔다(KAN-114)
describe('사이드바 파이프라인 메뉴(KAN-114)', () => {
  it('문서 업로드·검토 대기 메뉴가 없고, 처리 현황 메뉴는 /documents로 간다', async () => {
    renderApp('/documents');
    const aside = await screen.findByRole('complementary', { name: '주 메뉴' });
    expect(within(aside).queryByRole('link', { name: /^문서 업로드/ })).toBeNull();
    expect(within(aside).queryByRole('link', { name: /^검토 대기/ })).toBeNull();
    expect(within(aside).getByRole('link', { name: /^처리 현황/ })).toHaveAttribute('href', '/documents');
  });
});

// 업로드 화면은 처리 현황의 업로드 대기열이 됐다(KAN-114)
describe('예전 업로드 주소(KAN-114)', () => {
  it('/upload는 처리 현황으로 가고, 머리에 문서 업로드 단추가 있다', async () => {
    renderApp('/upload');
    expect(await screen.findByRole('heading', { name: '처리 현황' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /문서 업로드/ })).toBeInTheDocument();
  });

  // 첫 화면은 KAN-128에서 대시보드로 바뀌었다(결정 1A). 업로드 대기열은 처리 현황 화면만 보인다
  it('첫 화면(/)은 대시보드이고, 업로드 대기열은 보이지 않는다', async () => {
    renderApp('/');
    expect(await screen.findByRole('heading', { name: '대시보드', level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '업로드 대기열' })).toBeNull();
  });
});

// 검토 대기 화면은 처리 현황의 검토 대기 보기가 됐다(KAN-114)
describe('예전 검토 대기 주소(KAN-114)', () => {
  it('/review?…는 쿼리를 그대로 두고 처리 현황의 검토 대기 보기로 간다', async () => {
    const calls = renderApp('/review?tab=approvable&order=newest');
    expect(await screen.findByRole('tab', { name: '검토 대기' })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => expect(calls.some((c) => c.path === '/review-queue?tab=approvable&order=newest&size=25')).toBe(true));
  });
});
