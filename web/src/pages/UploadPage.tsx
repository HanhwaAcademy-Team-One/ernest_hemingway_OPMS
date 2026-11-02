import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { listSuppliers, processDocument, uploadBatch, uploadDocument } from '../api/client';
import type { DocumentView, SupplierView, UploadBatchView } from '../contract.gen';
import { Button, ErrorBanner, Icon, PageHeader, asError, formatSize, useToast, type ShownError } from '../components/ui';

const ALLOWED = ['md', 'txt', 'xlsx'];
const MAX_BYTES = 5_000_000; // 서버 settings.upload.max_bytes와 같은 값. 서버가 최종 판단한다(413)
const TYPE_ERROR = '지원하지 않는 형식입니다. md, txt, xlsx 파일만 올릴 수 있어요.';
const SIZE_ERROR = `파일이 ${MAX_BYTES / 1_000_000}MB를 넘습니다.`;
const TYPES: Record<string, { label: string; icon: string; cls: string }> = {
  md: { label: 'MD / 사양서', icon: 'article', cls: 'bg-status-proc/10 text-status-proc' },
  txt: { label: 'TXT / BOM 발췌', icon: 'description', cls: 'bg-surface-container text-on-surface-variant' },
  xlsx: { label: 'XLSX / 스펙시트', icon: 'table_chart', cls: 'bg-status-ok/10 text-status-ok' }
};
// 묶음 행(CR-006 A-26). 압축 해제·건너뜀·크기 판단은 모두 서버가 한다(화면은 행 종류만 고른다)
const ARCHIVE_EXT = 'zip';
const BATCH_TYPES: Record<'archive' | 'folder', { label: string; icon: string }> = {
  archive: { label: '압축 파일 · 서버에서 풀어 문서별로 등록', icon: 'folder_zip' },
  folder: { label: '폴더 · 서버가 지원 형식만 문서로 등록', icon: 'folder' }
};
const BATCH_PART_NO = '묶음은 문서에서 읽음, 검토 때 확인';

const GUIDES = [
  { icon: 'article', color: 'text-primary', title: '사양서 (md · txt)', desc: '문단, "키: 값" 줄, 표 행을 블록으로 나눕니다' },
  { icon: 'table_chart', color: 'text-tertiary', title: 'Excel 스펙시트 (xlsx)', desc: '시트·셀 위치와 함께 행을 읽습니다' },
  { icon: 'verified_user', color: 'text-secondary', title: '형식·크기 사전 확인', desc: `지원 형식, ${MAX_BYTES / 1_000_000}MB 이하만 올립니다` },
  { icon: 'folder_zip', color: 'text-primary', title: '압축(zip) · 폴더', desc: '지원 형식만 문서로 등록, OS 파일·숨김 파일은 건너뜀' }
];
const QUEUE_FULL = 'QUEUE_FULL'; // A-02의 429 오류 코드(서버 계약)
const START_HINT = '문서 현황에서 처리 시작을 누르세요';
const STEPS = ['문서 수집 & 형식 확인', '파싱 · 분류 · 속성 추출', '정규화 · 검증 · 중복 판정', '담당자 검토 → 등록'];

/** 폴더 묶음의 파일 하나와 그 상대 경로(webkitRelativePath) */
interface FolderEntry {
  file: File;
  path: string;
}

interface Row {
  id: number;
  kind: 'file' | 'archive' | 'folder'; // file은 A-01, archive·folder는 묶음 업로드(A-26)
  name: string; // 파일 이름(폴더면 폴더 이름)
  file: File | null; // file·archive. folder는 null
  entries: FolderEntry[]; // folder만
  ext: string;
  size: number;
  ok: boolean;
  err: string | null;
  failure: string | null; // A-01이 거절한 이유(서버 오류 문장). 화면은 판단하지 않고 그대로 보인다
  supplier: string | null;
  supplierPartNo: string;
}

/** 업로드 뒤 처리 시작(A-02)을 못 한 파일의 안내. 문서는 uploaded로 남아 문서 현황에서 이어 간다 */
function startFailure(name: string, e: ShownError): string {
  if (e.code === QUEUE_FULL) return `${name}: 올렸지만 처리 대기열이 가득 차 시작하지 못했습니다. ${START_HINT}`;
  return `${name}: 올렸지만 처리를 시작하지 못했습니다(${e.message}). ${START_HINT}`;
}
/** 묶음 문서의 처리 시작(A-02)이 QUEUE_FULL에서 멈췄을 때. 남은 문서는 uploaded('처리 대기')로 남는다 */
const queueFullNotice = (batch: string, left: number) =>
  `묶음 ${batch}: 처리 대기열이 가득 차 ${left}건은 '처리 대기'로 남았습니다. ${START_HINT}`;
/** 묶음에 건너뛴 항목이 있을 때(이유는 문서 현황의 묶음 칩에서 서버 값으로 본다) */
const skippedNotice = (b: UploadBatchView) =>
  `묶음 ${b.filename}: 문서 ${b.documents.length}건, 건너뜀 ${b.skipped.length}건(문서 현황의 묶음 칩에서 확인)`;

interface Notice {
  failed: number; // 올리기 실패로 목록에 남은 파일 수
  notStarted: string[]; // startFailure 문장
}

let nextId = 1;
function checkFile(file: File, size = file.size, supplier: string | null = null): Row {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  const base = { id: nextId++, name: file.name, file, entries: [], ext, size, failure: null, supplier, supplierPartNo: '' };
  // 압축 파일은 묶음 행이다. 크기·내용 판단은 서버(413·415·422)가 한다
  if (ext === ARCHIVE_EXT) return { ...base, kind: 'archive', ok: true, err: null };
  const err = !ALLOWED.includes(ext) ? TYPE_ERROR : size > MAX_BYTES ? SIZE_ERROR : null;
  return { ...base, kind: 'file', ok: !err, err };
}

/** 폴더 선택(webkitdirectory)으로 받은 파일 전부를 묶음 행 하나로. 거를 파일은 서버가 건너뛰고 이유를 돌려준다 */
function folderRow(files: File[]): Row {
  const entries = files.map((file) => ({ file, path: file.webkitRelativePath || file.name }));
  const name = entries[0]?.path.split('/')[0] || '폴더';
  const size = files.reduce((s, f) => s + f.size, 0);
  return { id: nextId++, kind: 'folder', name, file: null, entries, ext: '', size, ok: true, err: null, failure: null, supplier: null, supplierPartNo: '' };
}

export default function UploadPage() {
  const [files, setFiles] = useState<Row[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierView[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ShownError | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const toast = useToast();
  // 화면을 떠나면 거짓. 올리기는 누른 목록대로 끝까지 하되, 늦게 끝나도 이미 다른 화면에 있는 사용자를 끌고 가지 않는다
  const onPage = useRef(true);
  useEffect(() => {
    onPage.current = true;
    return () => { onPage.current = false; };
  }, []);

  useEffect(() => {
    listSuppliers().then(setSuppliers, (e: unknown) => setError(asError(e))); // A-14
  }, []);

  const add = (list: ArrayLike<File> | null) => {
    if (!list || busy) return; // 올리는 중에는 목록을 바꾸지 않는다(올릴 목록은 누른 시점에 정해진다)
    const rows = Array.from(list, (f) => checkFile(f)); // input을 비우기 전에 복사한다(FileList는 input과 함께 비워진다)
    setFiles((prev) => [...prev, ...rows]);
  };
  const addFolder = (list: ArrayLike<File> | null) => {
    if (!list || busy) return;
    const picked = Array.from(list); // add()와 같이 input을 비우기 전에 복사한다
    if (picked.length) setFiles((prev) => [...prev, folderRow(picked)]);
  };
  const update = (id: number, patch: Partial<Row>) => setFiles((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  const okFiles = files.filter((f) => f.ok);
  const badFiles = files.filter((f) => !f.ok);
  const sum = (list: Row[]) => formatSize(list.reduce((s, f) => s + f.size, 0));

  /** 행을 하나씩 올린다(차례대로, CR-008 P11). 한 행의 실패가 나머지를 멈추지 않는다(D7):
   * 올라간 행은 목록에서 빼고(다시 눌러도 다시 올라가지 않는다), 올리기에 실패한 행은 서버 문장과 함께 남긴다.
   * 단건은 A-01, 묶음(압축·폴더)은 A-26으로 올리고, 받은 문서마다 A-02로 처리를 시작한다 */
  async function start() {
    setBusy(true);
    setError(null);
    setNotice(null);
    const duplicates: string[] = [];
    const notStarted: string[] = [];
    const batchNotes: string[] = []; // 묶음의 건너뜀·대기열 가득 참. 토스트로도 알린다
    let failed = 0;
    let started = 0;
    const fail = (f: Row, e: unknown) => {
      failed += 1;
      update(f.id, { failure: asError(e).message });
    };
    for (const f of okFiles) {
      if (f.kind === 'file' && f.file) {
        let doc: DocumentView;
        try {
          doc = await uploadDocument(f.file, { supplier: f.supplier, supplierPartNo: f.supplierPartNo.trim() || null }); // A-01
        } catch (e) {
          fail(f, e);
          continue;
        }
        setFiles((prev) => prev.filter((r) => r.id !== f.id));
        if (doc.duplicate_of) duplicates.push(`${f.name} → ${doc.duplicate_of.doc_no}`);
        try {
          await processDocument(doc.doc_id); // A-02
          started += 1;
        } catch (e) {
          notStarted.push(startFailure(f.name, asError(e)));
        }
        continue;
      }
      let batch: UploadBatchView;
      try {
        batch = await uploadBatch(f.kind === 'archive' && f.file
          ? { archive: f.file, supplier: f.supplier }
          : { files: f.entries, supplier: f.supplier }); // A-26
      } catch (e) {
        fail(f, e);
        continue;
      }
      setFiles((prev) => prev.filter((r) => r.id !== f.id));
      if (batch.skipped.length) batchNotes.push(skippedNotice(batch));
      for (const doc of batch.documents) {
        if (doc.duplicate_of) duplicates.push(`${doc.relative_path ?? doc.filename} → ${doc.duplicate_of.doc_no}`);
      }
      for (const [i, doc] of batch.documents.entries()) {
        try {
          await processDocument(doc.doc_id); // A-02
          started += 1;
        } catch (e) {
          const err = asError(e);
          if (err.code === QUEUE_FULL) { // 대기열이 찼으면 이 묶음의 남은 처리 요청은 보내지 않는다(문서는 이미 올라갔다)
            const message = queueFullNotice(batch.filename, batch.documents.length - i);
            notStarted.push(message);
            batchNotes.push(message);
            break;
          }
          notStarted.push(startFailure(doc.relative_path ?? doc.filename, err));
        }
      }
    }
    setBusy(false);
    const warnings = [...(duplicates.length ? [`같은 파일이 이미 올라와 있음: ${duplicates.join(', ')}`] : []), ...batchNotes];
    if (warnings.length) toast(warnings.join(' '), 'warn');
    if (failed || notStarted.length) {
      if (onPage.current) setNotice({ failed, notStarted });
      else toast([...(failed ? [`${failed}개 파일을 올리지 못했습니다.`] : []), ...notStarted].join(' '), 'warn'); // 안내 줄이 없으니 토스트로
      return;
    }
    if (!warnings.length) toast(`${started}개 문서를 올리고 처리를 시작했습니다`);
    if (onPage.current) navigate('/documents');
  }

  return (
    <div className="flex flex-col w-full gap-space-lg">
      <PageHeader tag="S-01" eyebrow="Ontology Parsing Pipeline" title="문서 업로드 & 사양 자동 추출"
        sub="부품 사양서(md·txt)와 스펙시트(xlsx)를 올리면 클래스를 분류하고 속성을 추출해 온톨로지 규칙으로 검증합니다." />

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-space-md">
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

      {notice && <NoticeLine notice={notice} />}
      <ErrorBanner error={error} />

      <div className="relative bg-surface-container-lowest rounded-xl shadow-sm p-space-xl overflow-hidden flex flex-col items-center justify-center text-center">
        <div className="absolute inset-0 opacity-[0.05] pointer-events-none" style={{ backgroundImage: 'radial-gradient(#737686 1px, transparent 1px)', backgroundSize: '16px 16px' }} />
        <div
          className={`relative w-full max-w-4xl py-space-xl px-space-lg rounded-xl transition-all duration-200 flex flex-col items-center justify-center group border-[1.5px] border-dashed ${dragOver ? 'bg-status-proc-soft border-primary' : 'bg-slate-sunk/60 border-slate-line hover:bg-surface-container-low/70'}`}
          aria-disabled={busy}
          onDragOver={(e) => { e.preventDefault(); if (!busy) setDragOver(true); }}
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
            {`파일마다 협력사와 협력사 품번(선택)을 지정할 수 있습니다. 파일당 ${MAX_BYTES / 1_000_000}MB까지. 압축(zip)·폴더는 묶음으로 올립니다.`}
          </p>
          <div className="flex flex-wrap items-center justify-center gap-space-xs mb-space-lg">
            {[['bg-status-proc', 'MD', '사양서'], ['bg-outline', 'TXT', 'BOM 발췌'], ['bg-status-ok', 'XLSX', '스펙시트']].map(([dot, t, d]) => (
              <span key={t} className="px-space-sm py-1 rounded bg-surface-container-lowest text-on-surface font-label-md text-label-md shadow-sm flex items-center gap-1">
                <span className={`w-2 h-2 rounded-full ${dot}`} />{t} <span className="text-outline font-label-sm text-label-sm">({d})</span>
              </span>
            ))}
            <span className="px-space-sm py-1 rounded bg-surface-container-lowest text-on-surface-variant font-label-md text-label-md shadow-sm">최대 {MAX_BYTES / 1_000_000}MB</span>
          </div>
          <div className="flex items-center gap-space-sm flex-wrap justify-center">
            <button type="button" disabled={busy} aria-disabled={busy} onClick={() => input.current?.click()}
              className="inline-flex items-center gap-space-sm h-9 px-space-xl bg-primary text-on-primary rounded font-body-md-bold text-body-md-bold shadow-sm hover:bg-primary-container transition-colors disabled:opacity-40 disabled:cursor-not-allowed">
              <Icon name="folder_open" /><span>파일 선택</span>
            </button>
            <input ref={input} id="file-input" type="file" multiple hidden accept=".md,.txt,.xlsx,.zip" disabled={busy}
              onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
            <button type="button" disabled={busy} aria-disabled={busy} onClick={() => folderInput.current?.click()}
              className="inline-flex items-center gap-space-sm h-9 px-space-lg bg-surface-container-lowest text-on-surface rounded font-body-md-bold text-body-md-bold shadow-sm hover:bg-surface-container transition-colors disabled:opacity-40 disabled:cursor-not-allowed">
              <Icon name="drive_folder_upload" className="text-primary" /><span>폴더 선택</span>
            </button>
            <input ref={folderInput} id="folder-input" type="file" multiple hidden disabled={busy} {...{ webkitdirectory: '' }}
              onChange={(e) => { addFolder(e.target.files); e.target.value = ''; }} />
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
                  <th className="py-space-sm px-space-md w-40">협력사</th>
                  <th className="py-space-sm px-space-md w-40">협력사 품번 (선택)</th>
                  <th className="py-space-sm px-space-md w-24 text-right">크기</th>
                  <th className="py-space-sm px-space-md w-40">형식 확인</th>
                  <th className="py-space-sm px-space-md w-16 text-center">관리</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-container-low font-body-md text-body-md text-on-surface">
                {files.length === 0 && (
                  <tr><td colSpan={7} className="py-space-lg px-space-md text-center text-on-surface-variant">선택한 파일이 없습니다. 위에서 파일을 고르거나 끌어다 놓으세요.</td></tr>
                )}
                {files.map((f, i) => {
                  const batchType = f.kind === 'file' ? null : BATCH_TYPES[f.kind];
                  const t = batchType ? { ...batchType, cls: 'bg-primary/10 text-primary' } : TYPES[f.ext];
                  const sub = f.kind === 'folder' ? `${BATCH_TYPES.folder.label} · 파일 ${f.entries.length}개` : f.err ?? (t ? t.label : '');
                  return (
                    <tr key={f.id} className={f.ok && !f.failure ? 'hover:bg-slate-bg transition-colors' : 'bg-status-err-soft/30 hover:bg-status-err-soft/50 transition-colors'}>
                      <td className="py-space-sm px-space-md text-center font-tabular-data text-tabular-data text-outline">{String(i + 1).padStart(2, '0')}</td>
                      <td className="py-space-sm px-space-md">
                        <div className="flex items-center gap-space-sm">
                          <div className={`w-7 h-7 rounded flex items-center justify-center shrink-0 ${t ? t.cls : 'bg-status-err/10 text-status-err'}`}><Icon name={t ? t.icon : 'warning'} /></div>
                          <div className="flex flex-col min-w-0">
                            <span className={`font-body-md-bold text-body-md-bold truncate ${f.ok ? 'text-on-surface' : 'text-error line-through'}`}>{f.name}</span>
                            <span className={`font-label-sm text-label-sm ${f.ok ? 'text-outline' : 'text-status-err'}`}>{sub}</span>
                          </div>
                        </div>
                      </td>
                      <td className="py-space-sm px-space-md">
                        <select aria-label={`${f.name} 협력사`} disabled={!f.ok} value={f.supplier ?? ''}
                          onChange={(e) => update(f.id, { supplier: e.target.value || null })}
                          className="w-full h-8 px-2 rounded border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40">
                          <option value="">사내 문서 (협력사 없음)</option>
                          {suppliers.map((s) => <option key={s.code} value={s.code}>{s.name} ({s.code})</option>)}
                        </select>
                      </td>
                      <td className="py-space-sm px-space-md">
                        <input aria-label={`${f.name} 협력사 품번`} disabled={!f.ok || !f.supplier || !!batchType} value={f.supplierPartNo}
                          title={batchType ? BATCH_PART_NO : undefined}
                          onChange={(e) => update(f.id, { supplierPartNo: e.target.value })}
                          placeholder={batchType ? BATCH_PART_NO : f.supplier ? '없으면 문서에서 읽음' : '협력사 선택 후'}
                          className="w-full h-8 px-2 rounded border-0 bg-surface font-tabular-data text-label-md text-on-surface shadow-sm placeholder:text-outline focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40" />
                      </td>
                      <td className={`py-space-sm px-space-md text-right font-tabular-data text-tabular-data ${f.ok ? 'text-on-surface' : 'text-outline'}`}>{formatSize(f.size)}</td>
                      <td className="py-space-sm px-space-md">
                        {f.failure ? (
                          <div className="flex flex-col gap-0.5">
                            <span className="inline-flex self-start px-space-xs py-0.5 rounded bg-status-err-soft text-status-err font-label-sm text-label-sm items-center gap-1"><Icon name="cancel" size={12} />올리기 실패</span>
                            <span className="font-label-sm text-label-sm text-status-err">{f.failure}</span>
                          </div>
                        ) : batchType ? (
                          <span className="inline-flex px-space-xs py-0.5 rounded bg-status-proc-soft text-status-proc font-label-sm text-label-sm items-center gap-1"><Icon name="cloud_sync" size={12} />묶음 · 서버에서 확인</span>
                        ) : f.ok ? (
                          <span className="inline-flex px-space-xs py-0.5 rounded bg-status-ok-soft text-status-ok font-label-sm text-label-sm items-center gap-1"><Icon name="check_circle" size={12} />업로드 가능</span>
                        ) : (
                          <span className="inline-flex px-space-xs py-0.5 rounded bg-status-err-soft text-status-err font-label-sm text-label-sm items-center gap-1"><Icon name="cancel" size={12} />{f.err === SIZE_ERROR ? '크기 초과' : '지원하지 않는 형식'}</span>
                        )}
                      </td>
                      <td className="py-space-sm px-space-md text-center">
                        <button type="button" title="항목 삭제" aria-label={`${f.name} 빼기`} disabled={busy} aria-disabled={busy} onClick={() => setFiles((prev) => prev.filter((r) => r.id !== f.id))}
                          className="text-outline hover:text-error transition-colors p-1 rounded hover:bg-status-err-soft disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:bg-transparent">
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
              {okFiles.length ? `${okFiles.length}개 항목을 올리고 바로 처리를 시작합니다. 제외 파일은 올라가지 않습니다.` : '지원 형식의 파일을 추가하세요.'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-space-sm w-full sm:w-auto justify-end">
          <Button icon="close" className="h-9" disabled={!files.length || busy} onClick={() => setFiles([])}>대기열 비우기</Button>
          <button type="button" disabled={!okFiles.length || busy} onClick={() => void start()}
            className="h-9 px-space-xl rounded bg-primary text-on-primary hover:bg-primary-container font-body-md-bold text-body-md-bold shadow-md flex items-center gap-space-sm transition-all duration-150 active:scale-95 disabled:opacity-40 disabled:cursor-not-allowed">
            <Icon name={busy ? 'progress_activity' : 'play_arrow'} className={busy ? 'animate-spin' : ''} />
            <span>{busy ? '올리는 중…' : `업로드 후 처리 시작 (${okFiles.length}개)`}</span>
          </button>
        </div>
      </div>
    </div>
  );
}

/** 업로드가 끝났지만 일부가 실패했거나 처리를 시작하지 못했을 때의 요약(경고 톤). 화면을 옮기지 않고 남겨 둔다 */
function NoticeLine({ notice }: { notice: Notice }) {
  return (
    <div aria-live="polite" className="p-space-md rounded-lg bg-status-review-soft flex items-start gap-space-sm">
      <Icon name="warning" className="text-status-review" size={20} />
      <div className="flex flex-col gap-space-xs min-w-0">
        {notice.failed > 0 && (
          <span className="font-body-md-bold text-body-md-bold text-on-surface">{`올리지 못한 파일 ${notice.failed}개가 목록에 남았습니다. 다시 누르면 남은 파일만 올립니다.`}</span>
        )}
        {notice.notStarted.map((m) => <span key={m} className="font-body-md text-body-md text-on-surface">{m}</span>)}
        {notice.notStarted.length > 0 && (
          <Link to="/documents" className="self-start font-body-sm text-body-sm text-primary hover:underline">문서 현황으로 가기</Link>
        )}
      </div>
    </div>
  );
}
