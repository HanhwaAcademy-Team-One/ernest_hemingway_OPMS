// 한 문서에서 나온 후보 표(CR-012 5절 '문서 상세'). 검토 화면이 후보가 있는 문서에서만 그린다.
// 후보 목록은 A-03의 candidates(서버 값)이고, 각 행에서 그 후보의 검토 화면으로 간다. 표시 이름은 문서 텍스트라 텍스트로만 그린다.
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getDocumentStatus } from '../../api/client';
import type { CandidateSummary } from '../../contract.gen';
import { ErrorBanner, Icon, StatusChip, asError, btnClass, type ShownError } from '../../components/ui';
import { reviewPath } from '../../lib/paths';

const BODY_ID = 'candidate-panel-body';

function CandidateTable({ candidates, currentReviewId }: { candidates: CandidateSummary[]; currentReviewId: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left border-collapse">
        <thead>
          <tr className="bg-panel-head text-outline font-label-md text-label-md">
            <th className="py-space-xs px-space-md">번호</th>
            <th className="py-space-xs px-space-md">표시 이름</th>
            <th className="py-space-xs px-space-md">상태</th>
            <th className="py-space-xs px-space-md">클래스</th>
            <th className="py-space-xs px-space-md">품번</th>
            <th className="py-space-xs px-space-md text-right">검토 화면</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-surface-container font-body-md text-body-md">
          {candidates.map((c) => (
            <tr key={c.review_id} aria-current={c.review_id === currentReviewId || undefined}
              className={c.review_id === currentReviewId ? 'bg-status-review-soft/20' : 'hover:bg-slate-bg transition-colors'}>
              <td className="py-space-xs px-space-md font-tabular-data">{c.candidate_no} <span className="text-outline">{c.review_no}</span></td>
              <td className="py-space-xs px-space-md break-all">{c.label ?? '-'}</td>
              <td className="py-space-xs px-space-md"><StatusChip status={c.status} /></td>
              <td className="py-space-xs px-space-md">{c.class_code ?? '-'}</td>
              <td className="py-space-xs px-space-md font-tabular-data">{c.part_no ?? '-'}</td>
              <td className="py-space-xs px-space-md text-right">
                <Link to={reviewPath(c.review_id)} className={btnClass('soft')} aria-label={`${c.review_no} 검토 화면`}><Icon name="rule" size={14} />열기</Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 문서 단위 뷰(A-03)를 읽어 후보 표를 보인다. docId가 바뀌면 다시 읽는다.
 *  그릴지는 부모가 서버 값 candidate(후보 2개 이상일 때만 채워진다)로 정한다 */
export default function CandidatePanel({ docId, currentReviewId }: { docId: string; currentReviewId: string }) {
  const [candidates, setCandidates] = useState<CandidateSummary[] | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [open, setOpen] = useState(false); // 후보가 많으면 목록이 검토 내용을 밀어내므로 접어 둔다

  useEffect(() => {
    let alive = true;
    setCandidates(null);
    setError(null);
    getDocumentStatus(docId).then( // A-03
      (v) => { if (alive) setCandidates(v.candidates); },
      (e: unknown) => { if (alive) setError(asError(e)); }
    );
    return () => { alive = false; };
  }, [docId]);

  return (
    <section aria-label="같은 문서의 후보" className="rounded-panel bg-surface-container-lowest border border-glass-edge shadow-glass overflow-hidden">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls={BODY_ID}
        className="flex w-full items-center gap-space-xs p-space-md text-left font-body-md-bold text-body-md-bold text-on-surface hover:bg-slate-bg transition-colors">
        <Icon name="call_split" size={18} className="text-primary" />
        <span className="flex-1">이 문서의 후보{candidates ? ` ${candidates.length}개` : ''}</span>
        <Icon name={open ? 'expand_less' : 'expand_more'} size={18} className="text-outline" />
      </button>
      <ErrorBanner error={error} />
      {open && (
        <div id={BODY_ID} className="max-h-72 overflow-y-auto">
          {!candidates && !error && <p className="px-space-md pb-space-md font-body-sm text-body-sm text-on-surface-variant">불러오는 중…</p>}
          {candidates && <CandidateTable candidates={candidates} currentReviewId={currentReviewId} />}
        </div>
      )}
    </section>
  );
}
