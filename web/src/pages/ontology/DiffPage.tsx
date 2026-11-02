// 두 온톨로지 버전 비교(CR-007 5.4절, A-32). 올림·내용 같음·충분한지 판정은 서버 값이고, 화면은 값별 문구 표로 옮긴다.
// 변경 표(절 칩·종류 단추는 받은 변경 목록의 표시만 거른다)는 ChangeTable로 떼어 제안 화면(CR-010)과 함께 쓴다.
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { diffOntologyVersions } from '../../api/client';
import type { OntologyDiffView } from '../../contract.gen';
import { Button, ErrorBanner, Icon, PageHeader, asError, btnClass, type ShownError } from '../../components/ui';
import ChangeTable from './ChangeTable';
import { Badge, Card, ProposalList, SummaryTable, dash, diffPath, versionPath, type Tone } from './common';

/** 판정 문구(서버 값별). 여러 개가 함께 나올 수 있다 */
function verdicts(d: OntologyDiffView): [Tone, string][] {
  const out: [Tone, string][] = [];
  if (d.content_equal) out.push(['ok', '두 버전의 내용이 같습니다']);
  if (!d.content_equal && d.total_changes === 0) out.push(['review', '비교 항목에 나타나지 않는 차이가 있습니다(컴파일러 형식 차이일 수 있습니다)']);
  if (!d.bump_sufficient) out.push(['err', '실제 올림이 필요한 수준보다 낮습니다']);
  if (d.actual_bump === 'lower') out.push(['proc', '위 버전에서 아래 버전으로 보는 비교입니다']);
  if (d.compiler_mismatch) {
    out.push(['review', `두 스냅샷의 컴파일러 형식이 다릅니다(기준 ${dash(d.base.compiler_version)}, 대상 ${dash(d.target.compiler_version)})`]);
  }
  return out;
}
const VERDICT_CLS: Record<Tone, string> = {
  ok: 'bg-status-ok-soft text-status-ok', review: 'bg-status-review-soft text-status-review', err: 'bg-status-err-soft text-status-err',
  proc: 'bg-status-proc-soft text-status-proc', neutral: 'bg-surface-container text-on-surface-variant'
};
const VERDICT_ICON: Record<Tone, string> = { ok: 'check_circle', review: 'warning', err: 'error', proc: 'swap_vert', neutral: 'info' };

export default function DiffPage() {
  const { base = '', target = '' } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState<OntologyDiffView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);

  useEffect(() => {
    let live = true;
    setView(null);
    setError(null);
    diffOntologyVersions(base, target) // A-32
      .then((d) => { if (live) setView(d); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [base, target]);

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <PageHeader tag="ONTOLOGY" eyebrow="버전 비교" title={`${base} → ${target}`}>
        <Button icon="swap_horiz" onClick={() => navigate(diffPath(target, base))}>맞바꾸기</Button>
        <Link to="/ontology/versions" className={btnClass('secondary')}><Icon name="list" size={16} /><span>목록</span></Link>
      </PageHeader>
      <ErrorBanner error={error} />
      {!view && !error && <p className="font-body-md text-body-md text-on-surface-variant">불러오는 중…</p>}

      {view && (<>
        <div className="flex flex-col gap-space-xs">
          {verdicts(view).map(([tone, text]) => (
            <div key={text} data-testid="verdict" className={`p-space-sm rounded-lg flex items-center gap-space-sm font-body-md-bold text-body-md-bold ${VERDICT_CLS[tone]}`}>
              <Icon name={VERDICT_ICON[tone]} size={18} /><span>{text}</span>
            </div>
          ))}
        </div>

        <div className="flex items-center gap-space-sm flex-wrap">
          <span className="font-label-sm text-label-sm text-outline uppercase">필요 올림</span>
          <Badge tone="neutral">{view.required_bump}</Badge>
          <span className="font-label-sm text-label-sm text-outline uppercase">실제 올림</span>
          <Badge tone={view.bump_sufficient ? 'ok' : 'err'}>{view.actual_bump}</Badge>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-space-md">
          <Card title={`기준 ${view.base.version}`} icon="history" right={<Link to={versionPath(view.base.version)} className="font-body-sm text-body-sm text-primary hover:underline">상세</Link>}>
            <SummaryTable summary={view.base} />
          </Card>
          <Card title={`대상 ${view.target.version}`} icon="history" right={<Link to={versionPath(view.target.version)} className="font-body-sm text-body-sm text-primary hover:underline">상세</Link>}>
            <SummaryTable summary={view.target} />
          </Card>
        </div>

        <Card title="변경" icon="difference" right={<span className="font-label-sm text-label-sm text-outline">총 {view.total_changes}건</span>}>
          <ChangeTable key={`${base}->${target}`} changes={view.changes} total={view.total_changes} truncated={view.truncated} sections={view.sections} />
        </Card>

        <Card title="이 구간에서 새 코드를 만든 제안" icon="lightbulb">
          <ProposalList proposals={view.proposals} />
        </Card>
      </>)}
    </div>
  );
}
