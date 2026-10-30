// 가짜 API가 쓰는 예시 데이터. 2단계 API 초안의 예시와 같은 값이다.

export const ONTOLOGY = {
  CentrifugalPump: { id: 'CentrifugalPump', label: '원심펌프', category: '펌프', path: ['제품', '유체기계', '펌프', '원심펌프'] },
  BallValve: { id: 'BallValve', label: '볼밸브', category: '밸브', path: ['제품', '유체기계', '밸브', '볼밸브'] },
  GateValve: { id: 'GateValve', label: '게이트밸브', category: '밸브', path: ['제품', '유체기계', '밸브', '게이트밸브'] },
  InductionMotor: { id: 'InductionMotor', label: '유도전동기', category: '전동기', path: ['제품', '동력기기', '전동기', '유도전동기'] },
  GearReducer: { id: 'GearReducer', label: '기어감속기', category: '감속기', path: ['제품', '동력기기', '감속기', '기어감속기'] }
};

// 업로드한 파일 이름으로 어떤 추출 결과를 돌려줄지 고른다.
export function pickTemplate(fileName) {
  if (/HP-3000|pump|펌프/i.test(fileName)) return 'pump';
  if (/GB-12|감속기/i.test(fileName)) return 'reducer_fail';
  return 'valve';
}

export const TEMPLATES = {
  pump: {
    classId: 'CentrifugalPump',
    lines: [
      [1, 'HP-3000 산업용 원심펌프 제품 사양서'],
      [1, '제조사: 한빛기계(주) / 모델: HP-3000'],
      [1, '정격출력 5.5 kW, 4극 모터 직결'],
      [2, '최대 유량 120 L/m, 전양정 32 m'],
      [2, '본체 재질 SUS304, 임펠러 SCS13'],
      [2, '중량 48 kg (모터 포함)'],
      [3, '전원 사양: 별도 문의']
    ],
    attributes: [
      { key: 'name', label: '제품명', value: 'HP-3000 산업용 원심펌프', unit: null, required: true, line: 0, confidence: 0.97 },
      { key: 'modelNumber', label: '모델번호', value: 'HP-3000', unit: null, required: true, line: 1, confidence: 0.99 },
      { key: 'manufacturer', label: '제조사', value: '한빛기계(주)', unit: null, required: true, line: 1, confidence: 0.95 },
      { key: 'ratedPower', label: '정격출력', value: '5.5', unit: 'kW', allowed_units: ['kW'], numeric: true, line: 2, confidence: 0.93 },
      { key: 'ratedVoltage', label: '정격전압', value: null, unit: 'V', allowed_units: ['V'], numeric: true, required: true, line: 6, confidence: null },
      { key: 'maxFlowRate', label: '최대 유량', value: '120', unit: 'L/m', allowed_units: ['L/min', 'm³/h'], numeric: true, line: 3, confidence: 0.88 },
      { key: 'totalHead', label: '전양정', value: '32', unit: 'm', allowed_units: ['m'], numeric: true, line: 3, confidence: 0.9 },
      { key: 'bodyMaterial', label: '본체 재질', value: 'SUS304', unit: null, line: 4, confidence: 0.92 },
      { key: 'weight', label: '중량', value: '48', unit: 'kg', allowed_units: ['kg'], numeric: true, line: 5, confidence: 0.94 }
    ],
    bom: [
      { component: '임펠러 (SCS13)', quantity: 1, product_id: null },
      { component: '유도전동기 5.5 kW', quantity: 1, product_id: 'P-0003' },
      { component: '메카니컬 씰', quantity: 1, product_id: null },
      { component: '케이싱 (SUS304)', quantity: 1, product_id: null }
    ],
    duplicates: [
      {
        product_id: 'P-0006',
        name: 'HP-3000A 산업용 원심펌프',
        similarity: 0.91,
        diff: [
          { key: 'modelNumber', label: '모델번호', draft: 'HP-3000', existing: 'HP-3000A' },
          { key: 'manufacturer', label: '제조사', draft: '한빛기계(주)', existing: '한빛기계(주)' },
          { key: 'ratedPower', label: '정격출력', draft: '5.5 kW', existing: '7.5 kW' },
          { key: 'maxFlowRate', label: '최대 유량', draft: '120 L/min', existing: '150 L/min' }
        ]
      }
    ]
  },
  valve: {
    classId: 'BallValve',
    lines: [
      [1, 'MV-50 전동 볼밸브 스펙시트'],
      [1, '제조사 대성밸브 / 모델 MV-50'],
      [1, '호칭경 50A, 압력등급 10K'],
      [1, '작동전압 AC 220 VAC'],
      [1, '본체 SCS14']
    ],
    attributes: [
      { key: 'name', label: '제품명', value: 'MV-50 전동 볼밸브', unit: null, required: true, line: 0, confidence: 0.96 },
      { key: 'modelNumber', label: '모델번호', value: 'MV-50', unit: null, required: true, line: 1, confidence: 0.98 },
      { key: 'manufacturer', label: '제조사', value: '대성밸브', unit: null, required: true, line: 1, confidence: 0.94 },
      { key: 'nominalSize', label: '호칭경', value: '50', unit: 'A', allowed_units: ['A'], numeric: true, line: 2, confidence: 0.91 },
      { key: 'pressureRating', label: '압력등급', value: '10', unit: 'K', allowed_units: ['K'], numeric: true, line: 2, confidence: 0.9 },
      { key: 'operatingVoltage', label: '작동전압', value: '220', unit: 'VAC', allowed_units: ['V'], numeric: true, line: 3, confidence: 0.86 },
      { key: 'bodyMaterial', label: '본체 재질', value: 'SCS14', unit: null, line: 4, confidence: 0.89 }
    ],
    bom: [
      { component: '볼 (SCS14)', quantity: 1, product_id: null },
      { component: '전동 액추에이터', quantity: 1, product_id: null },
      { component: '시트 (PTFE)', quantity: 2, product_id: null }
    ],
    duplicates: []
  }
};

const p = (product_id, name, model_number, manufacturer, classId, registered_at, attributes, bom) => ({
  product_id, name, model_number, manufacturer, classId, registered_at,
  attributes: attributes.map(([key, label, value, unit]) => ({ key, label, value, unit })),
  bom: bom.map(([component, quantity, product_id = null]) => ({ component, quantity, product_id })),
  source_document: null
});

export const seedProducts = () => [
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
