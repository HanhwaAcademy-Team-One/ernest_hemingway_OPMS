// 온톨로지 제안 하나의 관계 그래프와 웹 판단(CR-010 5.1절, A-34·A-35).
// 그래프(노드·간선·상태·배치 칸), 변경 목록(CR-007 형식), 검사 결과, 판단 가능 여부는 모두 A-34 응답 그대로다. 화면은 그리기만 한다.
// 판단(A-35)이 200이면 A-34를 다시 읽는다. 그 다시 읽기가 실패하면 '판단은 저장됐습니다'를 보이고 판단 단추를 막는다(지난 지문으로 보내지 않게).
// 제안 문자열(라벨·정의·검사 메시지)은 LLM과 문서에서 온 값이다. 텍스트 노드로만 그린다(X6).
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getProposalGraph } from '../../../api/client';
import type { GraphFinding, ProposalGraphView } from '../../../contract.gen';
import { Button, ErrorBanner, Icon, PageHeader, asError, btnClass, type ShownError } from '../../../components/ui';
import ChangeTable from '../ChangeTable';
import { Badge, Card, LevelBadge, dash } from '../common';
import DecisionPanel from './DecisionPanel';
import NodeDetail from './NodeDetail';
import ProposalGraph from './ProposalGraph';
import { STATUS_BADGE } from './proposalText';

type Tab = 'graph' | 'changes' | 'findings';
const TABS: [Tab, string][] = [['graph', '관계 그래프'], ['changes', '변경 목록'], ['findings', '검사 결과']];

/** 고정 안내(서버 값별) */
export const REVIEW_PAGE_TEXT = {
  stale: '제안 이후 규칙이 바뀌었습니다. 아래는 현재 규칙 기준입니다',
  overlay: '제안을 현재 규칙에 가상으로 적용하지 못해(컴파일 오류) 현재 규칙 위에 제안 내용을 겹쳐 그렸습니다. 유효 속성은 일부만 보입니다',
  truncated: '그래프가 상한을 넘었습니다. 새 요소·충돌·상위 경로는 모두 보이고 일부 문맥은 접혔습니다',
  savedButReloadFailed: '판단은 저장됐습니다. 그래프를 다시 불러오세요'
} as const;

const SOURCE_LABEL: Record<GraphFinding['source'], string> = { check_basis: '현재 규칙 기준', check_base: '생성 때' };

/** 검사 결과 탭: 노드에 붙은 것과 머리의 것을 출처(현재 기준·생성 때)별로 서버 순서대로 */
function Findings({ view }: { view: ProposalGraphView }) {
  const all = [...view.findings, ...view.nodes.flatMap((n) => n.findings)];
  if (!all.length) return <p className="font-body-md text-body-md text-on-surface-variant">검사 결과가 없습니다</p>;
  return (
    <div className="flex flex-col gap-space-md">
      {(Object.keys(SOURCE_LABEL) as GraphFinding['source'][]).map((source) => {
        const items = all.filter((f) => f.source === source);
        if (!items.length) return null;
        return (
          <section key={source} aria-label={SOURCE_LABEL[source]} className="flex flex-col gap-space-xs">
            <h3 className="font-label-md text-label-md text-on-surface-variant">{SOURCE_LABEL[source]} {items.length}건</h3>
            <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
              {items.map((f, i) => (
                <li key={`${f.code}-${f.target ?? '-'}-${i}`} data-testid="finding" className="flex items-start gap-space-xs flex-wrap">
                  <LevelBadge level={f.severity} />
                  <strong className="font-tabular-data">{f.code}</strong>
                  {f.target && <span className="font-tabular-data text-on-surface-variant">{f.target}</span>}
                  <span className="text-on-surface">{f.message}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function Band({ tone, icon, children }: { tone: 'review' | 'err'; icon: string; children: string }) {
  const cls = tone === 'err' ? 'bg-status-err-soft text-status-err' : 'bg-status-review-soft text-status-review';
  return (
    <div role="status" className={`p-space-sm rounded-lg flex items-center gap-space-sm font-body-md-bold text-body-md-bold ${cls}`}>
      <Icon name={icon} size={18} /><span>{children}</span>
    </div>
  );
}

export default function ProposalReviewPage() {
  const { proposalId = '' } = useParams();
  const [view, setView] = useState<ProposalGraphView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [savedButStale, setSavedButStale] = useState(false);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('graph');
  const seq = useRef(0); // 늦게 온 옛 응답이 새 응답을 덮지 않게

  // afterDecision: 판단(A-35)을 저장한 뒤의 다시 읽기. 실패하면 '판단은 저장됐습니다'를 보인다
  const load = useCallback(async (afterDecision = false) => {
    const n = ++seq.current;
    setLoading(true);
    try {
      const next = await getProposalGraph(proposalId); // A-34
      if (n !== seq.current) return;
      setView(next);
      setError(null);
      setSavedButStale(false);
      setSelectedId((prev) => (prev && next.nodes.some((x) => x.id === prev) ? prev : null));
    } catch (e) {
      if (n !== seq.current) return;
      setError(asError(e));
      if (afterDecision) setSavedButStale(true);
    } finally {
      if (n === seq.current) setLoading(false);
    }
  }, [proposalId]);

  useEffect(() => {
    setView(null);
    setSelectedId(null);
    setSavedButStale(false);
    setTab('graph');
    void load();
  }, [load]);

  const onSelect = useCallback((id: string) => setSelectedId(id), []);
  const reloadButton = <Button icon="refresh" disabled={loading} onClick={() => void load(savedButStale)}>다시 불러오기</Button>;

  if (!view) {
    return (
      <div className="flex flex-col w-full gap-space-lg pb-space-xl">
        <PageHeader tag="ONTOLOGY" eyebrow="온톨로지 제안" title="온톨로지 제안">
          <Link to="/ontology/proposals" className={btnClass('secondary')}><Icon name="list" size={16} /><span>목록</span></Link>
        </PageHeader>
        <ErrorBanner error={error} />
        {error ? <div>{reloadButton}</div> : <p className="font-body-md text-body-md text-on-surface-variant">불러오는 중…</p>}
      </div>
    );
  }

  const p = view.proposal;
  const targetLabel = p.classes.find((c) => c.code === p.target_class)?.label_ko;
  const [statusLabel, statusTone] = STATUS_BADGE[p.status];
  const node = view.nodes.find((x) => x.id === selectedId) ?? null;
  const findingCount = view.findings.length + view.nodes.reduce((s, x) => s + x.findings.length, 0);
  const tabCount: Record<Tab, number> = { graph: view.nodes.length, changes: view.total_changes, findings: findingCount };

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <PageHeader tag="ONTOLOGY" eyebrow="온톨로지 제안" title={targetLabel ? `${targetLabel} (${dash(p.target_class)})` : dash(p.target_class)}>
        <Badge tone={statusTone}>{statusLabel}</Badge>
        <Link to={`/review/${encodeURIComponent(p.review_id)}`} className={btnClass('secondary')}>
          <Icon name="assignment" size={16} /><span>검토 건 {view.review_no ?? p.review_id}</span>
        </Link>
        <Link to="/ontology/proposals" className={btnClass('secondary')}><Icon name="list" size={16} /><span>목록</span></Link>
      </PageHeader>

      {savedButStale ? (
        <div role="alert" className="p-space-md rounded-lg bg-status-review-soft flex flex-wrap items-center gap-space-sm">
          <Icon name="cloud_done" className="text-status-review" size={20} />
          <span className="flex-1 min-w-0 flex flex-col">
            <span className="font-body-md-bold text-body-md-bold text-status-review">{REVIEW_PAGE_TEXT.savedButReloadFailed}</span>
            {error && <span className="font-label-sm text-label-sm text-on-surface-variant">{error.message}{error.code ? ` (${error.status} ${error.code})` : ''}</span>}
          </span>
          {reloadButton}
        </div>
      ) : error && (
        <div className="flex flex-col gap-space-xs"><ErrorBanner error={error} /><div>{reloadButton}</div></div>
      )}

      <div className="flex items-center gap-space-sm flex-wrap font-body-sm text-body-sm text-on-surface-variant">
        <span className="font-label-sm text-label-sm text-outline uppercase">규칙</span>
        <span>기준 <span className="font-tabular-data text-on-surface">{view.basis.base_version}</span></span>
        <Icon name="arrow_forward" size={14} />
        <span>현재 <span className="font-tabular-data text-on-surface">{view.basis.basis_version}</span></span>
        {view.basis.required_bump && <><span className="font-label-sm text-label-sm text-outline uppercase ml-space-sm">필요 올림</span><Badge tone="neutral">{view.basis.required_bump}</Badge></>}
        <span className="font-label-sm text-label-sm text-outline uppercase ml-space-sm">요청</span>
        <span>{p.requested_by}</span>
      </div>
      {view.basis.stale && <Band tone="review" icon="update">{REVIEW_PAGE_TEXT.stale}</Band>}
      {!view.basis.virtual_compiled && <Band tone="err" icon="layers">{REVIEW_PAGE_TEXT.overlay}</Band>}
      {view.truncated && <Band tone="review" icon="unfold_less">{REVIEW_PAGE_TEXT.truncated}</Band>}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-start">
        <div className="lg:col-span-8 flex flex-col gap-space-sm min-w-0">
          <div role="tablist" aria-label="제안 보기" className="flex items-center gap-space-xs flex-wrap">
            {TABS.map(([t, label]) => (
              <button key={t} type="button" role="tab" id={`tab-${t}`} aria-selected={tab === t} aria-controls={`panel-${t}`} onClick={() => setTab(t)}
                className={`h-8 px-space-md rounded font-body-sm text-body-sm transition-colors ${tab === t ? 'bg-primary text-on-primary' : 'bg-surface-container text-on-surface hover:bg-surface-container-high'}`}>
                {label}<span className="ml-1 font-tabular-data">{tabCount[t]}</span>
              </button>
            ))}
          </div>
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="bg-surface-container-lowest rounded shadow-sm p-space-md min-w-0">
            {tab === 'graph' && <ProposalGraph view={view} selectedId={selectedId} onSelect={onSelect} />}
            {tab === 'changes' && (
              view.basis.virtual_compiled
                ? <ChangeTable changes={view.changes} total={view.total_changes} truncated={view.changes_truncated} />
                : <p className="font-body-md text-body-md text-on-surface-variant">가상 적용이 컴파일되지 않아 변경 목록이 없습니다</p>
            )}
            {tab === 'findings' && <Findings view={view} />}
          </div>
        </div>
        <div className="lg:col-span-4 flex flex-col gap-space-lg min-w-0">
          <Card title="노드 상세" icon="info"><NodeDetail view={view} node={node} /></Card>
          <Card title="판단" icon="gavel">
            <DecisionPanel view={view} locked={savedButStale} onDecided={() => void load(true)} onStale={() => void load()} />
          </Card>
        </div>
      </div>
    </div>
  );
}
