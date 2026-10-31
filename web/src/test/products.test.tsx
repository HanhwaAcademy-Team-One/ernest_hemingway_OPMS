// 확장 기능(제품·BOM) 플래그(D8)가 true면 제품 메뉴와 목록(팀 목업 데이터 productMock.ts)이 보인다.
// 플래그는 모듈을 읽을 때 정해지므로 import보다 먼저 환경 변수를 바꾼다. false는 productsOff.test.tsx.
import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderApp } from './appStub';

vi.hoisted(() => vi.stubEnv('VITE_FEATURE_PRODUCTS', 'true'));

describe('제품 화면(플래그 true)', () => {
  it('제품 메뉴와 목업 제품 목록이 보이고, 제품 요청은 서버로 나가지 않는다', async () => {
    const calls = renderApp('/products');
    expect(await screen.findByText('CP-2200 원심펌프')).toBeInTheDocument();
    expect(screen.getByText('RG-40 감속기')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /제품 \(확장\)/ })).toBeInTheDocument();
    expect(calls.some((c) => c.path.startsWith('/products'))).toBe(false);
  });

  it('제품 상세(BOM)도 목업 데이터로 그린다', async () => {
    renderApp('/products/P-0006');
    expect(await screen.findByRole('heading', { name: 'HP-3000A 산업용 원심펌프' })).toBeInTheDocument();
    expect(screen.getByText('메카니컬 씰')).toBeInTheDocument();
  });
});
