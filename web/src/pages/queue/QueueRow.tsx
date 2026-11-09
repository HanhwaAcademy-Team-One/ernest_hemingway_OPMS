// 검토 대기 목록의 행과 칩(CR-004 5.1절). 사유·후보·재확인은 서버가 계산한 값(review_reasons, recheck)을 그대로 그린다.
// 에이전트 판정(CR-013)도 서버 값(review_reasons.agent_assessment)을 그리기만 한다. 화면은 판정하지 않는다.
import { Link } from 'react-router-dom';
import type { AgentAssessment, DocumentView, DuplicatePreview, ReasonItem, RecheckHint } from '../../contract.gen';
import CandidateTag from '../../components/CandidateTag';
import { Icon, btnClass, formatDate } from '../../components/ui';
import { reviewPath } from '../../lib/paths';
import { ProposalBadge } from '../review/ProposalPanel';

/** 사유 칩을 몇 개까지 보이고 나머지를 +n으로 줄이는가(화면 밀도 값) */
export const REASON_CHIPS_MAX = 3;
export const QUEUE_COLUMNS = 8;

const CHIP = 'inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-label-sm text-label-sm font-semibold whitespace-nowrap';
const LEVEL_TONE: Record<ReasonItem['level'], string> = {
  error: 'bg-status-err-soft text-status-err',
  warning: 'bg-status-review-soft text-status-review'
};
const VERDICT: Record<DuplicatePreview['verdict'], [label: string, tone: string]> = {
  confirmed: ['확정 중복', 'bg-status-err-soft text-status-err'],
  suspected: ['중복 의심', 'bg-status-review-soft text-status-review']
};

/** 재확인 배지의 title: 품번을 쉼표로, 서버가 자른 나머지는 '외 n' */
export function recheckTitle(hint: RecheckHint): string {
  const rest = hint.total - hint.part_nos.length;
  return rest > 0 ? `${hint.part_nos.join(', ')} 외 ${rest}` : hint.part_nos.join(', ');
}

export function RecheckBadge({ hint }: { hint: RecheckHint | null }) {
  if (!hint) return null;
  return (
    <span className={`${CHIP} bg-status-err-soft text-status-err`} title={recheckTitle(hint)}>
      <Icon name="sync_problem" size={14} />재확인 필요 · 새 품번 {hint.total}
    </span>
  );
}

/** 에이전트 승인 배지. title은 서버가 만든 근거 문장(텍스트로만 그린다) */
export function AgentBadge({ assessment }: { assessment: AgentAssessment | null | undefined }) {
  if (assessment?.verdict !== 'agent_approved') return null;
  const target = assessment.link_to ? `${assessment.link_to} 연결` : '신규';
  return (
    <span className={`${CHIP} bg-status-ok-soft text-status-ok`} title={assessment.basis.join('\n')}>
      <Icon name="smart_toy" size={14} />에이전트 승인 · {target}
    </span>
  );
}

/** 사람 검토로 넘긴 사유 중 이슈가 아닌 것(이슈는 위 사유 칩에 이미 있다). 이름은 서버 값 그대로 */
function AgentReasons({ assessment }: { assessment: AgentAssessment | null | undefined }) {
  const own = assessment?.verdict === 'needs_human' ? assessment.reasons.filter((r) => r.kind === 'agent') : [];
  if (!own.length) return null;
  return (
    <div className="flex items-center gap-space-xs flex-wrap mt-space-xs" aria-label="에이전트 사람 검토 사유">
      <Icon name="smart_toy" size={14} className="text-outline" />
      {own.map((r) => (
        <span key={r.code} className={`${CHIP} bg-surface-container text-on-surface-variant`} title={r.code}>{r.label}</span>
      ))}
    </div>
  );
}

function ReasonChips({ reasons }: { reasons: ReasonItem[] }) {
  if (!reasons.length) return <span className="text-outline">-</span>;
  const shown = reasons.slice(0, REASON_CHIPS_MAX);
  const rest = reasons.length - shown.length;
  return (
    <div className="flex items-center gap-space-xs flex-wrap" aria-label="검토 사유">
      {shown.map((r) => (
        <span key={r.code} className={`${CHIP} ${LEVEL_TONE[r.level]}`} title={r.code}>{r.label} ×{r.count}</span>
      ))}
      {rest > 0 && (
        <span className={`${CHIP} bg-surface-container text-on-surface-variant`} title={reasons.slice(REASON_CHIPS_MAX).map((r) => r.label).join(', ')}>
          +{rest}
        </span>
      )}
    </div>
  );
}

function TopDuplicate({ top, count }: { top: DuplicatePreview | null; count: number }) {
  if (!top) return <span className="text-on-surface-variant">후보 없음</span>;
  const [label, tone] = VERDICT[top.verdict];
  return (
    <div className="flex flex-col gap-0.5 min-w-0" aria-label="1순위 후보">
      <div className="flex items-center gap-space-xs flex-wrap">
        <span className="font-tabular-data font-semibold">{top.part_no}</span>
        <span className={`${CHIP} ${tone}`}>{label} {Math.round(top.score * 100)}%</span>
      </div>
      <span className="font-body-sm text-body-sm text-on-surface-variant break-words">{top.label}</span>
      {count > 1 && <span className="font-label-sm text-label-sm text-outline">후보 {count}건</span>}
    </div>
  );
}

export function QueueRow({ doc }: { doc: DocumentView }) {
  const reasons = doc.review_reasons;
  return (
    <tr className="hover:bg-slate-bg transition-colors align-top">
      <td className="py-space-md px-space-md font-tabular-data font-semibold whitespace-nowrap">
        <div className="flex items-center gap-space-xs"><Icon name="assignment_turned_in" size={16} className="text-status-review" />{doc.review_no}</div>
        <span className="font-label-sm text-label-sm text-outline font-normal">{doc.doc_no}</span>
      </td>
      <td className="py-space-md px-space-md font-body-md-bold">
        <div className="flex items-center gap-space-xs flex-wrap">
          <span className="break-all">{doc.filename}</span>
          <CandidateTag candidate={doc.candidate} />
          <AgentBadge assessment={reasons?.agent_assessment} />
          <ProposalBadge state={doc.proposal_state} />
          <RecheckBadge hint={doc.recheck} />
          {reasons?.returned && (
            <span className={`${CHIP} bg-status-review-soft text-status-review`}><Icon name="undo" size={14} />직전 요청 반영 안 됨</span>
          )}
        </div>
      </td>
      <td className="py-space-md px-space-md">
        {reasons ? <ReasonChips reasons={reasons.reasons} /> : <span className="text-outline">-</span>}
        <AgentReasons assessment={reasons?.agent_assessment} />
      </td>
      <td className="py-space-md px-space-md">
        {reasons ? <TopDuplicate top={reasons.top_duplicate} count={reasons.duplicate_count} /> : <span className="text-outline">-</span>}
      </td>
      <td className="py-space-md px-space-md text-on-surface-variant">{doc.supplier ?? '사내 문서'}</td>
      <td className="py-space-md px-space-md text-center font-tabular-data">{doc.review_round}</td>
      <td className="py-space-md px-space-md font-tabular-data text-label-md text-on-surface-variant whitespace-nowrap">{formatDate(doc.uploaded_at)}</td>
      <td className="py-space-md px-space-md text-right whitespace-nowrap">
        <Link to={reviewPath(doc.review_id)} className={btnClass('primary')}><Icon name="rule" size={16} />검토하기</Link>
      </td>
    </tr>
  );
}
