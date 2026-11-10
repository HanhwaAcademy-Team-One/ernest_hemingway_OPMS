// 온톨로지 변경 표(CR-007 DiffPage에서 떼어 냄, CR-010 G9). 버전 비교(A-32)와 제안 화면의 변경 목록(A-34)이 같은 표를 쓴다.
// 변경 목록·잘림·절별 개수는 서버 값이다. 절 칩·종류 단추는 받은 목록의 표시만 거른다(판정하지 않는다).
import { useState, type ReactNode } from 'react';
import type { OntologyChangeView, OntologyDiffSectionCount } from '../../contract.gen';
import { Badge, Json, SECTION_LABEL, dash, type Tone } from './common';

type Kind = OntologyChangeView['kind'];
type Section = OntologyChangeView['section'];
const KIND: Record<Kind, [label: string, tone: Tone]> = { added: ['추가', 'ok'], removed: ['삭제', 'err'], changed: ['변경', 'review'] };
const LEVEL_TONE: Record<OntologyChangeView['level'], Tone> = { major: 'err', minor: 'review', patch: 'neutral' };

function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={`h-7 px-space-sm rounded-full font-label-sm text-label-sm transition-colors ${on ? 'bg-primary-container text-on-primary' : 'bg-panel-head text-on-surface hover:bg-surface-container'}`}>
      {children}
    </button>
  );
}

interface Props {
  changes: OntologyChangeView[];
  /** 서버가 센 전체 변경 수 */
  total: number;
  /** 서버가 목록을 잘랐는지 */
  truncated: boolean;
  /** 절별 개수(A-32만 준다). 없으면 절 칩을 그리지 않는다 */
  sections?: OntologyDiffSectionCount[];
}

export default function ChangeTable({ changes, total, truncated, sections = [] }: Props) {
  const [section, setSection] = useState<Section | null>(null);
  const [kind, setKind] = useState<Kind | null>(null);
  const shown = changes.filter((c) => (section === null || c.section === section) && (kind === null || c.kind === kind));
  return (
    <div className="flex flex-col gap-space-sm">
      {truncated && (
        <p role="status" className="p-space-sm rounded-xl bg-status-review-soft text-status-review font-body-sm text-body-sm">
          변경 {total}건 중 {changes.length}건만 보입니다
        </p>
      )}
      {sections.length > 0 && (
        <div className="flex items-center gap-space-xs flex-wrap" aria-label="절별 개수">
          {sections.map((s) => (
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
            <tr className="bg-panel-head text-outline uppercase font-label-sm text-label-sm">
              <th scope="col" className="py-space-xs px-space-sm font-semibold">종류</th>
              <th scope="col" className="py-space-xs px-space-sm font-semibold">수준</th>
              <th scope="col" className="py-space-xs px-space-sm font-semibold">절</th>
              <th scope="col" className="py-space-xs px-space-sm font-semibold">코드</th>
              <th scope="col" className="py-space-xs px-space-sm font-semibold">필드</th>
              <th scope="col" className="py-space-xs px-space-sm font-semibold">전</th>
              <th scope="col" className="py-space-xs px-space-sm font-semibold">후</th>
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
  );
}
