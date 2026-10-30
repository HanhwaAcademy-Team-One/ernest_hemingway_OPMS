// 가짜 API의 예시 데이터. 임시: Step 3에서 data/gold·data/seed로 생성하는 스크립트로 바꾸고, Step 10에서 가짜 API와 함께 지운다.
// 검토 payload는 계약 예시(contracts/examples, 원본 src/registry/contract_examples.py)를 그대로 읽는다.
import type { ClassNode, PartView, ReviewPayload, SupplierView } from '../contract.gen';
import spec03Round1 from '../../../contracts/examples/ReviewPayload.spec03_round1.json';
import spec03Round2 from '../../../contracts/examples/ReviewPayload.spec03_round2.json';
import spec05 from '../../../contracts/examples/ReviewPayload.spec05_doc_supplier_part.json';
import spec06 from '../../../contracts/examples/ReviewPayload.spec06_low_confidence.json';
import spec06After from '../../../contracts/examples/ReviewPayload.spec06_after_set_class.json';
import spec07 from '../../../contracts/examples/ReviewPayload.spec07_no_class.json';
import b10234 from '../../../contracts/examples/PartView.b10234.json';
import classTree from '../../../contracts/examples/ClassNode.tree.json';

export type TemplateName = 'spec03' | 'spec05' | 'spec06' | 'spec07';

export interface Template {
  /** 첫 검토 화면 */
  round1: ReviewPayload;
  /** 오류를 모두 고친 뒤 중복 판정이 바뀌는 경우의 duplicates·issues(spec_03 → B-10234 confirmed) */
  resolved?: ReviewPayload;
  /** 저신뢰 매핑에서 set_class 후 추출이 끝난 화면 */
  afterSetClass?: ReviewPayload;
}

const payload = (data: unknown) => data as ReviewPayload;

export const TEMPLATES: Record<TemplateName, Template> = {
  spec03: { round1: payload(spec03Round1), resolved: payload(spec03Round2) },
  spec05: { round1: payload(spec05) },
  spec06: { round1: payload(spec06), afterSetClass: payload(spec06After) },
  spec07: { round1: payload(spec07) }
};

/** 업로드한 파일 이름으로 예시를 고른다. spec_05·06·07은 전용 예시, 그 밖에는 spec_03 예시. */
export function pickTemplate(filename: string): TemplateName {
  if (/spec_05/i.test(filename)) return 'spec05';
  if (/spec_06/i.test(filename)) return 'spec06';
  if (/spec_07/i.test(filename)) return 'spec07';
  return 'spec03';
}

export const SAMPLE_FILES: [string, number][] = [
  ['spec_01_hexbolt_clean.md', 1840],
  ['spec_02_hexbolt_variant.xlsx', 9216],
  ['spec_03_bom_sts.txt', 96],
  ['spec_04_flange_inch.md', 1520],
  ['spec_05_supplier_known.xlsx', 8704],
  ['spec_06_bolt_generic.md', 610],
  ['spec_07_not_a_part.txt', 420],
  ['spec_08_rule_violations.md', 1210]
];

export const SUPPLIERS: SupplierView[] = [
  { code: 'SupplierA', name: '가상 협력사 A' },
  { code: 'SupplierB', name: '가상 협력사 B' }
];

export const CLASS_TREE = classTree as unknown as ClassNode;

const SEED_AT = '2026-10-01T09:00:00+09:00';
const BOLT = { path: ['MechanicalPart', 'Fastener', 'Bolt'], labels: ['기계 부품', '체결 부품', '볼트'] };

type ValueRow = [key: string, label: string, datatype: 'string' | 'decimal' | 'concept', value: string | number, unit: string | null, display: string];
const values = (rows: ValueRow[]): PartView['values'] =>
  rows.map(([prop_key, label, datatype, value, unit, display]) => ({ prop_key, label, datatype, value, unit, display }));

/** 10.1절 시드 품목. B-10234는 계약 예시를 쓰되 연결 문서는 비운다. */
export function seedParts(): PartView[] {
  return [
    { ...(structuredClone(b10234) as unknown as PartView), documents: [] },
    {
      part_no: 'B-10235', label: '육각볼트 M10 40mm SCM435 무처리', class_code: 'HexBolt', class_label: '육각볼트',
      path: [...BOLT.path, 'HexBolt'], path_labels: [...BOLT.labels, '육각볼트'],
      values: values([
        ['threadSize', '나사 규격', 'string', 'M10', null, 'M10'], ['length', '길이', 'decimal', 40, 'mm', '40 mm'],
        ['material', '재질', 'concept', 'SCM435', null, 'SCM435'], ['surfaceTreatment', '표면처리', 'concept', 'Plain', null, '무처리'],
        ['strengthGrade', '강도 등급', 'string', '10.9', null, '10.9']
      ]),
      supplier_parts: [], documents: [], created_at: SEED_AT, created_by_review: 'seed'
    },
    {
      part_no: 'F-2001', label: '육각플랜지볼트 M8 25mm SUS304 아연도금', class_code: 'HexFlangeBolt', class_label: '육각플랜지볼트',
      path: [...BOLT.path, 'HexFlangeBolt'], path_labels: [...BOLT.labels, '육각플랜지볼트'],
      values: values([
        ['threadSize', '나사 규격', 'string', 'M8', null, 'M8'], ['length', '길이', 'decimal', 25, 'mm', '25 mm'],
        ['material', '재질', 'concept', 'SUS304', null, 'SUS304'], ['surfaceTreatment', '표면처리', 'concept', 'ZincPlated', null, '아연도금'],
        ['strengthGrade', '강도 등급', 'string', 'A2-70', null, 'A2-70'], ['flangeDiameter', '플랜지 지름', 'decimal', 17, 'mm', '17 mm']
      ]),
      supplier_parts: [], documents: [], created_at: SEED_AT, created_by_review: 'seed'
    }
  ];
}
