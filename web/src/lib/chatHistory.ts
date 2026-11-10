// 챗봇 대화 기록(KAN-110 PRD 10절). 브라우저 sessionStorage에만 둔다(서버는 대화를 저장하지 않는다).
// 화면이 그리는 것만 저장한다: 질문·답 문장·outcome·skill_ids·references·links·warnings.
// 서버 답의 표(tables)·사실(facts)·출처(sources·answer_source_ids)는 화면에 그리지 않으므로 메모리에도 저장소에도 두지 않는다
// (옛 저장물에 들어 있어도 읽을 때 무시한다). 첫 환영 메시지는 대화가 아니라 화면 고정 문구라 기록·history에 넣지 않는다.
// 개수·길이에 상한을 둔다. 저장소는 개인 창·차단 설정에서 없거나 예외를 던질 수 있어
// 읽기·쓰기 모두 try/catch이고, 실패해도 이번 화면의 대화는 메모리 상태로 동작한다. JSON 파싱 실패는 빈 기록이다.
// 온톨로지 제안 문장(ontology_proposals 스킬 결과)은 적용 전에는 화면 밖 어디에도 쓰지 않는다(CLAUDE.md 원칙 16).
// 그래서 그 스킬을 쓴 답은 문장을 고정 문구로 바꾸고 링크 문구를 저장하지 않는다.
import type { ChatAskIn, ChatAskOut, ChatLink, ChatLinkTarget, ChatReference, ChatTurnIn, ChatWarning } from '../contract.gen';

/** 브라우저 저장소 키 */
export const CHAT_STORAGE_KEY = 'kplm.chat';
/** 저장하는 대화 턴 수 상한(넘으면 오래된 것부터 버린다) */
export const CHAT_STORE_MAX_TURNS = 30;
/** 저장 문자열 하나의 글자 상한 */
export const CHAT_STORE_MAX_TEXT = 4000;
/** 한 답에 저장하는 링크 개수 상한, 참조·경고 개수 상한 */
export const CHAT_STORE_MAX_LINKS = 20;
export const CHAT_STORE_MAX_LIST = 50;
/** 저장 JSON 전체의 글자 상한(넘으면 오래된 턴부터 버린다) */
export const CHAT_STORE_MAX_CHARS = 400_000;

/** 계약 상수(contracts.py CHAT_*). 값이 계약 스키마와 같은지는 chat 시험이 본다 */
export const CHAT_QUESTION_MAX = 300;
export const CHAT_HISTORY_TURNS_MAX = 3;
export const CHAT_SKILLS_MAX = 5;
export const CHAT_REFERENCES_MAX = 50;

/** 이 스킬을 쓴 답은 제안 문장을 담을 수 있어 저장하지 않는다 */
export const PROPOSAL_SKILL_ID = 'ontology_proposals';
/** 제안 스킬 답을 저장할 때 문장 대신 쓰는 고정 문구 */
export const PROPOSAL_NOT_STORED = '온톨로지 제안 내용은 저장하지 않아요. 최신 내용은 다시 물어봐 주세요.';

/** 화면이 쓰는 답: 서버 답에서 표·사실·navigate·환경·출처를 뺀 것 */
export type ChatShownAnswer = Omit<ChatAskOut, 'facts' | 'tables' | 'navigate' | 'environment' | 'sources' | 'answer_source_ids'>;

/** 한 번의 질문과 화면에 보이는 답 */
export interface ChatTurn {
  question: string;
  answer: ChatShownAnswer;
}

const OUTCOMES: ReadonlySet<string> = new Set(['found', 'empty', 'unsupported', 'ambiguous', 'error']);

const clip = (s: string): string => (s.length > CHAT_STORE_MAX_TEXT ? `${s.slice(0, CHAT_STORE_MAX_TEXT)}…` : s);

// ---- 읽을 때 모양 검사(저장값은 믿지 않는다: 깨지거나 손으로 고친 값이 화면을 죽이지 않게) ----

type Rec = Record<string, unknown>;
const isRec = (v: unknown): v is Rec => typeof v === 'object' && v !== null && !Array.isArray(v);
const isStr = (v: unknown): v is string => typeof v === 'string';
const strList = (v: unknown): string[] | null => (Array.isArray(v) && v.every(isStr) ? (v as string[]) : null);

function readTarget(v: unknown): ChatLinkTarget | null {
  if (!isRec(v) || !isStr(v['screen'])) return null;
  const id = v['id'];
  if (id !== null && id !== undefined && !isStr(id)) return null;
  return { screen: v['screen'] as ChatLinkTarget['screen'], id: id ?? null, query: readQuery(v['query']) };
}

/** 이동 조건. 옛 저장값에는 없다(null). 값이 문자열이 아니면 버린다(주소를 만들 때 chatTargetPath가 한 번 더 걸러 낸다) */
function readQuery(v: unknown): Record<string, string> | null {
  if (!isRec(v)) return null;
  const entries = Object.entries(v);
  return entries.every(([, x]) => isStr(x)) ? Object.fromEntries(entries as [string, string][]) : null;
}

function readLink(v: unknown): ChatLink | null {
  if (!isRec(v) || !isStr(v['label'])) return null;
  const target = readTarget(v['target']);
  return target ? { label: v['label'], target } : null;
}

function readReference(v: unknown): ChatReference | null {
  if (!isRec(v) || !isStr(v['kind']) || !isStr(v['value'])) return null;
  return { kind: v['kind'] as ChatReference['kind'], value: v['value'] };
}

function readWarning(v: unknown): ChatWarning | null {
  if (!isRec(v) || !isStr(v['code']) || !isStr(v['message'])) return null;
  return { code: v['code'] as ChatWarning['code'], message: v['message'] };
}

/** 항목 하나라도 모양이 틀리면 null(그 턴을 버린다) */
function readList<T>(v: unknown, read: (x: unknown) => T | null): T[] | null {
  if (!Array.isArray(v)) return null;
  const out: T[] = [];
  for (const x of v) {
    const r = read(x);
    if (r === null) return null;
    out.push(r);
  }
  return out;
}

function readAnswer(v: unknown): ChatShownAnswer | null {
  if (!isRec(v) || !isStr(v['answer']) || !isStr(v['outcome']) || !OUTCOMES.has(v['outcome'])) return null;
  const skillIds = strList(v['skill_ids']);
  const references = readList(v['references'], readReference);
  const links = readList(v['links'], readLink);
  const warnings = readList(v['warnings'], readWarning);
  if (!skillIds || !references || !links || !warnings) return null;
  return { answer: v['answer'], outcome: v['outcome'] as ChatShownAnswer['outcome'], skill_ids: skillIds, references, links, warnings };
}

function readTurn(v: unknown): ChatTurn | null {
  if (!isRec(v) || !isStr(v['question'])) return null;
  const answer = readAnswer(v['answer']);
  return answer ? { question: v['question'], answer } : null;
}

// ---- 쓸 때 상한과 제안 문장 제외 ----

/** 서버 답에서 화면이 쓰는 것만 고른다(표·사실·navigate·환경·출처는 버린다). 문자열은 자르지 않는다 */
export function toShownAnswer(a: ChatAskOut | ChatShownAnswer): ChatShownAnswer {
  return { answer: a.answer, outcome: a.outcome, skill_ids: a.skill_ids, references: a.references, links: a.links, warnings: a.warnings };
}

/** 저장용 사본. 제안 스킬 답은 문장을 고정 문구로 바꾸고 링크를 비우며, 나머지는 개수·길이를 자른다. 표·사실·navigate는 저장하지 않는다 */
export function toStoredAnswer(a: ChatAskOut | ChatShownAnswer): ChatShownAnswer {
  const s = toShownAnswer(a);
  const proposal = s.skill_ids.includes(PROPOSAL_SKILL_ID);
  return {
    ...s,
    answer: proposal ? PROPOSAL_NOT_STORED : clip(s.answer),
    links: proposal ? [] : s.links.slice(0, CHAT_STORE_MAX_LINKS).map((l) => ({ ...l, label: clip(l.label) })),
    references: s.references.slice(0, CHAT_STORE_MAX_LIST),
    warnings: s.warnings.slice(0, CHAT_STORE_MAX_LIST).map((w) => ({ ...w, message: clip(w.message) }))
  };
}

/** 개수 상한 안에서, 직렬화한 크기가 상한 안에 들 때까지 오래된 턴부터 버린 사본 */
function fit(turns: ChatTurn[]): { kept: ChatTurn[]; json: string } {
  let kept = turns.slice(-CHAT_STORE_MAX_TURNS).map((t) => ({ question: clip(t.question), answer: toStoredAnswer(t.answer) }));
  let json = JSON.stringify(kept);
  while (json.length > CHAT_STORE_MAX_CHARS && kept.length > 1) {
    kept = kept.slice(1);
    json = JSON.stringify(kept);
  }
  return { kept, json };
}

/** 저장한 대화. 없거나 읽지 못하거나 JSON이 깨졌으면 빈 기록. 모양이 틀린 턴은 버린다 */
export function loadTurns(): ChatTurn[] {
  try {
    const raw = sessionStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return [];
    const data: unknown = JSON.parse(raw);
    if (!Array.isArray(data)) return [];
    const turns = data.map(readTurn).filter((t): t is ChatTurn => t !== null);
    return turns.slice(-CHAT_STORE_MAX_TURNS);
  } catch {
    return [];
  }
}

/** 대화를 저장한다. 비었으면 지운다. 저장소에 쓰지 못해도 조용히 넘어간다 */
export function saveTurns(turns: ChatTurn[]): void {
  try {
    if (turns.length === 0) {
      sessionStorage.removeItem(CHAT_STORAGE_KEY);
      return;
    }
    sessionStorage.setItem(CHAT_STORAGE_KEY, fit(turns).json);
  } catch {
    /* 저장하지 못해도 이번 화면에서는 메모리 상태로 동작한다 */
  }
}

/** "새 대화": 저장한 기록을 지운다 */
export function clearTurns(): void {
  try {
    sessionStorage.removeItem(CHAT_STORAGE_KEY);
  } catch {
    /* 지우지 못해도 화면 상태는 이미 비웠다 */
  }
}

/** 서버로 보낼 history: 최근 CHAT_HISTORY_TURNS_MAX턴의 질문·skill_ids·references뿐이다(앞 답 문장은 보내지 않는다) */
export function buildHistory(turns: ChatTurn[]): ChatTurnIn[] {
  return turns.slice(-CHAT_HISTORY_TURNS_MAX).map((t) => ({
    question: t.question.slice(0, CHAT_QUESTION_MAX),
    skill_ids: t.answer.skill_ids.slice(0, CHAT_SKILLS_MAX) as ChatTurnIn['skill_ids'],
    references: t.answer.references.slice(0, CHAT_REFERENCES_MAX).map((r) => ({ kind: r.kind, value: r.value }))
  }));
}

/** 질문 요청 본문. history가 비면 키를 싣지 않는다 */
export function buildAskBody(question: string, turns: ChatTurn[]): ChatAskIn {
  const history = buildHistory(turns);
  return history.length ? { question, history: history as ChatAskIn['history'] } : { question };
}
