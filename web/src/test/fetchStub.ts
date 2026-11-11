// 화면 테스트용 작은 fetch 대역. 응답은 contracts/examples(계약 예시)를 그대로 쓴다. 서버 규칙을 다시 구현하지 않는다:
// 테스트가 경로마다 줄 응답(또는 차례대로 줄 응답 목록)을 정하고, 대역은 요청을 기록하고 응답을 스키마로 검사만 한다.
// 응답이 스키마 검사에 실패하거나 정하지 않은 요청이 오면 그 요청은 reject되고(화면은 실패로 본다), 테스트도 끝날 때 그 오류로 실패한다.
// 화면이 실패를 삼키면(빈 목록 등) 대역의 잘못이 드러나지 않으므로 여기서 테스트 오류로 올린다.
// 의도한 실패 응답은 status(4xx·5xx)와 ApiError 본문으로 준다.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { onTestFinished, vi } from 'vitest';
import type { DocumentView, DraftView, ReviewPayload, StatusCountsView } from '../contract.gen';
import { REVIEWER_STORAGE_KEY } from '../lib/reviewerName';
import { assertMatches, type DefRef } from './schema';

/** 검토 화면 테스트가 쓰는 검토자 이름(CR-010 J9: 이름 칸이 비면 요청을 막는다) */
export const TEST_REVIEWER = '김검토';

/** 이름 칸의 저장값을 미리 넣는다(null이면 비운다). 테스트 안에서 부르고, 테스트가 끝나면 지운다(화면에서 입력한 값도) */
export function presetReviewer(name: string | null = TEST_REVIEWER): void {
  if (name === null) localStorage.removeItem(REVIEWER_STORAGE_KEY);
  else localStorage.setItem(REVIEWER_STORAGE_KEY, name);
  onTestFinished(() => localStorage.removeItem(REVIEWER_STORAGE_KEY));
}

const examplesDir = join(__dirname, '../../../contracts/examples');

/** contracts/examples/<name>.json */
export function example<T = unknown>(name: string): T {
  return JSON.parse(readFileSync(join(examplesDir, `${name}.json`), 'utf8')) as T;
}

/** 검토 payload 예시 + 문서 예시로 A-04 응답을 만든다(저장분은 테스트가 정한다).
 *  resume_actions는 payload의 allowed_actions 그대로다(recheck 없음). 재확인 표시(document.recheck)도 비운다.
 *  중복 다시 확인이 필요한 테스트는 둘을 직접 준다(CR-004 D23) */
export function draftOf(payloadName: string, pending: DraftView['pending_edits'] = {}): DraftView {
  const payload = example<ReviewPayload>(`ReviewPayload.${payloadName}`);
  const document = {
    ...example<DocumentView>('DocumentView.spec03_in_review'), review_id: payload.review_id, review_round: payload.review_round,
    recheck: null
  };
  return {
    ...payload, document, pending_edits: pending, pending_edits_stale: false,
    ontology_proposal: null, class_suggestion: null, can_request_proposal: false, class_assignment: null,
    resume_actions: [...payload.allowed_actions], agent_assessment: null
  };
}

export interface Reply {
  status?: number;
  body: unknown;
  def?: DefRef; // 주면 스키마로 검사한다. 배열 응답은 'ClassNode[]'처럼 적는다
}

export interface Call {
  method: string;
  path: string;
  body: unknown;
}

type Route = [method: string, path: RegExp, replies: Reply[]];

/** 상태별 건수(A-39). counts를 주면 그 상태만 그 수이고 나머지는 0이다. total은 합이다 */
export function statusCounts(counts: Partial<Record<DocumentView['status'], number>> = {}): StatusCountsView {
  const base = example<StatusCountsView>('StatusCountsView.default');
  const items = base.documents.items.map((i) => ({ status: i.status, count: counts[i.status] ?? 0 }));
  return {
    ...base,
    documents: { total: items.reduce((n, i) => n + i.count, 0), items },
    proposals: { total: 0, items: base.proposals.items.map((i) => ({ status: i.status, count: 0 })) }
  };
}

/** 경로마다 응답 목록을 차례로 준다(마지막 응답은 계속 준다). 정하지 않은 경로는 실패한다.
 * 테스트 안에서 불러야 한다(검사 실패·정하지 않은 요청을 테스트 끝에 올린다) */
// 처리 현황이 목록과 함께 읽는 상태별 건수(A-39). 테스트가 경로를 정하지 않으면 모두 0이다(다른 경로는 여전히 실패한다)
const ZERO_COUNTS_ROUTE = (): Route => ['GET', /^\/stats\/status-counts$/, [{ body: statusCounts(), def: 'StatusCountsView' }]];

export function stubApi(routes: Route[]): Call[] {
  const calls: Call[] = [];
  const used = new Map<Route, number>();
  const violations: string[] = [];
  onTestFinished(() => {
    if (violations.length) throw new Error(`fetch 대역에서 실패한 요청이 있습니다:\n${violations.join('\n')}`);
  });
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^\/api\/v1/, '');
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body ?? null;
    calls.push({ method, path, body });
    const route = [...routes, ZERO_COUNTS_ROUTE()].find(([m, re]) => m === method && re.test(path));
    if (!route) {
      violations.push(`정하지 않은 요청 ${method} ${path}`);
      throw new Error(`대역에 정하지 않은 요청: ${method} ${path}`);
    }
    const n = used.get(route) ?? 0;
    used.set(route, n + 1);
    const reply = route[2][Math.min(n, route[2].length - 1)] as Reply;
    if (reply.def) {
      try {
        assertMatches(reply.def, reply.body);
      } catch (e) {
        violations.push(`계약 불일치 ${method} ${path}: ${e instanceof Error ? e.message : String(e)}`);
        throw e;
      }
    }
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  });
  return calls;
}
