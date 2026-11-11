// 화면 주소. 경로 조각(품번·검토 id·제품 id·문서 id)은 서버 값이라 encodeURIComponent로 감싼다
// ('#'·'?'·'/'가 든 품번이 다른 주소가 되지 않게). 읽는 쪽 useParams는 디코딩한 값을 주고, client.ts가 다시 인코딩해 보낸다.
// 온톨로지 화면의 versionPath·diffPath·proposalPath와 같은 방식이다.
import type { ChatLinkTarget, DocumentView } from '../contract.gen';
// 정의는 한 곳에만 둔다: 온톨로지 화면이 이미 쓰는 함수를 여기서 다시 내보낸다(챗봇 이동이 같은 주소를 만든다)
import { VERSION_TAB_LABELS, versionPath } from '../pages/ontology/common';
import { STATUS_FILTERS, proposalPath } from '../pages/ontology/proposals/proposalText';
import { GROUP_LABELS, ORDER_LABELS, TAB_LABELS } from '../pages/queue/query';

export { proposalPath, versionPath };

export const partPath = (partNo: string) => `/parts/${encodeURIComponent(partNo)}`;
export const reviewPath = (reviewId: string) => `/review/${encodeURIComponent(reviewId)}`;
export const productPath = (productId: string) => `/products/${encodeURIComponent(productId)}`;
export const splitPath = (docId: string) => `/documents/${encodeURIComponent(docId)}/split`;
/** 실패한 검토 건(KAN-114). 한 문서에서 여러 후보가 나올 수 있어 검토 건을 쿼리로 붙인다 */
export const failurePath = (docId: string, reviewId: string) =>
  `/documents/${encodeURIComponent(docId)}/failure?review=${encodeURIComponent(reviewId)}`;

// 목록 화면 경로(App.tsx의 라우트와 같다)
export const UPLOAD_PATH = '/upload'; // 메인(처음) 화면. 라우트가 처리 현황으로 보낸다(KAN-114)
export const REVIEW_QUEUE_PATH = '/review';
export const DOCUMENTS_PATH = '/documents';
export const PARTS_PATH = '/parts';
export const ONTOLOGY_VERSIONS_PATH = '/ontology/versions';
export const ONTOLOGY_PROPOSALS_PATH = '/ontology/proposals';

type Screen = ChatLinkTarget['screen'];
const LIST_PATH: Record<Screen, string> = {
  upload: UPLOAD_PATH,
  review_queue: REVIEW_QUEUE_PATH,
  review: REVIEW_QUEUE_PATH,
  documents: DOCUMENTS_PATH,
  document_split: DOCUMENTS_PATH,
  parts: PARTS_PATH,
  part: PARTS_PATH,
  ontology_versions: ONTOLOGY_VERSIONS_PATH,
  ontology_version: ONTOLOGY_VERSIONS_PATH,
  ontology_proposals: ONTOLOGY_PROPOSALS_PATH,
  ontology_proposal: ONTOLOGY_PROPOSALS_PATH
};
const DETAIL_PATH: Partial<Record<Screen, (id: string) => string>> = {
  review: reviewPath,
  document_split: splitPath,
  part: partPath,
  ontology_version: versionPath,
  ontology_proposal: proposalPath
};

// ---- 챗봇 링크의 화면 조건(ChatLinkTarget.query) ----
// 서버가 실어 준 값도 믿지 않는다. 화면이 읽는 키와 값만 걸러 주소 검색 매개변수로 붙이고, 나머지는 버린다.
// 서버의 허용 목록(chat/skills/links.py SCREEN_QUERY_RULES)과 같다. 값 집합은 시험이 두 곳을 맞춰 본다.
type QueryRule = (value: string) => boolean;
const oneOf = (allowed: Record<string, unknown>): QueryRule => (v) => Object.prototype.hasOwnProperty.call(allowed, v);
const CLASS_CODE = /^[A-Za-z0-9_]{1,64}$/; // 클래스 코드(영숫자·밑줄). 서버 CLASS_QUERY_PATTERN과 같다
/** 처리 현황의 상태 필터(pages/status/DocsView.tsx FILTERS). Record라 계약 상태가 바뀌면 typecheck가 잡는다 */
export const DOC_FILTER_STATUS: Record<Exclude<DocumentView['status'], 'needs_review'>, true> = {
  uploaded: true, processing: true, in_review: true, registered: true, rejected: true, failed: true
};
const SEARCH_TEXT = /^[A-Za-z0-9_.-]{1,64}$/; // 부품 검색어(품번·규격). 서버 SEARCH_QUERY_PATTERN과 같다(한글·공백은 싣지 못한다)
/** 온톨로지 제안 목록의 상태 칩(proposalText.ts STATUS_FILTERS가 정본). 칩에 없는 상태는 화면이 거르지 못해 버린다 */
export const PROPOSAL_FILTER_STATUS: Record<string, true> = Object.fromEntries(
  STATUS_FILTERS.flatMap(([status]) => (status === null ? [] : [[status, true as const]]))
);
// 키 순서가 곧 주소의 매개변수 순서다. 각 화면이 주소에서 읽는 이름과 같다:
// 검토 대기 parseQueueParams(tab·group·class·order), 처리 현황 DocsView(status), 부품 목록 PartsPage(class·q), 제안 목록 ProposalsPage(status)
// 스키마 버전 상세 VersionPage(tab)는 상세 화면이라 id와 함께 쓴다
const QUERY_RULES: Partial<Record<Screen, Record<string, QueryRule>>> = {
  review_queue: { tab: oneOf(TAB_LABELS), group: oneOf(GROUP_LABELS), class: (v) => CLASS_CODE.test(v), order: oneOf(ORDER_LABELS) },
  documents: { status: oneOf(DOC_FILTER_STATUS) },
  parts: { class: (v) => CLASS_CODE.test(v), q: (v) => SEARCH_TEXT.test(v) },
  ontology_proposals: { status: oneOf(PROPOSAL_FILTER_STATUS) },
  ontology_version: { tab: oneOf(VERSION_TAB_LABELS) }
};
// 조건을 읽는 화면의 주소. 검토 대기는 처리 현황의 검토 대기 보기(App.tsx ReviewQueueRedirect가 만드는 주소와 같다: /documents?view=queue&…)
const QUERY_VIEW: Partial<Record<Screen, { path: string; base: Record<string, string> }>> = {
  review_queue: { path: DOCUMENTS_PATH, base: { view: 'queue' } },
  documents: { path: DOCUMENTS_PATH, base: {} },
  parts: { path: PARTS_PATH, base: {} },
  ontology_proposals: { path: ONTOLOGY_PROPOSALS_PATH, base: {} }
};

/** query에서 화면이 읽는 키와 값만 남긴 검색 매개변수. 걸 조건이 하나도 없으면 null */
function queryParams(target: ChatLinkTarget, base: Record<string, string>): URLSearchParams | null {
  const rules = QUERY_RULES[target.screen];
  const query: unknown = target.query;
  if (!rules || typeof query !== 'object' || query === null || Array.isArray(query)) return null;
  const params = new URLSearchParams(base);
  let kept = 0;
  for (const [key, allows] of Object.entries(rules)) {
    if (!Object.prototype.hasOwnProperty.call(query, key)) continue;
    const value = (query as Record<string, unknown>)[key];
    if (typeof value !== 'string' || !allows(value)) continue;
    params.set(key, value);
    kept += 1;
  }
  return kept > 0 ? params : null;
}

/** 챗봇 링크 대상 → 화면 경로. 서버가 준 URL 문자열은 쓰지 않는다.
 *  목록 화면은 id를 무시한다. 상세 화면인데 id가 없거나 비었거나 알 수 없는 화면이면 안전하게 해당 목록(없으면 검토 대기)으로 간다.
 *  query가 있으면 허용된 키·값만 주소 검색 매개변수로 붙인다(전부 버려지면 쿼리 없이). 목록 화면(검토 대기·처리 현황·부품·제안)과
 *  스키마 버전 상세(tab: 처음 여는 탭)만 조건을 읽는다 */
export function chatTargetPath(target: ChatLinkTarget): string {
  const detail = DETAIL_PATH[target.screen];
  if (detail && typeof target.id === 'string' && target.id.trim() !== '') {
    const detailParams = queryParams(target, {}); // 상세 화면이 처음 읽는 조건(스키마 버전 상세의 tab)만. 허용 표에 없는 화면은 null
    return detailParams ? `${detail(target.id)}?${detailParams.toString()}` : detail(target.id);
  }
  const view = QUERY_VIEW[target.screen];
  const params = view ? queryParams(target, view.base) : null;
  if (params && view) return `${view.path}?${params.toString()}`;
  return LIST_PATH[target.screen] ?? REVIEW_QUEUE_PATH;
}
