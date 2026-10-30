// 화면은 이 파일의 함수만 부른다. 가짜 API와 실제 FastAPI는 같은 경로·형식을 쓰므로
// VITE_USE_MOCK 값만 바꾸면 연결 대상이 바뀐다. (API 번호는 "제품 등록 API 초안" 문서 기준)
import { handle } from './mockServer.js';

const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false';
const BASE = import.meta.env.VITE_API_BASE || '/api/v1';

export const isMock = USE_MOCK;

export class ApiError extends Error {
  constructor(status, error) {
    super(error?.message || `요청 실패 (${status})`);
    this.status = status;
    this.code = error?.code;
    this.details = error?.details;
  }
}

async function request(method, path, body) {
  if (USE_MOCK) {
    const res = await handle(method, path, body);
    if (res.status >= 400) throw new ApiError(res.status, res.body?.error);
    return res.body;
  }
  const isForm = body instanceof FormData;
  const res = await fetch(BASE + path, {
    method,
    headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data?.error);
  return data;
}

const qs = (params) => {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== '')).toString();
  return s ? `?${s}` : '';
};

// A-01
export function uploadDocument(file) {
  const form = new FormData();
  form.append('file', file);
  return request('POST', '/documents', form);
}
// A-02
export const processDocument = (id, fromStage) =>
  request('POST', `/documents/${id}/process`, fromStage ? { from_stage: fromStage } : undefined);
// A-03
export const getDocumentStatus = (id) => request('GET', `/documents/${id}/status`);
// A-11 (초안에서 추가)
export const listDocuments = (params = {}) => request('GET', `/documents${qs(params)}`);
// A-04
export const getDraft = (id) => request('GET', `/drafts/${id}`);
// A-05
export const updateDraft = (id, patch) => request('PATCH', `/drafts/${id}`, patch);
// A-06
export const approveDraft = (id, reviewer) => request('POST', `/drafts/${id}/approve`, { reviewer });
// A-07
export const rejectDraft = (id, payload) => request('POST', `/drafts/${id}/reject`, payload);
// A-08
export const listProducts = (params = {}) => request('GET', `/products${qs(params)}`);
// A-09
export const getProduct = (id) => request('GET', `/products/${id}`);
// A-10
export const exportProduct = (id) => request('GET', `/products/${id}/export`);
