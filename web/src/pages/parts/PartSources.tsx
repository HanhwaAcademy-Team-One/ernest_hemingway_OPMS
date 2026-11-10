// 부품 상세의 원문(KAN-114). 연결 문서의 텍스트 원본을 A-25로 보인다(표준 JSON 미리보기 자리).
// 문서가 여럿이면 문서 번호 단추로 고르고, 처음에는 가장 최근에 연결된 문서를 보인다. 고르기만 할 뿐 판단하지 않는다.
// 원문은 신뢰할 수 없는 입력이라 SourceText가 텍스트 노드로만 그린다
import { useState } from 'react';
import type { PartView } from '../../contract.gen';
import { Icon } from '../../components/ui';
import SourceText from '../review/SourceText';

const NO_BLOCKS: Set<string> = new Set();
type PartDocument = PartView['documents'][number];

/** 최근 연결 순(같은 시각이면 받은 순서). 서버 순서를 바꾸지 않도록 사본을 정렬한다.
 *  시간대 표기(+00:00·+09:00)가 섞여도 맞게 시각으로 비교한다(PR 리뷰). 읽을 수 없는 값은 맨 뒤로 */
const timeOf = (iso: string) => {
  const t = Date.parse(iso);
  return Number.isNaN(t) ? -Infinity : t;
};
const newestFirst = (docs: PartDocument[]) => [...docs].sort((a, b) => timeOf(b.linked_at) - timeOf(a.linked_at));

export default function PartSources({ documents }: { documents: PartDocument[] }) {
  const docs = newestFirst(documents);
  const [picked, setPicked] = useState<string | null>(null);
  const doc = docs.find((d) => d.doc_id === picked) ?? docs[0] ?? null;
  return (
    <section aria-label="원문" className="flex flex-col gap-space-xs">
      <div className="flex items-center justify-between gap-space-sm flex-wrap">
        <span className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
          <Icon name="document_scanner" className="text-primary" size={18} />원문
        </span>
        {docs.length > 1 && (
          <div role="tablist" aria-label="원문 문서" className="inline-flex flex-wrap gap-0.5 rounded-seg bg-panel-head p-[3px]">
            {docs.map((d) => (
              <button key={d.doc_id} type="button" role="tab" aria-selected={d.doc_id === doc?.doc_id} title={d.filename}
                onClick={() => setPicked(d.doc_id)}
                className={`h-6 px-space-sm rounded-seg-item font-tabular-data text-label-md transition-colors ${d.doc_id === doc?.doc_id ? 'bg-surface-container-lowest text-on-surface font-semibold shadow-seg' : 'text-on-surface-variant hover:text-on-surface'}`}>
                {d.doc_no}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="rounded-lg bg-slate-sunk p-space-md max-h-96 overflow-y-auto border-[1.5px] border-dashed border-slate-line">
        {!doc && <p className="font-body-sm text-body-sm text-on-surface-variant">연결된 원문이 없습니다.</p>}
        {doc && doc.source_kind === 'text' && (
          <>
            <p className="mb-space-xs font-label-sm text-label-sm text-on-surface-variant">{doc.filename}</p>
            <SourceText key={doc.doc_id} docId={doc.doc_id} hover={null} errorBlocks={NO_BLOCKS} />
          </>
        )}
        {doc && doc.source_kind !== 'text' && (
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            {doc.source_kind === null
              ? `${doc.filename}: 원본이 보관되지 않은 문서라 원문을 볼 수 없습니다.`
              : `${doc.filename}: 스프레드시트(xlsx) 원본은 원문 보기를 지원하지 않습니다. 연결 문서에서 원본을 내려받아 확인하세요.`}
          </p>
        )}
      </div>
    </section>
  );
}
