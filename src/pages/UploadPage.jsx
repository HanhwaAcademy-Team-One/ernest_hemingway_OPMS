import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { processDocument, uploadDocument } from '../api/client.js';
import { Button, ErrorBanner, Icon, PageHeader, formatSize, useToast } from '../components/ui.jsx';

const ALLOWED = ['pdf', 'xlsx', 'xls', 'csv'];
const TYPE_ERROR = '지원하지 않는 형식입니다. PDF, XLSX, XLS, CSV 파일만 올릴 수 있어요.';
const TYPES = {
  pdf: { label: 'PDF / 사양서', icon: 'picture_as_pdf', cls: 'bg-error/10 text-error' },
  xlsx: { label: 'XLSX / 스펙시트', icon: 'table_chart', cls: 'bg-status-ok/10 text-status-ok' },
  xls: { label: 'XLS / 스펙시트', icon: 'table_chart', cls: 'bg-status-ok/10 text-status-ok' },
  csv: { label: 'CSV / BOM', icon: 'csv', cls: 'bg-status-proc/10 text-status-proc' }
};

// 실제 파일이 없어도 흐름을 볼 수 있게 넣어 두는 예시 파일
const SAMPLES = [
  ['HP-3000_사양서.pdf', 2516582],
  ['MV-50_밸브_스펙.xlsx', 88064],
  ['조립도면.dwg', 5347737]
];
const fakeFile = ([name, size]) => new File([new Uint8Array(Math.min(size, 1024))], name);

const GUIDES = [
  { icon: 'picture_as_pdf', color: 'text-primary', title: 'PDF 카탈로그 및 사양서', desc: '정격값, 치수 표에서 속성을 추출합니다' },
  { icon: 'table_chart', color: 'text-tertiary', title: 'Excel / CSV 스펙시트', desc: 'BOM 행과 속성 열을 읽습니다' },
  { icon: 'verified_user', color: 'text-secondary', title: '형식 사전 확인', desc: '지원하지 않는 형식은 올리기 전에 제외합니다' }
];
const STEPS = ['문서 수집 & 형식 확인', '파싱 · 속성 추출', '온톨로지 매핑 · 검증', '검토 대기열 전달'];

function checkFile(file, size) {
  const ext = file.name.split('.').pop().toLowerCase();
  const ok = ALLOWED.includes(ext);
  return { file, ext, size: size ?? file.size, ok, err: ok ? null : TYPE_ERROR };
}

export default function UploadPage() {
  const [files, setFiles] = useState(() => SAMPLES.map((s) => checkFile(fakeFile(s), s[1])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const input = useRef(null);
  const navigate = useNavigate();
  const toast = useToast();

  const add = (list) => setFiles((prev) => [...prev, ...Array.from(list).map((f) => checkFile(f))]);
  const okFiles = files.filter((f) => f.ok);
  const badFiles = files.filter((f) => !f.ok);
  const sum = (list) => formatSize(list.reduce((s, f) => s + f.size, 0));

  async function start() {
    setBusy(true);
    setError(null);
    try {
      for (const f of okFiles) {
        const doc = await uploadDocument(f.file); // A-01
        await processDocument(doc.document_id); // A-02
      }
      toast(`${okFiles.length}개 문서를 올리고 처리를 시작했습니다`);
      navigate('/documents');
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col w-full gap-space-lg">
      <PageHeader tag="S-01" eyebrow="Ontology Parsing Pipeline" title="문서 업로드 & 사양 자동 추출"
        sub="제품 사양서(PDF), 스펙시트(Excel/CSV), BOM 파일을 올리면 속성을 추출해 온톨로지에 매핑합니다." />

      <div className="grid grid-cols-1 md:grid-cols-3 gap-space-md">
        {GUIDES.map((g) => (
          <div key={g.title} className="flex items-start gap-space-md bg-surface-container-lowest p-space-md rounded-lg shadow-sm">
            <div className={`w-9 h-9 rounded bg-surface-container flex items-center justify-center shrink-0 ${g.color}`}><Icon name={g.icon} size={20} /></div>
            <div className="flex flex-col min-w-0">
              <span className="font-body-md-bold text-body-md-bold text-on-surface">{g.title}</span>
              <span className="font-body-sm text-body-sm text-on-surface-variant">{g.desc}</span>
            </div>
          </div>
        ))}
      </div>

      <ErrorBanner error={error} />

      <div className="relative bg-surface-container-lowest rounded-xl shadow-sm p-space-xl overflow-hidden flex flex-col items-center justify-center text-center">
        <div className="absolute inset-0 opacity-[0.05] pointer-events-none" style={{ backgroundImage: 'radial-gradient(#737686 1px, transparent 1px)', backgroundSize: '16px 16px' }} />
        <div
          className={`relative w-full max-w-4xl py-space-xl px-space-lg rounded-xl transition-all duration-200 flex flex-col items-center justify-center group border-[1.5px] border-dashed ${dragOver ? 'bg-status-proc-soft border-primary' : 'bg-slate-sunk/60 border-slate-line hover:bg-surface-container-low/70'}`}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => { e.preventDefault(); setDragOver(false); add(e.dataTransfer.files); }}>
          <div className="relative mb-space-md flex items-center justify-center">
            <div className="w-20 h-20 rounded-full bg-surface-container-lowest flex items-center justify-center shadow-md group-hover:scale-105 transition-transform duration-200">
              <Icon name="cloud_upload" className="text-primary" size={38} />
            </div>
            <div className="absolute -right-2 -bottom-1 w-8 h-8 rounded-full bg-primary-container text-on-primary-container flex items-center justify-center shadow-sm">
              <Icon name="document_scanner" />
            </div>
          </div>
          <h2 className="font-headline-md text-headline-md text-on-surface mb-space-xs">파일을 끌어다 놓거나 선택하세요</h2>
          <p className="font-body-md text-body-md text-on-surface-variant max-w-md mb-space-lg">
            파일 이름에 HP-3000이 들어가면 펌프, 그 밖에는 밸브 예시 결과가 나옵니다 (가짜 API).
          </p>
          <div className="flex flex-wrap items-center justify-center gap-space-xs mb-space-lg">
            {[['bg-error', 'PDF', '사양서'], ['bg-status-ok', 'XLSX / XLS', '스펙시트'], ['bg-status-proc', 'CSV', 'BOM']].map(([dot, t, d]) => (
              <span key={t} className="px-space-sm py-1 rounded bg-surface-container-lowest text-on-surface font-label-md text-label-md shadow-sm flex items-center gap-1">
                <span className={`w-2 h-2 rounded-full ${dot}`} />{t} <span className="text-outline font-label-sm text-label-sm">({d})</span>
              </span>
            ))}
          </div>
          <div className="flex items-center gap-space-sm flex-wrap justify-center">
            <button type="button" onClick={() => input.current.click()}
              className="inline-flex items-center gap-space-sm h-9 px-space-xl bg-primary text-on-primary rounded font-body-md-bold text-body-md-bold shadow-sm hover:bg-primary-container transition-colors">
              <Icon name="folder_open" /><span>파일 선택</span>
            </button>
            <input ref={input} id="file-input" type="file" multiple hidden onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
            <Button icon="playlist_add" className="h-9" onClick={() => setFiles((prev) => [...prev, ...SAMPLES.map((s) => checkFile(fakeFile(s), s[1]))])}>예시 파일 다시 넣기</Button>
          </div>
        </div>
      </div>

      <div className="flex flex-col gap-space-sm">
        <div className="flex items-center justify-between flex-wrap gap-space-sm">
          <div className="flex items-center gap-space-sm">
            <Icon name="queue_play_next" className="text-primary" size={20} />
            <h3 className="font-headline-sm text-headline-sm text-on-surface">업로드 대기열</h3>
            <span className="px-space-xs py-0.5 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm">총 {files.length}개 파일</span>
          </div>
          <button type="button" disabled={!badFiles.length} onClick={() => setFiles(okFiles)}
            className="h-7 px-space-sm rounded bg-surface-container-lowest text-on-surface-variant hover:text-error text-body-sm font-body-sm shadow-sm transition-colors flex items-center gap-1 disabled:opacity-40">
            <Icon name="playlist_remove" size={14} /><span>제외 파일 일괄 제거</span>
          </button>
        </div>
        <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-sunk text-outline font-label-md text-label-md">
                  <th className="py-space-sm px-space-md w-12 text-center">NO</th>
                  <th className="py-space-sm px-space-md">파일</th>
                  <th className="py-space-sm px-space-md w-36">문서 유형</th>
                  <th className="py-space-sm px-space-md w-28 text-right">파일 크기</th>
                  <th className="py-space-sm px-space-md w-56">형식 확인</th>
                  <th className="py-space-sm px-space-md w-20 text-center">관리</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-container-low font-body-md text-body-md text-on-surface">
                {files.length === 0 && (
                  <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">선택한 파일이 없습니다. 위에서 파일을 고르거나 끌어다 놓으세요.</td></tr>
                )}
                {files.map((f, i) => {
                  const t = TYPES[f.ext];
                  return (
                    <tr key={`${f.file.name}-${i}`} className={f.ok ? 'hover:bg-slate-bg transition-colors' : 'bg-status-err-soft/30 hover:bg-status-err-soft/50 transition-colors'}>
                      <td className="py-space-sm px-space-md text-center font-tabular-data text-tabular-data text-outline">{String(i + 1).padStart(2, '0')}</td>
                      <td className="py-space-sm px-space-md">
                        <div className="flex items-center gap-space-sm">
                          <div className={`w-7 h-7 rounded flex items-center justify-center shrink-0 ${t ? t.cls : 'bg-status-err/10 text-status-err'}`}><Icon name={t ? t.icon : 'warning'} /></div>
                          <div className="flex flex-col min-w-0">
                            <span className={`font-body-md-bold text-body-md-bold truncate ${f.ok ? 'text-on-surface' : 'text-error line-through'}`}>{f.file.name}</span>
                            {!f.ok && <span className="font-label-sm text-label-sm text-status-err">{f.err}</span>}
                          </div>
                        </div>
                      </td>
                      <td className="py-space-sm px-space-md">
                        <span className={`font-label-sm text-label-sm px-space-xs py-0.5 rounded uppercase ${t ? 'bg-surface-container text-on-surface-variant' : 'bg-error-container text-on-error-container'}`}>{t ? t.label : `${f.ext} / 미지원`}</span>
                      </td>
                      <td className={`py-space-sm px-space-md text-right font-tabular-data text-tabular-data ${f.ok ? 'text-on-surface' : 'text-outline'}`}>{formatSize(f.size)}</td>
                      <td className="py-space-sm px-space-md">
                        {f.ok ? (
                          <span className="inline-flex px-space-xs py-0.5 rounded bg-status-ok-soft text-status-ok font-label-sm text-label-sm items-center gap-1"><Icon name="check_circle" size={12} />업로드 가능</span>
                        ) : (
                          <span className="inline-flex px-space-xs py-0.5 rounded bg-status-err-soft text-status-err font-label-sm text-label-sm items-center gap-1"><Icon name="cancel" size={12} />지원하지 않는 형식</span>
                        )}
                      </td>
                      <td className="py-space-sm px-space-md text-center">
                        <button type="button" title="항목 삭제" aria-label={`${f.file.name} 빼기`} onClick={() => setFiles(files.filter((_, j) => j !== i))}
                          className="text-outline hover:text-error transition-colors p-1 rounded hover:bg-status-err-soft">
                          <Icon name="delete" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="flex flex-col sm:flex-row items-center justify-between px-space-md py-space-sm bg-slate-sunk font-label-sm text-label-sm text-on-surface-variant gap-space-sm">
            <div className="flex items-center gap-space-md flex-wrap">
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-status-ok" /> 올릴 파일: <strong className="text-on-surface font-body-md-bold">{okFiles.length}개 ({sum(okFiles)})</strong></span>
              <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-status-err" /> 제외 파일: <strong className="text-error font-body-md-bold">{badFiles.length}개</strong></span>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-space-sm">
        {STEPS.map((s, i) => (
          <div key={s} className={`p-space-md rounded-lg bg-surface-container-lowest shadow-sm flex items-center gap-space-sm ${i ? 'opacity-60' : ''}`}>
            <div className={`w-8 h-8 rounded-full flex items-center justify-center font-label-sm text-label-sm font-bold shrink-0 ${i ? 'bg-surface-container text-on-surface-variant' : 'bg-primary text-on-primary'}`}>{i + 1}</div>
            <div className="flex flex-col min-w-0">
              <span className={`text-on-surface truncate ${i ? 'font-body-md text-body-md' : 'font-body-md-bold text-body-md-bold'}`}>{s}</span>
              <span className={`font-label-sm text-label-sm ${i ? 'text-outline' : 'text-primary'}`}>{i ? '다음 단계' : '현재 단계'}</span>
            </div>
          </div>
        ))}
      </div>

      <div className="sticky bottom-4 z-30 bg-surface-container-lowest p-space-md rounded-xl shadow-lg flex flex-col sm:flex-row items-center justify-between gap-space-md">
        <div className="flex items-center gap-space-md">
          <div className="w-10 h-10 rounded bg-primary/10 text-primary flex items-center justify-center shrink-0"><Icon name="terminal" size={24} /></div>
          <div className="flex flex-col">
            <span className="font-body-md-bold text-body-md-bold text-on-surface">{okFiles.length ? '처리 준비 완료' : '올릴 파일이 없습니다'}</span>
            <p className="font-body-sm text-body-sm text-on-surface-variant">
              {okFiles.length ? `파일 ${okFiles.length}개를 올리고 바로 처리를 시작합니다. 제외 파일은 올라가지 않습니다.` : '지원 형식의 파일을 추가하세요.'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-space-sm w-full sm:w-auto justify-end">
          <Button icon="close" className="h-9" disabled={!files.length || busy} onClick={() => setFiles([])}>대기열 비우기</Button>
          <button type="button" disabled={!okFiles.length || busy} onClick={start}
            className="h-9 px-space-xl rounded bg-primary text-on-primary hover:bg-primary-container font-body-md-bold text-body-md-bold shadow-md flex items-center gap-space-sm transition-all duration-150 active:scale-95 disabled:opacity-40 disabled:cursor-not-allowed">
            <Icon name={busy ? 'progress_activity' : 'play_arrow'} className={busy ? 'animate-spin' : ''} />
            <span>{busy ? '올리는 중…' : `업로드 후 처리 시작 (${okFiles.length}개)`}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
