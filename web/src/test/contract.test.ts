// 계약 예시(contracts/examples)가 contracts/registry_api.schema.json을 통과하는지 본다.
// 서버 동작(9.2절)은 백엔드 테스트(tests/unit/test_api_flow.py)가 실제 그래프로 확인한다.
import { readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { draftOf, example } from './fetchStub';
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
