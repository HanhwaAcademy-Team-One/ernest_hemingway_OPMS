import type { DraftView, DuplicateView, PropertyView } from '../../contract.gen';

export const REVIEWER = '검토자'; // 뼈대는 로그인이 없다(T7). 인증을 넣을 때 로그인 사용자로 바꾼다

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

export const hasConfirmed = (draft: DraftView) => draft.duplicates.some((d) => d.verdict === 'confirmed');
export const hasConflicts = (d: DuplicateView) => Object.keys(d.conflicts).length > 0;
export const canEdit = (draft: DraftView) => draft.allowed_actions.includes('edit');
export const extracted = (draft: DraftView) => draft.allowed_actions.includes('approve');

export function defaultChoice(draft: DraftView): Choice {
  const confirmed = draft.duplicates.find((d) => d.verdict === 'confirmed');
  return confirmed ? { kind: 'link', partNo: confirmed.part_no } : { kind: 'new' };
}

export const propByKey = (draft: DraftView) => new Map<string, PropertyView>(draft.properties.map((p) => [p.prop_key, p]));
