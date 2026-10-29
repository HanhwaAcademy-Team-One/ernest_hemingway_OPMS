import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { listDocuments, processDocument } from '../api/client.js';
import { ErrorBanner, Icon, STAGE_LABELS, STAGE_ORDER, StageBar, StatusChip, btnClass, formatDate, usePolling } from '../components/ui.jsx';

const REJECT_LABELS = { DUPLICATE: '기존 제품과 중복', LOW_QUALITY: '문서 품질이 낮아 추출 불가', NOT_PRODUCT: '제품 문서가 아님', OTHER: '기타' };
const POLL_MS = 2000;

const ROW = {
  processing: { icon: 'draft', iconCls: 'text-primary', rowCls: '', tone: 'text-status-proc' },
  uploaded: { icon: 'draft', iconCls: 'text-primary', rowCls: '', tone: 'text-status-proc' },
  failed: { icon: 'error_outline', iconCls: 'text-status-err', rowCls: 'bg-status-err-soft/10', tone: 'text-status-err' },
  review: { icon: 'assignment_turned_in', iconCls: 'text-status-review', rowCls: 'bg-status-review-soft/20', tone: 'text-status-review' },
  rejected: { icon: 'block', iconCls: 'text-status-err', rowCls: '', tone: 'text-status-err' },
  registered: { icon: 'verified', iconCls: 'text-status-ok', rowCls: '', tone: 'text-status-ok' }
};

function detail(d) {
  const n = STAGE_ORDER.indexOf(d.current_stage) + 1;
  switch (d.status) {
    case 'processing': return [`${n}/5 ${STAGE_LABELS[d.current_stage]} 중`, '처리 중인 단계는 2초마다 갱신됩니다'];
    case 'uploaded': return ['처리 대기', '처리 요청 전입니다'];
    case 'failed': return [`${n}/5 ${STAGE_LABELS[d.current_stage]} 실패`, `"${d.error?.message}"`];
    case 'review': return ['5/5 추출 및 매핑 완료', '검토 화면에서 확인 후 승인하세요'];
    case 'rejected': return ['반려됨', `사유: ${REJECT_LABELS[d.error?.code] || d.error?.code}${d.error?.message ? ` · ${d.error.message}` : ''}`];
    default: return ['5/5 등록 완료', d.product_id ? `제품 ${d.product_id}로 등록됨` : ''];
  }
}

function progress(d) {
  const done = d.stages.filter((s) => s.state === 'done').length;
  if (d.status === 'failed') return [`Stage ${done + 1} / 5 (중단)`, 'FAIL'];
  if (d.status === 'review') return ['Stage 5 / 5 (검토 필요)', '100%'];
  if (d.status === 'registered' || d.status === 'rejected') return ['Stage 5 / 5 (완료)', '100%'];
  return [`Stage ${Math.min(done + 1, 5)} / 5`, `${done * 20}%`];
}

const METRICS = [
  { key: 'all', label: '전체 문서', icon: 'folder_open', tone: 'text-on-surface', bar: 'bg-primary', soft: 'bg-surface-container', unit: '건' },
  { key: 'processing', label: '처리 중', icon: 'autorenew', tone: 'text-status-proc', bar: 'bg-status-proc', soft: 'bg-status-proc-soft', unit: '자동 진행' },
  { key: 'review', label: '검토 대기', icon: 'assignment_late', tone: 'text-status-review', bar: 'bg-status-review', soft: 'bg-status-review-soft', unit: '검토 필요' },
  { key: 'registered', label: '등록 완료', icon: 'check_circle', tone: 'text-status-ok', bar: 'bg-status-ok', soft: 'bg-status-ok-soft', unit: '제품 등록' },
  { key: 'failed', label: '실패 · 반려', icon: 'error', tone: 'text-status-err', bar: 'bg-status-err', soft: 'bg-status-err-soft', unit: '확인 필요' }
];

export default function StatusPage() {
  const [docs, setDocs] = useState(null);
  const [error, setError] = useState(null);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    try {
      const { items } = await listDocuments({ size: 200 }); // A-11
      setDocs(items);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  // 처리 중인 문서가 있는 동안만 다시 조회한다. (A-03을 문서마다 부르는 대신 목록으로 한 번에)
  const polling = !!docs?.some((d) => d.status === 'processing');
  usePolling(load, POLL_MS, polling);

  async function retry(d) {
    try {
      await processDocument(d.document_id, d.error?.stage); // A-02 다시 처리
      load();
    } catch (e) {
      setError(e);
    }
  }

  const total = docs?.length || 0;
  const count = {
    all: total,
    processing: docs?.filter((d) => d.status === 'processing' || d.status === 'uploaded').length || 0,
    review: docs?.filter((d) => d.status === 'review').length || 0,
    registered: docs?.filter((d) => d.status === 'registered').length || 0,
    failed: docs?.filter((d) => d.status === 'failed' || d.status === 'rejected').length || 0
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
              <span className="font-label-sm text-label-sm text-outline">문서별 5단계 진행 상태</span>
            </div>
          </div>
          <div className="flex items-center gap-space-sm">
            <button type="button" onClick={load} className={btnClass('soft')}>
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
          <div className="flex-1 grid grid-cols-5 gap-space-xs">
            {[['업로드', 'Raw Ingest'], ['문서 파싱', 'Parse'], ['속성 추출', 'Extraction'], ['온톨로지 매핑', 'Mapping'], ['검증', 'Validation']].map(([k, en], i) => (
              <div key={k} className="flex flex-col items-center text-center p-space-xs rounded bg-surface-container-low min-w-0">
                <span className="font-label-sm text-label-sm font-semibold text-on-surface truncate">{String(i + 1).padStart(2, '0')} {k}</span>
                <span className="font-tabular-data text-label-sm text-outline truncate">{en}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-5 gap-space-md">
        {METRICS.map((m, i) => (
          <div key={m.key} className={`p-space-md rounded bg-surface-container-lowest shadow-sm flex flex-col justify-between ${i === 4 ? 'col-span-2 md:col-span-1' : ''}`}>
            <div className={`flex items-center justify-between ${m.key === 'all' ? 'text-on-surface-variant' : m.tone}`}>
              <span className="font-label-sm text-label-sm uppercase font-semibold">{m.label}</span>
              <Icon name={m.icon} className={m.key === 'processing' && count.processing ? 'animate-spin' : ''} />
            </div>
            <div className="flex items-baseline gap-space-xs mt-space-sm">
              <span className={`font-headline-lg text-headline-lg font-bold font-tabular-data ${m.tone}`}>{docs ? count[m.key] : '-'}</span>
              <span className={`font-body-sm text-body-sm ${m.key === 'all' ? 'text-outline' : m.tone}`}>{m.unit}</span>
            </div>
            <div className={`w-full h-1 rounded mt-space-sm overflow-hidden ${m.soft}`}>
              <div className={`h-full ${m.bar}`} style={{ width: total ? `${(count[m.key] / total) * 100}%` : 0 }} />
            </div>
          </div>
        ))}
      </div>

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
                <th className="py-space-sm px-space-md font-semibold">문서 ID</th>
                <th className="py-space-sm px-space-md font-semibold">파일명</th>
                <th className="py-space-sm px-space-md font-semibold w-64">진행 상태 (5 STAGES)</th>
                <th className="py-space-sm px-space-md font-semibold">현재 단계</th>
                <th className="py-space-sm px-space-md font-semibold text-center">상태</th>
                <th className="py-space-sm px-space-md font-semibold">업로드 일시</th>
                <th className="py-space-sm px-space-md font-semibold text-right">작업</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-container text-body-md font-body-md">
              {!docs && <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
              {docs?.length === 0 && <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">올린 문서가 없습니다.</td></tr>}
              {docs?.map((d) => {
                const r = ROW[d.status] || ROW.processing;
                const [title, sub] = detail(d);
                const [stageText, pct] = progress(d);
                return (
                  <tr key={d.document_id} className={`hover:bg-slate-bg transition-colors ${r.rowCls}`}>
                    <td className="py-space-md px-space-md font-tabular-data text-on-surface font-semibold">
                      <div className="flex items-center gap-space-xs"><Icon name={r.icon} size={16} className={r.iconCls} /><span>{d.document_id}</span></div>
                    </td>
                    <td className="py-space-md px-space-md"><span className="font-body-md-bold text-body-md-bold text-on-surface">{d.file_name}</span></td>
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
                    <td className="py-space-md px-space-md font-tabular-data text-on-surface-variant text-label-md whitespace-nowrap">{formatDate(d.created_at)}</td>
                    <td className="py-space-md px-space-md text-right whitespace-nowrap">
                      {d.status === 'review' && (
                        <button type="button" onClick={() => navigate(`/review/${d.draft_id}`)}
                          className="inline-flex items-center gap-space-xs px-space-md py-1 rounded bg-primary-container text-on-primary hover:bg-primary transition-all font-body-md-bold text-body-md-bold shadow-sm">
                          <Icon name="rule" size={16} /><span>검토하기</span>
                        </button>
                      )}
                      {d.status === 'failed' && (
                        <button type="button" onClick={() => retry(d)}
                          className="inline-flex items-center gap-space-xs px-space-sm py-1 rounded bg-error-container text-on-error-container hover:bg-error hover:text-on-error transition-colors font-body-sm text-body-sm shadow-sm font-semibold">
                          <Icon name="replay" size={14} /><span>다시 처리</span>
                        </button>
                      )}
                      {d.status === 'registered' && (
                        <Link to={`/products/${d.product_id}`}
                          className="inline-flex items-center gap-space-xs px-space-sm py-1 rounded bg-surface-container-low text-primary hover:text-on-primary hover:bg-primary transition-colors font-body-sm text-body-sm font-medium">
                          <Icon name="dataset" size={14} /><span>제품 보기</span>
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
          <span className="font-label-sm text-label-sm text-outline">표시 중: {total} / {total} 문서</span>
        </div>
      </div>
    </div>
  );
}
