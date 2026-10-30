// 화면은 이 파일의 함수만 부른다. 경로·본문은 PRD 9.2절 웹 API(A-01~A-16)와 contract.gen.ts를 따른다.
// 가짜 API는 개발 서버·테스트에서만 동적 import로 불러온다(운영 빌드에는 __MOCK_ENABLED__=false라 들어가지 않는다).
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
  PartExport,
  PartPage,
  PartView,
  RejectIn,
  SetClassIn,
  SupplierView
} from '../contract.gen';

export const isMock = __MOCK_ENABLED__ && import.meta.env.VITE_USE_MOCK !== 'false';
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
export interface MockResponse {
  status: number;
  body: unknown;
}

function errorOf(body: unknown): Partial<ErrorBody> | null {
  if (body && typeof body === 'object' && 'error' in body) return (body as { error: Partial<ErrorBody> }).error;
  return null;
}

async function request<T>(method: Method, path: string, body?: RequestBody): Promise<T> {
  if (__MOCK_ENABLED__ && isMock) {
    const { handle } = await import('./mockServer');
    const res = await handle(method, path, body);
    if (res.status >= 400) throw new ApiError(res.status, errorOf(res.body));
    return res.body as T;
  }
  const isForm = body instanceof FormData;
  const res = await fetch(BASE + path, {
    method,
    headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined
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

/** 재개 작업(A-16)이 끝날 때까지 기다린다. 결과는 문서 상태가 아니라 이 값으로만 판정한다. */
export async function waitForAction(actionId: string, intervalMs = 500, timeoutMs = 120_000): Promise<ActionView> {
  const started = Date.now();
  for (;;) {
    const view = await getAction(actionId);
    if (view.status === 'done' || view.status === 'failed') return view;
    if (Date.now() - started > timeoutMs) throw new ApiError(408, { code: 'ACTION_TIMEOUT', message: '작업 결과를 기다리다 시간이 지났습니다' });
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

/** 화면이 쓰는 내부 요청 함수(확장 기능 모듈용). */
export const rawRequest = request;
