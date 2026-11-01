import type { DraftView, DuplicateView, PropertyView, ReviewHistoryEntry } from '../../contract.gen';

// 검토자 이름은 상수가 아니라 화면 입력이다(CR-010 J9): lib/reviewerName.ts의 useReviewerName()과 components/ReviewerNameField.tsx

/** 중복 후보 패널의 선택: 기존 품번에 연결 또는 신규 등록(반려는 별도 버튼) */
export type Choice = { kind: 'new' } | { kind: 'link'; partNo: string };

/** 칸의 상태: 입력 중(저장 전) / 저장됨(반영 전) / 반영됨 */
export type FieldState = 'typing' | 'saved' | 'applied' | 'none';

export const REJECT_REASONS: [code: 'KEY_PROPERTY_GAP' | 'LOW_QUALITY' | 'NOT_PART' | 'DUPLICATE_DOC' | 'OTHER', label: string][] = [
  ['KEY_PROPERTY_GAP', '핵심 속성은 같지만 다른 부품'],
  ['LOW_QUALITY', '문서 품질이 낮아 추출 불가'],
  ['NOT_PART', '부품 문서가 아님'],
  ['DUPLICATE_DOC', '같은 문서를 다시 올림'],
  ['OTHER', '기타']
];
export type RejectReason = (typeof REJECT_REASONS)[number][0];
export const rejectReasonLabel = (code: RejectReason) => REJECT_REASONS.find(([v]) => v === code)?.[1] ?? code;

/** 승인·반려·클래스 지정·재확인 메모의 글자 상한. 계약 contracts.py COMMENT_MAX_LEN과 같은 값이고,
 *  생성 스키마의 maxLength와 같음을 src/test/history.test.tsx가 고정한다(CR-004 D20) */
export const COMMENT_MAX_LEN = 1000;

type HistoryAction = ReviewHistoryEntry['action'];
type HistoryOutcome = ReviewHistoryEntry['outcome'];

const HISTORY_ACTION_LABELS: Record<HistoryAction, string> = {
  approve: '승인', edit: '수정 반영', set_class: '클래스 지정', reject: '반려', recheck: '중복 다시 확인', auto_hold: '자동 보류'
};

/** 이력 항목의 조치 문구. 연결 승인은 대상 품번, 클래스 지정은 클래스 코드를 붙인다(화면 텍스트일 뿐 판단이 아니다) */
export function historyActionText(e: ReviewHistoryEntry): string {
  if (e.action === 'approve' && e.link_to) return `연결 승인 ${e.link_to}`;
  if (e.action === 'set_class' && e.class_code) return `클래스 지정 ${e.class_code}`;
  return HISTORY_ACTION_LABELS[e.action];
}

/** 이력 결과(outcome) 칩: 문구와 색. 결과는 서버가 기록에서 유도한 값이다(CR-004 D17) */
export const HISTORY_OUTCOMES: Record<HistoryOutcome, [label: string, chip: string]> = {
  applied: ['반영됨', 'bg-status-ok-soft text-status-ok'],
  returned: ['되돌아옴', 'bg-status-review-soft text-status-review'],
  not_applied: ['반영 안 됨', 'bg-status-err-soft text-status-err'],
  pending: ['처리 중', 'bg-status-proc-soft text-status-proc'],
  failed: ['실패', 'bg-status-err-soft text-status-err']
};

export const hasConfirmed = (draft: DraftView) => draft.duplicates.some((d) => d.verdict === 'confirmed');
export const hasConflicts = (d: DuplicateView) => Object.keys(d.conflicts).length > 0;
export const canEdit = (draft: DraftView) => draft.allowed_actions.includes('edit');
export const extracted = (draft: DraftView) => draft.allowed_actions.includes('approve');

export function defaultChoice(draft: DraftView): Choice {
  const confirmed = draft.duplicates.find((d) => d.verdict === 'confirmed');
  return confirmed ? { kind: 'link', partNo: confirmed.part_no } : { kind: 'new' };
}

export const propByKey = (draft: DraftView) => new Map<string, PropertyView>(draft.properties.map((p) => [p.prop_key, p]));
