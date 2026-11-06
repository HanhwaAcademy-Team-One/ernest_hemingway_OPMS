// 검토 대기 화면(S-03, CR-004 5.1절)의 쿼리 상태. 주소 검색 매개변수 ↔ A-21 쿼리(ReviewQueueQuery)만 바꾼다.
// 탭·묶음·정렬 값의 뜻과 거르기는 서버가 한다. 여기 문구표는 화면 텍스트일 뿐 판단이 아니다(StatusChip과 같은 방식).
import type { ReviewQueueQuery, ReviewReasons } from '../../contract.gen';
import { FEATURE_SUPPLIERS } from '../../lib/features';

export type QueueTab = NonNullable<ReviewQueueQuery['tab']>;
export type QueueGroup = ReviewReasons['group'];
export type QueueOrder = NonNullable<ReviewQueueQuery['order']>;

// Record라 계약 Literal이 늘면 typecheck가 문구 빠짐을 잡는다
export const TAB_LABELS: Record<QueueTab, string> = { all: '전체', approvable: '승인 가능', needs_action: '조치 필요' };
export const GROUP_LABELS: Record<QueueGroup, string> = {
  class_pending: '클래스 지정 필요',
  blocked: '오류 해결 필요',
  pending_edits: '저장분 반영 필요',
  link_required: '기존 품번 연결 필요',
  approvable: '승인 가능'
};
export const ORDER_LABELS: Record<QueueOrder, string> = { oldest: '오래된 순', newest: '최근 순' };

/** 소제목 표시 순서(5.1절). 서버가 정한 묶음 우선순위와 같은 순서로 그리기만 한다 */
export const GROUP_ORDER: QueueGroup[] = ['class_pending', 'blocked', 'pending_edits', 'link_required', 'approvable'];

/** 화면이 들고 있는 쿼리. 기본값(tab=all, order=oldest, page=1)과 빈 필터는 주소와 요청에서 뺀다 */
export interface QueueState {
  tab: QueueTab;
  group: QueueGroup | null;
  classCode: string | null;
  supplier: string | null;
  order: QueueOrder;
  page: number;
}

const pick = <K extends string>(labels: Record<K, string>, value: string | null): K | null =>
  value !== null && Object.prototype.hasOwnProperty.call(labels, value) ? (value as K) : null;

/** 주소 → 상태. 모르는 값은 기본값으로 둔다(묶음이 탭 밖인지는 서버가 422로 가린다) */
export function parseQueueParams(params: URLSearchParams): QueueState {
  const page = Number(params.get('page'));
  return {
    tab: pick(TAB_LABELS, params.get('tab')) ?? 'all',
    group: pick(GROUP_LABELS, params.get('group')),
    classCode: params.get('class') || null,
    supplier: FEATURE_SUPPLIERS ? params.get('supplier') || null : null, // 협력사를 숨기면 옛 주소의 값도 보내지 않는다(KAN-105)
    order: pick(ORDER_LABELS, params.get('order')) ?? 'oldest',
    page: Number.isInteger(page) && page >= 1 ? page : 1
  };
}

/** 상태 → 주소 검색 매개변수(A-21 쿼리 이름 그대로) */
export function toQueueParams(s: QueueState): URLSearchParams {
  const next = new URLSearchParams();
  if (s.tab !== 'all') next.set('tab', s.tab);
  if (s.group) next.set('group', s.group);
  if (s.classCode) next.set('class', s.classCode);
  if (s.supplier) next.set('supplier', s.supplier);
  if (s.order !== 'oldest') next.set('order', s.order);
  if (s.page !== 1) next.set('page', String(s.page));
  return next;
}

/** 상태 → A-21 쿼리. 쪽 크기는 서버 기본값을 쓴다 */
export function toQuery(s: QueueState): Partial<ReviewQueueQuery> {
  return {
    tab: s.tab === 'all' ? undefined : s.tab,
    group: s.group ?? undefined,
    class: s.classCode ?? undefined,
    supplier: s.supplier ?? undefined,
    order: s.order === 'oldest' ? undefined : s.order,
    page: s.page === 1 ? undefined : s.page
  };
}

/** 탭·묶음·클래스·협력사 중 하나라도 걸려 있는가(빈 상태 문구를 고른다) */
export const hasFilter = (s: QueueState) => s.tab !== 'all' || s.group !== null || s.classCode !== null || s.supplier !== null;

export const INITIAL_STATE: QueueState = { tab: 'all', group: null, classCode: null, supplier: null, order: 'oldest', page: 1 };
