// 대시보드(KAN-128 1차). 첫 화면이다. 상태 비율(문서·온톨로지 제안 도넛, A-39)과 온톨로지 그래프(A-29 현재 버전 → A-31 스키마, A-15 부품 수).
// 숫자·순서는 서버 값을 그대로 그린다. 상단 바와 화면 제목 줄은 고정이고, 그래프 칸들은 테두리 없는 영역 안에서만 스크롤한다
// (처리 현황과 같은 page-fill: 아래 끝이 사이드바 아래 끝과 같다. 좁은 화면에서는 화면 전체가 스크롤된다).
// 반려 사유·검토 에이전트 칸은 API 합의 뒤 2차에 더한다(결정 5A).
import { useCallback, useEffect, useState } from 'react';
import { getOntologySchema, getStatusCounts, listClasses, listOntologyVersions } from '../api/client';
import { ErrorBanner, Icon, PageHeader, asError, btnClass, formatDate, type ShownError } from '../components/ui';
import type { DocumentView, OntologyProposalView, OntologySchemaView, StatusCountsView } from '../contract.gen';
import OntologyGraph from './dashboard/OntologyGraph';
import { partCounts } from './dashboard/graphModel';
import StatusDonut, { type DonutSlice } from './dashboard/StatusDonut';
import { STATUS_BADGE, STATUS_FILTERS } from './ontology/proposals/proposalText';
import { DOC_STATUS_FILTERS } from './status/DocsView';

type DocStatus = DocumentView['status'];
type ProposalStatus = OntologyProposalView['status'];

// 조각 색(토큰). 같은 계열 상태는 진하기로 나눈다. 이름은 처리 현황 필터와 제안 상태 배지의 문구를 그대로 쓴다
const DOC_STROKE: Record<DocStatus, string> = {
  uploaded: 'stroke-outline', processing: 'stroke-status-proc', in_review: 'stroke-status-review', needs_review: 'stroke-status-review/50',
  registered: 'stroke-status-ok', rejected: 'stroke-on-surface-variant', failed: 'stroke-status-err'
};
const DOC_OTHER_LABEL: Partial<Record<DocStatus, string>> = { needs_review: '보류(평가)' }; // 처리 현황 필터에 없는 상태
const PROPOSAL_STROKE: Record<ProposalStatus, string> = {
  queued: 'stroke-status-proc/50', running: 'stroke-status-proc', failed: 'stroke-status-err/60', draft: 'stroke-status-review',
  invalid: 'stroke-status-err', accepted: 'stroke-status-ok', declined: 'stroke-on-surface-variant/60', approved: 'stroke-status-ok/60',
  applied: 'stroke-primary-container', rejected: 'stroke-on-surface-variant', superseded: 'stroke-outline-variant'
};
const PROPOSAL_LINKABLE = new Set(STATUS_FILTERS.map(([s]) => s).filter((s): s is ProposalStatus => s !== null));

const PANEL = 'shrink-0 flex flex-col min-w-0 bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass';
const PANEL_HEAD = 'flex flex-wrap items-center justify-between gap-space-sm px-space-md py-space-sm border-b border-on-surface/[0.07]';
const PANEL_TITLE = 'm-0 flex items-center gap-space-xs font-headline-sm text-headline-sm text-on-surface';

function docSlices(view: StatusCountsView): DonutSlice[] {
  return view.documents.items.map(({ status, count }) => {
    const filter = DOC_STATUS_FILTERS.find((f) => f.status === status);
    return { key: status, count, stroke: DOC_STROKE[status], label: filter?.label ?? DOC_OTHER_LABEL[status] ?? status,
      to: filter ? `/documents?status=${status}` : null };
  });
}
function proposalSlices(view: StatusCountsView): DonutSlice[] {
  return view.proposals.items.map(({ status, count }) => ({
    key: status, count, stroke: PROPOSAL_STROKE[status], label: STATUS_BADGE[status][0],
    to: PROPOSAL_LINKABLE.has(status) ? `/ontology/proposals?status=${status}` : null
  }));
}

interface Graph { schema: OntologySchemaView; parts: Map<string, number> }

export default function DashboardPage() {
  const [counts, setCounts] = useState<StatusCountsView | null>(null);
  const [countsError, setCountsError] = useState<ShownError | null>(null);
  const [graph, setGraph] = useState<Graph | null | 'none'>(null); // 'none' = 현재 버전이 없다(sync 전)
  const [graphError, setGraphError] = useState<ShownError | null>(null);
  const [key, setKey] = useState(0);
  const refresh = useCallback(() => setKey((k) => k + 1), []);

  useEffect(() => {
    let live = true;
    setCountsError(null);
    getStatusCounts() // A-39
      .then((v) => { if (live) setCounts(v); })
      .catch((e: unknown) => { if (live) setCountsError(asError(e)); });
    return () => { live = false; };
  }, [key]);

  useEffect(() => {
    let live = true;
    setGraphError(null);
    (async () => {
      const versions = await listOntologyVersions(); // A-29(semver 내림차순, 현재 버전 표시는 서버 값)
      const current = versions.items.find((v) => v.current);
      if (!current) return 'none' as const;
      const [schema, tree] = await Promise.all([getOntologySchema(current.version), listClasses()]); // A-31, A-15
      return { schema, parts: partCounts(tree) };
    })()
      .then((g) => { if (live) setGraph(g); })
      .catch((e: unknown) => { if (live) setGraphError(asError(e)); });
    return () => { live = false; };
  }, [key]);

  return (
    <div className="page-fill flex flex-col w-full gap-space-md pb-space-xl md:pb-0">
      <PageHeader title="대시보드">
        {counts && <span className="font-label-sm text-label-sm text-outline">마지막 갱신 {formatDate(counts.counted_at)}</span>}
        <button type="button" onClick={refresh} className={btnClass('soft')}>
          <Icon name="sync" size={16} className="text-primary" /><span>새로고침</span>
        </button>
      </PageHeader>
      <div role="region" aria-label="대시보드 그래프 영역" tabIndex={0}
        className="dash-board flex flex-col gap-space-md min-w-0 pb-24 focus:outline-none md:flex-1 md:min-h-0 md:overflow-y-auto md:overscroll-contain md:rounded-panel">
        <section aria-labelledby="dash-status" className={PANEL}>
          <header className={PANEL_HEAD}>
            <h2 id="dash-status" className={PANEL_TITLE}><Icon name="donut_large" className="text-primary-container" />상태 비율</h2>
            <span className="font-label-sm text-label-sm text-outline">마우스를 올리면 건수, 누르면 그 상태 목록</span>
          </header>
          <div className="p-space-md flex flex-col gap-space-md">
            <ErrorBanner error={countsError} />
            {counts && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-md">
                <StatusDonut title="문서 상태" source="A-11 상태별 total · 검토 건 기준" slices={docSlices(counts)} total={counts.documents.total}
                  centerLabel="전체 검토 건" linkName="처리 현황" />
                <StatusDonut title="온톨로지 제안 상태" source="A-33 상태별 total" slices={proposalSlices(counts)} total={counts.proposals.total}
                  centerLabel="전체 제안" linkName="온톨로지 제안 목록" />
              </div>
            )}
          </div>
        </section>
        <section aria-labelledby="dash-onto" className={PANEL}>
          <header className={PANEL_HEAD}>
            <h2 id="dash-onto" className={PANEL_TITLE}><Icon name="account_tree" className="text-primary-container" />온톨로지 그래프</h2>
            {graph && graph !== 'none' && (
              <span className="font-label-sm text-label-sm text-outline">
                현재 버전 {graph.schema.version} · 클래스 {graph.schema.classes.length}개 · 속성 {graph.schema.properties.length}개 · 원을 끌어 옮기고, 휠로 확대·축소, 누르면 오른쪽에 정보가 나옵니다
              </span>
            )}
          </header>
          <div className="p-space-md flex flex-col gap-space-md">
            <ErrorBanner error={graphError} />
            {graph === 'none' && <p className="m-0 font-body-md text-body-md text-on-surface-variant">아직 반영된 온톨로지 버전이 없습니다(ontology sync 전).</p>}
            {graph && graph !== 'none' && <OntologyGraph schema={graph.schema} parts={graph.parts} />}
          </div>
        </section>
      </div>
    </div>
  );
}
