// 화면은 이 파일의 함수만 부른다. 경로·본문은 PRD 9.2절 웹 API(A-01~A-16, CR-003 A-17·A-18, CR-004 A-19~A-21, CR-007 A-29~A-32)와
// contract.gen.ts를 따른다.
// 개발 서버는 /api를 FastAPI(데모 백엔드 또는 실제 API, 기본 127.0.0.1:8000)로 넘긴다(vite.config.ts).
import type {
  ActionView,
  ApplyIn,
  ApproveIn,
  ClassNode,
  DocumentPage,
  DocumentView,
  DraftEditsIn,
  DraftView,
  ErrorBody,
  OntologyDiffView,
  OntologyProposalView,
  OntologySchemaView,
  OntologyVersionPage,
  OntologyVersionView,
  PartExport,
  PartPage,
  PartSearchIn,
  PartSearchPage,
  PartView,
  ProposalRequestIn,
  RecheckIn,
  RejectIn,
  ReviewHistoryView,
  ReviewQueuePage,
  ReviewQueueQuery,
  SearchPropertyView,
  SetClassIn,
  SupplierView
} from '../contract.gen';

const BASE = import.meta.env.VITE_API_BASE || '/api/v1';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | undefined;
  readonly details: Record<string, unknown> | null | undefined;

  constructor(status: number, error?: Partial<ErrorBody> | null) {
    super(error?.message || `요청 실패 (${status})`);
    this.status = status;
    this.code = error?.code;
    this.details = error?.details;
  }
}

export type Method = 'GET' | 'POST' | 'PATCH';
export type RequestBody = FormData | object | undefined;

function errorOf(body: unknown): Partial<ErrorBody> | null {
  if (body && typeof body === 'object' && 'error' in body) return (body as { error: Partial<ErrorBody> }).error;
  return null;
}

async function request<T>(method: Method, path: string, body?: RequestBody, signal?: AbortSignal): Promise<T> {
  const isForm = body instanceof FormData;
  const res = await fetch(BASE + path, {
    method,
    headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
    signal
  });
  const data: unknown = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, errorOf(data));
  return data as T;
}

const qs = (params: Record<string, string | number | undefined>): string => {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== '') as [string, string | number][];
  const s = new URLSearchParams(entries.map(([k, v]) => [k, String(v)])).toString();
  return s ? `?${s}` : '';
};
const seg = encodeURIComponent;

export interface UploadOptions {
  supplier: string | null;
  supplierPartNo: string | null;
}

// A-01
export function uploadDocument(file: File, opts: UploadOptions): Promise<DocumentView> {
  const form = new FormData();
  form.append('file', file);
  if (opts.supplier) form.append('supplier', opts.supplier);
  if (opts.supplierPartNo) form.append('supplier_part_no', opts.supplierPartNo);
  return request('POST', '/documents', form);
}
// A-02
export const processDocument = (docId: string) => request<DocumentView>('POST', `/documents/${seg(docId)}/process`);
// A-03
export const getDocumentStatus = (docId: string) => request<DocumentView>('GET', `/documents/${seg(docId)}/status`);
// A-11
export const listDocuments = (params: { status?: DocumentView['status']; page?: number; size?: number } = {}) =>
  request<DocumentPage>('GET', `/documents${qs(params)}`);
// A-04
export const getDraft = (reviewId: string) => request<DraftView>('GET', `/drafts/${seg(reviewId)}`);
// A-05
export const saveDraftEdits = (reviewId: string, body: DraftEditsIn) => request<DraftView>('PATCH', `/drafts/${seg(reviewId)}`, body);
// A-12
export const applyDraft = (reviewId: string, body: ApplyIn) => request<ActionView>('POST', `/drafts/${seg(reviewId)}/apply`, body);
// A-06
export const approveDraft = (reviewId: string, body: ApproveIn) => request<ActionView>('POST', `/drafts/${seg(reviewId)}/approve`, body);
// A-07
export const rejectDraft = (reviewId: string, body: RejectIn) => request<ActionView>('POST', `/drafts/${seg(reviewId)}/reject`, body);
// A-13
export const setDraftClass = (reviewId: string, body: SetClassIn) => request<ActionView>('POST', `/drafts/${seg(reviewId)}/class`, body);
// A-16
export const getAction = (actionId: string) => request<ActionView>('GET', `/actions/${seg(actionId)}`);
// A-08
export const listParts = (params: { q?: string; class?: string; page?: number; size?: number } = {}) =>
  request<PartPage>('GET', `/parts${qs(params)}`);
// A-09
export const getPart = (partNo: string) => request<PartView>('GET', `/parts/${seg(partNo)}`);
// A-10
export const exportPart = (partNo: string) => request<PartExport>('GET', `/parts/${seg(partNo)}/export`);
// A-14
export const listSuppliers = () => request<SupplierView[]>('GET', '/suppliers');
// A-15
export const listClasses = () => request<ClassNode[]>('GET', '/classes');
// A-17 온톨로지 제안 요청: 202(새 작업) 또는 200(같은 키의 기존 제안)
export const requestProposal = (reviewId: string, body: ProposalRequestIn) =>
  request<OntologyProposalView>('POST', `/drafts/${seg(reviewId)}/ontology-proposals`, body);
// A-18
export const getProposal = (proposalId: string, signal?: AbortSignal) =>
  request<OntologyProposalView>('GET', `/ontology-proposals/${seg(proposalId)}`, undefined, signal);

// A-19 중복 다시 확인(recheck): 202(새 작업) 또는 200(같은 action_id·같은 종류). 결과는 A-16으로 본다
export const recheckDraft = (reviewId: string, body: RecheckIn) =>
  request<ActionView>('POST', `/drafts/${seg(reviewId)}/recheck`, body);
// A-20 결정 이력(상태와 무관)
export const getReviewHistory = (reviewId: string) => request<ReviewHistoryView>('GET', `/reviews/${seg(reviewId)}/history`);
// A-21 검토 대기 목록. 필터·탭·개수·쪽 나눔은 서버가 한다. class는 예약어라 키 이름을 문자열로 둔다
export const listReviewQueue = (params: Partial<ReviewQueueQuery> = {}) =>
  request<ReviewQueuePage>('GET', `/review-queue${qs(params as Record<string, string | number | undefined>)}`);

// CR-005 부품 속성 검색(읽기 전용). 조건 해석·일치·점수·정렬은 서버가 한다. 422 INVALID_CRITERIA·SEARCH_TOO_BROAD도 ApiError로 받는다
// A-22 속성 조건으로 부품 검색
export const searchParts = (body: PartSearchIn) => request<PartSearchPage>('POST', '/parts/search', body);
// A-23 그 분류 범위의 검색 칸 정의(화면은 이 값으로만 칸을 그린다)
export const listSearchProperties = (classCode: string) =>
  request<SearchPropertyView[]>('GET', `/classes/${seg(classCode)}/search-properties`);

// CR-007 온톨로지 스키마 버전 열람(읽기 전용). 503 ONTOLOGY_BUSY도 ApiError로 받아 서버 문장을 보인다(자동 재시도 없음)
// A-29 버전 목록(메타데이터만, semver 내림차순)
export const listOntologyVersions = (params: { page?: number; size?: number } = {}) =>
  request<OntologyVersionPage>('GET', `/ontology/versions${qs(params)}`);
// A-30 버전 하나의 요약과 연결 제안
export const getOntologyVersion = (version: string) => request<OntologyVersionView>('GET', `/ontology/versions/${seg(version)}`);
// A-31 버전 하나의 스키마 전체
export const getOntologySchema = (version: string) =>
  request<OntologySchemaView>('GET', `/ontology/versions/${seg(version)}/schema`);
// A-32 두 버전 비교(base → target)
export const diffOntologyVersions = (base: string, target: string) =>
  request<OntologyDiffView>('GET', `/ontology/versions/${seg(base)}/diff/${seg(target)}`);

/** 실행기가 맡고 있는 제안 상태(서버 전이 표의 queued·running). 이 상태가 끝날 때까지 A-18을 다시 묻는다.
 *  서버 정의(records.IN_FLIGHT_STATUSES)와 같음은 tests/unit/test_contracts.py가, 계약 ProposalStatus 안의 값임은
 *  src/test/contract.test.ts가 고정한다 */
export const PROPOSAL_IN_FLIGHT: readonly OntologyProposalView['status'][] = ['queued', 'running'];

/** 실행기 작업을 기다리는 간격과 제한 시간(ms). 재개(A-16)는 파이프라인 한 번, 제안(A-18)은 LLM 호출이 있어 더 길게 둔다 */
export const ACTION_WAIT = { intervalMs: 500, timeoutMs: 120_000 } as const;
export const PROPOSAL_WAIT = { intervalMs: 1000, timeoutMs: 300_000 } as const;

export interface WaitOptions {
  signal?: AbortSignal; // 끊으면 다음 요청을 보내지 않고 AbortError로 끝난다(화면을 떠날 때)
  intervalMs?: number;
  timeoutMs?: number;
}

/** 신호가 끊겼으면 AbortError를 던진다 */
function throwIfAborted(signal: AbortSignal | undefined): void {
  if (signal?.aborted) throw new DOMException('대기를 취소했습니다', 'AbortError');
}

/** ms만큼 기다린다. 신호가 끊기면 바로 AbortError */
function pause(ms: number, signal: AbortSignal | undefined): Promise<void> {
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('대기를 취소했습니다', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

/** 대기를 끊어 생긴 오류인지(화면은 이 오류를 보이지 않는다) */
export const isAbort = (e: unknown): boolean => e instanceof DOMException && e.name === 'AbortError';

/** 제안 생성(A-17이 넣은 실행기 작업)이 끝날 때까지 A-18을 기다린다. A-16(/actions)은 쓰지 않는다.
 *  제한 시간이 지나면 408 PROPOSAL_TIMEOUT. 그때도 제안은 서버에서 계속될 수 있다(화면이 다시 확인을 제공한다) */
export async function waitForProposal(proposalId: string, opts: WaitOptions = {}): Promise<OntologyProposalView> {
  const { signal, intervalMs = PROPOSAL_WAIT.intervalMs, timeoutMs = PROPOSAL_WAIT.timeoutMs } = opts;
  const started = Date.now();
  for (;;) {
    throwIfAborted(signal);
    const view = await getProposal(proposalId, signal);
    throwIfAborted(signal);
    if (!PROPOSAL_IN_FLIGHT.includes(view.status)) return view;
    if (Date.now() - started > timeoutMs) throw new ApiError(408, { code: 'PROPOSAL_TIMEOUT', message: '온톨로지 제안을 기다리다 시간이 지났습니다' });
    await pause(intervalMs, signal);
  }
}

/** 재개 작업(A-16)이 끝날 때까지 기다린다. 결과는 문서 상태가 아니라 이 값으로만 판정한다. */
export async function waitForAction(actionId: string, intervalMs: number = ACTION_WAIT.intervalMs,
  timeoutMs: number = ACTION_WAIT.timeoutMs): Promise<ActionView> {
  const started = Date.now();
  for (;;) {
    const view = await getAction(actionId);
    if (view.status === 'done' || view.status === 'failed') return view;
    if (Date.now() - started > timeoutMs) throw new ApiError(408, { code: 'ACTION_TIMEOUT', message: '작업 결과를 기다리다 시간이 지났습니다' });
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
