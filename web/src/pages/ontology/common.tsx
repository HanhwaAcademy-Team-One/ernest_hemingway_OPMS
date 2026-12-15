// 온톨로지 버전 화면 셋(CR-007 5절)이 함께 쓰는 작은 조각. 판정은 하지 않고 서버 값을 값별 표로 문구·색에 옮기기만 한다.
// 문자열(라벨·코드·JSON)은 텍스트 노드로만 그린다(dangerouslySetInnerHTML 금지).
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { OntologyDiffSectionCount, OntologyVersionSummary, VersionProposalRef } from '../../contract.gen';
import { Icon, formatDate } from '../../components/ui';

export type Tone = 'ok' | 'review' | 'err' | 'proc' | 'neutral';
const TONE: Record<Tone, string> = {
  ok: 'bg-status-ok-soft text-status-ok',
  review: 'bg-status-review-soft text-status-review',
  err: 'bg-status-err-soft text-status-err',
  proc: 'bg-status-proc-soft text-status-proc',
  neutral: 'bg-surface-container text-on-surface-variant'
};

export function Badge({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center px-space-xs py-0.5 rounded-lg font-label-sm text-label-sm font-semibold whitespace-nowrap ${TONE[tone]}`}>
      {children}
    </span>
  );
}

/** 코드·표기 칩 목록. 비면 '-' */
export function Chips({ items }: { items: string[] }) {
  if (!items.length) return <span className="text-outline">-</span>;
  return (
    <span className="inline-flex flex-wrap gap-space-xs">
      {items.map((t) => <span key={t} className="px-space-xs py-0.5 rounded-lg bg-slate-sunk font-label-sm text-label-sm text-on-surface">{t}</span>)}
    </span>
  );
}

/** 경로 조각은 encodeURIComponent로 감싼다(버전 문자열은 서버 값이다) */
export const versionPath = (version: string) => `/ontology/versions/${encodeURIComponent(version)}`;
export const diffPath = (base: string, target: string) =>
  `/ontology/versions/${encodeURIComponent(base)}/diff/${encodeURIComponent(target)}`;

/** 버전 상세 화면의 탭(VersionPage). 주소의 ?tab= 값이 처음 여는 탭이다. 챗봇 이동의 허용 표(lib/paths.ts)와 서버 허용 표(links.py VERSION_TABS)가 이 값을 쓴다 */
export const VERSION_TAB_LABELS = { summary: '요약', schema: '스키마' } as const;
export type VersionTab = keyof typeof VERSION_TAB_LABELS;
/** 주소의 tab 값 → 탭. 없거나 모르는 값이면 요약(지금까지의 동작) */
export const versionTabOf = (value: string | null): VersionTab =>
  value !== null && Object.prototype.hasOwnProperty.call(VERSION_TAB_LABELS, value) ? (value as VersionTab) : 'summary';

export const dash = (v: string | number | null | undefined): string => (v === null || v === undefined || v === '' ? '-' : String(v));
export const shortCommit = (c: string | null) => (c ? c.slice(0, 7) : '-');
export const when = (iso: string | null) => (iso ? formatDate(iso) : '-');

export const SECTION_LABEL: Record<OntologyDiffSectionCount['section'], string> = {
  class: '클래스', property: '속성', concept: '개념', unit: '단위', rule: '규칙', relation: '관계', entity: '개체',
  severity_defaults: '등급 기본값', version: '버전', term: '표기'
};

/** 이슈 등급 배지(error·warning) */
export function LevelBadge({ level }: { level: 'error' | 'warning' }) {
  return <Badge tone={level === 'error' ? 'err' : 'review'}>{level}</Badge>;
}

/** 버전 메타데이터 표(상세 머리, 비교의 두 버전) */
export function SummaryTable({ summary }: { summary: OntologyVersionSummary }) {
  const rows: [string, ReactNode][] = [
    ['해시', <span className="font-tabular-data break-all">{summary.hash}</span>],
    ['반영 시각', when(summary.applied_at)],
    ['반영자', dash(summary.applied_by)],
    ['git 커밋', <span className="inline-flex items-center gap-space-xs">
      <span className="font-tabular-data" title={summary.git_commit ?? undefined}>{dash(summary.git_commit)}</span>
      {summary.git_dirty && <Badge tone="review">dirty</Badge>}
    </span>],
    ['컴파일러', dash(summary.compiler_version)],
    ['이전 버전', dash(summary.previous_version)]
  ];
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-space-lg gap-y-space-xs font-body-sm text-body-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-label-sm text-label-sm text-outline uppercase">{k}</dt>
          <dd className="text-on-surface min-w-0">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** 도입 판정(서버 introduced)과 기록 버전을 문구로 옮긴다. version을 주면(상세) 기록 버전이 이 버전과 다를 때 '늦게 표시됨'을 보인다 */
function introducedNote(p: VersionProposalRef, version: string | undefined): ReactNode {
  if (p.introduced === false) return <Badge tone="review">기록 버전과 실제 도입 버전이 다름</Badge>;
  if (p.introduced === null) return <Badge tone="neutral">도입 버전 확인 불가</Badge>;
  if (version !== undefined && p.applied_version !== version) return <Badge tone="review">늦게 표시됨(기록 {p.applied_version})</Badge>;
  return null;
}

/** 연결된 CR-003 제안 목록(서버가 고른 행과 순서 그대로) */
export function ProposalList({ proposals, version }: { proposals: VersionProposalRef[]; version?: string }) {
  if (!proposals.length) return <p className="font-body-md text-body-md text-on-surface-variant">연결된 제안 없음</p>;
  return (
    <ul className="flex flex-col divide-y divide-surface-container">
      {proposals.map((p) => (
        <li key={p.proposal_id} data-testid="proposal" className="py-space-sm flex flex-col gap-space-xs">
          <div className="flex items-center gap-space-sm flex-wrap">
            <span className="font-tabular-data text-label-md text-on-surface">{p.proposal_id}</span>
            <span className="font-body-md-bold text-body-md-bold text-on-surface">{dash(p.target_class)}</span>
            {introducedNote(p, version)}
          </div>
          <div className="flex items-center gap-space-sm flex-wrap font-body-sm text-body-sm text-on-surface-variant">
            <span>새 코드</span><Chips items={p.new_codes} />
            <span>· 결정자 {dash(p.decided_by)}</span>
            <span>· 기록 버전 <span className="font-tabular-data">{p.applied_version}</span></span>
            {p.review_no && <Link to={`/review/${encodeURIComponent(p.review_id)}`} className="text-primary hover:underline">검토 건 {p.review_no}</Link>}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** 흰 카드 틀 */
export function Card({ title, icon, children, right }: { title: string; icon?: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass overflow-hidden">
      <div className="p-space-md bg-surface-container-low flex flex-wrap items-center justify-between gap-space-sm">
        <div className="flex items-center gap-space-sm">
          {icon && <Icon name={icon} className="text-on-surface-variant" />}
          <h2 className="font-headline-sm text-headline-sm text-on-surface">{title}</h2>
        </div>
        {right}
      </div>
      <div className="p-space-md">{children}</div>
    </section>
  );
}

/** JSON 텍스트 칸. null이면 '-' */
export function Json({ value }: { value: string | null }) {
  if (value === null) return <span className="text-outline">-</span>;
  return <pre className="m-0 p-space-xs rounded-xl bg-slate-sunk font-tabular-data text-label-sm text-on-surface whitespace-pre-wrap break-all">{value}</pre>;
}
