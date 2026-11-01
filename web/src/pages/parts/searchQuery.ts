// 부품 속성 검색(CR-005 5.2절)의 주소 상태 ↔ 조건 ↔ A-22 본문. 순수 함수만 둔다.
// 주소: c.<prop_key>=값(같음), c.<prop_key>.min·c.<prop_key>.max(범위), mode=similar, page.
// 조건의 해석·일치·점수는 서버가 한다. 여기서는 빈 칸을 빼고 모양(kind 판별 유니온)만 맞춘다.
import type { EqualsCriterionIn, PartSearchIn, RangeCriterionIn, SearchPropertyView } from '../../contract.gen';

export type CriterionIn = EqualsCriterionIn | RangeCriterionIn;
export type CriterionKind = CriterionIn['kind'];
export type SearchMode = NonNullable<PartSearchIn['mode']>;

/** 주소에서 읽는 조건 키. 이 모양이 아닌 키는 무시한다 */
export const CRITERION_KEY = /^c\.([A-Za-z0-9_]+)(?:\.(min|max))?$/;

/** 칸 하나의 입력 상태. 같음은 value, 범위는 min·max만 쓴다 */
export interface FieldInput {
  kind: CriterionKind;
  value: string;
  min: string;
  max: string;
}
export type SearchForm = Record<string, FieldInput>;

const blank = (s: string | undefined | null): boolean => !s || s.trim() === '';
const isSearchKey = (key: string): boolean => CRITERION_KEY.test(key) || key === 'mode' || key === 'page';

/** 주소의 조건(처음 나온 순서). 빈 값은 뺀다. 같은 속성에 같음과 범위 키가 함께 있으면 범위를 쓴다 */
export function readCriteria(params: URLSearchParams): CriterionIn[] {
  const order: string[] = [];
  const parts = new Map<string, { value?: string; min?: string; max?: string }>();
  for (const [key, raw] of params) {
    const m = CRITERION_KEY.exec(key);
    if (!m || blank(raw)) continue;
    const prop = m[1] as string;
    const end = m[2] as 'min' | 'max' | undefined;
    if (!parts.has(prop)) { order.push(prop); parts.set(prop, {}); }
    const slot = parts.get(prop) as { value?: string; min?: string; max?: string };
    slot[end ?? 'value'] ??= raw.trim();
  }
  return order.map((prop_key): CriterionIn => {
    const p = parts.get(prop_key) as { value?: string; min?: string; max?: string };
    if (p.min === undefined && p.max === undefined) return { kind: 'equals', prop_key, value: p.value as string };
    return rangeOf(prop_key, p.min, p.max);
  });
}

/** 범위 조건. 빈 끝은 키를 넣지 않는다(서버 스키마 minProperties) */
function rangeOf(prop_key: string, min: string | undefined, max: string | undefined): RangeCriterionIn {
  const c: RangeCriterionIn = { kind: 'range', prop_key };
  if (!blank(min)) c.min = (min as string).trim();
  if (!blank(max)) c.max = (max as string).trim();
  return c;
}

export const readMode = (params: URLSearchParams): SearchMode => (params.get('mode') === 'similar' ? 'similar' : 'all');

/** 쪽 번호. 양의 정수가 아니면 1 */
export function readPage(params: URLSearchParams): number {
  const n = Number(params.get('page'));
  return Number.isInteger(n) && n >= 1 ? n : 1;
}

/** 검색 상태(c.*·mode·page)를 지운 새 주소 값. 분류를 바꾸거나 조건을 지울 때 */
export function clearSearch(params: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams();
  for (const [k, v] of params) if (!isSearchKey(k)) next.append(k, v);
  return next;
}

/** '찾기': 검색 상태를 새 조건으로 바꾸고 첫 쪽으로. 속성 검색 중에는 검색어(q)를 쓰지 않으므로 주소에서도 지운다(숨은 조건 방지) */
export function writeSearch(params: URLSearchParams, criteria: CriterionIn[], mode: SearchMode): URLSearchParams {
  const next = clearSearch(params);
  if (criteria.length === 0) return next;
  next.delete('q');
  for (const c of criteria) {
    if (c.kind === 'equals') next.set(`c.${c.prop_key}`, c.value);
    else {
      if (c.min !== undefined) next.set(`c.${c.prop_key}.min`, c.min);
      if (c.max !== undefined) next.set(`c.${c.prop_key}.max`, c.max);
    }
  }
  if (mode === 'similar') next.set('mode', 'similar');
  return next;
}

/** 쪽 넘김. 1쪽이면 page 키를 넣지 않는다 */
export function withPage(params: URLSearchParams, page: number): URLSearchParams {
  const next = new URLSearchParams(params);
  if (page > 1) next.set('page', String(page)); else next.delete('page');
  return next;
}

/** A-22 본문. 조건이 없으면 null(목록은 A-08). size는 보내지 않아 서버 기본(part_search.page_size)을 쓴다 */
export function searchBody(classCode: string, criteria: CriterionIn[], mode: SearchMode, page: number): PartSearchIn | null {
  if (criteria.length === 0) return null;
  const [first, ...rest] = criteria as [CriterionIn, ...CriterionIn[]];
  const body: PartSearchIn = { class_code: classCode, criteria: [first, ...rest], mode };
  if (page > 1) body.page = page;
  return body;
}

const emptyInput = (): FieldInput => ({ kind: 'equals', value: '', min: '', max: '' });

/** 서버 칸 정의(A-23)와 주소 조건으로 입력 상태를 만든다. 칸에 없는 조건은 입력 상태에 없다(그 조건은 서버가 unknown_property로 알린다) */
export function formOf(fields: SearchPropertyView[], criteria: CriterionIn[]): SearchForm {
  const form: SearchForm = {};
  for (const f of fields) form[f.prop_key] = emptyInput();
  for (const c of criteria) {
    const slot = form[c.prop_key];
    if (!slot) continue;
    form[c.prop_key] = c.kind === 'equals'
      ? { ...slot, kind: 'equals', value: c.value }
      : { ...slot, kind: 'range', min: c.min ?? '', max: c.max ?? '' };
  }
  return form;
}

/** 입력 상태 → 조건(칸 정의 순서). 빈 칸은 뺀다. 범위는 서버가 그 칸에 range를 허락할 때만 */
export function criteriaOf(fields: SearchPropertyView[], form: SearchForm): CriterionIn[] {
  const out: CriterionIn[] = [];
  for (const f of fields) {
    const input = form[f.prop_key];
    if (!input) continue;
    if (input.kind === 'range' && f.kinds.includes('range')) {
      if (!blank(input.min) || !blank(input.max)) out.push(rangeOf(f.prop_key, input.min, input.max));
    } else if (!blank(input.value)) {
      out.push({ kind: 'equals', prop_key: f.prop_key, value: input.value.trim() });
    }
  }
  return out;
}
