// 화면 테스트용 작은 fetch 대역. 응답은 contracts/examples(계약 예시)를 그대로 쓴다. 서버 규칙을 다시 구현하지 않는다:
// 테스트가 경로마다 줄 응답(또는 차례대로 줄 응답 목록)을 정하고, 대역은 요청을 기록하고 응답을 스키마로 검사만 한다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { vi } from 'vitest';
import type { DocumentView, DraftView, ReviewPayload } from '../contract.gen';
import { assertMatches, type DefName } from './schema';

const examplesDir = join(__dirname, '../../../contracts/examples');

/** contracts/examples/<name>.json */
export function example<T = unknown>(name: string): T {
  return JSON.parse(readFileSync(join(examplesDir, `${name}.json`), 'utf8')) as T;
}

/** 검토 payload 예시 + 문서 예시로 A-04 응답을 만든다(저장분은 테스트가 정한다) */
export function draftOf(payloadName: string, pending: DraftView['pending_edits'] = {}): DraftView {
  const payload = example<ReviewPayload>(`ReviewPayload.${payloadName}`);
  const document = { ...example<DocumentView>('DocumentView.spec03_in_review'), review_id: payload.review_id, review_round: payload.review_round };
  return {
    ...payload, document, pending_edits: pending, pending_edits_stale: false,
    ontology_proposal: null, class_suggestion: null, can_request_proposal: false, class_assignment: null
  };
}

export interface Reply {
  status?: number;
  body: unknown;
  def?: DefName; // 주면 스키마로 검사한다
}

export interface Call {
  method: string;
  path: string;
  body: unknown;
}

type Route = [method: string, path: RegExp, replies: Reply[]];

/** 경로마다 응답 목록을 차례로 준다(마지막 응답은 계속 준다). 정하지 않은 경로는 실패한다 */
export function stubApi(routes: Route[]): Call[] {
  const calls: Call[] = [];
  const used = new Map<Route, number>();
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^\/api\/v1/, '');
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body ?? null;
    calls.push({ method, path, body });
    const route = routes.find(([m, re]) => m === method && re.test(path));
    if (!route) throw new Error(`대역에 정하지 않은 요청: ${method} ${path}`);
    const n = used.get(route) ?? 0;
    used.set(route, n + 1);
    const reply = route[2][Math.min(n, route[2].length - 1)] as Reply;
    if (reply.def) assertMatches(reply.def, reply.body);
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  });
  return calls;
}
