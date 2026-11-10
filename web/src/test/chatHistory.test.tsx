// 챗봇 대화 기록 lib(KAN-110 PRD 10절): 상한, 제안 문장 제외, 읽기 검사, 서버로 보낼 history 모양, 계약 상수 일치.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import schema from '../../../contracts/registry_api.schema.json';
import type { ChatAskOut } from '../contract.gen';
import {
  buildAskBody, buildHistory, CHAT_HISTORY_TURNS_MAX, CHAT_QUESTION_MAX, CHAT_REFERENCES_MAX, CHAT_SKILLS_MAX, CHAT_STORAGE_KEY,
  CHAT_STORE_MAX_CHARS, CHAT_STORE_MAX_ROWS, CHAT_STORE_MAX_TEXT, CHAT_STORE_MAX_TURNS, clearTurns, loadTurns, PROPOSAL_NOT_STORED,
  saveTurns, toStoredAnswer, type ChatTurn
} from '../lib/chatHistory';
import { example } from './fetchStub';
import { assertMatches } from './schema';

const found = () => example<ChatAskOut>('ChatAskOut.found');
const turn = (q: string, a: ChatAskOut = found()): ChatTurn => ({ question: q, answer: a });

beforeEach(() => sessionStorage.clear());
afterEach(() => sessionStorage.clear());

describe('계약 상수', () => {
  it('질문·history·skill_ids·references 상한이 계약 스키마와 같다', () => {
    const defs = schema.$defs as unknown as Record<string, { properties: Record<string, { maxLength?: number; maxItems?: number }> }>;
    expect(defs['ChatAskIn']?.properties['question']?.maxLength).toBe(CHAT_QUESTION_MAX);
    expect(defs['ChatAskIn']?.properties['history']?.maxItems).toBe(CHAT_HISTORY_TURNS_MAX);
    expect(defs['ChatTurnIn']?.properties['question']?.maxLength).toBe(CHAT_QUESTION_MAX);
    expect(defs['ChatTurnIn']?.properties['skill_ids']?.maxItems).toBe(CHAT_SKILLS_MAX);
    expect(defs['ChatTurnIn']?.properties['references']?.maxItems).toBe(CHAT_REFERENCES_MAX);
  });
});

describe('saveTurns·loadTurns', () => {
  it('저장한 대로 되읽는다', () => {
    saveTurns([turn('q1'), turn('q2')]);
    expect(loadTurns().map((t) => t.question)).toEqual(['q1', 'q2']);
    expect(loadTurns()[0]?.answer.tables[0]?.rows).toHaveLength(2);
  });

  it('저장하는 답은 navigate를 비운다(복원한 답이 다시 이동시키지 않게)', () => {
    saveTurns([turn('q', { ...found(), navigate: { screen: 'review_queue', id: null } })]);
    expect(loadTurns()[0]?.answer.navigate).toBeNull();
  });

  it('턴 수 상한을 넘으면 오래된 것부터 버린다', () => {
    saveTurns(Array.from({ length: CHAT_STORE_MAX_TURNS + 5 }, (_, i) => turn(`q${i}`)));
    const got = loadTurns();
    expect(got).toHaveLength(CHAT_STORE_MAX_TURNS);
    expect(got[0]?.question).toBe('q5');
  });

  it('긴 문자열·많은 행은 자르고 표를 truncated로 표시한다', () => {
    const a = found();
    const cell = { value: 'x'.repeat(CHAT_STORE_MAX_TEXT + 10), source_ids: ['registry_state:review_queue'] as [string] };
    const table = a.tables[0];
    if (!table) throw new Error('예시에 표가 있어야 한다');
    const big: ChatAskOut = {
      ...a, answer: 'y'.repeat(CHAT_STORE_MAX_TEXT + 10),
      tables: [{ ...table, rows: Array.from({ length: CHAT_STORE_MAX_ROWS + 3 }, () => ({ 검토번호: cell })) }]
    };
    const s = toStoredAnswer(big);
    expect(s.answer.length).toBe(CHAT_STORE_MAX_TEXT + 1);
    expect(s.tables[0]?.rows).toHaveLength(CHAT_STORE_MAX_ROWS);
    expect(s.tables[0]?.truncated).toBe(true);
    expect(String(s.tables[0]?.rows[0]?.['검토번호']?.value).length).toBe(CHAT_STORE_MAX_TEXT + 1);
  });

  it('전체 크기 상한을 넘으면 오래된 턴부터 버린다', () => {
    const wide: ChatAskOut = { ...found(), answer: 'z'.repeat(CHAT_STORE_MAX_TEXT) };
    const n = Math.ceil(CHAT_STORE_MAX_CHARS / (CHAT_STORE_MAX_TEXT / 2));
    saveTurns(Array.from({ length: Math.min(n, CHAT_STORE_MAX_TURNS) }, (_, i) => turn(`q${i}`, wide)));
    const raw = sessionStorage.getItem(CHAT_STORAGE_KEY) ?? '';
    expect(raw.length).toBeLessThanOrEqual(CHAT_STORE_MAX_CHARS);
    expect(loadTurns().at(-1)?.question).toBe(`q${Math.min(n, CHAT_STORE_MAX_TURNS) - 1}`);
  });

  it('빈 대화를 저장하면 키를 지운다', () => {
    saveTurns([turn('q')]);
    saveTurns([]);
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).toBeNull();
  });

  it('clearTurns는 저장 기록을 지운다', () => {
    saveTurns([turn('q')]);
    clearTurns();
    expect(loadTurns()).toEqual([]);
  });

  it('깨진 JSON·배열 아님·모양이 틀린 턴은 빈 기록이거나 그 턴만 버린다', () => {
    sessionStorage.setItem(CHAT_STORAGE_KEY, '{');
    expect(loadTurns()).toEqual([]);
    sessionStorage.setItem(CHAT_STORAGE_KEY, '"text"');
    expect(loadTurns()).toEqual([]);
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([{ question: 'ok', answer: found() }, { question: 'bad', answer: { ...found(), outcome: 'weird' } }, null, 3]));
    expect(loadTurns().map((t) => t.question)).toEqual(['ok']);
    // 깊은 모양(셀 값이 객체)도 버린다
    const broken = found();
    const bad = { ...broken, facts: [{ label: 'x', value: { value: { evil: true }, source_ids: ['a'] } }] };
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([{ question: 'q', answer: bad }]));
    expect(loadTurns()).toEqual([]);
  });

  it('온톨로지 제안 스킬 답은 문장·사실·표·링크 문구를 비우고 고정 문구로 바꾼다', () => {
    const base = found();
    const a: ChatAskOut = { ...base, skill_ids: ['review_queue', 'ontology_proposals'], answer: '제안 SECRET' };
    const s = toStoredAnswer(a);
    expect(s.answer).toBe(PROPOSAL_NOT_STORED);
    expect([s.facts, s.tables, s.links]).toEqual([[], [], []]);
    expect(s.skill_ids).toEqual(a.skill_ids);
    expect(s.references).toEqual(a.references);
    expect(JSON.stringify(s)).not.toContain('SECRET');
  });
});

describe('buildHistory·buildAskBody', () => {
  const refs = (n: number) => Array.from({ length: n }, (_, i) => ({ kind: 'part' as const, value: `P-${i}` }));

  it('최근 3턴의 질문·skill_ids·references만 담는다', () => {
    const turns = Array.from({ length: 5 }, (_, i) => turn(`q${i}`, { ...found(), skill_ids: ['s'], references: refs(i + 1) }));
    const h = buildHistory(turns);
    expect(h.map((x) => x.question)).toEqual(['q2', 'q3', 'q4']);
    for (const x of h) expect(Object.keys(x).sort()).toEqual(['question', 'references', 'skill_ids']);
    expect(JSON.stringify(h)).not.toContain(found().answer);
  });

  it('계약 상한(질문 300·skill_ids 5·references 50)을 넘는 값은 잘라 보낸다', () => {
    const t = turn('q'.repeat(CHAT_QUESTION_MAX + 20), { ...found(), skill_ids: ['a', 'b', 'c', 'd', 'e', 'f', 'g'], references: refs(CHAT_REFERENCES_MAX + 8) });
    const body = buildAskBody('새 질문', [t]);
    assertMatches('ChatAskIn', body);
    expect(body.history?.[0]?.question).toHaveLength(CHAT_QUESTION_MAX);
    expect(body.history?.[0]?.skill_ids).toHaveLength(CHAT_SKILLS_MAX);
    expect(body.history?.[0]?.references).toHaveLength(CHAT_REFERENCES_MAX);
  });

  it('기록이 없으면 history 키를 싣지 않는다', () => {
    expect(buildAskBody('질문', [])).toEqual({ question: '질문' });
  });
});
