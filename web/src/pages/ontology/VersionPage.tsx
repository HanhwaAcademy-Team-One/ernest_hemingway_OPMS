// 온톨로지 버전 하나의 상세(CR-007 5.3절, A-30)와 스키마 열람(A-31). 스키마는 그 탭을 처음 열 때 한 번만 부른다.
// 스냅샷을 읽을 수 없으면(snapshot_problem) 코드별 고정 문구만 보이고 개수·스키마 탭은 그리지 않는다.
import { useEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { getOntologySchema, getOntologyVersion } from '../../api/client';
import type { OntologyCounts, OntologySchemaView, OntologyVersionView } from '../../contract.gen';
import { ErrorBanner, Icon, PageHeader, asError, btnClass, type ShownError } from '../../components/ui';
import { Badge, Card, ProposalList, SummaryTable, VERSION_TAB_LABELS, dash, diffPath, versionTabOf, type VersionTab } from './common';
import SchemaView from './SchemaView';

type Problem = NonNullable<OntologyVersionView['snapshot_problem']>;
const PROBLEM: Record<Problem, string> = {
  parse_failed: '이 서버의 컴파일러 형식으로 읽을 수 없는 스냅샷입니다',
  hash_mismatch: '스냅샷 내용이 기록된 해시와 다릅니다'
};

const COUNTS: [keyof OntologyCounts, string][] = [
  ['classes', '클래스'], ['leaf_classes', '리프 클래스'], ['properties', '속성'], ['concepts', '개념'],
  ['schemes', '개념 체계'], ['units', '단위'], ['rules', '규칙'], ['terms', '표기']
];

export default function VersionPage() {
  const { version = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const urlTab = versionTabOf(params.get('tab')); // ?tab=schema로 열면 스키마 탭에서 시작한다(챗봇의 '스키마 구조 보여줘'). 없거나 모르는 값이면 요약
  const [view, setView] = useState<OntologyVersionView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [tab, setTab] = useState<VersionTab>(urlTab);
  const [schema, setSchema] = useState<OntologySchemaView | null>(null);
  const [schemaError, setSchemaError] = useState<ShownError | null>(null);
  const schemaFor = useRef<string | null>(null); // A-31을 이미 부른 버전

  useEffect(() => {
    let live = true;
    setView(null);
    setError(null);
    setSchema(null);
    setSchemaError(null);
    schemaFor.current = null;
    getOntologyVersion(version) // A-30
      .then((v) => { if (live) setView(v); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [version]);

  // 주소의 tab이 바뀌거나 다른 버전으로 가면 그 탭으로 맞춘다(주소에 tab이 없으면 요약)
  useEffect(() => { setTab(urlTab); }, [urlTab, version]);

  // 스키마 탭을 처음 열 때만 A-31을 부른다(탭을 오가도 다시 부르지 않는다). 그사이 버전이 바뀌면 늦은 응답은 버린다
  useEffect(() => {
    if (tab !== 'schema' || schemaFor.current === version) return;
    const asked = version;
    schemaFor.current = asked;
    getOntologySchema(asked) // A-31
      .then((s) => { if (schemaFor.current === asked) setSchema(s); })
      .catch((e: unknown) => { if (schemaFor.current === asked) setSchemaError(asError(e)); });
  }, [tab, version]);

  // 탭을 바꾸면 주소도 맞춘다(새로고침·링크 공유에도 같은 탭). 요약은 기본이라 tab을 지운다. 이력은 쌓지 않는다
  const selectTab = (next: VersionTab) => {
    setTab(next);
    setParams(next === 'summary' ? {} : { tab: next }, { replace: true });
  };

  const summary = view?.summary;
  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <PageHeader tag="ONTOLOGY" eyebrow="스키마 버전" title={`버전 ${version}`} sub={summary ? undefined : '불러오는 중…'}>
        {summary?.current && <Badge tone="ok">현재</Badge>}
        {summary?.previous_version && (
          <Link to={diffPath(summary.previous_version, summary.version)} className={btnClass('primary')}>
            <Icon name="compare_arrows" size={16} /><span>이전 버전과 비교</span>
          </Link>
        )}
        <Link to="/ontology/versions" className={btnClass('secondary')}><Icon name="list" size={16} /><span>목록</span></Link>
      </PageHeader>
      <ErrorBanner error={error} />

      {view && summary && (<>
        <Card title="메타데이터" icon="info"><SummaryTable summary={summary} /></Card>

        {view.snapshot_problem ? (
          <div role="alert" className="p-space-md rounded-lg bg-status-review-soft flex items-start gap-space-sm">
            <Icon name="warning" className="text-status-review" size={20} />
            <div className="flex flex-col gap-space-xs font-body-sm text-body-sm text-on-surface">
              <span className="font-body-md-bold text-body-md-bold text-status-review">{PROBLEM[view.snapshot_problem]}</span>
              <span>스냅샷 컴파일러 {dash(summary.compiler_version)} · 이 서버의 컴파일러 {view.current_compiler_version}</span>
              <span>git 커밋 <span className="font-tabular-data">{dash(summary.git_commit)}</span></span>
            </div>
          </div>
        ) : (
          <div role="tablist" aria-label="버전 보기" className="flex gap-space-xs">
            {(Object.entries(VERSION_TAB_LABELS) as [VersionTab, string][]).map(([t, name]) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => selectTab(t)}
                className={`h-8 px-space-md rounded-full font-body-md text-body-md transition-colors ${tab === t ? 'bg-primary-container text-on-primary' : 'bg-panel-head text-on-surface hover:bg-surface-container'}`}>
                {name}
              </button>
            ))}
          </div>
        )}

        {!view.snapshot_problem && tab === 'summary' && view.counts && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-space-md">
            {COUNTS.map(([k, label]) => (
              <div key={k} data-testid={`count-${k}`} className="p-space-md rounded-panel bg-surface-container-lowest border border-glass-edge shadow-glass flex flex-col gap-space-xs">
                <span className="font-label-sm text-label-sm uppercase font-semibold text-on-surface-variant">{label}</span>
                <span className="font-headline-lg text-headline-lg font-bold font-tabular-data text-on-surface">{view.counts?.[k]}</span>
              </div>
            ))}
          </div>
        )}

        {(view.snapshot_problem || tab === 'summary') && (
          <Card title="이 버전에서 새 코드를 만든 제안" icon="lightbulb">
            <ProposalList proposals={view.proposals} version={summary.version} />
          </Card>
        )}

        {!view.snapshot_problem && tab === 'schema' && (
          <Card title="스키마" icon="account_tree">
            <ErrorBanner error={schemaError} />
            {!schema && !schemaError && <p className="font-body-md text-body-md text-on-surface-variant">불러오는 중…</p>}
            {schema && <SchemaView schema={schema} />}
          </Card>
        )}
      </>)}
    </div>
  );
}
