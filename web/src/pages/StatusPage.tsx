import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { downloadDocumentSource, listDocuments, processDocument } from '../api/client';
import type { DocumentPage, DocumentView, UploadBatchRef } from '../contract.gen';
import {
  Button, DownloadButton, ErrorBanner, Icon, STAGE_LABELS, STAGE_ORDER, StageBar, StatusChip, asError, btnClass, formatDate, usePolling, type ShownError
} from '../components/ui';
import { partPath, reviewPath } from '../lib/paths';
import BatchModal from './BatchModal';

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

type MetricKey = 'all' | 'waiting' | 'processing' | 'review' | 'registered' | 'failed';
const METRICS: { key: MetricKey; label: string; icon: string; tone: string; head?: string; bar: string; soft: string; unit: string }[] = [
  { key: 'all', label: '전체 문서', icon: 'folder_open', tone: 'text-on-surface', head: 'text-on-surface-variant', bar: 'bg-primary', soft: 'bg-surface-container', unit: '건' },
  // 처리 요청 전(uploaded). 대기열에 자리가 나면 서버가 자동으로 시작하므로(KAN-96) 처리 중과 따로 센다
  { key: 'waiting', label: '시작 대기', icon: 'hourglass_empty', tone: 'text-outline', head: 'text-on-surface-variant', bar: 'bg-outline', soft: 'bg-slate-sunk', unit: '대기열' },
  { key: 'processing', label: '처리 중', icon: 'autorenew', tone: 'text-status-proc', bar: 'bg-status-proc', soft: 'bg-status-proc-soft', unit: '자동 진행' },
  { key: 'review', label: '검토 대기', icon: 'assignment_late', tone: 'text-status-review', bar: 'bg-status-review', soft: 'bg-status-review-soft', unit: '검토 필요' },
  { key: 'registered', label: '등록 완료', icon: 'check_circle', tone: 'text-status-ok', bar: 'bg-status-ok', soft: 'bg-status-ok-soft', unit: '부품 등록' },
  { key: 'failed', label: '실패 · 반려', icon: 'error', tone: 'text-status-err', bar: 'bg-status-err', soft: 'bg-status-err-soft', unit: '확인 필요' }
];

export default function StatusPage() {
  const [data, setData] = useState<DocumentPage | null>(null);
  const [page, setPage] = useState(1);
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
      const next = await listDocuments({ page, size: PAGE_SIZE }); // A-11
      if (n !== seq.current) return;
      setData(next);
      setError(null);
    } catch (e) {
      if (n === seq.current) setError(asError(e));
    }
  }, [page]);
  useEffect(() => { void load(); }, [load]);
  // 처리 중이거나 시작 대기(서버가 자동으로 시작한다, KAN-96)인 문서가 있는 동안만 다시 조회한다. (A-03을 문서마다 부르는 대신 목록으로 한 번에)
  const docs = data?.items ?? null;
  const polling = !!docs?.some((d) => d.status === 'processing' || d.status === 'uploaded');
  usePolling(() => { void load(); }, POLL_MS, polling);

  // 처리를 요청 중인 문서. 이중 클릭 방지는 상태 갱신보다 먼저 ref로 막고, 단추 비활성은 state로 그린다.
  // 다시 읽은 목록이 그 행의 새 상태를 보일 때까지 막는다(그 전에 다시 누르면 같은 문서에 A-02가 또 나가 409가 된다)
  const starting = useRef(new Set<string>());
  const [startingIds, setStartingIds] = useState<ReadonlySet<string>>(new Set());
  async function process(d: DocumentView) {
    if (starting.current.has(d.doc_id)) return;
    starting.current.add(d.doc_id);
    setStartingIds(new Set(starting.current));
    try {
      await processDocument(d.doc_id); // A-02: uploaded면 처리 시작, failed면 실패한 노드부터 다시 실행. 판단은 서버(409·429)
      await load();
    } catch (e) {
      const err = asError(e);
      // 자동 시작(KAN-96)이나 다른 화면이 먼저 시작했으면 409다. 다시 읽은 목록이 새 상태를 보이므로 오류로 띄우지 않는다
      if (err.code === 'INVALID_STATE') await load();
      else setError(err);
    } finally {
      starting.current.delete(d.doc_id);
      setStartingIds(new Set(starting.current));
    }
  }

  const list = docs ?? [];
  const shown = list.length;
  const total = data?.total ?? 0; // 전체 문서 수는 서버 total. 상태별 수는 계약에 없어 이 쪽에서 센다(쪽이 나뉘면 그렇다고 알린다)
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  const has = (...s: DocStatus[]) => list.filter((d) => s.includes(d.status)).length;
  const count: Record<MetricKey, number> = {
    all: total,
    waiting: has('uploaded'),
    processing: has('processing'),
    review: has('in_review', 'needs_review'),
    registered: has('registered'),
    failed: has('failed', 'rejected')
  };

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <div className="flex flex-col gap-space-md">
        <div className="flex flex-wrap items-center justify-between gap-space-md">
          <div className="flex flex-col gap-space-xs">
            <div className="flex items-center gap-space-sm">
              <span className="font-label-sm text-label-sm uppercase tracking-wider px-space-xs py-0.5 rounded bg-surface-container-high text-primary font-bold">STAGE S-02</span>
              <span className="font-label-md text-label-md text-on-surface-variant">PIPELINE MONITOR</span>
            </div>
            <div className="flex items-baseline gap-space-sm flex-wrap">
              <h1 className="font-headline-lg text-headline-lg text-on-surface">처리 현황</h1>
              <span className="font-label-sm text-label-sm text-outline">문서별 {TOTAL}단계 진행 상태</span>
            </div>
          </div>
          <div className="flex items-center gap-space-sm">
            <button type="button" onClick={() => void load()} className={btnClass('soft')}>
              <Icon name="sync" size={16} className="text-primary" /><span>새로고침</span>
            </button>
            <Link to="/upload" className={btnClass('primary')}><Icon name="upload_file" size={16} /><span>문서 더 올리기</span></Link>
          </div>
        </div>

        <div className="w-full bg-surface-container-lowest p-space-md rounded shadow-sm flex flex-col md:flex-row items-stretch md:items-center justify-between gap-space-md">
          <div className="flex items-center gap-space-sm">
            <Icon name="account_tree" className="text-primary" size={20} />
            <span className="font-label-sm text-label-sm font-semibold uppercase tracking-wider text-on-surface">Standard Pipeline</span>
          </div>
          <div className="flex-1 grid grid-cols-4 md:grid-cols-8 gap-space-xs">
            {STAGE_ORDER.map((s, i) => (
              <div key={s} className="flex flex-col items-center text-center p-space-xs rounded bg-surface-container-low min-w-0">
                <span className="font-label-sm text-label-sm font-semibold text-on-surface truncate max-w-full">{String(i + 1).padStart(2, '0')} {STAGE_LABELS[s]}</span>
                <span className="font-tabular-data text-label-sm text-outline truncate max-w-full">{s}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-space-md">
        {METRICS.map((m) => (
          <div key={m.key} className="p-space-md rounded bg-surface-container-lowest shadow-sm flex flex-col justify-between">
            <div className={`flex items-center justify-between ${m.head ?? m.tone}`}>
              <span className="font-label-sm text-label-sm uppercase font-semibold">{m.label}</span>
              <Icon name={m.icon} className={m.key === 'processing' && count.processing ? 'animate-spin' : ''} />
            </div>
            <div className="flex items-baseline gap-space-xs mt-space-sm">
              <span className={`font-headline-lg text-headline-lg font-bold font-tabular-data ${m.tone}`}>{docs ? count[m.key] : '-'}</span>
              <span className={`font-body-sm text-body-sm ${m.key === 'all' ? 'text-outline' : m.tone}`}>{m.unit}</span>
            </div>
            <div className={`w-full h-1 rounded mt-space-sm overflow-hidden ${m.soft}`}>
              <div className={`h-full ${m.bar}`} style={{ width: shown ? `${(m.key === 'all' ? 1 : count[m.key] / shown) * 100}%` : 0 }} />
            </div>
          </div>
        ))}
      </div>
      {total > shown && (
        <p className="-mt-space-sm flex items-center gap-space-xs font-body-sm text-body-sm text-on-surface-variant">
          <Icon name="info" size={16} className="text-status-proc" />
          상태별 수는 이 쪽({shown}건) 기준입니다. 전체 {total}건은 아래에서 쪽을 넘겨 보세요
        </p>
      )}

      <ErrorBanner error={error} />

      <div className="flex flex-col bg-surface-container-lowest rounded shadow-sm overflow-hidden">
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
              {docs?.length === 0 && <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">올린 문서가 없습니다.</td></tr>}
              {list.map((d) => {
                const r = ROW[d.status];
                const [title, sub] = detail(d);
                const [stageText, pct] = progress(d);
                return (
                  <tr key={d.doc_id} className={`hover:bg-slate-bg transition-colors ${r.rowCls}`}>
                    <td className="py-space-md px-space-md font-tabular-data text-on-surface font-semibold">
                      <div className="flex items-center gap-space-xs"><Icon name={r.icon} size={16} className={r.iconCls} /><span>{d.doc_no}</span></div>
                      <span className="font-label-sm text-label-sm text-outline font-normal">{d.review_no}</span>
                    </td>
                    <td className="py-space-md px-space-md">
                      <div className="flex flex-col">
                        <span className="font-body-md-bold text-body-md-bold text-on-surface">{d.filename}</span>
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
                      {d.status === 'uploaded' && (
                        <button type="button" onClick={() => void process(d)} disabled={startingIds.has(d.doc_id)}
                          className="inline-flex items-center gap-space-xs px-space-sm py-1 rounded bg-primary text-on-primary hover:bg-primary-container transition-colors font-body-sm text-body-sm shadow-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed">
                          <Icon name="play_arrow" size={14} /><span>처리 시작</span>
                        </button>
                      )}
                      {d.status === 'failed' && (
                        <button type="button" onClick={() => void process(d)} disabled={startingIds.has(d.doc_id)}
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
      {batch && <BatchModal batch={batch} onClose={closeBatch} />}
    </div>
  );
}
