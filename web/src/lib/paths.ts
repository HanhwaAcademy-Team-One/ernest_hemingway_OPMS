// 화면 주소. 경로 조각(품번·검토 id·제품 id·문서 id)은 서버 값이라 encodeURIComponent로 감싼다
// ('#'·'?'·'/'가 든 품번이 다른 주소가 되지 않게). 읽는 쪽 useParams는 디코딩한 값을 주고, client.ts가 다시 인코딩해 보낸다.
// 온톨로지 화면의 versionPath·diffPath·proposalPath와 같은 방식이다.
export const partPath = (partNo: string) => `/parts/${encodeURIComponent(partNo)}`;
export const reviewPath = (reviewId: string) => `/review/${encodeURIComponent(reviewId)}`;
export const productPath = (productId: string) => `/products/${encodeURIComponent(productId)}`;
export const splitPath = (docId: string) => `/documents/${encodeURIComponent(docId)}/split`;
/** 실패한 검토 건(KAN-114). 한 문서에서 여러 후보가 나올 수 있어 검토 건을 쿼리로 붙인다 */
export const failurePath = (docId: string, reviewId: string) =>
  `/documents/${encodeURIComponent(docId)}/failure?review=${encodeURIComponent(reviewId)}`;
