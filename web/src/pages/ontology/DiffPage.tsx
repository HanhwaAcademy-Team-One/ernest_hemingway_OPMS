// 두 온톨로지 버전 비교(CR-007 5.4절, A-32). 올림·내용 같음·충분한지 판정은 서버 값이고, 화면은 값별 문구 표로 옮긴다.
// 절 칩·종류 단추는 받은 변경 목록의 표시만 거른다.
import { useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { diffOntologyVersions } from '../../api/client';
import type { OntologyChangeView, OntologyDiffView } from '../../contract.gen';
import { Button, ErrorBanner, Icon, PageHeader, asError, btnClass, type ShownError } from '../../components/ui';
import { Badge, Card, Json, ProposalList, SECTION_LABEL, SummaryTable, dash, diffPath, versionPath, type Tone } from './common';

type Kind = OntologyChangeView['kind'];
type Section = OntologyChangeView['section'];
const KIND: Record<Kind, [label: string, tone: Tone]> = { added: ['추가', 'ok'], removed: ['삭제', 'err'], changed: ['변경', 'review'] };
const LEVEL_TONE: Record<OntologyChangeView['level'], Tone> = { major: 'err', minor: 'review', patch: 'neutral' };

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

function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={`h-7 px-space-sm rounded font-label-sm text-label-sm transition-colors ${on ? 'bg-primary text-on-primary' : 'bg-surface-container text-on-surface hover:bg-surface-container-high'}`}>
      {children}
    </button>
  );
}

export default function DiffPage() {
  const { base = '', target = '' } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState<OntologyDiffView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [section, setSection] = useState<Section | null>(null);
  const [kind, setKind] = useState<Kind | null>(null);

  useEffect(() => {
    let live = true;
    setView(null);
    setError(null);
    setSection(null);
    setKind(null);
    diffOntologyVersions(base, target) // A-32
      .then((d) => { if (live) setView(d); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [base, target]);

  const shown = view?.changes.filter((c) => (section === null || c.section === section) && (kind === null || c.kind === kind)) ?? [];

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
          <div className="flex flex-col gap-space-sm">
            {view.truncated && (
              <p role="status" className="p-space-sm rounded bg-status-review-soft text-status-review font-body-sm text-body-sm">
                변경 {view.total_changes}건 중 {view.changes.length}건만 보입니다
              </p>
            )}
            {view.sections.length > 0 && (
              <div className="flex items-center gap-space-xs flex-wrap" aria-label="절별 개수">
                {view.sections.map((s) => (
                  <Toggle key={s.section} on={section === s.section} onClick={() => setSection(section === s.section ? null : s.section)}>
                    {SECTION_LABEL[s.section]} +{s.added} −{s.removed} ~{s.changed}
                  </Toggle>
                ))}
              </div>
            )}
            <div className="flex items-center gap-space-xs flex-wrap" aria-label="종류">
              <Toggle on={kind === null} onClick={() => setKind(null)}>전체</Toggle>
              {(Object.keys(KIND) as Kind[]).map((k) => (
                <Toggle key={k} on={kind === k} onClick={() => setKind(kind === k ? null : k)}>{KIND[k][0]}</Toggle>
              ))}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="bg-slate-sunk text-outline uppercase font-label-sm text-label-sm">
                    <th className="py-space-xs px-space-sm font-semibold">종류</th>
                    <th className="py-space-xs px-space-sm font-semibold">수준</th>
                    <th className="py-space-xs px-space-sm font-semibold">절</th>
                    <th className="py-space-xs px-space-sm font-semibold">코드</th>
                    <th className="py-space-xs px-space-sm font-semibold">필드</th>
                    <th className="py-space-xs px-space-sm font-semibold">전</th>
                    <th className="py-space-xs px-space-sm font-semibold">후</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-container font-body-sm text-body-sm text-on-surface">
                  {shown.length === 0 && <tr><td colSpan={7} className="py-space-md px-space-sm text-center text-on-surface-variant">보일 변경이 없습니다</td></tr>}
                  {shown.map((c, i) => (
                    <tr key={`${c.target}#${c.kind}#${i}`} data-testid="change-row" title={c.target}>
                      <td className="py-space-xs px-space-sm align-top"><Badge tone={KIND[c.kind][1]}>{KIND[c.kind][0]}</Badge></td>
                      <td className="py-space-xs px-space-sm align-top"><Badge tone={LEVEL_TONE[c.level]}>{c.level}</Badge></td>
                      <td className="py-space-xs px-space-sm align-top whitespace-nowrap">{SECTION_LABEL[c.section]}</td>
                      <td className="py-space-xs px-space-sm align-top font-tabular-data">{dash(c.code)}</td>
                      <td className="py-space-xs px-space-sm align-top font-tabular-data">{dash(c.field)}</td>
                      <td className="py-space-xs px-space-sm align-top min-w-[10rem]"><Json value={c.before_json} /></td>
                      <td className="py-space-xs px-space-sm align-top min-w-[10rem]"><Json value={c.after_json} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </Card>

        <Card title="이 구간에서 새 코드를 만든 제안" icon="lightbulb">
          <ProposalList proposals={view.proposals} />
        </Card>
      </>)}
    </div>
  );
}
