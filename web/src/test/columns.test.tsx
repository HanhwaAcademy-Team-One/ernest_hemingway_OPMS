// 표 칸 설정(KAN-114). 보기마다 따로 이 브라우저(localStorage)에 기억하고, 고정 칸(파일명·작업)은 숨길 수 없다.
// 저장소를 못 써도 기본값(모두 보임)으로 동작한다. 칸 설정은 서버 요청을 바꾸지 않는다
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DocumentPage, DocumentView, ReviewQueuePage } from '../contract.gen';
import { COLUMNS_STORAGE_PREFIX } from '../lib/columns';
import StatusPage from '../pages/StatusPage';
import { example, stubApi, type Call } from './fetchStub';

const doc = example<DocumentView>('DocumentView.spec03_in_review');
const queue = example<ReviewQueuePage>('ReviewQueuePage.example');

function renderAt(path: string): Call[] {
  const calls = stubApi([
    ['GET', /^\/documents\?/, [{ body: { items: [doc], total: 1, page: 1, size: 200 } satisfies DocumentPage, def: 'DocumentPage' }]],
    ['GET', /^\/review-queue/, [{ body: queue, def: 'ReviewQueuePage' }]],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
    ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]
  ]);
  render(<MemoryRouter initialEntries={[path]}><StatusPage /></MemoryRouter>);
  return calls;
}

const header = (name: string) => screen.queryByRole('columnheader', { name });
const openMenu = async () => {
  await userEvent.click(await screen.findByRole('button', { name: '칸' }));
  return within(screen.getByRole('group', { name: '보일 칸' }));
};
const stored = (view: string) => localStorage.getItem(COLUMNS_STORAGE_PREFIX + view);

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe('칸 설정(KAN-114)', () => {
  it('칸을 끄면 그 머리와 행의 칸이 빠지고 이 브라우저에 기억하며, 고정 칸은 끌 수 없다', async () => {
    const calls = renderAt('/documents');
    await screen.findByText(doc.filename);
    const reads = calls.length;
    const menu = await openMenu();
    expect(menu.getByRole('checkbox', { name: /파일명/ })).toBeDisabled();
    expect(menu.getByRole('checkbox', { name: /작업/ })).toBeDisabled();
    await userEvent.click(menu.getByRole('checkbox', { name: '진행 상태' }));
    expect(header(`진행 상태 (8 STAGES)`)).toBeNull();
    expect(screen.getByText(doc.filename).closest('tr')?.children).toHaveLength(6);
    expect(stored('docs')).toBe('["progress"]');
    expect(calls).toHaveLength(reads); // 칸 설정은 다시 읽지 않는다
  });

  it('기억한 값으로 시작하고, 모르는 칸·고정 칸·깨진 값은 버린다', async () => {
    localStorage.setItem(COLUMNS_STORAGE_PREFIX + 'docs', JSON.stringify(['stage', 'file', 'nope']));
    renderAt('/documents');
    await screen.findByText(doc.filename);
    expect(header('현재 단계')).toBeNull();
    expect(header('파일명')).toBeInTheDocument();
    localStorage.setItem(COLUMNS_STORAGE_PREFIX + 'queue', '{깨짐');
    await userEvent.click(screen.getByRole('tab', { name: '검토 대기' }));
    expect(await screen.findByRole('columnheader', { name: '1순위 후보' })).toBeInTheDocument();
  });

  it('기본값으로를 누르면 모든 칸이 돌아오고 기억한 값을 지운다', async () => {
    localStorage.setItem(COLUMNS_STORAGE_PREFIX + 'docs', JSON.stringify(['status', 'uploaded']));
    renderAt('/documents');
    await screen.findByText(doc.filename);
    const menu = await openMenu();
    await userEvent.click(menu.getByRole('button', { name: '기본값으로' }));
    expect(header('상태')).toBeInTheDocument();
    expect(header('업로드 일시')).toBeInTheDocument();
    expect(stored('docs')).toBeNull();
    expect(menu.getByRole('button', { name: '기본값으로' })).toBeDisabled();
  });

  it('검토 대기 보기는 따로 기억하고, 문서 보기 설정에 영향이 없다', async () => {
    renderAt('/documents?view=queue');
    await screen.findByText((queue.items[0] as DocumentView).filename);
    const menu = await openMenu();
    await userEvent.click(menu.getByRole('checkbox', { name: '협력사' }));
    expect(header('협력사')).toBeNull();
    expect(screen.getByText((queue.items[0] as DocumentView).filename).closest('tr')?.children).toHaveLength(7);
    expect(stored('queue')).toBe('["supplier"]');
    expect(stored('docs')).toBeNull();
  });

  it('Esc를 누르면 칸 목록이 닫힌다', async () => {
    renderAt('/documents');
    await openMenu();
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('group', { name: '보일 칸' })).toBeNull());
  });

  it('저장소를 못 쓰면 기본값으로 시작하고, 이번 화면에서는 칸을 끌 수 있다', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked'); });
    renderAt('/documents');
    await screen.findByText(doc.filename);
    expect(header('현재 단계')).toBeInTheDocument();
    const menu = await openMenu();
    await userEvent.click(menu.getByRole('checkbox', { name: '현재 단계' }));
    expect(header('현재 단계')).toBeNull();
  });
});
