// 확장 기능(제품·BOM) 플래그(D8)가 false면 제품 라우트·메뉴가 없다. true는 products.test.tsx.
import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderApp } from './appStub';

vi.hoisted(() => vi.stubEnv('VITE_FEATURE_PRODUCTS', 'false'));

describe('제품 화면(플래그 false)', () => {
  it('제품 메뉴가 없고 /products는 처리 현황으로 간다(모르는 주소, KAN-114)', async () => {
    const calls = renderApp('/products');
    expect(await screen.findByRole('heading', { name: '처리 현황' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /제품 \(확장\)/ })).toBeNull();
    expect(screen.queryByText('CP-2200 원심펌프')).toBeNull();
    expect(calls.some((c) => c.path.startsWith('/products'))).toBe(false);
  });
});
