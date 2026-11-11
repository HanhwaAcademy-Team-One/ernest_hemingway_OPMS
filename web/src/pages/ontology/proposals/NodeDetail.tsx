// 제안 관계 그래프의 노드 상세(CR-010 5.1·5.3절, G12). 응답 안의 노드 값(정의·자료형·근거 인용·유효 속성·검사 결과)과
// 그 노드에 걸린 간선만 그린다. 판단하지 않는다. 문자열은 텍스트 노드로만 그린다(X6). 선택이 바뀌면 aria-live로 알린다.
import type { ReactNode } from 'react';
import type { GraphEffectiveProperty, GraphFinding, GraphNodeView, ProposalGraphView } from '../../../contract.gen';
import { Badge, LevelBadge, dash } from '../common';
import type { NodeDetailProps } from './graphProps';
import {
  EDGE_TEXT, FINDING_SOURCE_TEXT, FLAG_TEXT, KIND_TEXT, LANE_TEXT, STATUS_TEXT, type GraphStatus
} from './graphText';

const STATUS_TONE: Record<GraphStatus, 'proc' | 'review' | 'neutral'> = { new: 'proc', changed: 'review', existing: 'neutral' };

/** 상태 배지(글자로 구별). already_present면 '이미 있음'을 함께 */
export function GraphStatusBadge({ node }: { node: Pick<GraphNodeView, 'status' | 'flags'> }) {
  return (
    <span className="inline-flex items-center gap-space-xs">
      <Badge tone={STATUS_TONE[node.status]}>{STATUS_TEXT[node.status]}</Badge>
      {node.flags.includes('already_present') && <Badge tone="err">{FLAG_TEXT.already_present}</Badge>}
      {node.flags.includes('collision') && <Badge tone="err">{FLAG_TEXT.collision}</Badge>}
    </span>
  );
}

/** 검사 결과 목록(출처: 현재 기준·생성 때). 메시지는 서버가 이스케이프한 문장이다 */
export function FindingList({ findings, empty = '검사 결과 없음' }: { findings: GraphFinding[]; empty?: string }) {
  if (!findings.length) return <p className="font-body-sm text-body-sm text-on-surface-variant">{empty}</p>;
  return (
    <ul className="flex flex-col gap-space-xs">
      {findings.map((f, i) => (
        <li key={`${f.source}:${f.code}:${i}`} className="flex flex-wrap items-baseline gap-space-xs font-body-sm text-body-sm">
          <LevelBadge level={f.severity} />
          <Badge tone="neutral">{FINDING_SOURCE_TEXT[f.source]}</Badge>
          <span className="font-label-sm text-label-sm text-on-surface-variant">{f.code}</span>
          <span className="text-on-surface break-words">{f.message}</span>
        </li>
      ))}
    </ul>
  );
}

const range = (p: GraphEffectiveProperty) => (p.min === null && p.max === null ? '-' : `${dash(p.min)} ~ ${dash(p.max)}`);
const yes = (v: boolean) => (v ? '예' : '-');

/** 유효 속성 표(G12). 표 보기와 상세가 함께 쓴다 */
export function EffectiveTable({ node, caption }: { node: GraphNodeView; caption: string }) {
  const rows = node.effective ?? [];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left font-body-sm text-body-sm">
        <caption className="text-left font-body-md-bold text-body-md-bold text-on-surface pb-space-xs">{caption}</caption>
        <thead className="bg-panel-head font-label-sm text-label-sm text-on-surface-variant">
          <tr>
            {['속성', '필수', '고정 값', '범위', '선언한 클래스', '핵심', '블로킹', '구분', '상태'].map((h) => (
              <th key={h} scope="col" className="px-space-sm py-space-xs whitespace-nowrap">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.prop} className="border-t border-slate-line">
              <th scope="row" className="px-space-sm py-space-xs font-normal">
                <span className="text-on-surface">{p.label}</span>{' '}
                <span className="font-label-sm text-label-sm text-on-surface-variant">{p.prop}</span>
              </th>
              <td className="px-space-sm py-space-xs">{yes(p.required)}</td>
              <td className="px-space-sm py-space-xs font-tabular-data">{p.fixed ?? '-'}</td>
              <td className="px-space-sm py-space-xs font-tabular-data">{range(p)}</td>
              <td className="px-space-sm py-space-xs font-label-sm text-label-sm">
                {p.declared_at}{p.declared_at === node.code ? ' (이 클래스)' : ' (물려받음)'}
              </td>
              <td className="px-space-sm py-space-xs">{yes(p.key)}</td>
              <td className="px-space-sm py-space-xs">{yes(p.blocking)}</td>
              <td className="px-space-sm py-space-xs">{yes(p.distinguishing)}</td>
              <td className="px-space-sm py-space-xs"><Badge tone={STATUS_TONE[p.status]}>{STATUS_TEXT[p.status]}</Badge></td>
            </tr>
          ))}
        </tbody>
      </table>
      {node.effective_partial && (
        <p className="pt-space-xs font-body-sm text-body-sm text-status-review">
          가상 적용 컴파일에 실패해 부모의 유효 속성과 제안 제약만 보입니다(일부).
        </p>
      )}
    </div>
  );
}

function labelOf(view: ProposalGraphView, id: string): string {
  const n = view.nodes.find((x) => x.id === id);
  return n ? `${n.label} (${n.code})` : id;
}

function Relations({ view, node }: NodeDetailProps & { node: GraphNodeView }) {
  const edges = view.edges.filter((e) => e.source === node.id || e.target === node.id);
  if (!edges.length) return <p className="font-body-sm text-body-sm text-on-surface-variant">보이는 관계 없음</p>;
  return (
    <ul className="flex flex-col gap-space-xs font-body-sm text-body-sm">
      {edges.map((e) => {
        const out = e.source === node.id;
        return (
          <li key={e.id} className="flex flex-wrap items-baseline gap-space-xs">
            <Badge tone={STATUS_TONE[e.status]}>{STATUS_TEXT[e.status]}</Badge>
            <span className="text-on-surface-variant">{EDGE_TEXT[e.kind]}{out ? ' →' : ' ←'}</span>
            <span className="text-on-surface">{labelOf(view, out ? e.target : e.source)}</span>
            {e.required && <span className="text-on-surface-variant">(필수)</span>}
            {e.blocking && <span className="text-on-surface-variant">(블로킹)</span>}
          </li>
        );
      })}
    </ul>
  );
}

function Field({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[6rem_1fr] gap-space-sm font-body-sm text-body-sm">
      <dt className="text-on-surface-variant">{name}</dt>
      <dd className="text-on-surface break-words min-w-0">{children}</dd>
    </div>
  );
}

function Body({ view, node }: NodeDetailProps & { node: GraphNodeView }) {
  return (
    <>
      <div className="flex flex-col gap-space-xs">
        <span className="font-label-sm text-label-sm text-on-surface-variant">{KIND_TEXT[node.kind]} · {LANE_TEXT[node.lane]} 차선</span>
        <h3 className="font-headline-sm text-headline-sm text-on-surface break-words">{node.label}</h3>
        <span className="font-label-md text-label-md text-on-surface-variant break-all">{node.code}</span>
        <GraphStatusBadge node={node} />
      </div>
      <dl className="flex flex-col gap-space-xs">
        {node.flags.length > 0 && <Field name="표식">{node.flags.map((f) => FLAG_TEXT[f]).join(' · ')}</Field>}
        {node.kind === 'more' && <Field name="접힌 수">{`${node.hidden_count ?? 0}개(그래프 상한으로 접었습니다)`}</Field>}
        {node.definition !== null && <Field name="정의">{node.definition}</Field>}
        {node.datatype !== null && <Field name="자료형">{node.datatype}</Field>}
        {node.canonical_unit !== null && <Field name="기준 단위">{node.canonical_unit}</Field>}
        {node.scheme !== null && <Field name="개념 체계">{node.scheme}</Field>}
        {node.quote !== null && (
          <Field name="근거 인용">
            <span className="font-label-sm text-label-sm text-on-surface-variant">{node.quote.block_id}</span>{' '}
            <q className="bg-doc-highlight/60 px-0.5">{node.quote.quote}</q>
          </Field>
        )}
      </dl>
      {node.effective !== null && <EffectiveTable node={node} caption="유효 속성" />}
      <section className="flex flex-col gap-space-xs" aria-label="검사 결과">
        <h4 className="font-body-md-bold text-body-md-bold text-on-surface">검사 결과</h4>
        <FindingList findings={node.findings} />
      </section>
      <section className="flex flex-col gap-space-xs" aria-label="관계">
        <h4 className="font-body-md-bold text-body-md-bold text-on-surface">관계</h4>
        <Relations view={view} node={node} />
      </section>
    </>
  );
}

/** 노드 상세 패널. 페이지(C10-4)가 ProposalGraph의 선택과 함께 쓴다 */
export function NodeDetail({ view, node }: NodeDetailProps) {
  return (
    <section aria-label="노드 상세" aria-live="polite" className="flex flex-col gap-space-md p-space-md rounded-xl bg-surface-container-lowest border border-slate-line">
      {node ? <Body view={view} node={node} /> : (
        <p className="font-body-sm text-body-sm text-on-surface-variant">그래프나 표에서 노드를 고르면 상세가 보입니다.</p>
      )}
    </section>
  );
}

export default NodeDetail;
