// 챗봇 대화 기록 lib(KAN-110 PRD 10절): 상한, 제안 문장 제외, 읽기 검사, 서버로 보낼 history 모양, 계약 상수 일치.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import schema from '../../../contracts/registry_api.schema.json';
import type { ChatAskOut } from '../contract.gen';
import {
  buildAskBody, buildHistory, CHAT_HISTORY_TURNS_MAX, CHAT_QUESTION_MAX, CHAT_REFERENCES_MAX, CHAT_SKILLS_MAX, CHAT_STORAGE_KEY,
  CHAT_STORE_MAX_CHARS, CHAT_STORE_MAX_TEXT, CHAT_STORE_MAX_TURNS, clearTurns, loadTurns, PROPOSAL_NOT_STORED,
  saveTurns, toShownAnswer, toStoredAnswer, type ChatTurn
} from '../lib/chatHistory';
import { example } from './fetchStub';
import { assertMatches } from './schema';

const found = () => example<ChatAskOut>('ChatAskOut.found');
const turn = (q: string, a: ChatAskOut = found()): ChatTurn => ({ question: q, answer: toShownAnswer(a) });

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
    expect(loadTurns()[0]?.answer.answer).toBe(found().answer);
    expect(loadTurns()[0]?.answer.links).toEqual(found().links);
  });

  it('저장물에 facts·tables·navigate·environment가 없다(서버 답 전체를 넘겨도)', () => {
    const full = { ...found(), navigate: { screen: 'review_queue' as const, id: null } };
    expect(full.facts.length).toBeGreaterThan(0);
    expect(full.tables.length).toBeGreaterThan(0);
    saveTurns([{ question: 'q', answer: full }]);
    const raw = JSON.parse(sessionStorage.getItem(CHAT_STORAGE_KEY) ?? 'null') as { answer: Record<string, unknown> }[];
    expect(Object.keys(raw[0]?.answer ?? {}).sort()).toEqual(['answer', 'links', 'outcome', 'references', 'skill_ids', 'warnings']);
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).not.toContain(full.facts[0]?.label ?? '__none__');
    expect(Object.keys(toShownAnswer(full))).not.toContain('tables');
  });

  it('저장물에 출처(sources·answer_source_ids)가 없고, 옛 저장물에 있어도 읽을 때 버린다', () => {
    const full = found();
    expect(full.sources.length).toBeGreaterThan(0);
    expect(full.answer_source_ids.length).toBeGreaterThan(0);
    saveTurns([turn('q')]);
    const saved = sessionStorage.getItem(CHAT_STORAGE_KEY) ?? '';
    expect(saved).not.toContain('answer_source_ids');
    expect(saved).not.toContain('"sources"');
    expect(saved).not.toContain(full.sources[0]?.label ?? '__none__');
    // 옛 저장물(출처가 든 것, 또는 모양이 틀린 출처)도 읽히고 출처는 무시한다
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([
      { question: 'old', answer: full }, { question: 'broken', answer: { ...full, sources: 'x', answer_source_ids: 3 } }
    ]));
    const got = loadTurns();
    expect(got.map((t) => t.question)).toEqual(['old', 'broken']);
    for (const t of got) {
      expect(Object.keys(t.answer)).not.toContain('sources');
      expect(Object.keys(t.answer)).not.toContain('answer_source_ids');
    }
  });

  it('예전 형식(facts·tables가 든 저장물)도 읽되 그 값은 버린다', () => {
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([{ question: 'old', answer: found() }]));
    const got = loadTurns();
    expect(got.map((t) => t.question)).toEqual(['old']);
    expect(Object.keys(got[0]?.answer ?? {})).not.toContain('facts');
    expect(Object.keys(got[0]?.answer ?? {})).not.toContain('tables');
    expect(Object.keys(got[0]?.answer ?? {})).not.toContain('navigate');
  });

  it('턴 수 상한을 넘으면 오래된 것부터 버린다', () => {
    saveTurns(Array.from({ length: CHAT_STORE_MAX_TURNS + 5 }, (_, i) => turn(`q${i}`)));
    const got = loadTurns();
    expect(got).toHaveLength(CHAT_STORE_MAX_TURNS);
    expect(got[0]?.question).toBe('q5');
  });

  it('줄바꿈과 글머리가 든 답 문장은 저장했다 되읽어도 그대로다', () => {
    const multi = '검토 대기는 9건이에요.\n\n• 승인 가능 5건\n• 목록: rv-0001, rv-0002 외 7건\n\n자세한 내용은 아래 버튼으로 볼 수 있어요.';
    saveTurns([turn('q', { ...found(), answer: multi })]);
    expect(sessionStorage.getItem(CHAT_STORAGE_KEY)).toContain('\\n\\n•'); // JSON 문자열에서는 \n이 이스케이프로 남는다
    expect(loadTurns()[0]?.answer.answer).toBe(multi);
    expect(toStoredAnswer({ ...found(), answer: multi }).answer).toBe(multi);
  });

  it('긴 문자열은 자른다', () => {
    const big: ChatAskOut = {
      ...found(), answer: 'y'.repeat(CHAT_STORE_MAX_TEXT + 10),
      links: [{ label: 'l'.repeat(CHAT_STORE_MAX_TEXT + 10), target: { screen: 'review_queue', id: null, query: null } }]
    };
    const s = toStoredAnswer(big);
    expect(s.answer.length).toBe(CHAT_STORE_MAX_TEXT + 1);
    expect(s.links[0]?.label.length).toBe(CHAT_STORE_MAX_TEXT + 1);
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
    // 깊은 모양(링크 대상이 객체가 아님)도 그 턴만 버린다
    const bad = { ...found(), links: [{ label: 'x', target: 'review_queue' }] };
    sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify([{ question: 'q', answer: bad }]));
    expect(loadTurns()).toEqual([]);
  });

  it('온톨로지 제안 스킬 답은 문장을 고정 문구로 바꾸고 링크를 비운다', () => {
    const base = found();
    const a: ChatAskOut = { ...base, skill_ids: ['review_queue', 'ontology_proposals'], answer: '제안 SECRET',
      links: [{ label: 'SECRET 링크', target: { screen: 'ontology_proposals', id: null, query: null } }] };
    const s = toStoredAnswer(a);
    expect(s.answer).toBe(PROPOSAL_NOT_STORED);
    expect(s.links).toEqual([]);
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
