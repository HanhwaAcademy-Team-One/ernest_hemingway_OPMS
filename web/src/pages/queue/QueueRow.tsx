// 검토 대기 목록의 행과 칩(CR-004 5.1절). 사유·후보·재확인은 서버가 계산한 값(review_reasons, recheck)을 그대로 그린다.
import { Link } from 'react-router-dom';
import type { DocumentView, DuplicatePreview, ReasonItem, RecheckHint } from '../../contract.gen';
import CandidateTag from '../../components/CandidateTag';
import { Icon, btnClass, formatDate } from '../../components/ui';
import type { ColumnDef } from '../../lib/columns';
import { reviewPath } from '../../lib/paths';
import { ProposalBadge } from '../review/ProposalPanel';

/** 사유 칩을 몇 개까지 보이고 나머지를 +n으로 줄이는가(화면 밀도 값) */
export const REASON_CHIPS_MAX = 3;
// 표 칸(KAN-114 칸 설정). 파일명·작업은 행을 알아보고 검토하기를 누르는 칸이라 숨길 수 없다
export type QueueColumn = 'review' | 'file' | 'reasons' | 'top' | 'supplier' | 'round' | 'uploaded' | 'actions';
export const QUEUE_COLUMN_DEFS: ColumnDef<QueueColumn>[] = [
  { key: 'review', label: '검토 건' },
  { key: 'file', label: '파일명', fixed: true },
  { key: 'reasons', label: '검토 사유' },
  { key: 'top', label: '1순위 후보' },
  { key: 'supplier', label: '협력사' },
  { key: 'round', label: '라운드' },
  { key: 'uploaded', label: '업로드 일시' },
  { key: 'actions', label: '작업', fixed: true }
];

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

/** shown: 보일 칸(칸 설정). 주지 않으면 모두 보인다 */
export function QueueRow({ doc, shown = () => true }: { doc: DocumentView; shown?: (key: QueueColumn) => boolean }) {
  const reasons = doc.review_reasons;
  return (
    <tr className="hover:bg-slate-bg transition-colors align-top">
      {shown('review') && (
        <td className="py-space-md px-space-md font-tabular-data font-semibold whitespace-nowrap">
          <div className="flex items-center gap-space-xs"><Icon name="assignment_turned_in" size={16} className="text-status-review" />{doc.review_no}</div>
          <span className="font-label-sm text-label-sm text-outline font-normal">{doc.doc_no}</span>
        </td>
      )}
      <td className="py-space-md px-space-md font-body-md-bold">
        <div className="flex items-center gap-space-xs flex-wrap">
          <span className="break-all">{doc.filename}</span>
          <CandidateTag candidate={doc.candidate} />
          <ProposalBadge state={doc.proposal_state} />
          <RecheckBadge hint={doc.recheck} />
          {reasons?.returned && (
            <span className={`${CHIP} bg-status-review-soft text-status-review`}><Icon name="undo" size={14} />직전 요청 반영 안 됨</span>
          )}
        </div>
      </td>
      {shown('reasons') && (
        <td className="py-space-md px-space-md">
          {reasons ? <ReasonChips reasons={reasons.reasons} /> : <span className="text-outline">-</span>}
        </td>
      )}
      {shown('top') && (
        <td className="py-space-md px-space-md">
          {reasons ? <TopDuplicate top={reasons.top_duplicate} count={reasons.duplicate_count} /> : <span className="text-outline">-</span>}
        </td>
      )}
      {shown('supplier') && <td className="py-space-md px-space-md text-on-surface-variant">{doc.supplier ?? '사내 문서'}</td>}
      {shown('round') && <td className="py-space-md px-space-md text-center font-tabular-data">{doc.review_round}</td>}
      {shown('uploaded') && <td className="py-space-md px-space-md font-tabular-data text-label-md text-on-surface-variant whitespace-nowrap">{formatDate(doc.uploaded_at)}</td>}
      <td className="py-space-md px-space-md text-right whitespace-nowrap">
        <Link to={reviewPath(doc.review_id)} className={btnClass('primary')}><Icon name="rule" size={16} />검토하기</Link>
      </td>
    </tr>
  );
}
