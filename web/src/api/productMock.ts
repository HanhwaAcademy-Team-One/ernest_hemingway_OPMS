// 확장 기능(제품·BOM)의 가짜 데이터. 팀 목업의 예시를 그대로 옮겼다(PRD 2절 '남기되 플래그로 숨긴다', D8).
// 서버에 제품 API가 아직 없어서, VITE_FEATURE_PRODUCTS=true일 때만 products.ts가 동적 import로 부른다.
// 플래그가 false인 운영 빌드에는 들어가지 않는다(bundle.test.ts).
import type { BomLine, ProductAttribute, ProductSummary, ProductView } from './products';

export interface MockResponse {
  status: number;
  body: unknown;
}

interface ProductRecord extends Omit<ProductView, 'ontology_class'> {
  classId: keyof typeof ONTOLOGY;
}

const ONTOLOGY = {
  CentrifugalPump: { id: 'CentrifugalPump', label: '원심펌프', category: '펌프', path: ['제품', '유체기계', '펌프', '원심펌프'] },
  BallValve: { id: 'BallValve', label: '볼밸브', category: '밸브', path: ['제품', '유체기계', '밸브', '볼밸브'] },
  GateValve: { id: 'GateValve', label: '게이트밸브', category: '밸브', path: ['제품', '유체기계', '밸브', '게이트밸브'] },
  InductionMotor: { id: 'InductionMotor', label: '유도전동기', category: '전동기', path: ['제품', '동력기기', '전동기', '유도전동기'] },
  GearReducer: { id: 'GearReducer', label: '기어감속기', category: '감속기', path: ['제품', '동력기기', '감속기', '기어감속기'] }
} as const;

type AttrRow = [string, string, string | number, string | null];
type BomRow = [string, number, string?];

const p = (product_id: string, name: string, model_number: string, manufacturer: string, classId: ProductRecord['classId'],
  registered_at: string, attributes: AttrRow[], bom: BomRow[]): ProductRecord => ({
  product_id, name, model_number, manufacturer, classId, registered_at,
  attributes: attributes.map(([key, label, value, unit]): ProductAttribute => ({ key, label, value, unit })),
  bom: bom.map(([component, quantity, product_id = null]): BomLine => ({ component, quantity, product_id })),
  source_document: null
});

const seed = (): ProductRecord[] => [
  p('P-0007', 'CP-2200 원심펌프', 'CP-2200', '한빛기계(주)', 'CentrifugalPump', '2026-10-20T14:03:00+09:00',
    [['ratedPower', '정격출력', 2.2, 'kW'], ['maxFlowRate', '최대 유량', 80, 'L/min'], ['totalHead', '전양정', 25, 'm']],
    [['임펠러', 1], ['유도전동기 2.2 kW', 1]]),
  p('P-0006', 'HP-3000A 산업용 원심펌프', 'HP-3000A', '한빛기계(주)', 'CentrifugalPump', '2026-10-18T10:20:00+09:00',
    [['ratedPower', '정격출력', 7.5, 'kW'], ['maxFlowRate', '최대 유량', 150, 'L/min'], ['ratedVoltage', '정격전압', 380, 'V']],
    [['임펠러', 1], ['유도전동기 7.5 kW', 1], ['메카니컬 씰', 1]]),
  p('P-0005', 'GV-80 게이트밸브', 'GV-80', '대성밸브', 'GateValve', '2026-10-15T16:45:00+09:00',
    [['nominalSize', '호칭경', 80, 'A'], ['pressureRating', '압력등급', 10, 'K']],
    [['디스크', 1], ['스템', 1]]),
  p('P-0004', 'BM-75 볼밸브', 'BM-75', '대성밸브', 'BallValve', '2026-10-12T09:30:00+09:00',
    [['nominalSize', '호칭경', 75, 'A'], ['pressureRating', '압력등급', 16, 'K']],
    [['볼', 1], ['시트', 2]]),
  p('P-0003', 'IM-5.5 유도전동기', 'IM-5.5', '세진모터', 'InductionMotor', '2026-10-09T11:00:00+09:00',
    [['ratedPower', '정격출력', 5.5, 'kW'], ['ratedVoltage', '정격전압', 380, 'V'], ['poles', '극수', 4, null]],
    [['고정자', 1], ['회전자', 1], ['베어링', 2]]),
  p('P-0002', 'RG-40 감속기', 'RG-40', '세진모터', 'GearReducer', '2026-10-05T13:15:00+09:00',
    [['reductionRatio', '감속비', '1:40', null], ['allowableTorque', '허용토크', 420, 'N·m']],
    [['웜기어', 1], ['하우징', 1]])
];

let products: ProductRecord[] = seed();
export function resetProducts(): void {
  products = seed();
}

const view = (r: ProductRecord): ProductView => {
  const { classId, ...rest } = r;
  const c = ONTOLOGY[classId];
  return { ...rest, ontology_class: { id: c.id, label: c.label, path: [...c.path] } };
};
const summary = (r: ProductRecord): ProductSummary => ({
  product_id: r.product_id, name: r.name, model_number: r.model_number, manufacturer: r.manufacturer,
  category: ONTOLOGY[r.classId].category, class_label: ONTOLOGY[r.classId].label, registered_at: r.registered_at
});
const notFound = (): MockResponse => ({ status: 404, body: { error: { code: 'PRODUCT_NOT_FOUND', message: '제품을 찾을 수 없습니다', details: null } } });

export function handleProducts(method: string, path: string, query: URLSearchParams): MockResponse {
  if (method !== 'GET') return { status: 405, body: { error: { code: 'METHOD_NOT_ALLOWED', message: '읽기 전용', details: null } } };
  const [, , id, sub] = path.split('/');
  if (!id) {
    const q = (query.get('q') || '').toLowerCase();
    const category = query.get('category');
    const items = products
      .filter((r) => (!category || ONTOLOGY[r.classId].category === category) && (!q || (r.name + r.model_number).toLowerCase().includes(q)))
      .map(summary);
    return { status: 200, body: { items, total: items.length, page: 1, size: items.length } };
  }
  const r = products.find((x) => x.product_id === decodeURIComponent(id));
  if (!r) return notFound();
  const v = view(r);
  if (sub === 'export') return { status: 200, body: { ...v, attributes: v.attributes.map(({ label: _label, ...a }) => a) } };
  return { status: 200, body: v };
}
