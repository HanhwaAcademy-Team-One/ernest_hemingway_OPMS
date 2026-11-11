// 확장 기능(제품·BOM) 플래그(D8)가 false면 제품 라우트·메뉴가 없다. true는 products.test.tsx.
import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderApp } from './appStub';

vi.hoisted(() => vi.stubEnv('VITE_FEATURE_PRODUCTS', 'false'));

describe('제품 화면(플래그 false)', () => {
  // 모르는 주소는 첫 화면으로 간다. 첫 화면은 KAN-128에서 처리 현황 → 대시보드로 바뀌었다(결정 1A)
  it('제품 메뉴가 없고 /products는 첫 화면(대시보드)으로 간다(모르는 주소, KAN-114·KAN-128)', async () => {
    const calls = renderApp('/products');
    expect(await screen.findByRole('heading', { name: '대시보드', level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /제품 \(확장\)/ })).toBeNull();
    expect(screen.queryByText('CP-2200 원심펌프')).toBeNull();
    expect(calls.some((c) => c.path.startsWith('/products'))).toBe(false);
  });
});
