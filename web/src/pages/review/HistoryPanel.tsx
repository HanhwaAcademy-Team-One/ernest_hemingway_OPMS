// 결정 이력(CR-004 5.2절, A-20). 상태와 무관하게 읽으므로 등록·반려 뒤에도 메모를 다시 본다.
// 사람 입력(검토자·메모·고친 값)과 서버 메시지는 텍스트 노드로만 그리고 <bdi>로 감싼다(D21): 옛 값에 양방향 문자가 있어도
// 주변 표시를 뒤집지 않는다. 조치·결과·반려 사유 문구는 화면 텍스트일 뿐이고 결과(outcome)는 서버 값만 본다.
import { useEffect, useId, useState } from 'react';
import { Link } from 'react-router-dom';
import { getReviewHistory } from '../../api/client';
import type { ReviewHistoryEntry, ReviewHistoryView } from '../../contract.gen';
import { ErrorBanner, Icon, asError, formatDate, type ShownError } from '../../components/ui';
import { partPath } from '../../lib/paths';
import { HISTORY_OUTCOMES, historyActionText, rejectReasonLabel } from './types';

interface Props {
  reviewId: string;
  /** 값이 바뀌면 다시 읽는다(재개 결과 뒤) */
  reloadKey?: number;
  /** 처음부터 펼친다(검토 대기가 아닌 상태) */
  defaultOpen?: boolean;
  /** 등록된 건이면 이력 응답의 part_no로 부품 상세 링크를 보인다 */
  showPartLink?: boolean;
  /** 결정 기록이 하나도 없으면 아무것도 그리지 않는다(실패 화면, KAN-114) */
  hideWhenEmpty?: boolean;
}

type Scalar = string | number | null;
const scalarText = (v: Scalar) => (v === null ? '(값 없음)' : String(v));

function ValueList({ label, values }: { label: string; values: Record<string, Scalar> }) {
  const entries = Object.entries(values);
  if (!entries.length) return null;
  return (
    <div className="flex flex-col gap-0.5">
      <span className="font-label-sm text-label-sm text-on-surface-variant">{label}</span>
      <ul className="flex flex-col gap-0.5 font-label-md text-label-md">
        {entries.map(([k, v]) => (
          <li key={k} className="break-words"><span className="text-on-surface-variant">{k}</span>: <bdi className="whitespace-pre-wrap break-words">{scalarText(v)}</bdi></li>
        ))}
      </ul>
    </div>
  );
}

function Entry({ e }: { e: ReviewHistoryEntry }) {
  const [outcomeLabel, outcomeChip] = HISTORY_OUTCOMES[e.outcome];
  return (
    <li className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-space-xs" aria-label={`라운드 ${e.review_round} 결정`}>
      <div className="flex flex-wrap items-center gap-space-sm">
        <span className="px-1.5 rounded-lg bg-surface-container font-label-sm text-label-sm text-on-surface-variant">라운드 {e.review_round}</span>
        <span className="font-body-md-bold text-body-md-bold text-on-surface">{historyActionText(e)}</span>
        <span className={`px-space-xs py-0.5 rounded-lg font-label-sm text-label-sm font-semibold whitespace-nowrap ${outcomeChip}`}>{outcomeLabel}</span>
        <span className="ml-auto flex items-center gap-space-xs font-label-sm text-label-sm text-on-surface-variant min-w-0">
          <Icon name="person" size={14} /><bdi className="break-words min-w-0">{e.reviewer}</bdi>
          <span className="text-outline">·</span>
          <span className="font-tabular-data whitespace-nowrap">{formatDate(e.decided_at)}</span>
        </span>
      </div>
      {e.reject_reason && <span className="font-body-sm text-body-sm text-status-err">반려 사유: {rejectReasonLabel(e.reject_reason)}</span>}
      {e.accept_conflicts && <span className="font-label-sm text-label-sm text-on-surface-variant">핵심 속성 차이를 확인하고 연결했습니다</span>}
      {e.confirm_doc_supplier_part_no && <span className="font-label-sm text-label-sm text-on-surface-variant">문서의 협력사 품번을 확인하고 저장했습니다</span>}
      {e.confirm_doc_supplier && <span className="font-label-sm text-label-sm text-on-surface-variant">문서의 협력사를 확인하고 단가를 저장했습니다</span>}
      {e.accept_price_change && <span className="font-label-sm text-label-sm text-on-surface-variant">기존 단가를 바꾸는 것을 허용했습니다</span>}
      {e.comment !== '' && (
        <div className="flex flex-col gap-0.5 p-space-xs rounded-xl bg-surface-container-lowest">
          <span className="font-label-sm text-label-sm text-on-surface-variant">메모{e.comment_truncated && ' (길어서 잘림)'}</span>
          <bdi className="whitespace-pre-wrap break-words font-body-sm text-body-sm text-on-surface">{e.comment}</bdi>
        </div>
      )}
      <ValueList label="고친 값" values={e.edits} />
      <ValueList label="고친 견적 값" values={e.quote_edits} />
      <ValueList label="버린 저장분" values={e.discarded_edits} />
      {e.returned_issues.length > 0 && (
        <div className="flex flex-col gap-0.5">
          <span className="font-label-sm text-label-sm text-status-review">되돌아온 이유</span>
          <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
            {e.returned_issues.map((i) => (
              <li key={`${i.stage}-${i.code}-${i.prop_key}`} className="flex items-start gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-status-review mt-1.5 shrink-0" />
                <bdi className="whitespace-pre-wrap break-words">{i.message}</bdi>
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
}

/** 접을 수 있는 '검토 이력 n건' 카드. 화면 진입 때와 reloadKey가 바뀔 때 A-20을 읽는다 */
export default function HistoryPanel({ reviewId, reloadKey = 0, defaultOpen = false, showPartLink = false, hideWhenEmpty = false }: Props) {
  const [history, setHistory] = useState<ReviewHistoryView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [open, setOpen] = useState(defaultOpen);
  const bodyId = useId();

  useEffect(() => {
    let alive = true; // 검토 건이 바뀌거나 화면을 떠난 뒤 도착한 옛 응답은 버린다
    getReviewHistory(reviewId) // A-20
      .then((h) => { if (alive) { setHistory(h); setError(null); } }, (e: unknown) => { if (alive) setError(asError(e)); });
    return () => { alive = false; };
  }, [reviewId, reloadKey]);

  const count = history?.entries.length;
  // 읽는 중에도 숨긴다(기록이 없을 때 잠깐 나타났다 사라지지 않게). 못 읽었으면 오류를 보이려고 그린다
  if (hideWhenEmpty && !error && (!history || (history.entries.length === 0 && history.omitted === 0))) return null;
  return (
    <section aria-label="검토 이력" className="rounded-panel bg-surface-container-lowest p-space-md border border-glass-edge shadow-glass flex flex-col gap-space-sm">
      <div className="flex flex-wrap items-center gap-space-sm">
        <button type="button" aria-expanded={open} aria-controls={bodyId} onClick={() => setOpen((o) => !o)}
          className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface hover:text-primary">
          <Icon name={open ? 'expand_less' : 'expand_more'} />
          <span>검토 이력{count !== undefined ? ` ${count}건` : error ? ' (불러오지 못함)' : ''}</span>
        </button>
        {showPartLink && history?.status === 'registered' && history.part_no && (
          <Link to={partPath(history.part_no)} className="ml-auto inline-flex items-center gap-space-xs font-body-sm text-body-sm text-primary underline">
            <Icon name="dataset" size={14} />부품 상세 {history.part_no}
          </Link>
        )}
      </div>
      {open && (
        <div id={bodyId} className="flex flex-col gap-space-sm">
          <ErrorBanner error={error} />
          {!history && !error && <p className="font-body-sm text-body-sm text-on-surface-variant">불러오는 중…</p>}
          {history && history.entries.length === 0 && <p className="font-body-sm text-body-sm text-on-surface-variant">아직 결정 기록이 없습니다.</p>}
          {history && history.entries.length > 0 && (
            <ol className="flex flex-col gap-space-sm">
              {history.entries.map((e) => <Entry key={e.action_id} e={e} />)}
            </ol>
          )}
          {history && history.omitted > 0 && (
            <p className="font-label-sm text-label-sm text-on-surface-variant">표시할 수 없는 기록 {history.omitted}건</p>
          )}
        </div>
      )}
    </section>
  );
}
