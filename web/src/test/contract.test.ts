// 계약 예시(contracts/examples)가 contracts/registry_api.schema.json을 통과하는지 본다.
// 서버 동작(9.2절)은 백엔드 테스트(tests/unit/test_api_flow.py)가 실제 그래프로 확인한다.
import { readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import schema from '../../../contracts/registry_api.schema.json';
import { PROPOSAL_IN_FLIGHT } from '../api/client';
import { draftOf, example, stubApi } from './fetchStub';
import { assertMatches, type DefName } from './schema';

const examplesDir = join(__dirname, '../../../contracts/examples');

describe('계약 예시', () => {
  const files = readdirSync(examplesDir).filter((f) => f.endsWith('.json'));
  it('예시가 있다', () => expect(files.length).toBeGreaterThan(10));
  it.each(files)('%s가 스키마를 통과한다', (file) => {
    const def = file.split('.')[0] as DefName;
    assertMatches(def, example(file.replace(/\.json$/, '')));
  });
  it('화면 테스트가 예시로 만든 검토 초안도 스키마를 통과한다', () => {
    for (const name of ['spec03_round1', 'spec03_round2', 'spec03_stale', 'spec05_doc_supplier_part', 'spec06_low_confidence', 'spec07_no_class']) {
      assertMatches('DraftView', draftOf(name));
    }
  });
});

describe('대역의 스키마 검사(U4b)', () => {
  const tree = example('ClassNode.tree');
  it('배열 응답은 항목 def에 []를 붙여 검사한다', () => {
    expect(() => assertMatches('ClassNode[]', [tree])).not.toThrow();
    expect(() => assertMatches('ClassNode[]', [])).not.toThrow();
  });
  it('배열을 항목 def로, 항목을 배열 def로 검사하면 실패한다', () => {
    expect(() => assertMatches('ClassNode', [tree])).toThrow(/ClassNode 불일치/);
    expect(() => assertMatches('ClassNode[]', tree)).toThrow(/ClassNode\[\] 불일치/);
    expect(() => assertMatches('ClassNode[]', [tree, { code: 'X' }])).toThrow(/\/1/);
  });
  it.fails('검사에 실패한 응답을 화면이 삼켜도 테스트는 실패한다', async () => {
    stubApi([['GET', /^\/classes$/, [{ body: [tree], def: 'ClassNode' }]]]);
    await fetch('/api/v1/classes').catch(() => null); // 화면처럼 실패를 삼킨다
  });
  it.fails('정하지 않은 요청을 화면이 삼켜도 테스트는 실패한다', async () => {
    stubApi([]);
    await fetch('/api/v1/suppliers').catch(() => null);
  });
});

describe('제안 진행 중 상태(CR-003 R7)', () => {
  const statuses: string[] = schema.$defs.OntologyProposalView.properties.status.enum;
  it('PROPOSAL_IN_FLIGHT는 계약 ProposalStatus 안의 queued·running이다(서버 IN_FLIGHT_STATUSES는 백엔드 테스트가 묶는다)', () => {
    expect(PROPOSAL_IN_FLIGHT.every((s) => statuses.includes(s))).toBe(true);
    expect([...PROPOSAL_IN_FLIGHT].sort()).toEqual(['queued', 'running']);
    expect(new Set(PROPOSAL_IN_FLIGHT).size).toBe(PROPOSAL_IN_FLIGHT.length);
  });
});
