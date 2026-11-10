// 화면 주소. 경로 조각(품번·검토 id·제품 id·문서 id)은 서버 값이라 encodeURIComponent로 감싼다
// ('#'·'?'·'/'가 든 품번이 다른 주소가 되지 않게). 읽는 쪽 useParams는 디코딩한 값을 주고, client.ts가 다시 인코딩해 보낸다.
// 온톨로지 화면의 versionPath·diffPath·proposalPath와 같은 방식이다.
import type { ChatLinkTarget } from '../contract.gen';
// 정의는 한 곳에만 둔다: 온톨로지 화면이 이미 쓰는 함수를 여기서 다시 내보낸다(챗봇 이동이 같은 주소를 만든다)
import { versionPath } from '../pages/ontology/common';
import { proposalPath } from '../pages/ontology/proposals/proposalText';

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

/** 챗봇 링크 대상 → 화면 경로. 서버가 준 URL 문자열은 쓰지 않는다.
 *  목록 화면은 id를 무시한다. 상세 화면인데 id가 없거나 비었거나 알 수 없는 화면이면 안전하게 해당 목록(없으면 검토 대기)으로 간다 */
export function chatTargetPath(target: ChatLinkTarget): string {
  const detail = DETAIL_PATH[target.screen];
  if (detail && typeof target.id === 'string' && target.id.trim() !== '') return detail(target.id);
  return LIST_PATH[target.screen] ?? REVIEW_QUEUE_PATH;
}
