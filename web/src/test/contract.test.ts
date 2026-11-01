// 계약 예시(contracts/examples)가 contracts/registry_api.schema.json을 통과하는지 본다.
// 서버 동작(9.2절)은 백엔드 테스트(tests/unit/test_api_flow.py)가 실제 그래프로 확인한다.
import { readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import schema from '../../../contracts/registry_api.schema.json';
import { getReviewHistory, listReviewQueue, PROPOSAL_IN_FLIGHT, PROPOSAL_NO_BODY, recheckDraft } from '../api/client';
import type { DocumentView } from '../contract.gen';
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
  it('PROPOSAL_NO_BODY는 계약 ProposalStatus 안의 queued·running·failed다(서버 정의와 같음은 백엔드 테스트가 묶는다, B3-FIX-A S3)', () => {
    expect(PROPOSAL_NO_BODY.every((s) => statuses.includes(s))).toBe(true);
    expect([...PROPOSAL_NO_BODY].sort()).toEqual(['failed', 'queued', 'running']);
    expect(PROPOSAL_IN_FLIGHT.every((s) => PROPOSAL_NO_BODY.includes(s))).toBe(true);
  });
});

describe('계약 v4 요청 모양(2차 묶음 C0)', () => {
  const ch = (cp: number) => String.fromCodePoint(cp); // 소스에 보이지 않는 문자를 쓰지 않는다
  it('검토자 이름 패턴은 보이지 않는 문자를 거르고, 메모는 전각 공백·줄바꿈 없는 공백을 허용한다(CR-004 D19)', () => {
    expect(() => assertMatches('ApplyIn', { reviewer: '김대영', review_round: 1 })).not.toThrow();
    for (const bad of [ch(0xfeff), `kim${ch(0x200b)}`, `a${ch(0x202e)}b`, 'a\tb', '']) {
      expect(() => assertMatches('ApplyIn', { reviewer: bad, review_round: 1 })).toThrow();
    }
    const comment = `줄 하나\n전각${ch(0x3000)}공백${ch(0xa0)}끝\t`;
    expect(() => assertMatches('RecheckIn', { reviewer: 'kim', review_round: 1, comment })).not.toThrow();
    expect(() => assertMatches('RecheckIn', { reviewer: 'kim', review_round: 1, comment: `a${ch(0x2028)}` })).toThrow();
  });
  it('속성 검색 조건은 kind로 나뉘고 range는 끝이 하나 이상이다(CR-005 PS23)', () => {
    const ok = { class_code: 'Bolt', criteria: [{ kind: 'equals', prop_key: 'threadSize', value: 'M8' }, { kind: 'range', prop_key: 'length', min: '25' }] };
    expect(() => assertMatches('PartSearchIn', ok)).not.toThrow();
    expect(() => assertMatches('PartSearchIn', { class_code: 'Bolt', criteria: [{ prop_key: 'threadSize', value: 'M8' }] })).toThrow();
    expect(() => assertMatches('PartSearchIn', { class_code: 'Bolt', criteria: [{ kind: 'range', prop_key: 'length' }] })).toThrow();
    expect(() => assertMatches('PartSearchIn', { class_code: 'Bolt', criteria: [] })).toThrow();
  });
  it('검토 대기 쿼리는 class 키를 쓰고 모르는 키를 거른다(CR-004 D13)', () => {
    expect(() => assertMatches('ReviewQueueQuery', { tab: 'approvable', class: 'Bolt', size: 50 })).not.toThrow();
    expect(() => assertMatches('ReviewQueueQuery', { class_code: 'Bolt' })).toThrow();
    expect(() => assertMatches('ReviewQueueQuery', { size: 201 })).toThrow();
  });
  it('draftOf는 resume_actions를 allowed_actions 그대로 두고 재확인 표시를 비운다(CR-004 D23)', () => {
    const draft = draftOf('spec03_round1');
    expect(draft.resume_actions).toEqual(draft.allowed_actions);
    expect(draft.resume_actions).not.toContain('recheck');
    expect(draft.document.recheck).toBeNull();
    expect(example<DocumentView>('DocumentView.spec03_in_review').recheck).not.toBeNull();
  });
});

describe('2차 묶음 API 함수(CR-004 A-19~A-21)', () => {
  it('경로와 본문·쿼리를 계약대로 보낸다', async () => {
    const calls = stubApi([
      ['POST', /^\/drafts\/[^/]+\/recheck$/, [{ status: 202, body: example('ActionView.recheck_done'), def: 'ActionView' }]],
      ['GET', /^\/reviews\/[^/]+\/history$/, [{ body: example('ReviewHistoryView.registered'), def: 'ReviewHistoryView' }]],
      ['GET', /^\/review-queue/, [{ body: example('ReviewQueuePage.example'), def: 'ReviewQueuePage' }]]
    ]);
    const body = { reviewer: 'kim', review_round: 1, comment: '' };
    expect((await recheckDraft('R 1', body)).kind).toBe('recheck');
    expect((await getReviewHistory('R1')).entries).toHaveLength(4);
    expect((await listReviewQueue({ tab: 'needs_action', class: 'Bolt', page: 2 })).counts.recheck).toBe(1);
    await listReviewQueue();
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /drafts/R%201/recheck', 'GET /reviews/R1/history', 'GET /review-queue?tab=needs_action&class=Bolt&page=2', 'GET /review-queue'
    ]);
    expect(calls[0]?.body).toEqual(body);
  });
});
