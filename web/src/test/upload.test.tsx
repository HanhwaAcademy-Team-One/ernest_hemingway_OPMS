// 업로드 화면(S-01)의 파일 추가 경로(BUG-001). 협력사 목록(A-14)만 대역이 주고, 업로드 요청은 보내지 않는다.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import UploadPage from '../pages/UploadPage';
import { stubApi } from './fetchStub';

async function renderUpload(): Promise<HTMLInputElement> {
  const calls = stubApi([['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]]]);
  const { container } = render(
    <MemoryRouter initialEntries={['/upload']}>
      <UploadPage />
    </MemoryRouter>
  );
  await waitFor(() => expect(calls.some((c) => c.path === '/suppliers')).toBe(true));
  return container.querySelector<HTMLInputElement>('#file-input') as HTMLInputElement;
}

const fileOf = (name: string, size?: number): File => {
  const f = new File(['# 사양서'], name);
  if (size !== undefined) Object.defineProperty(f, 'size', { value: size });
  return f;
};
const rowCount = () => screen.queryAllByRole('button', { name: /빼기$/ }).length;

describe('업로드 화면 파일 추가(BUG-001)', () => {
  it('input을 비우면 FileList도 비워지는 브라우저에서도 고른 파일이 목록에 남는다(회귀)', async () => {
    const input = await renderUpload();
    // Chromium처럼 value = ''가 input.files가 돌려준 같은 목록 객체를 비우도록 흉내 낸다
    const bag: File[] = [fileOf('spec01.md')];
    Object.defineProperty(input, 'files', { configurable: true, get: () => bag });
    Object.defineProperty(input, 'value', {
      configurable: true,
      get: () => (bag.length ? `C:\\fakepath\\${bag[0]?.name ?? ''}` : ''),
      set: (v: string) => { if (v === '') bag.length = 0; }
    });
    fireEvent.change(input);
    expect(await screen.findByText('spec01.md')).toBeInTheDocument();
    expect(rowCount()).toBe(1);
  });

  it('파일 선택으로 md와 xlsx를 고르면 행 2개가 생기고 지원 형식으로 보인다', async () => {
    const input = await renderUpload();
    await userEvent.upload(input, [fileOf('spec01.md'), fileOf('sheet.xlsx')]);
    expect(rowCount()).toBe(2);
    expect(screen.getByText('MD / 사양서')).toBeInTheDocument();
    expect(screen.getByText('XLSX / 스펙시트')).toBeInTheDocument();
    expect(screen.getByText('총 2개 파일')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(2개\)/ })).toBeEnabled();
  });

  it('같은 파일을 두 번 고르면 행이 2개가 된다(고른 뒤 input을 비운다)', async () => {
    const input = await renderUpload();
    const same = fileOf('spec01.md');
    await userEvent.upload(input, same);
    await userEvent.upload(input, same);
    expect(rowCount()).toBe(2);
    expect(input.value).toBe('');
  });

  it('지원하지 않는 형식과 5MB 초과 파일은 오류 행으로 보이고 처리 대상에서 빠진다', async () => {
    const input = await renderUpload();
    const user = userEvent.setup({ applyAccept: false }); // accept 필터를 끄고 화면의 검사만 본다
    await user.upload(input, [fileOf('spec01.md'), fileOf('drawing.pdf'), fileOf('big.md', 5_000_001)]);
    expect(rowCount()).toBe(3);
    expect(screen.getByText('지원하지 않는 형식')).toBeInTheDocument();
    expect(screen.getByText('크기 초과')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /업로드 후 처리 시작 \(1개\)/ })).toBeEnabled();
  });

  it('끌어다 놓은 파일도 행으로 생긴다', async () => {
    await renderUpload();
    const zone = screen.getByRole('heading', { name: '파일을 끌어다 놓거나 선택하세요' }).parentElement as HTMLElement;
    fireEvent.drop(zone, { dataTransfer: { files: [fileOf('spec01.md'), fileOf('note.txt')] } });
    expect(await screen.findByText('note.txt')).toBeInTheDocument();
    expect(rowCount()).toBe(2);
  });
});
