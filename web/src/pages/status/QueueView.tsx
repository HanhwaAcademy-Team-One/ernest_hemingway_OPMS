// 처리 현황의 '검토 대기' 보기(KAN-114, 예전 검토 대기 화면 S-03·CR-004 5.1절). 데이터는 A-21(listReviewQueue)이고,
// 탭·묶음·필터·정렬·개수·쪽 나눔은 서버가 한다. 화면은 주소의 검색 매개변수를 쿼리로 보내고,
// 받은 쪽을 서버가 준 review_reasons.group대로 소제목 아래 나눠 그리기만 한다. 묶음·클래스·협력사·정렬은 왼쪽 필터 패널에 둔다
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { listClasses, listReviewQueue, listSuppliers } from '../../api/client';
import type { DocumentView, ReviewQueueCounts, ReviewQueuePage as QueuePage, SupplierView } from '../../contract.gen';
import { Button, ErrorBanner, Icon, asError, type ShownError } from '../../components/ui';
import { QueueFilters, flattenClasses, type ClassOption } from '../queue/QueueFilters';
import { useColumns } from '../../lib/columns';
import { QUEUE_COLUMN_DEFS, QueueRow } from '../queue/QueueRow';
import {
  GROUP_LABELS, GROUP_ORDER, INITIAL_STATE, TAB_LABELS, hasFilter, parseQueueParams, toQuery, toQueueParams,
  type QueueGroup, type QueueState, type QueueTab
} from '../queue/query';
import { ColumnMenu } from './ColumnMenu';
import { FacetPanel } from './FacetPanel';

const TAB_COUNT: Record<QueueTab, keyof ReviewQueueCounts> = {
  all: 'total', approvable: 'approvable_total', needs_action: 'needs_action_total'
};
const UNSUMMARIZED = '사유 미계산';

interface Section {
  group: QueueGroup | null; // null = review_reasons가 없는 행
  rows: DocumentView[];
}

/** 받은 쪽을 서버 group 순서로 나눈다. 묶음 안의 순서는 서버 순서 그대로 */
function sectionsOf(items: DocumentView[]): Section[] {
  const sections: Section[] = GROUP_ORDER.map((group) => ({ group, rows: items.filter((d) => d.review_reasons?.group === group) }));
  sections.push({ group: null, rows: items.filter((d) => !d.review_reasons) });
  return sections.filter((s) => s.rows.length > 0);
}

/** 주소의 view=queue는 처리 현황이 이 보기를 고르는 값이다. 쿼리를 바꿀 때 함께 남긴다 */
const inQueueView = (p: URLSearchParams) => {
  p.set('view', 'queue');
  return p;
};

/** refreshKey가 바뀌면 지금 쿼리로 다시 읽는다(머리의 새로고침) */
export default function QueueView({ refreshKey }: { refreshKey: number }) {
  const [params, setParams] = useSearchParams();
  const state = parseQueueParams(params);
  const queryKey = toQueueParams(state).toString();
  const [data, setData] = useState<QueuePage | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [classes, setClasses] = useState<ClassOption[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierView[]>([]);
  const cols = useColumns('queue', QUEUE_COLUMN_DEFS);

  useEffect(() => {
    // 필터 선택지. 못 읽으면 '전체'만 남기고 목록은 그대로 쓴다
    listClasses().then((tree) => setClasses(flattenClasses(tree)), () => setClasses([])); // A-15
    listSuppliers().then(setSuppliers, () => setSuppliers([])); // A-14
  }, []);

  useEffect(() => {
    let live = true; // 늦게 온 이전 쿼리의 응답이 지금 화면을 덮지 않게
    listReviewQueue(toQuery(parseQueueParams(new URLSearchParams(queryKey)))).then( // A-21
      (r) => { if (live) { setData(r); setError(null); } },
      (e: unknown) => { if (live) setError(asError(e)); }
    );
    return () => { live = false; };
  }, [queryKey, refreshKey]);

  /** 쿼리를 바꾼다. 쪽을 따로 주지 않으면 1쪽으로 */
  const update = (patch: Partial<QueueState>) => setParams(inQueueView(toQueueParams({ ...state, page: 1, ...patch })));
  const resetFilters = () => setParams(inQueueView(toQueueParams({ ...INITIAL_STATE, order: state.order })));
  const counts = data?.counts ?? null;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;

  return (
    <div className="flex flex-col gap-space-lg">
      <ErrorBanner error={error} />
      <div className="flex flex-col md:flex-row bg-surface-container-lowest rounded shadow-sm overflow-hidden">
        <FacetPanel>
          {/* 묶음은 한 탭에만 속하므로, 고르면 탭을 '전체'로 둬도 결과가 같고 탭 밖 묶음(422)이 생기지 않는다 */}
          <QueueFilters classes={classes} suppliers={suppliers} counts={counts}
            group={state.group} classCode={state.classCode} supplier={state.supplier} order={state.order}
            onGroup={(group) => update(group ? { tab: 'all', group } : { group: null })}
            onClass={(classCode) => update({ classCode })} onSupplier={(supplier) => update({ supplier })} onOrder={(order) => update({ order })} />
        </FacetPanel>
        <div className="flex-1 min-w-0 flex flex-col">
          <div className="flex flex-col gap-space-md p-space-md border-b border-surface-container">
            <div className="flex items-center justify-between gap-space-md flex-wrap">
              <div role="tablist" aria-label="검토 대기 탭" className="flex items-center gap-space-xs flex-wrap">
                {(Object.keys(TAB_LABELS) as QueueTab[]).map((t) => {
                  const selected = state.tab === t;
                  return (
                    <button key={t} type="button" role="tab" aria-selected={selected} onClick={() => update({ tab: t, group: null })}
                      className={`inline-flex items-center gap-space-xs h-8 px-space-md rounded font-body-md-bold text-body-md-bold transition-colors ${selected ? 'bg-primary text-on-primary' : 'bg-surface text-on-surface-variant hover:bg-surface-container'}`}>
                      {TAB_LABELS[t]}
                      <span className="font-tabular-data">{counts ? counts[TAB_COUNT[t]] : '-'}</span>
                    </button>
                  );
                })}
              </div>
              <div className="flex items-center gap-space-md">
                {counts && (
                  <span className="inline-flex items-center gap-1 font-label-md text-label-md text-status-err">
                    <Icon name="sync_problem" size={16} />재확인 필요 {counts.recheck}건
                  </span>
                )}
                <ColumnMenu columns={cols} />
              </div>
            </div>
            {counts && counts.unsummarized > 0 && (
              <div role="note" className="flex items-start gap-space-sm p-space-sm rounded bg-status-proc-soft text-status-proc font-body-sm text-body-sm">
                <Icon name="info" size={16} />
                일부 검토 건의 사유 묶음이 아직 계산되지 않았습니다(관리자: registry migrate review-queue --apply)
              </div>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-sunk text-outline font-label-md text-label-md">
                  {cols.shown('review') && <th className="py-space-sm px-space-md">검토 건</th>}
                  <th className="py-space-sm px-space-md">파일명</th>
                  {cols.shown('reasons') && <th className="py-space-sm px-space-md">검토 사유</th>}
                  {cols.shown('top') && <th className="py-space-sm px-space-md">1순위 후보</th>}
                  {cols.shown('supplier') && <th className="py-space-sm px-space-md">협력사</th>}
                  {cols.shown('round') && <th className="py-space-sm px-space-md text-center whitespace-nowrap">라운드</th>}
                  {cols.shown('uploaded') && <th className="py-space-sm px-space-md">업로드 일시</th>}
                  <th className="py-space-sm px-space-md text-right">작업</th>
                </tr>
              </thead>
              {!data && !error && (
                <tbody><tr><td colSpan={cols.count} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr></tbody>
              )}
              {data?.items.length === 0 && (
                <tbody>
                  <tr><td colSpan={cols.count} className="py-space-lg px-space-md text-center text-on-surface-variant">
                    {data.counts.total === 0 && !hasFilter(state) ? (
                      <>검토 대기 중인 문서가 없습니다. <Link to="/documents" className="text-primary underline">처리 현황 보기</Link></>
                    ) : (
                      <span className="inline-flex items-center gap-space-sm flex-wrap justify-center">
                        조건에 맞는 검토 대기 문서가 없습니다
                        <Button variant="secondary" icon="filter_alt_off" onClick={resetFilters}>필터 초기화</Button>
                      </span>
                    )}
                  </td></tr>
                </tbody>
              )}
              {data && sectionsOf(data.items).map((s) => (
                <tbody key={s.group ?? 'none'} aria-label={s.group ? GROUP_LABELS[s.group] : UNSUMMARIZED}
                  className="divide-y divide-surface-container font-body-md text-body-md">
                  <tr className="bg-status-review-soft/20">
                    <th colSpan={cols.count} scope="colgroup" className="py-space-xs px-space-md text-left">
                      {s.group ? (
                        <button type="button" onClick={() => update({ group: s.group })} aria-pressed={state.group === s.group} title="이 묶음만 보기"
                          className="inline-flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface hover:text-primary">
                          {GROUP_LABELS[s.group]}
                          <span className="font-tabular-data text-on-surface-variant">{data.counts[s.group]}</span>
                        </button>
                      ) : (
                        <span className="font-body-md-bold text-body-md-bold text-on-surface-variant">{UNSUMMARIZED}</span>
                      )}
                    </th>
                  </tr>
                  {s.rows.map((d) => <QueueRow key={d.review_id} doc={d} shown={cols.shown} />)}
                </tbody>
              ))}
            </table>
          </div>
          {data && data.total > data.size && (
            <nav aria-label="쪽 이동" className="flex items-center justify-end gap-space-sm p-space-md border-t border-surface-container">
              <Button variant="secondary" icon="chevron_left" disabled={data.page <= 1} onClick={() => update({ page: data.page - 1 })}>이전</Button>
              <span className="font-tabular-data text-on-surface-variant">{data.page} / {pages}</span>
              <Button variant="secondary" icon="chevron_right" disabled={data.page >= pages} onClick={() => update({ page: data.page + 1 })}>다음</Button>
            </nav>
          )}
        </div>
      </div>
    </div>
  );
}
