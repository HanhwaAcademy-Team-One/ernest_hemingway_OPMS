// 확장 기능: 제품과 BOM(PRD D8, 개발 순서 끝 '확장 기능: 제품과 BOM').
// 계약(contract_version 2)에 아직 없으므로 타입은 여기서 손으로 둔다. 확장을 넣을 때 contracts.py로 옮기고 contract_version 3으로 올린다.
// 서버에 제품 API가 없어서 응답은 팀 목업 데이터(productMock.ts)가 준다. 플래그가 켜졌을 때만 동적 import로 불러,
// 플래그가 false인 운영 빌드에는 들어가지 않는다.
import { ApiError } from './client';

export const FEATURE_PRODUCTS = import.meta.env.VITE_FEATURE_PRODUCTS === 'true';

export interface ProductAttribute {
  key: string;
  label: string;
  value: string | number | null;
  unit: string | null;
}

export interface BomLine {
  component: string;
  quantity: number;
  product_id: string | null;
}

export interface ProductClass {
  id: string;
  label: string;
  path: string[];
}

export interface ProductSummary {
  product_id: string;
  name: string;
  model_number: string;
  manufacturer: string;
  category: string;
  class_label: string;
  registered_at: string;
}

export interface ProductView {
  product_id: string;
  name: string;
  model_number: string;
  manufacturer: string;
  ontology_class: ProductClass;
  attributes: ProductAttribute[];
  bom: BomLine[];
  source_document: { document_id: string; file_name: string } | null;
  registered_at: string;
}

export interface ProductPage {
  items: ProductSummary[];
  total: number;
  page: number;
  size: number;
}

// 사이드바·필터에서 쓰는 분류 코드 ↔ API의 category 값
export const PRODUCT_CATEGORIES: { code: string; label: string; short: string; api?: string }[] = [
  { code: 'ALL', label: '전체 카탈로그', short: '전체' },
  { code: 'PUMP', label: '펌프 (Pump)', short: '펌프', api: '펌프' },
  { code: 'VALVE', label: '밸브 (Valve)', short: '밸브', api: '밸브' },
  { code: 'MOTOR', label: '전동기 (Motor)', short: '전동기', api: '전동기' },
  { code: 'REDUCER', label: '감속기 (Reducer)', short: '감속기', api: '감속기' }
];

const qs = (params: Record<string, string | number | undefined>) => {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]);
  const s = new URLSearchParams(entries).toString();
  return s ? `?${s}` : '';
};

async function productRequest<T>(url: string): Promise<T> {
  if (!FEATURE_PRODUCTS) throw new ApiError(404, { code: 'FEATURE_DISABLED', message: '제품 화면은 꺼져 있습니다' });
  const { handleProducts } = await import('./productMock');
  const [path = '', search = ''] = url.split('?');
  const res = handleProducts('GET', path, new URLSearchParams(search));
  const error = (res.body as { error?: ConstructorParameters<typeof ApiError>[1] } | null)?.error;
  if (res.status >= 400) throw new ApiError(res.status, error);
  return res.body as T;
}

export const listProducts = (params: { q?: string; category?: string; size?: number } = {}) =>
  productRequest<ProductPage>(`/products${qs(params)}`);
export const getProduct = (id: string) => productRequest<ProductView>(`/products/${encodeURIComponent(id)}`);
export const exportProduct = (id: string) => productRequest<Omit<ProductView, 'attributes'> & { attributes: Omit<ProductAttribute, 'label'>[] }>(
  `/products/${encodeURIComponent(id)}/export`);
