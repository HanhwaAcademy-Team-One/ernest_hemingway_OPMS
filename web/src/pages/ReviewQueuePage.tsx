import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { listDocuments } from '../api/client';
import type { DocumentView } from '../contract.gen';
import { ErrorBanner, Icon, PageHeader, asError, btnClass, formatDate, type ShownError } from '../components/ui';
import { ProposalBadge } from './review/ProposalPanel';

export default function ReviewQueuePage() {
  const [docs, setDocs] = useState<DocumentView[] | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  useEffect(() => {
    listDocuments({ status: 'in_review', size: 200 }).then((r) => setDocs(r.items), (e: unknown) => setError(asError(e))); // A-11
  }, []);

  return (
    <div className="flex flex-col w-full gap-space-lg">
      <PageHeader tag="S-03" eyebrow="Human-in-the-Loop" title="검토 대기" sub="분류·추출·검증·중복 판정이 끝나 담당자 판단을 기다리는 문서입니다. 검토할 문서를 고르세요." />
      <ErrorBanner error={error} />
      <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-sunk text-outline font-label-md text-label-md">
                <th className="py-space-sm px-space-md">검토 건</th>
                <th className="py-space-sm px-space-md">파일명</th>
                <th className="py-space-sm px-space-md">협력사</th>
                <th className="py-space-sm px-space-md text-center">라운드</th>
                <th className="py-space-sm px-space-md">업로드 일시</th>
                <th className="py-space-sm px-space-md text-right">작업</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-container font-body-md text-body-md">
              {!docs && <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
              {docs?.length === 0 && (
                <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">
                  검토 대기 중인 문서가 없습니다. <Link to="/documents" className="text-primary underline">처리 현황 보기</Link>
                </td></tr>
              )}
              {docs?.map((d) => (
                <tr key={d.review_id} className="hover:bg-slate-bg transition-colors bg-status-review-soft/20">
                  <td className="py-space-md px-space-md font-tabular-data font-semibold">
                    <div className="flex items-center gap-space-xs"><Icon name="assignment_turned_in" size={16} className="text-status-review" />{d.review_no}</div>
                    <span className="font-label-sm text-label-sm text-outline font-normal">{d.doc_no}</span>
                  </td>
                  <td className="py-space-md px-space-md font-body-md-bold">
                    <div className="flex items-center gap-space-xs flex-wrap">{d.filename}<ProposalBadge state={d.proposal_state} /></div>
                  </td>
                  <td className="py-space-md px-space-md text-on-surface-variant">{d.supplier ?? '사내 문서'}</td>
                  <td className="py-space-md px-space-md text-center font-tabular-data">{d.review_round}</td>
                  <td className="py-space-md px-space-md font-tabular-data text-label-md text-on-surface-variant">{formatDate(d.uploaded_at)}</td>
                  <td className="py-space-md px-space-md text-right">
                    <Link to={`/review/${d.review_id}`} className={btnClass('primary')}><Icon name="rule" size={16} />검토하기</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
