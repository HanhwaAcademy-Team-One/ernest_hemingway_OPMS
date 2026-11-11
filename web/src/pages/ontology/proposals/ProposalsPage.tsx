// 온톨로지 제안 목록(CR-010 5.1절, A-33). 상태 거르기·정렬·쪽 나눔·개수·마지막 판단은 서버 값이다. 화면은 표로 옮기기만 한다.
// 상태 칩과 쪽 번호는 주소(?status=&page=)에 둬 새로 고쳐도 같은 목록이다. 행을 누르면 관계 그래프·판단 화면으로 간다.
// 목표 클래스 라벨은 제안 본문의 LLM 문자열이다. 텍스트 노드로만 그린다.
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { listProposals } from '../../../api/client';
import type { OntologyProposalPage, OntologyProposalSummary, OntologyProposalView } from '../../../contract.gen';
import { Button, ErrorBanner, PageHeader, asError, type ShownError } from '../../../components/ui';
import { TABLE_PAGE_SIZE } from '../../../lib/paging';
import { Badge, dash, when } from '../common';
import { DECISION_LABEL, PREVIOUS_DECISION, STATUS_BADGE, STATUS_FILTERS, UNVERIFIED, proposalPath } from './proposalText';

type Status = OntologyProposalView['status'];
const FILTER_STATUSES = STATUS_FILTERS.map(([s]) => s).filter((s): s is Status => s !== null);

const pageOf = (raw: string | null): number => {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : 1;
};
/** 주소의 status가 칩에 있는 값이면 그 값, 아니면 null(서버 기본) */
const statusOf = (raw: string | null): Status | null => FILTER_STATUSES.find((s) => s === raw) ?? null;

function Counts({ s }: { s: OntologyProposalSummary }) {
  const c = s.counts;
  return (
    <span className="font-tabular-data text-label-md text-on-surface-variant whitespace-nowrap">
      클래스 {c.classes} · 속성 {c.properties} · 개념 {c.concepts} · 표기 {c.terms}
    </span>
  );
}

function Check({ s }: { s: OntologyProposalSummary }) {
  const { check_errors: errors, check_warnings: warnings } = s.counts;
  if (!errors && !warnings) return <span className="text-outline">-</span>;
  return (
    <span className="inline-flex items-center gap-space-xs flex-wrap">
      {errors > 0 && <Badge tone="err">오류 {errors}</Badge>}
      {warnings > 0 && <Badge tone="review">경고 {warnings}</Badge>}
    </span>
  );
}

function LastDecision({ s }: { s: OntologyProposalSummary }) {
  const d = s.last_decision;
  if (!d) return <span className="text-outline">-</span>;
  return (
    <span className="flex flex-col gap-0.5 min-w-0">
      <span className="inline-flex items-center gap-space-xs flex-wrap">
        <Badge tone={d.decision === 'accept' ? 'ok' : 'err'}>{DECISION_LABEL[d.decision]}</Badge>
        {!d.current && <Badge tone="neutral">{PREVIOUS_DECISION}</Badge>}
      </span>
      <span className="font-label-sm text-label-sm text-on-surface-variant">
        <bdi>{d.reviewer}</bdi> ({UNVERIFIED}) · {when(d.decided_at)}
      </span>
    </span>
  );
}

export default function ProposalsPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const page = pageOf(params.get('page'));
  const status = statusOf(params.get('status'));
  const [data, setData] = useState<OntologyProposalPage | null>(null);
  const [error, setError] = useState<ShownError | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    listProposals({ status: status ? [status] : [], page, size: TABLE_PAGE_SIZE }) // A-33
      .then((d) => { if (live) setData(d); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [status, page]);

  const items = data?.items ?? [];
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  const go = (next: { status?: Status | null; page?: number }) => {
    const s = next.status === undefined ? status : next.status;
    const n = next.page ?? 1;
    const q: Record<string, string> = {};
    if (s) q.status = s;
    if (n > 1) q.page = String(n);
    setParams(q);
  };

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <PageHeader tag="ONTOLOGY" title="온톨로지 제안" />
      <ErrorBanner error={error} />

      <div role="group" aria-label="상태" className="flex items-center gap-space-xs flex-wrap">
        {STATUS_FILTERS.map(([s, label]) => (
          <button key={label} type="button" aria-pressed={status === s} onClick={() => go({ status: s })}
            className={`h-8 px-space-md rounded-full font-body-sm text-body-sm transition-colors ${status === s ? 'bg-primary-container text-on-primary' : 'bg-panel-head text-on-surface hover:bg-surface-container'}`}>
            {label}
          </button>
        ))}
      </div>

      <div className="flex flex-col bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="bg-panel-head text-outline uppercase font-label-md text-label-md">
                <th scope="col" className="py-space-sm px-space-md font-semibold">검토 번호</th>
                <th scope="col" className="py-space-sm px-space-md font-semibold">목표 클래스</th>
                <th scope="col" className="py-space-sm px-space-md font-semibold">상태</th>
                <th scope="col" className="py-space-sm px-space-md font-semibold">새 요소</th>
                <th scope="col" className="py-space-sm px-space-md font-semibold">검사</th>
                <th scope="col" className="py-space-sm px-space-md font-semibold">마지막 판단</th>
                <th scope="col" className="py-space-sm px-space-md font-semibold">요청</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-container text-body-md font-body-md">
              {!data && !error && <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
              {data && items.length === 0 && (
                <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">이 조건의 제안이 없습니다</td></tr>
              )}
              {items.map((s) => {
                const [label, tone] = STATUS_BADGE[s.status];
                return (
                  <tr key={s.proposal_id} data-testid="proposal-row" onClick={() => navigate(proposalPath(s.proposal_id))}
                    className="hover:bg-slate-bg transition-colors cursor-pointer align-top">
                    <td className="py-space-sm px-space-md font-tabular-data text-label-md text-on-surface whitespace-nowrap">{dash(s.review_no)}</td>
                    <td className="py-space-sm px-space-md">
                      <Link to={proposalPath(s.proposal_id)} onClick={(e) => e.stopPropagation()} className="flex flex-col min-w-0 hover:underline">
                        <span className="font-body-md-bold text-body-md-bold text-primary">{s.target_label ?? dash(s.target_class)}</span>
                        <span className="font-tabular-data text-label-sm text-on-surface-variant">{dash(s.target_class)}</span>
                      </Link>
                    </td>
                    <td className="py-space-sm px-space-md"><Badge tone={tone}>{label}</Badge></td>
                    <td className="py-space-sm px-space-md"><Counts s={s} /></td>
                    <td className="py-space-sm px-space-md"><Check s={s} /></td>
                    <td className="py-space-sm px-space-md"><LastDecision s={s} /></td>
                    <td className="py-space-sm px-space-md">
                      <span className="flex flex-col">
                        <span className="font-tabular-data text-label-md text-on-surface-variant whitespace-nowrap">{when(s.requested_at)}</span>
                        <span className="font-label-sm text-label-sm text-outline">{s.requested_by} · 기준 {s.base_version}</span>
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {data && (
          <div className="p-space-md flex items-center justify-between gap-space-md">
            <span className="font-label-sm text-label-sm text-outline">총 {data.total}건 · {data.page} / {pages} 쪽</span>
            <div className="flex items-center gap-space-xs">
              <Button variant="soft" icon="chevron_left" disabled={data.page <= 1} onClick={() => go({ page: data.page - 1 })}>이전</Button>
              <Button variant="soft" icon="chevron_right" disabled={data.page >= pages} onClick={() => go({ page: data.page + 1 })}>다음</Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
