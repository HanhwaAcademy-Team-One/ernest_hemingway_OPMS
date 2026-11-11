// 화면은 이 파일의 함수만 부른다. 경로·본문은 PRD 9.2절 웹 API(A-01~A-16, CR-003 A-17·A-18, CR-004 A-19~A-21,
// CR-005 A-22·A-23, CR-006 A-24~A-28, CR-007 A-29~A-32, CR-010 A-33~A-35, CR-012 A-36·A-37, KAN-110 A-38, KAN-128 A-39~A-41)와 contract.gen.ts를 따른다.
// 개발 서버는 /api를 FastAPI(데모 백엔드 또는 실제 API, 기본 127.0.0.1:8000)로 넘긴다(vite.config.ts).
import type {
  ActionView,
  AgentStatsView,
  ApplyIn,
  ApproveIn,
  ChatAskIn,
  ChatAskOut,
  ClassNode,
  DocumentPage,
  DocumentView,
  DraftEditsIn,
  DraftView,
  ErrorBody,
  OntologyDiffView,
  OntologyProposalPage,
  OntologyProposalView,
  OntologySchemaView,
  OntologyVersionPage,
  OntologyVersionView,
  PartExport,
  PartPage,
  PartSearchIn,
  PartSearchPage,
  PartView,
  ProposalDecisionIn,
  ProposalDecisionResult,
  ProposalGraphView,
  ProposalRequestIn,
  RecheckIn,
  RejectIn,
  RejectReasonStatsView,
  ReviewHistoryView,
  ReviewQueuePage,
  ReviewQueueQuery,
  SearchPropertyView,
  SetClassIn,
  SourceTextView,
  SplitDecisionIn,
  SplitProposalView,
  StatusCountsView,
  SupplierView,
  UploadBatchView
} from '../contract.gen';

import { notifyUnauthenticated } from '../lib/authEvents';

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
  if (res.status === 401) notifyUnauthenticated(); // KAN-124. 로그인이 끝났다: 관문이 로그인 화면으로 바꾼다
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
// plan_state=proposed는 분할 확인 대기 문서만(CR-012 v1.4)
export const listDocuments = (params: { status?: DocumentView['status']; plan_state?: 'proposed'; page?: number; size?: number } = {}) =>
  request<DocumentPage>('GET', `/documents${qs(params)}`);
// A-36 분할안 조회(CR-012 v1.4). 분할안이 없는 문서는 404 SPLIT_NOT_FOUND
export const getSplitProposal = (docId: string) => request<SplitProposalView>('GET', `/documents/${seg(docId)}/split`);
// A-37 분할 확인(CR-012 v1.4). 409 SPLIT_NOT_PENDING·422 SPLIT_TOO_FEW 등은 ApiError로 받아 서버 문장을 보인다
export const decideSplit = (docId: string, body: SplitDecisionIn) => request<DocumentView>('POST', `/documents/${seg(docId)}/split`, body);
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
export const getAction = (actionId: string, signal?: AbortSignal) =>
  request<ActionView>('GET', `/actions/${seg(actionId)}`, undefined, signal);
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
// A-39 대시보드 상태별 건수(KAN-128). 상태별 수는 A-11·A-33의 status= total과 같은 셈이고 순서·0건 상태도 서버가 준다
export const getStatusCounts = () => request<StatusCountsView>('GET', '/stats/status-counts');
export type RejectPeriod = RejectReasonStatsView['period'];
// A-40 대시보드 반려 사유별 건수(KAN-128)
export const getRejectReasons = (period: RejectPeriod) => request<RejectReasonStatsView>('GET', `/stats/reject-reasons${qs({ period })}`);
// A-41 대시보드 검토 에이전트 통계(KAN-128). 비율·기간 묶음은 서버가 계산한다
export const getAgentStats = () => request<AgentStatsView>('GET', '/stats/agent');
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
// A-38 챗봇 질문(KAN-110, 읽기 전용). 429 CHAT_BUSY·503 CHAT_DISABLED는 ApiError로 받는다. 화면은 마운트 때 부르지 않는다.
// body.context(KAN-130)는 지금 보는 화면의 대상(components/chat/chatContext.ts가 경로에서 뽑는다). 서버가 존재를 확인한 뒤에만 쓴다
export const askChat = (body: ChatAskIn, signal?: AbortSignal) => request<ChatAskOut>('POST', '/chat/ask', body, signal);
// A-23 그 분류 범위의 검색 칸 정의(화면은 이 값으로만 칸을 그린다)
export const listSearchProperties = (classCode: string) =>
  request<SearchPropertyView[]>('GET', `/classes/${seg(classCode)}/search-properties`);

// CR-006 원본 보관·묶음 업로드. 검사·건너뜀 판정·파일 이름 정리는 모두 서버가 한다(화면은 서버 값과 문장만 보인다)

/** 내려받은 원본. filename은 서버 응답의 Content-Disposition(attachment)에서 읽은 이름이다 */
export interface Download {
  blob: Blob;
  filename: string;
}

/** Content-Disposition에서 파일 이름을 읽는다. RFC 5987 filename*(UTF-8)을 먼저, 없으면 filename(ASCII 대체 이름) */
export function dispositionFilename(header: string | null): string | null {
  if (!header) return null;
  const star = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (star?.[1]) {
    try {
      return decodeURIComponent(star[1].trim());
    } catch {
      // 잘못된 퍼센트 인코딩이면 ASCII 대체 이름으로 간다
    }
  }
  const plain = /filename\s*=\s*"([^"]*)"/i.exec(header) ?? /filename\s*=\s*([^;]+)/i.exec(header);
  return plain?.[1]?.trim() || null;
}

/** 바이트 응답(attachment)을 받는다. 실패면 JSON 오류 본문으로 ApiError를 던져 기존 배너·토스트로 보인다 */
async function requestBlob(path: string): Promise<Download> {
  const res = await fetch(BASE + path);
  if (res.status === 401) notifyUnauthenticated(); // KAN-124
  if (!res.ok) {
    const data: unknown = await res.json().catch(() => null);
    throw new ApiError(res.status, errorOf(data));
  }
  const blob = await res.blob();
  return { blob, filename: dispositionFilename(res.headers.get('Content-Disposition')) ?? 'download' };
}

// A-24 문서 원본 내려받기
export const downloadDocumentSource = (docId: string) => requestBlob(`/documents/${seg(docId)}/source`);
// A-25 텍스트 원문(줄)과 블록 → 줄 범위(locations)
export const getSourceText = (docId: string) => request<SourceTextView>('GET', `/documents/${seg(docId)}/source/text`);

/** 묶음 업로드 본문. archive(zip 하나) 또는 files(폴더의 파일과 webkitRelativePath)를 준다 */
export interface BatchUpload {
  archive?: File;
  files?: { file: File; path: string }[];
  supplier: string | null;
}
// A-26 묶음 업로드(multipart: archive 또는 같은 순서의 files·paths, supplier)
export function uploadBatch(body: BatchUpload): Promise<UploadBatchView> {
  const form = new FormData();
  if (body.archive) form.append('archive', body.archive);
  for (const { file, path } of body.files ?? []) {
    form.append('files', file);
    form.append('paths', path);
  }
  if (body.supplier) form.append('supplier', body.supplier);
  return request('POST', '/upload-batches', form);
}
// A-27 묶음 하나(문서·건너뜀)
export const getUploadBatch = (batchId: string) => request<UploadBatchView>('GET', `/upload-batches/${seg(batchId)}`);
// A-28 압축 원본 내려받기
export const downloadBatchSource = (batchId: string) => requestBlob(`/upload-batches/${seg(batchId)}/source`);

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

// CR-010 온톨로지 제안 목록·그래프·웹 판단. 그래프(노드·간선·상태·배치 칸)와 판단 가능 여부(allowed·blockers)는 서버가 정한다.
// 409·403·503도 ApiError로 받아 화면이 서버 문장과 고정 안내를 보인다(자동 재시도 없음)
/** A-33 목록 질의. status는 여러 번 줄 수 있고, 주지 않으면 서버 기본(draft·invalid·accepted·declined)이다 */
export interface ProposalListQuery {
  status?: OntologyProposalView['status'][];
  page?: number;
  size?: number;
}
function proposalListQs({ status = [], page, size }: ProposalListQuery): string {
  const p = new URLSearchParams();
  for (const s of status) p.append('status', s);
  if (page !== undefined) p.set('page', String(page));
  if (size !== undefined) p.set('size', String(size));
  const s = p.toString();
  return s ? `?${s}` : '';
}
// A-33 제안 목록(정렬·쪽 나눔·마지막 판단은 서버가 한다)
export const listProposals = (query: ProposalListQuery = {}) =>
  request<OntologyProposalPage>('GET', `/ontology-proposals${proposalListQs(query)}`);
// A-34 제안 관계 그래프 + 변경 목록 + 판단 상태 + 내용 지문
export const getProposalGraph = (proposalId: string, signal?: AbortSignal) =>
  request<ProposalGraphView>('GET', `/ontology-proposals/${seg(proposalId)}/graph`, undefined, signal);
// A-35 웹 등록 판단(JSON 본문, BUG-006). expected_status·expected_digest는 A-34가 준 값 그대로 보낸다
export const decideProposal = (proposalId: string, body: ProposalDecisionIn) =>
  request<ProposalDecisionResult>('POST', `/ontology-proposals/${seg(proposalId)}/decision`, body);

/** 실행기가 맡고 있는 제안 상태(서버 전이 표의 queued·running). 이 상태가 끝날 때까지 A-18을 다시 묻는다.
 *  서버 정의(records.IN_FLIGHT_STATUSES)와 같음은 tests/unit/test_contracts.py가, 계약 ProposalStatus 안의 값임은
 *  src/test/contract.test.ts가 고정한다 */
export const PROPOSAL_IN_FLIGHT: readonly OntologyProposalView['status'][] = ['queued', 'running'];

/** 본문(제안 내용)이 아직 없는 제안 상태. A-34가 409 PROPOSAL_NOT_READY를 내는 상태와 같아 '관계 그래프로 보기'를 숨긴다.
 *  서버 정의(전이 표에서 draft·invalid로 가기 전 상태)와 같음은 tests/unit/test_contracts.py가, 계약 ProposalStatus 안의
 *  값임은 src/test/contract.test.ts가 고정한다(B3-FIX-A S3) */
export const PROPOSAL_NO_BODY: readonly OntologyProposalView['status'][] = ['queued', 'running', 'failed'];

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

/** 재개 작업(A-16)이 끝날 때까지 기다린다. 결과는 문서 상태가 아니라 이 값으로만 판정한다.
 *  신호가 끊기면(화면을 떠나면) 다음 요청을 보내지 않고 AbortError로 끝난다(waitForProposal과 같다) */
export async function waitForAction(actionId: string, opts: WaitOptions = {}): Promise<ActionView> {
  const { signal, intervalMs = ACTION_WAIT.intervalMs, timeoutMs = ACTION_WAIT.timeoutMs } = opts;
  const started = Date.now();
  for (;;) {
    throwIfAborted(signal);
    const view = await getAction(actionId, signal);
    throwIfAborted(signal);
    if (view.status === 'done' || view.status === 'failed') return view;
    if (Date.now() - started > timeoutMs) throw new ApiError(408, { code: 'ACTION_TIMEOUT', message: '작업 결과를 기다리다 시간이 지났습니다' });
    await pause(intervalMs, signal);
  }
}
