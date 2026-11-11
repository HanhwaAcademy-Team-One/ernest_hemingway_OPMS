// 온톨로지 변경 제안(CR-003). 버튼을 켤지(can_request_proposal), 무엇을 보일지(status·error)는 서버 값만 본다.
// 제안의 문자열(라벨·정의·이유·인용·검사 메시지)은 문서와 LLM에서 온 신뢰할 수 없는 값이다. 모두 텍스트 노드로만 그린다(E42).
// HTML로 해석하는 경로(innerHTML 등)를 쓰지 않는다.
// CR-010: 본문이 있는 제안은 관계 그래프·웹 판단 화면으로 가는 링크를, 마지막 웹 판단(last_decision)은 한 줄로 보인다.
// KAN-133: 제안 내용(새 클래스·속성·제약·개념)과 검사 결과 목록 대신 관계 그래프(A-34)를 카드 안에 그린다. 검사 문장은 상세보기에 있다.
// '지금 유효한 판단인지'는 서버 값 current만 본다(J15). declined에는 다시 요청하는 길을 고정 안내로 둔다(J14).
import { Link } from 'react-router-dom';
import { PROPOSAL_NO_BODY } from '../../api/client';
import type { DocumentView, OntologyProposalView } from '../../contract.gen';
import { Button, Icon, btnClass, formatDate } from '../../components/ui';
import { DECISION_LABEL, PREVIOUS_DECISION, UNVERIFIED, proposalPath } from '../ontology/proposals/proposalText';
import ProposalGraphBox from './ProposalGraphBox';

type Status = OntologyProposalView['status'];
type Tone = 'proc' | 'review' | 'err' | 'ok';

const TONE: Record<Tone, string> = {
  proc: 'bg-status-proc-soft text-status-proc',
  review: 'bg-status-review-soft text-status-review',
  err: 'bg-status-err-soft text-status-err',
  ok: 'bg-status-ok-soft text-status-ok'
};

// 상태별 제목과 설명(서버 상태 값 → 고정 문구)
const STATUS_TEXT: Record<Status, [title: string, sub: string, tone: Tone, icon: string]> = {
  queued: ['제안을 만드는 중', '요청을 받아 차례를 기다리고 있습니다. 이 검토 건의 다른 작업은 그대로 할 수 있습니다.', 'proc', 'hourglass_top'],
  running: ['제안을 만드는 중', '문서를 읽고 온톨로지 변경 제안을 만들고 있습니다.', 'proc', 'hourglass_top'],
  failed: ['제안을 만들지 못했습니다', '', 'err', 'error'],
  draft: ['제안 초안 · 관리자 검토 대기', '온톨로지 관리자가 검사하고 반영합니다. 반영되기 전에는 클래스 목록이 바뀌지 않습니다.', 'review', 'schema'],
  invalid: ['검사를 통과하지 못한 제안', '검사 오류 때문에 이 제안은 그대로 반영할 수 없습니다. 내용은 상세보기에서 확인하세요.', 'err', 'rule'],
  // CR-010: 웹 판단(accepted·declined)은 관리자 CLI 반영 전 단계다. approved(원본에 반영)와 헷갈리지 않게 문구를 나눈다
  accepted: ['등록 승인됨 · 관리자 반영 대기', '웹에서 등록을 승인했습니다. 관리자가 CLI로 반영하기 전에는 규칙이 바뀌지 않습니다.', 'review', 'how_to_reg'],
  declined: ['웹에서 반려됨 · 관리자 확인 대기', '웹에서 이 제안을 반려했습니다. 관리자가 확인한 뒤 정리합니다.', 'err', 'block'],
  approved: ['관리자가 원본에 반영했습니다 · sync 대기', '원본에 반영했고 규칙 반영(sync)을 기다립니다.', 'ok', 'task_alt'],
  applied: ['새 규칙에 반영됐습니다', '', 'ok', 'verified'],
  rejected: ['관리자가 반려했습니다', '', 'err', 'block'],
  superseded: ['다른 제안으로 반영됐습니다', '같은 내용이 다른 승인 제안으로 이미 반영됐습니다.', 'ok', 'verified']
};

/** declined 제안의 다시 요청 안내(J14, 고정) */
export const DECLINED_GUIDE = '다른 제안을 받으려면 클래스를 지정해 라운드를 넘기거나, 규칙 버전이 바뀐 뒤 다시 요청하거나, 관리자에게 reject를 요청하세요';

// 목록 배지(DocumentView.proposal_state → 고정 문구)
const BADGE: Record<NonNullable<DocumentView['proposal_state']>, [label: string, tone: Tone]> = {
  requested: ['제안 생성 중', 'proc'],
  ready: ['제안 검토 대기', 'review'],
  invalid: ['제안 검사 실패', 'err'],
  failed: ['제안 실패', 'err'],
  accepted: ['제안 등록 승인됨', 'review'],
  declined: ['제안 웹 반려', 'err'],
  approved: ['제안 원본 반영됨', 'ok'],
  applied: ['새 클래스 반영됨', 'ok'],
  rejected: ['제안 반려', 'err']
};

export function ProposalBadge({ state }: { state: DocumentView['proposal_state'] }) {
  if (!state) return null;
  const [label, tone] = BADGE[state];
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-lg font-label-sm text-label-sm font-semibold whitespace-nowrap ${TONE[tone]}`}>
      <Icon name="schema" size={14} />{label}
    </span>
  );
}

/** 마지막 웹 판단 한 줄. 이름은 본인 확인 안 된 입력이라 <bdi>로 감싼다 */
function LastDecision({ d }: { d: NonNullable<OntologyProposalView['last_decision']> }) {
  return (
    <p data-testid="last-decision" className="flex items-center gap-space-xs flex-wrap font-label-sm text-label-sm text-on-surface-variant">
      <Icon name="gavel" size={14} />
      <span>마지막 웹 판단: {DECISION_LABEL[d.decision]}</span>
      {!d.current && <span className="px-1.5 rounded-lg bg-surface-container text-on-surface-variant">{PREVIOUS_DECISION}</span>}
      <span>· <bdi>{d.reviewer}</bdi> ({UNVERIFIED}) · {formatDate(d.decided_at)}</span>
      {d.comment && <span className="min-w-0 break-words">· <bdi>{d.comment}</bdi></span>}
    </p>
  );
}

function sub(p: OntologyProposalView): string {
  const [, text] = STATUS_TEXT[p.status];
  if (p.status === 'failed') return p.error ?? ''; // 서버가 준 오류 코드별 고정 문장만 보인다(E42)
  if (p.status === 'applied') return p.applied_version ? `규칙 버전 ${p.applied_version}에 반영됐습니다.` : '';
  if (p.status === 'rejected') return p.decision_reason ? `반려 사유: ${p.decision_reason}` : '';
  return text;
}

interface Props {
  proposal: OntologyProposalView | null;
  /** 서버 값 can_request_proposal: 누르면 새 작업이 생긴다 */
  canRequest: boolean;
  requesting: boolean;
  onRequest: () => void;
  /** 주면 '다시 확인'을 그린다. 화면이 진행 중인 제안을 기다리다 시간이 지났을 때만 준다(A-18 대기를 다시 시작) */
  onRecheck?: () => void;
}

/** 온톨로지 제안 카드와 요청 버튼(A-17). 제안이 없고 요청도 못 하면 그리지 않는다 */
export default function ProposalPanel({ proposal, canRequest, requesting, onRequest, onRecheck }: Props) {
  if (!proposal && !canRequest) return null;
  const head = proposal ? STATUS_TEXT[proposal.status] : null;
  return (
    <section aria-label="온톨로지 제안" className="rounded-panel p-space-md border border-glass-edge shadow-glass flex flex-col gap-space-md bg-surface-container-lowest">
      <div className="flex items-start gap-space-sm">
        <span className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 ${head ? TONE[head[2]] : TONE.review}`}><Icon name={head ? head[3] : 'schema'} /></span>
        <div className="flex flex-col gap-0.5 min-w-0 flex-1">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">{head ? head[0] : '맞는 클래스가 없나요?'}</span>
          <span className="font-body-sm text-body-sm text-on-surface-variant">
            {proposal ? sub(proposal) : '문서를 근거로 새 클래스·속성을 담은 온톨로지 변경 제안을 받을 수 있습니다. 제안은 자동으로 반영되지 않습니다.'}
          </span>
          {proposal && (
            <span className="font-label-sm text-label-sm text-outline">
              요청 {proposal.requested_by} · 기준 규칙 {proposal.base_version}{proposal.request_count > 1 ? ` · 요청 ${proposal.request_count}회` : ''}
            </span>
          )}
        </div>
        {onRecheck && <Button variant="soft" icon="refresh" onClick={onRecheck}>다시 확인</Button>}
        {canRequest && (
          <Button variant="primary" icon="auto_awesome" disabled={requesting} onClick={onRequest}>
            {proposal ? '제안 다시 요청' : '온톨로지 제안 요청'}
          </Button>
        )}
      </div>
      {proposal && (
        <>
          {proposal.status === 'declined' && (
            <p role="note" className="p-space-sm rounded-xl bg-status-err-soft text-on-surface font-body-sm text-body-sm">{DECLINED_GUIDE}</p>
          )}
          {(proposal.last_decision || !PROPOSAL_NO_BODY.includes(proposal.status)) && (
            <div className="flex items-center justify-between gap-space-sm flex-wrap">
              {proposal.last_decision ? <LastDecision d={proposal.last_decision} /> : <span />}
              {!PROPOSAL_NO_BODY.includes(proposal.status) && (
                <Link to={proposalPath(proposal.proposal_id)} className={btnClass('soft')}>
                  <Icon name="account_tree" size={16} /><span>상세보기</span>
                </Link>
              )}
            </div>
          )}
          {proposal.reason && <p className="font-body-sm text-body-sm text-on-surface">{proposal.reason}</p>}
          {!PROPOSAL_NO_BODY.includes(proposal.status) && <ProposalGraphBox key={proposal.proposal_id} proposalId={proposal.proposal_id} status={proposal.status} />}
        </>
      )}
    </section>
  );
}
