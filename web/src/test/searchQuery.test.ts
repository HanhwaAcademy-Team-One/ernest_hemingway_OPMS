// 부품 속성 검색의 주소 상태 ↔ 조건 ↔ A-22 본문(CR-005 5.2절). 순수 함수만 본다. 본문은 계약 스키마(PartSearchIn)로 검사한다.
import { describe, expect, it } from 'vitest';
import type { SearchPropertyView } from '../contract.gen';
import {
  clearSearch, criteriaOf, formOf, readCriteria, readMode, readPage, searchBody, withPage, writeSearch, type CriterionIn
} from '../pages/parts/searchQuery';
import { example } from './fetchStub';
import { assertMatches } from './schema';

const material = example<SearchPropertyView>('SearchPropertyView.bolt');
// 칸 이름은 테스트 데이터일 뿐이고 함수는 서버 칸 정의(prop_key·kinds)만 본다
const field = (prop_key: string, kinds: SearchPropertyView['kinds']): SearchPropertyView => ({
  ...material, prop_key, label: `${prop_key} 라벨`, datatype: kinds.includes('range') ? 'decimal' : 'string', options: [], kinds
});
const FIELDS = [field('aKey', ['equals']), field('bKey', ['equals', 'range']), material];

const CRITERIA: CriterionIn[] = [
  { kind: 'equals', prop_key: 'threadSize', value: 'M8' },
  { kind: 'equals', prop_key: 'material', value: 'Stainless' },
  { kind: 'range', prop_key: 'length', min: '25', max: '35' }
];

describe('주소 ↔ 조건', () => {
  it('같음·범위 양쪽을 주소에 쓰고 같은 조건으로 읽는다(왕복)', () => {
    const next = writeSearch(new URLSearchParams('class=Bolt'), CRITERIA, 'all');
    expect(next.toString()).toBe('class=Bolt&c.threadSize=M8&c.material=Stainless&c.length.min=25&c.length.max=35');
    expect(readCriteria(next)).toEqual(CRITERIA);
    expect(readMode(next)).toBe('all');
  });

  it('범위 한쪽만이면 그 끝만 쓰고 읽는다(빈 끝은 키 없음)', () => {
    const only: CriterionIn[] = [{ kind: 'range', prop_key: 'length', max: '2.5 cm' }];
    const next = writeSearch(new URLSearchParams(), only, 'similar');
    expect(next.toString()).toBe('c.length.max=2.5+cm&mode=similar');
    expect(readCriteria(next)).toEqual(only);
    expect(readMode(next)).toBe('similar');
  });

  it('모르는 키·빈 값은 무시한다', () => {
    const p = new URLSearchParams('c.a=1&c.b=&c.c=%20&c.bad-key=1&c.d.mid=3&cc.e=1&c.=1&x=2&c.f.min=');
    expect(readCriteria(p)).toEqual([{ kind: 'equals', prop_key: 'a', value: '1' }]);
  });

  it('같은 속성에 같음과 범위 키가 함께 있으면 범위, 같은 키가 두 번이면 처음 것', () => {
    const p = new URLSearchParams('c.len=30&c.len.min=25&c.x=1&c.x=2');
    expect(readCriteria(p)).toEqual([
      { kind: 'range', prop_key: 'len', min: '25' },
      { kind: 'equals', prop_key: 'x', value: '1' }
    ]);
  });

  it('찾기는 이전 조건·쪽·검색어를 지우고 분류는 남긴다. 조건이 없으면 검색 상태만 지운다', () => {
    const before = new URLSearchParams('class=Bolt&q=M8&c.old=1&mode=similar&page=3');
    expect(writeSearch(before, [CRITERIA[0] as CriterionIn], 'all').toString()).toBe('class=Bolt&c.threadSize=M8');
    expect(writeSearch(before, [], 'similar').toString()).toBe('class=Bolt&q=M8');
    expect(clearSearch(before).toString()).toBe('class=Bolt&q=M8');
  });

  it('쪽 번호: 양의 정수만, 1쪽이면 키를 지운다', () => {
    expect(readPage(new URLSearchParams('page=3'))).toBe(3);
    for (const bad of ['page=0', 'page=-1', 'page=1.5', 'page=x', '']) expect(readPage(new URLSearchParams(bad))).toBe(1);
    expect(withPage(new URLSearchParams('c.a=1&page=2'), 3).toString()).toBe('c.a=1&page=3');
    expect(withPage(new URLSearchParams('c.a=1&page=2'), 1).toString()).toBe('c.a=1');
  });
});

describe('A-22 본문', () => {
  it('판별 유니온 모양이고 계약 스키마(PartSearchIn)를 통과한다. 계약 예시와 같다', () => {
    const body = searchBody('Bolt', CRITERIA, 'all', 1);
    assertMatches('PartSearchIn', body);
    expect(body).toEqual(example('PartSearchIn.bolt_m8_stainless'));
    const paged = searchBody('HexBolt', [{ kind: 'range', prop_key: 'length', min: '2.5 cm' }], 'similar', 2);
    assertMatches('PartSearchIn', paged);
    expect(paged).toEqual({ class_code: 'HexBolt', criteria: [{ kind: 'range', prop_key: 'length', min: '2.5 cm' }], mode: 'similar', page: 2 });
  });

  it('조건이 없으면 본문이 없다(목록은 A-08)', () => {
    expect(searchBody('Bolt', [], 'all', 1)).toBeNull();
  });
});

describe('입력 상태 ↔ 조건(서버 칸 정의 순서)', () => {
  it('칸 정의 순서로 조건을 만들고 빈 칸·빈 범위는 뺀다', () => {
    const form = formOf(FIELDS, []);
    form.material = { kind: 'equals', value: 'SUS304', min: '', max: '' };
    form.aKey = { kind: 'equals', value: '  ', min: '', max: '' };
    form.bKey = { kind: 'range', value: '', min: '', max: ' 30 ' };
    expect(criteriaOf(FIELDS, form)).toEqual([
      { kind: 'range', prop_key: 'bKey', max: '30' },
      { kind: 'equals', prop_key: 'material', value: 'SUS304' }
    ]);
    form.bKey = { kind: 'range', value: '9', min: '', max: '' };
    expect(criteriaOf(FIELDS, form)).toEqual([{ kind: 'equals', prop_key: 'material', value: 'SUS304' }]);
  });

  it('주소 조건으로 입력 상태를 채우고, 칸에 없는 조건은 버리며, range를 허락하지 않는 칸은 같음으로 보낸다', () => {
    const form = formOf(FIELDS, [
      { kind: 'equals', prop_key: 'aKey', value: 'x' },
      { kind: 'range', prop_key: 'bKey', min: '1' },
      { kind: 'equals', prop_key: 'unknown', value: 'y' }
    ]);
    expect(Object.keys(form)).toEqual(['aKey', 'bKey', 'material']);
    expect(form.bKey).toEqual({ kind: 'range', value: '', min: '1', max: '' });
    form.aKey = { kind: 'range', value: 'x', min: '5', max: '' };
    expect(criteriaOf(FIELDS, form)).toEqual([
      { kind: 'equals', prop_key: 'aKey', value: 'x' },
      { kind: 'range', prop_key: 'bKey', min: '1' }
    ]);
  });
});
