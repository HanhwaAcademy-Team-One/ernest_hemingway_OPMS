// 확장 기능: 제품과 BOM(PRD D8, 개발 순서 끝 '확장 기능: 제품과 BOM').
// 계약(contract_version 1)에 아직 없으므로 타입은 여기서 손으로 둔다. 확장을 넣을 때 contracts.py로 옮기고 contract_version 2로 올린다.
import { rawRequest } from './client';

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

export const listProducts = (params: { q?: string; category?: string; size?: number } = {}) =>
  rawRequest<ProductPage>('GET', `/products${qs(params)}`);
export const getProduct = (id: string) => rawRequest<ProductView>('GET', `/products/${encodeURIComponent(id)}`);
export const exportProduct = (id: string) => rawRequest<Omit<ProductView, 'attributes'> & { attributes: Omit<ProductAttribute, 'label'>[] }>(
  'GET', `/products/${encodeURIComponent(id)}/export`);
