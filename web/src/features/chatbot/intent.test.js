import { describe, expect, it } from 'vitest';
import { classMatches, extractCriteria, flatten, navigationAnswer } from './intent.js';

const tree = [{
  code: 'MechanicalPart', label: '기계 부품', children: [{
    code: 'Bolt', label: '볼트', children: [
      { code: 'HexBolt', label: '육각볼트', children: [] },
      { code: 'HexFlangeBolt', label: '육각플랜지볼트', children: [] }
    ]
  }]
}];

const fields = [
  { prop_key: 'threadSize', label: '나사 규격', datatype: 'string', options: [] },
  { prop_key: 'length', label: '길이', datatype: 'decimal', options: [] },
  { prop_key: 'material', label: '재질', datatype: 'concept', options: [
    { code: 'SUS304', label: 'SUS304' },
    { code: 'SCM435', label: 'SCM435' }
  ] }
];

describe('읽기 전용 챗봇의 질문 해석', () => {
  it('서버 클래스 트리를 경로와 함께 펴서 사용한다', () => {
    const nodes = flatten(tree);
    expect(nodes.find((n) => n.code === 'HexBolt')?.path)
      .toEqual(['기계 부품', '볼트', '육각볼트']);
  });

  it('긴 클래스 라벨을 먼저 선택한다', () => {
    const matches = classMatches('육각플랜지볼트 찾아줘', flatten(tree));
    expect(matches[0].code).toBe('HexFlangeBolt');
  });

  it('서버가 제공한 속성 라벨과 선택지에서 검색 조건을 만든다', () => {
    const criteria = extractCriteria('육각볼트 나사 규격 M8 길이 30 재질 SUS304 찾아줘', fields);
    expect(criteria).toEqual([
      { kind: 'equals', prop_key: 'threadSize', value: 'M8' },
      { kind: 'equals', prop_key: 'length', value: '30' },
      { kind: 'equals', prop_key: 'material', value: 'SUS304' }
    ]);
  });

  it('속성 라벨 없이 나온 개념형 표기도 서버 옵션에서 찾는다', () => {
    const criteria = extractCriteria('육각볼트 SUS304 찾아줘', fields);
    expect(criteria).toEqual([{ kind: 'equals', prop_key: 'material', value: 'SUS304' }]);
  });

  it('근거 없는 속성을 임의로 채우지 않는다', () => {
    expect(extractCriteria('육각볼트 찾아줘', fields)).toEqual([]);
  });

  it('검토대기 질문은 해당 UI 경로를 안내한다', () => {
    expect(navigationAnswer('검토 대기는 어디서 봐?')).toContain('/review');
  });
});
