// 제안 목록·판단 화면(CR-010 C10-4)의 고정 문구 표. 서버 값(상태·판단·막는 이유) → 문구·색으로 옮기기만 한다.
// 무엇을 할 수 있는지(allowed·blockers)는 서버가 정하고 화면은 이 표로 그 이유를 문장으로 보인다.
import type { OntologyProposalView, ProposalDecisionState, ProposalDecisionView } from '../../../contract.gen';
import type { Tone } from '../common';

type Status = OntologyProposalView['status'];
type Blocker = ProposalDecisionState['blockers'][number];
type Decision = ProposalDecisionView['decision'];

/** 상태 배지(목록·머리·판단 패널). 웹 판단(accepted·declined)과 원본 반영(approved)을 다른 문구로 나눈다(4.5절) */
export const STATUS_BADGE: Record<Status, [label: string, tone: Tone]> = {
  queued: ['생성 대기', 'proc'],
  running: ['생성 중', 'proc'],
  failed: ['생성 실패', 'err'],
  draft: ['판단 대기', 'review'],
  invalid: ['검사 실패', 'err'],
  accepted: ['등록 승인 · 반영 대기', 'ok'],
  declined: ['웹 반려', 'err'],
  approved: ['원본 반영됨 · sync 대기', 'ok'],
  applied: ['새 규칙에 반영됨', 'ok'],
  rejected: ['관리자 반려', 'err'],
  superseded: ['다른 제안으로 반영됨', 'neutral']
};

/** 목록의 상태 칩(5.1절). null은 상태를 주지 않는 요청(서버 기본: 판단 대기·검사 실패·등록 승인·반려)이다 */
export const STATUS_FILTERS: [status: Status | null, label: string][] = [
  ['draft', '판단 대기'],
  ['invalid', '검사 실패'],
  ['accepted', '등록 승인'],
  ['declined', '반려'],
  [null, '전체']
];

export const DECISION_LABEL: Record<Decision, string> = { accept: '등록 승인', decline: '반려' };

/** 판단을 막는 이유(서버 blockers) → 고정 문장(5.4절) */
export const BLOCKER_TEXT: Record<Blocker, string> = {
  web_decisions_disabled: '이 서버에서는 웹 판단을 껐습니다',
  invalid_proposal: '검사 오류가 있는 제안입니다. 관리자가 CLI로 반려(reject)합니다',
  status_not_decidable: '지금 제안 상태에서는 웹에서 할 수 없는 판단이 있습니다',
  basis_check_failed: '현재 규칙에 적용하면 검사 오류가 납니다. 등록 승인할 수 없습니다'
};

/** 반영 절차 안내(고정, 4.9절) */
export const APPLY_BY_CLI = '반영은 관리자가 CLI로 합니다. 웹 판단은 제안 상태와 판단 기록만 바꿉니다';
/** 데모 백엔드 안내(서버 값 decision.demo, X8) */
export const DEMO_NOTICE = '데모 판단은 서버를 끄면 사라집니다';
/** 이름 옆 작은 표기(J9) */
export const UNVERIFIED = '본인 확인 안 됨';
/** 판단 이력·마지막 판단에서 current가 거짓인 줄(J15) */
export const PREVIOUS_DECISION = '이전 판단';

/** 제안 화면 경로(proposal_id는 서버 값이라 인코딩한다) */
export const proposalPath = (proposalId: string) => `/ontology/proposals/${encodeURIComponent(proposalId)}`;
