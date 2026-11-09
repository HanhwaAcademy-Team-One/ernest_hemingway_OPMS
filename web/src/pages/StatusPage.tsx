import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { downloadDocumentSource, listDocuments, processDocument } from '../api/client';
import type { DocumentPage, DocumentView, UploadBatchRef } from '../contract.gen';
import CandidateTag from '../components/CandidateTag';
import {
  Button, DownloadButton, ErrorBanner, Icon, PageHeader, STAGE_LABELS, STAGE_ORDER, StageBar, StatusChip, asError, btnClass, formatDate, usePolling, type ShownError
} from '../components/ui';
import { partPath, reviewPath, splitPath } from '../lib/paths';
import BatchModal from './BatchModal';
import { FacetPanel, FacetRadioGroup, type FacetOption } from './status/FacetPanel';
import UploadModal from './status/UploadModal';

const POLL_MS = 2000;
const PAGE_SIZE = 200; // A-11 size 상한(PRD #web-api). 문서가 더 많으면 쪽을 넘긴다
const TOTAL = STAGE_ORDER.length;
type DocStatus = DocumentView['status'];

const ROW: Record<DocStatus, { icon: string; iconCls: string; rowCls: string; tone: string }> = {
  uploaded: { icon: 'draft', iconCls: 'text-primary', rowCls: '', tone: 'text-status-proc' },
  processing: { icon: 'draft', iconCls: 'text-primary', rowCls: '', tone: 'text-status-proc' },
  failed: { icon: 'error_outline', iconCls: 'text-status-err', rowCls: 'bg-status-err-soft/10', tone: 'text-status-err' },
  in_review: { icon: 'assignment_turned_in', iconCls: 'text-status-review', rowCls: 'bg-status-review-soft/20', tone: 'text-status-review' },
  needs_review: { icon: 'pause_circle', iconCls: 'text-status-review', rowCls: '', tone: 'text-status-review' },
  rejected: { icon: 'block', iconCls: 'text-status-err', rowCls: '', tone: 'text-status-err' },
  registered: { icon: 'verified', iconCls: 'text-status-ok', rowCls: '', tone: 'text-status-ok' }
};

function detail(d: DocumentView): [string, string] {
  // 분할 확인 대기 문서의 후보 1은 uploaded지만 자동으로 시작하지 않는다(서버 plan_state)
  if (d.status === 'uploaded' && d.plan_state === 'proposed') return ['분할 확인 대기', '여러 부품일 수 있어 분할안을 확인한 뒤 처리합니다'];
  const stage = d.current_stage ?? 'upload';
  const n = STAGE_ORDER.indexOf(stage) + 1;
  switch (d.status) {
    case 'processing': return [`${n}/${TOTAL} ${STAGE_LABELS[stage]} 중`, d.last_action ? '검토 결정을 반영하는 중입니다' : '처리 중인 단계는 2초마다 갱신됩니다'];
    case 'uploaded': return ['처리 대기', '대기열에 자리가 나면 자동으로 시작합니다'];
    case 'failed': return [`${n}/${TOTAL} ${STAGE_LABELS[stage]} 실패`, `"${d.failed_reason ?? '원인 미상'}"`];
    case 'in_review': return [`${n}/${TOTAL} 담당자 검토 대기`, `검토 라운드 ${d.review_round} · 검토 화면에서 확인 후 승인하세요`];
    case 'needs_review': return ['자동 평가에서 보류', '오류가 남아 승인하지 않았습니다'];
    case 'rejected': return ['반려됨', `검토 ${d.review_no}`];
    case 'registered': return [`${TOTAL}/${TOTAL} 등록 완료`, d.part_no ? `품번 ${d.part_no}에 등록됨` : ''];
  }
}

function progress(d: DocumentView): [string, string] {
  const done = d.stages.filter((s) => s.state === 'done').length;
  if (d.status === 'failed') return [`Stage ${done + 1} / ${TOTAL} (중단)`, 'FAIL'];
  if (d.status === 'in_review') return [`Stage ${done + 1} / ${TOTAL} (검토 필요)`, `${Math.round((done / TOTAL) * 100)}%`];
  if (d.status === 'registered' || d.status === 'rejected') return [`Stage ${TOTAL} / ${TOTAL} (완료)`, '100%'];
  return [`Stage ${Math.min(done + 1, TOTAL)} / ${TOTAL}`, `${Math.round((done / TOTAL) * 100)}%`];
}

// 필터 패널의 '상태' 선택지(KAN-114, 상태 카드를 대신한다). 거르기는 서버(A-11 status)가 한다.
// 시작 대기(uploaded)는 서버가 대기열에 자리가 나면 자동으로 시작하므로(KAN-96) 처리 중과 따로 센다
const FILTERS: { status: DocStatus; label: string; dot: string }[] = [
  { status: 'uploaded', label: '시작 대기', dot: 'bg-outline' },
  { status: 'processing', label: '처리 중', dot: 'bg-status-proc' },
  { status: 'in_review', label: '검토 대기', dot: 'bg-status-review' },
  { status: 'registered', label: '등록 완료', dot: 'bg-status-ok' },
  { status: 'rejected', label: '반려', dot: 'bg-on-surface-variant' },
  { status: 'failed', label: '실패', dot: 'bg-status-err' }
];
/** 주소의 status 값. 모르는 값이면 '전체'(null)로 본다 */
const asFilter = (v: string | null): DocStatus | null => FILTERS.find((f) => f.status === v)?.status ?? null;
// 분할 확인 대기 문서는 사람이 확인해야 움직이므로 자동 갱신 대상이 아니다
const hasActive = (p: DocumentPage | null) =>
  !!p?.items.some((d) => d.status === 'processing' || (d.status === 'uploaded' && d.plan_state !== 'proposed'));

export default function StatusPage() {
  const [params, setParams] = useSearchParams();
  const status = asFilter(params.get('status'));
  // 쪽 번호는 state로 두되 고른 상태에 묶는다. 상태가 바뀌면(필터·뒤로 가기) 1쪽부터 본다
  const [paging, setPaging] = useState<{ status: DocStatus | null; page: number }>({ status: null, page: 1 });
  const page = paging.status === status ? paging.page : 1;
  const setPage = (n: number) => setPaging({ status, page: n });
  const pickStatus = (s: DocStatus | null) => setParams(s ? { status: s } : {});
  // 업로드 창(KAN-114)은 주소 ?upload=1로 연다. 예전 /upload 주소와 다른 화면의 '새 문서 등록'이 이 주소로 온다
  const uploadOpen = params.get('upload') === '1';
  const setUpload = useCallback((open: boolean) => setParams((p) => {
    const next = new URLSearchParams(p);
    if (open) next.set('upload', '1');
    else next.delete('upload');
    return next;
  }), [setParams]);
  const closeUpload = useCallback(() => setUpload(false), [setUpload]);
  const [data, setData] = useState<DocumentPage | null>(null); // 표(고른 상태만)
  const [cardData, setCardData] = useState<DocumentPage | null>(null); // 필터 패널의 상태별 수(늘 전체)
  const [pendingSplit, setPendingSplit] = useState(0); // 분할 확인 대기 문서 수(A-11 plan_state=proposed의 total)
  const [error, setError] = useState<ShownError | null>(null);
  const [batch, setBatch] = useState<UploadBatchRef | null>(null); // 묶음 칩을 눌러 연 묶음(CR-006 A-27)
  const closeBatch = useCallback(() => setBatch(null), []);
  const navigate = useNavigate();

  // 마지막으로 보낸 목록 요청만 화면에 쓴다. 폴링·새로고침·처리 시작 뒤 다시 읽기가 겹치면 늦게 도착한 이전 응답이
  // 새 목록(처리 중)을 덮고 폴링까지 끄기 때문이다(ProposalReviewPage의 seq와 같은 방식)
  const seq = useRef(0);
  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      // 표는 고른 상태만 읽는다. 상태별 수는 늘 전체에서 세므로, 거를 때만 거르지 않은 1쪽을 따로 읽는다
      const [next, cards] = await Promise.all([
        listDocuments({ status: status ?? undefined, page, size: PAGE_SIZE }), // A-11
        status ? listDocuments({ size: PAGE_SIZE }) : Promise.resolve(null) // A-11
      ]);
      if (n !== seq.current) return;
      setData(next);
      setCardData(cards ?? next);
      setError(null);
    } catch (e) {
      if (n === seq.current) setError(asError(e));
    }
  }, [status, page]);
  // 분할 확인 대기 문서 수(A-11 plan_state=proposed의 total, 개수만 쓴다). 사람이 확인해야 바뀌므로 2초 폴링에는 싣지 않고
  // 첫 로드·새로고침·사용자의 작업 뒤에만 읽는다. 목록과 따로 두어 폴링 응답이 이 수의 갱신을 버리지 않게 한다
  const pendingSeq = useRef(0);
  const loadPending = useCallback(async () => {
    const n = ++pendingSeq.current;
    try {
      const pending = await listDocuments({ plan_state: 'proposed', size: 1 });
      if (n === pendingSeq.current) setPendingSplit(pending.total);
    } catch (e) {
      if (n === pendingSeq.current) setError(asError(e));
    }
  }, []);
  const reload = useCallback(() => Promise.all([load(), loadPending()]), [load, loadPending]);
  // 모두 올렸으면 창을 닫고 목록을 다시 읽는다(새 문서는 시작 대기로 보이고, 자동 갱신이 이어서 따라간다)
  const uploaded = useCallback(() => {
    closeUpload();
    void reload();
  }, [closeUpload, reload]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void loadPending(); }, [loadPending]);
  // 처리 중이거나 시작 대기(서버가 자동으로 시작한다, KAN-96)인 문서가 있는 동안만 다시 조회한다. (A-03을 문서마다 부르는 대신 목록으로 한 번에)
  // 끝난 상태로 걸러 봐도 상태별 수는 전체를 세므로 전체 쪽을 기준으로 삼고, 표에만 있는 처리 중 문서(전체 1쪽 밖)도 함께 본다
  const docs = data?.items ?? null;
  const cardDocs = cardData?.items ?? null;
  const polling = hasActive(cardData) || hasActive(data);
  usePolling(() => { void load(); }, POLL_MS, polling);

  // 처리를 요청 중인 줄(검토 건). 이중 클릭 방지는 상태 갱신보다 먼저 ref로 막고, 단추 비활성은 state로 그린다.
  // 다시 읽은 목록이 그 행의 새 상태를 보일 때까지 막는다(그 전에 다시 누르면 같은 문서에 A-02가 또 나가 409가 된다).
  // A-02는 문서 단위라 한 문서의 후보 줄이 모두 시작되지만, 줄마다 단추가 있으므로 키는 review_id다(눌린 줄만 '시작 중'으로 막는다).
  // 형제 줄을 이어서 누르면 서버가 409 INVALID_STATE를 주고, 아래에서 오류 없이 목록만 다시 읽는다
  const starting = useRef(new Set<string>());
  const [startingIds, setStartingIds] = useState<ReadonlySet<string>>(new Set());
  async function process(d: DocumentView) {
    if (starting.current.has(d.review_id)) return;
    starting.current.add(d.review_id);
    setStartingIds(new Set(starting.current));
    try {
      await processDocument(d.doc_id); // A-02: 문서 단위. uploaded면 처리 시작, failed면 실패한 노드부터 다시 실행. 판단은 서버(409·429)
      await reload();
    } catch (e) {
      const err = asError(e);
      // 자동 시작(KAN-96)이나 다른 화면이 먼저 시작했으면 409다. 다시 읽은 목록이 새 상태를 보이므로 오류로 띄우지 않는다
      if (err.code === 'INVALID_STATE') await reload();
      else if (err.code === 'SPLIT_CONFIRM_REQUIRED') {
        // 분할 확인 대기 문서다. 다시 읽은 목록이 줄에 '분할 확인'을 보이므로, 서버 문장만 남긴다
        await reload();
        setError(err);
      } else setError(err);
    } finally {
      starting.current.delete(d.review_id);
      setStartingIds(new Set(starting.current));
    }
  }

  const list = docs ?? [];
  const shown = list.length;
  const total = data?.total ?? 0; // 표의 수(고른 상태)
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  // 상태별 수는 전체 문서 기준. 전체 수는 서버 total, 상태별 수는 계약에 없어 이 쪽에서 센다(쪽이 나뉘면 그렇다고 알린다)
  const cardList = cardDocs ?? [];
  const cardShown = cardList.length;
  const cardTotal = cardData?.total ?? 0;
  const facet: FacetOption<DocStatus>[] = [
    { value: null, label: '전체', count: cardDocs ? cardTotal : null },
    ...FILTERS.map((f) => ({ value: f.status, label: f.label, dot: f.dot, count: cardDocs ? cardList.filter((d) => d.status === f.status).length : null }))
  ];

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <div className="flex flex-col gap-space-md">
        <PageHeader title="처리 현황" sub="문서별 처리 상태를 보고, 필요한 문서를 처리하거나 검토합니다.">
          <button type="button" onClick={() => void reload()} className={btnClass('soft')}>
            <Icon name="sync" size={16} className="text-primary" /><span>새로고침</span>
          </button>
          <button type="button" onClick={() => setUpload(true)} className={btnClass('primary')}>
            <Icon name="add" size={16} /><span>문서 업로드</span>
          </button>
        </PageHeader>
      </div>

      <ErrorBanner error={error} />
      {pendingSplit > 0 && (
        <p role="status" className="flex items-center gap-space-xs font-body-md text-body-md text-status-review">
          <Icon name="call_split" size={18} />분할 확인이 필요한 문서 {pendingSplit}건 · 확인하기 전에는 처리하지 않습니다
        </p>
      )}

      <div className="flex flex-col md:flex-row bg-surface-container-lowest rounded shadow-sm overflow-hidden">
        <FacetPanel>
          <FacetRadioGroup legend="상태" options={facet} value={status} onChange={pickStatus} />
          {cardTotal > cardShown && (
            <p className="flex items-start gap-space-xs font-body-sm text-body-sm text-on-surface-variant">
              <Icon name="info" size={16} className="text-status-proc shrink-0" />
              {status
                ? `상태별 수는 최근 올린 ${cardShown}건 기준입니다(전체 ${cardTotal}건)`
                : `상태별 수는 이 쪽(${cardShown}건) 기준입니다. 전체 ${cardTotal}건은 표에서 쪽을 넘겨 보세요`}
            </p>
          )}
        </FacetPanel>
        <div className="flex-1 min-w-0 flex flex-col">
          <div className="p-space-md bg-surface-container-low flex flex-wrap items-center justify-between gap-space-sm">
            <div className="flex items-center gap-space-sm">
              <Icon name="table_chart" className="text-on-surface-variant" />
              <span className="font-headline-sm text-headline-sm text-on-surface">문서 처리 대기열</span>
              <span className="px-space-xs py-0.5 rounded bg-surface-container font-label-sm text-label-sm text-outline">총 {total}건</span>
            </div>
            <div className="flex items-center gap-space-xs text-on-surface-variant font-label-sm text-label-sm">
              <span className={`inline-block w-2 h-2 rounded-full ${polling ? 'bg-status-ok animate-pulse' : 'bg-outline'}`} />
              <span>{polling ? `자동 갱신 중: ${POLL_MS / 1000}초마다` : '처리 중인 문서 없음'}</span>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="bg-slate-sunk text-outline uppercase font-label-md text-label-md">
                  <th className="py-space-sm px-space-md font-semibold">문서</th>
                  <th className="py-space-sm px-space-md font-semibold">파일명</th>
                  <th className="py-space-sm px-space-md font-semibold w-64">진행 상태 ({TOTAL} STAGES)</th>
                  <th className="py-space-sm px-space-md font-semibold">현재 단계</th>
                  <th className="py-space-sm px-space-md font-semibold text-center">상태</th>
                  <th className="py-space-sm px-space-md font-semibold">업로드 일시</th>
                  <th className="py-space-sm px-space-md font-semibold text-right">작업</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-container text-body-md font-body-md">
                {!docs && <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
                {docs?.length === 0 && (
                  <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">
                    {status ? (
                      <span className="inline-flex items-center gap-space-sm flex-wrap justify-center">
                        이 상태의 문서가 없습니다
                        <Button variant="secondary" icon="filter_alt_off" onClick={() => pickStatus(null)}>전체 보기</Button>
                      </span>
                    ) : '올린 문서가 없습니다.'}
                  </td></tr>
                )}
                {list.map((d) => {
                  const r = ROW[d.status];
                  const [title, sub] = detail(d);
                  const [stageText, pct] = progress(d);
                  return (
                    <tr key={d.review_id} className={`hover:bg-slate-bg transition-colors ${r.rowCls}`}>
                      <td className="py-space-md px-space-md font-tabular-data text-on-surface font-semibold">
                        <div className="flex items-center gap-space-xs"><Icon name={r.icon} size={16} className={r.iconCls} /><span>{d.doc_no}</span></div>
                        <span className="font-label-sm text-label-sm text-outline font-normal">{d.review_no}</span>
                      </td>
                      <td className="py-space-md px-space-md">
                        <div className="flex flex-col">
                          <div className="flex items-center gap-space-xs flex-wrap">
                            <span className="font-body-md-bold text-body-md-bold text-on-surface">{d.filename}</span>
                            <CandidateTag candidate={d.candidate} />
                          </div>
                          {d.relative_path && <span className="font-tabular-data text-label-sm text-on-surface-variant break-all">{d.relative_path}</span>}
                          <span className="font-label-sm text-label-sm text-outline">{d.supplier ?? '사내 문서'}{d.supplier_part_no ? ` · ${d.supplier_part_no}` : ''}</span>
                          {d.batch && (
                            <button type="button" onClick={() => setBatch(d.batch)} title="묶음 보기"
                              className="self-start mt-0.5 inline-flex items-center gap-1 px-space-xs py-0.5 rounded bg-surface-container text-on-surface-variant hover:text-primary hover:bg-surface-container-high transition-colors font-label-sm text-label-sm">
                              <Icon name={d.batch.kind === 'archive' ? 'folder_zip' : 'folder'} size={12} /><span>{d.batch.filename}</span>
                            </button>
                          )}
                        </div>
                      </td>
                      <td className="py-space-md px-space-md">
                        <div className="flex flex-col gap-space-xs">
                          <div className="flex items-center justify-between font-label-sm text-label-sm">
                            <span className={`font-semibold ${r.tone}`}>{stageText}</span>
                            <span className={`font-tabular-data ${d.status === 'processing' ? 'text-outline' : r.tone}`}>{pct}</span>
                          </div>
                          <StageBar stages={d.stages} status={d.status} />
                        </div>
                      </td>
                      <td className="py-space-md px-space-md">
                        <div className="flex flex-col">
                          <span className={`font-body-md-bold flex items-center gap-space-xs ${r.tone}`}>
                            {d.status === 'processing' && <Icon name="refresh" size={16} className="animate-spin" />}{title}
                          </span>
                          <span className={`font-label-sm text-label-sm ${d.status === 'failed' ? 'text-status-err' : 'text-outline'}`}>{sub}</span>
                        </div>
                      </td>
                      <td className="py-space-md px-space-md text-center"><StatusChip status={d.status} /></td>
                      <td className="py-space-md px-space-md font-tabular-data text-on-surface-variant text-label-md whitespace-nowrap">{formatDate(d.uploaded_at)}</td>
                      <td className="py-space-md px-space-md text-right whitespace-nowrap">
                        {d.source_kind !== null && (
                          <DownloadButton label={`${d.filename} 원본 내려받기`} className="mr-space-xs align-middle" fetcher={() => downloadDocumentSource(d.doc_id)} />
                        )}
                        {d.status === 'in_review' && (
                          <button type="button" onClick={() => navigate(reviewPath(d.review_id))}
                            className="inline-flex items-center gap-space-xs px-space-md py-1 rounded bg-primary-container text-on-primary hover:bg-primary transition-all font-body-md-bold text-body-md-bold shadow-sm">
                            <Icon name="rule" size={16} /><span>검토하기</span>
                          </button>
                        )}
                        {d.plan_state === 'proposed' && (
                          <>
                            <span className="inline-flex items-center gap-1 px-space-xs py-0.5 mr-space-xs rounded bg-status-review-soft text-status-review font-label-sm text-label-sm font-semibold">
                              <Icon name="call_split" size={12} />분할 확인 필요
                            </span>
                            <Link to={splitPath(d.doc_id)} className={btnClass('primary')}><Icon name="rule" size={16} /><span>분할 확인</span></Link>
                          </>
                        )}
                        {d.status === 'uploaded' && d.plan_state !== 'proposed' && (
                          <button type="button" onClick={() => void process(d)} disabled={startingIds.has(d.review_id)}
                            className="inline-flex items-center gap-space-xs px-space-sm py-1 rounded bg-primary text-on-primary hover:bg-primary-container transition-colors font-body-sm text-body-sm shadow-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed">
                            <Icon name="play_arrow" size={14} /><span>이 문서 처리</span>
                          </button>
                        )}
                        {d.status === 'failed' && d.plan_state !== 'proposed' && (
                          <button type="button" onClick={() => void process(d)} disabled={startingIds.has(d.review_id)}
                            className="inline-flex items-center gap-space-xs px-space-sm py-1 rounded bg-error-container text-on-error-container hover:bg-error hover:text-on-error transition-colors font-body-sm text-body-sm shadow-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed">
                            <Icon name="replay" size={14} /><span>다시 처리</span>
                          </button>
                        )}
                        {(d.status === 'registered' || d.status === 'rejected') && <Link to={reviewPath(d.review_id)} className="inline-flex items-center gap-space-xs px-space-sm py-1 mr-space-xs rounded bg-surface-container-low text-on-surface-variant hover:text-primary transition-colors font-body-sm text-body-sm font-medium"><Icon name="history" size={14} /><span>이력</span></Link>}
                        {d.status === 'registered' && d.part_no && (
                          <Link to={partPath(d.part_no)}
                            className="inline-flex items-center gap-space-xs px-space-sm py-1 rounded bg-surface-container-low text-primary hover:text-on-primary hover:bg-primary transition-colors font-body-sm text-body-sm font-medium">
                            <Icon name="dataset" size={14} /><span>부품 보기</span>
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="p-space-md bg-surface-container-lowest flex items-center justify-between gap-space-md">
            <span className="font-label-sm text-label-sm text-outline">표시 중: {shown} / {total} 문서</span>
            {data && data.total > data.size && (
              <nav aria-label="쪽 이동" className="flex items-center gap-space-sm">
                <Button variant="secondary" icon="chevron_left" disabled={data.page <= 1} onClick={() => setPage(data.page - 1)}>이전</Button>
                <span className="font-tabular-data text-on-surface-variant">{data.page} / {pages}</span>
                <Button variant="secondary" icon="chevron_right" disabled={data.page >= pages} onClick={() => setPage(data.page + 1)}>다음</Button>
              </nav>
            )}
          </div>
        </div>
      </div>
      {batch && <BatchModal batch={batch} onClose={closeBatch} />}
      {uploadOpen && <UploadModal onClose={closeUpload} onUploaded={uploaded} />}
    </div>
  );
}
