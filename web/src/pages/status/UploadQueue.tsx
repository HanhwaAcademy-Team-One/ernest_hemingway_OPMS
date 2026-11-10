// 처리 현황의 업로드(KAN-114 추가 기능 1). 머리의 '문서 업로드' 단추(파일 선택·폴더 선택)와 화면 어디든 끌어다 놓기(파일·폴더)로
// 고른 항목을 보기(문서·검토 대기) 위의 업로드 대기열에 쌓고, 대기열에서 행마다 협력사·협력사 품번(선택)을 정해 올린다.
// 형식·크기는 미리 보여 주기만 하고 최종 판단은 서버(413·415·422)가 한다. 처리 시작도 서버가 자동으로 한다(KAN-96)
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type DragEvent, type ReactNode } from 'react';
import { listSuppliers, uploadBatch, uploadDocument } from '../../api/client';
import type { DocumentView, SupplierView, UploadBatchView } from '../../contract.gen';
import { Button, ErrorBanner, Icon, asError, btnClass, formatSize, useToast, type ShownError } from '../../components/ui';

const ALLOWED = ['md', 'txt', 'xlsx', 'csv', 'pdf'];
const MAX_BYTES = 5_000_000; // 서버 settings.upload.max_bytes와 같은 값. 서버가 최종 판단한다(413)
const TYPE_ERROR = '지원하지 않는 형식입니다. md, txt, xlsx, csv, pdf 파일만 올릴 수 있어요.';
const SIZE_ERROR = `파일이 ${MAX_BYTES / 1_000_000}MB를 넘습니다.`;
const TYPES: Record<string, { label: string; icon: string; cls: string }> = {
  md: { label: 'MD / 사양서', icon: 'article', cls: 'bg-status-proc/10 text-status-proc' },
  txt: { label: 'TXT / BOM 발췌', icon: 'description', cls: 'bg-surface-container text-on-surface-variant' },
  xlsx: { label: 'XLSX / 스펙시트', icon: 'table_chart', cls: 'bg-status-ok/10 text-status-ok' },
  csv: { label: 'CSV / 견적서·BOM', icon: 'table_view', cls: 'bg-status-review/10 text-status-review' },
  pdf: { label: 'PDF / 사양서', icon: 'picture_as_pdf', cls: 'bg-error-container text-on-error-container' }
};
// 묶음 행(CR-006 A-26). 압축 해제·건너뜀·크기 판단은 모두 서버가 한다(화면은 행 종류만 고른다)
const ARCHIVE_EXT = 'zip';
const BATCH_TYPES: Record<'archive' | 'folder', { label: string; icon: string }> = {
  archive: { label: '압축 파일 · 서버에서 풀어 문서별로 등록', icon: 'folder_zip' },
  folder: { label: '폴더 · 서버가 지원 형식만 문서로 등록', icon: 'folder' }
};
const BATCH_PART_NO = '묶음은 문서에서 읽음, 검토 때 확인';
const AUTO_START_HINT = '대기열에 자리가 나면 자동으로 처리를 시작합니다'; // 서버 자동 시작(KAN-96)
/** 대기열을 접었을 때 보이는 줄 수(화면 밀도 값). 이보다 많으면 '전체 보기'로 편다 */
export const QUEUE_PREVIEW_ROWS = 3;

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
  failure: string | null; // 서버가 거절한 이유(서버 오류 문장). 화면은 판단하지 않고 그대로 보인다
  supplier: string | null;
  supplierPartNo: string;
}

/** 묶음에 건너뛴 항목이 있을 때(이유는 문서 보기의 묶음 칩에서 서버 값으로 본다) */
const skippedNotice = (b: UploadBatchView) =>
  `묶음 ${b.filename}: 문서 ${b.documents.length}건, 건너뜀 ${b.skipped.length}건(문서 현황의 묶음 칩에서 확인)`;

let nextId = 1;
function checkFile(file: File): Row {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  const base = { id: nextId++, name: file.name, file, entries: [], ext, size: file.size, failure: null, supplier: null, supplierPartNo: '' };
  // 압축 파일은 묶음 행이다. 크기·내용 판단은 서버(413·415·422)가 한다
  if (ext === ARCHIVE_EXT) return { ...base, kind: 'archive', ok: true, err: null };
  const err = !ALLOWED.includes(ext) ? TYPE_ERROR : file.size > MAX_BYTES ? SIZE_ERROR : null;
  return { ...base, kind: 'file', ok: !err, err };
}

/** 폴더 하나의 파일 전부(상대 경로 포함)를 묶음 행 하나로. 거를 파일은 서버가 건너뛰고 이유를 돌려준다 */
function folderRowOf(entries: FolderEntry[]): Row {
  const name = entries[0]?.path.split('/')[0] || '폴더';
  const size = entries.reduce((s, e) => s + e.file.size, 0);
  return { id: nextId++, kind: 'folder', name, file: null, entries, ext: '', size, ok: true, err: null, failure: null, supplier: null, supplierPartNo: '' };
}

/** 폴더 선택(webkitdirectory)으로 받은 파일들. 상대 경로는 브라우저가 붙인 webkitRelativePath다 */
const folderRow = (files: File[]): Row => folderRowOf(files.map((file) => ({ file, path: file.webkitRelativePath || file.name })));

// ---- 끌어다 놓은 폴더 읽기. 브라우저는 폴더를 놓으면 files에 빈 항목만 넣으므로 항목(webkitGetAsEntry)으로 안을 읽는다
const fileOfEntry = (entry: FileSystemFileEntry) => new Promise<File>((resolve, reject) => entry.file(resolve, reject));

/** 폴더 바로 아래 항목 전부. readEntries는 한 번에 일부만 주므로 빈 목록이 올 때까지 읽는다 */
async function childrenOf(dir: FileSystemDirectoryEntry): Promise<FileSystemEntry[]> {
  const reader = dir.createReader();
  const all: FileSystemEntry[] = [];
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
    if (!batch.length) return all;
    all.push(...batch);
  }
}

/** 항목 아래 파일 전부를 '폴더/하위/파일' 상대 경로와 함께 */
async function filesUnder(entry: FileSystemEntry, prefix = ''): Promise<FolderEntry[]> {
  const path = prefix + entry.name;
  if (entry.isFile) return [{ file: await fileOfEntry(entry as FileSystemFileEntry), path }];
  if (!entry.isDirectory) return [];
  const nested = await Promise.all((await childrenOf(entry as FileSystemDirectoryEntry)).map((c) => filesUnder(c, `${path}/`)));
  return nested.flat();
}

/** 놓은 항목들을 행으로. 파일은 파일 행, 폴더는 폴더마다 묶음 행(빈 폴더는 건너뛴다). 놓은 순서를 지킨다 */
async function rowsOfEntries(entries: FileSystemEntry[]): Promise<Row[]> {
  const rows: Row[] = [];
  for (const entry of entries) {
    if (entry.isFile) rows.push(checkFile(await fileOfEntry(entry as FileSystemFileEntry)));
    else if (entry.isDirectory) {
      const files = await filesUnder(entry);
      if (files.length) rows.push(folderRowOf(files));
    }
  }
  return rows;
}

export interface UploadQueue {
  rows: Row[];
  busy: boolean;
  failed: number | null; // 마지막 올리기에서 실패해 남은 행 수(안내 줄)
  add: (list: ArrayLike<File> | null) => void;
  addFolder: (list: ArrayLike<File> | null) => void;
  remove: (id: number) => void;
  update: (id: number, patch: Pick<Partial<Row>, 'supplier' | 'supplierPartNo'>) => void;
  clear: () => void;
  clearBad: () => void;
  start: () => Promise<void>;
  dropProps: { onDragOver: (e: DragEvent) => void; onDragLeave: (e: DragEvent) => void; onDrop: (e: DragEvent) => void };
  dragOver: boolean;
}

/** 대기열 상태. onUploaded는 모두 올렸을 때 부른다(화면을 떠난 뒤 끝나면 부르지 않는다) */
export function useUploadQueue(onUploaded: () => void): UploadQueue {
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const toast = useToast();
  // 화면을 떠나면 거짓. 올리기는 누른 목록대로 끝까지 하되, 늦게 끝나도 이미 다른 화면에 있는 사용자를 끌고 가지 않는다
  const onPage = useRef(true);
  useEffect(() => {
    onPage.current = true;
    return () => { onPage.current = false; };
  }, []);

  const add = (list: ArrayLike<File> | null) => {
    if (!list || busy) return; // 올리는 중에는 목록을 바꾸지 않는다(올릴 목록은 누른 시점에 정해진다)
    const picked = Array.from(list, checkFile); // input을 비우기 전에 복사한다(FileList는 input과 함께 비워진다)
    if (picked.length) setRows((prev) => [...prev, ...picked]);
  };
  const addFolder = (list: ArrayLike<File> | null) => {
    if (!list || busy) return;
    const picked = Array.from(list); // add()와 같이 input을 비우기 전에 복사한다
    if (picked.length) setRows((prev) => [...prev, folderRow(picked)]);
  };
  const patch = (id: number, p: Partial<Row>) => setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...p } : r)));
  const drop = (id: number) => setRows((prev) => prev.filter((r) => r.id !== id));

  /** 행을 하나씩 올린다(차례대로, CR-008 P11). 한 행의 실패가 나머지를 멈추지 않는다(D7):
   * 올라간 행은 목록에서 빼고(다시 눌러도 다시 올라가지 않는다), 올리기에 실패한 행은 서버 문장과 함께 남긴다.
   * 단건은 A-01, 묶음(압축·폴더)은 A-26으로 올린다 */
  async function start() {
    setBusy(true);
    setFailed(null);
    const duplicates: string[] = [];
    const batchNotes: string[] = []; // 묶음의 건너뜀. 토스트로도 알린다
    let failures = 0;
    let uploaded = 0;
    for (const f of rows.filter((r) => r.ok)) {
      try {
        if (f.kind === 'file' && f.file) {
          const doc: DocumentView = await uploadDocument(f.file, { supplier: f.supplier, supplierPartNo: f.supplierPartNo.trim() || null }); // A-01
          uploaded += 1;
          if (doc.duplicate_of) duplicates.push(`${f.name} → ${doc.duplicate_of.doc_no}`);
        } else {
          const batch = await uploadBatch(f.kind === 'archive' && f.file
            ? { archive: f.file, supplier: f.supplier }
            : { files: f.entries, supplier: f.supplier }); // A-26
          uploaded += batch.documents.length;
          if (batch.skipped.length) batchNotes.push(skippedNotice(batch));
          for (const doc of batch.documents) {
            if (doc.duplicate_of) duplicates.push(`${doc.relative_path ?? doc.filename} → ${doc.duplicate_of.doc_no}`);
          }
        }
        drop(f.id);
      } catch (e) {
        failures += 1;
        patch(f.id, { failure: asError(e).message });
      }
    }
    setBusy(false);
    const warnings = [...(duplicates.length ? [`같은 파일이 이미 올라와 있음: ${duplicates.join(', ')}`] : []), ...batchNotes];
    if (warnings.length) toast(warnings.join(' '), 'warn');
    // 하나라도 올라갔으면 실패가 있어도 목록을 다시 읽는다. 업로드와 목록이 한 화면이라, 안 읽으면 올라간 문서가 보이지 않는다(PR 리뷰)
    if (uploaded > 0 && onPage.current) onUploaded();
    if (failures) {
      if (onPage.current) setFailed(failures);
      else toast(`${failures}개 파일을 올리지 못했습니다.`, 'warn'); // 안내 줄이 없으니 토스트로
      return;
    }
    if (!warnings.length) toast(`${uploaded}개 문서를 올렸습니다. ${AUTO_START_HINT}`);
  }

  const dropProps = {
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes('Files')) return; // 화면 안의 글자·링크 끌기는 그대로 둔다
      e.preventDefault();
      if (!busy) setDragOver(true);
    },
    onDragLeave: (e: DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragOver(false);
    },
    onDrop: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes('Files')) return;
      e.preventDefault();
      setDragOver(false);
      if (busy) return; // 올리는 중에는 목록을 바꾸지 않는다
      // 항목은 이 이벤트 안에서만 읽을 수 있으므로 먼저 꺼내 둔다. 항목을 못 주는 브라우저는 파일 목록으로 받는다
      const entries = Array.from(e.dataTransfer.items ?? [], (item) => item.webkitGetAsEntry?.() ?? null)
        .filter((entry): entry is FileSystemEntry => entry !== null);
      if (!entries.length) {
        add(e.dataTransfer.files);
        return;
      }
      rowsOfEntries(entries).then(
        (picked) => { if (picked.length) setRows((prev) => [...prev, ...picked]); },
        () => toast('끌어다 놓은 폴더를 읽지 못했습니다. 문서 업로드의 폴더 선택으로 올려 주세요.', 'warn')
      );
    }
  };

  return {
    rows, busy, failed, add, addFolder, dropProps, dragOver, start,
    remove: drop,
    update: (id, p) => { if (!busy) patch(id, p); },
    clear: () => { setRows([]); setFailed(null); },
    clearBad: () => setRows((prev) => prev.filter((r) => r.ok))
  };
}

interface SharedUploadQueue {
  queue: UploadQueue;
  uploadedVersion: number; // 올리기가 끝나(하나 이상 올라가) 목록을 다시 읽어야 할 때마다 1씩 오른다
}
const UploadQueueContext = createContext<SharedUploadQueue | null>(null);

/** 업로드 대기열을 화면 밖(앱 셸)에 둔다. 처리 현황을 떠났다 돌아와도 고른 파일이 남고, 올리는 중에 떠나도 끝까지 올린다(PR 리뷰) */
export function UploadQueueProvider({ children }: { children: ReactNode }) {
  const [uploadedVersion, setUploadedVersion] = useState(0);
  const queue = useUploadQueue(useCallback(() => setUploadedVersion((v) => v + 1), []));
  return <UploadQueueContext.Provider value={{ queue, uploadedVersion }}>{children}</UploadQueueContext.Provider>;
}

/** 앱 셸의 대기열. 셸 밖에서 그리면(테스트·단독 화면) null */
export const useSharedUploadQueue = () => useContext(UploadQueueContext);

/** 머리의 '문서 업로드' 단추. 누르면 파일 선택·폴더 선택 메뉴가 열린다(브라우저는 한 선택 창에서 파일과 폴더를 함께 고르지 못한다) */
export function UploadButton({ queue }: { queue: UploadQueue }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const menuId = useId();
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);
  const pick = (target: HTMLInputElement | null) => {
    setOpen(false);
    target?.click();
  };
  const ITEM = 'w-full flex items-center gap-space-sm px-space-sm py-1.5 rounded-xl text-left font-body-md text-body-md text-on-surface hover:bg-surface-container-low';
  return (
    <div ref={box} className="relative">
      <button type="button" aria-haspopup="menu" aria-expanded={open} aria-controls={menuId} disabled={queue.busy}
        onClick={() => setOpen((v) => !v)} className={btnClass('primary')}>
        <Icon name="add" size={16} /><span>문서 업로드</span><Icon name="arrow_drop_down" size={18} />
      </button>
      {open && (
        <div id={menuId} role="menu" aria-label="문서 업로드"
          className="absolute right-0 top-full mt-space-xs z-20 w-40 p-space-xs rounded-lg bg-surface-container-lowest shadow-lg border border-surface-container flex flex-col">
          <button type="button" role="menuitem" onClick={() => pick(input.current)} className={ITEM}>
            <Icon name="upload_file" size={16} className="text-primary" />파일 선택
          </button>
          <button type="button" role="menuitem" onClick={() => pick(folderInput.current)} className={ITEM}>
            <Icon name="drive_folder_upload" size={16} className="text-primary" />폴더 선택
          </button>
        </div>
      )}
      <input ref={input} id="file-input" type="file" multiple hidden accept=".md,.txt,.xlsx,.csv,.pdf,.zip" disabled={queue.busy}
        onChange={(e) => { queue.add(e.target.files); e.target.value = ''; }} />
      <input ref={folderInput} id="folder-input" type="file" multiple hidden disabled={queue.busy} {...{ webkitdirectory: '' }}
        onChange={(e) => { queue.addFolder(e.target.files); e.target.value = ''; }} />
    </div>
  );
}

/** 보기 위의 업로드 대기열. 비었으면 그리지 않는다. QUEUE_PREVIEW_ROWS를 넘으면 접어 두고 '전체 보기'로 편다 */
export function UploadQueuePanel({ queue }: { queue: UploadQueue }) {
  return queue.rows.length ? <QueueBox queue={queue} /> : null;
}

/** 대기열 상자. 그려질 때(항목이 생겼을 때) 협력사 목록(A-14)을 읽는다. 못 읽으면 오류를 보이고 '사내 문서'만 고를 수 있다 */
function QueueBox({ queue }: { queue: UploadQueue }) {
  const [expanded, setExpanded] = useState(false);
  const [suppliers, setSuppliers] = useState<SupplierView[]>([]);
  const [error, setError] = useState<ShownError | null>(null);
  const listId = useId();
  const { rows, busy } = queue;
  useEffect(() => {
    listSuppliers().then(setSuppliers, (e: unknown) => setError(asError(e))); // A-14
  }, []);
  const okRows = rows.filter((r) => r.ok);
  const badRows = rows.filter((r) => !r.ok);
  const folded = rows.length > QUEUE_PREVIEW_ROWS && !expanded;
  const shown = folded ? rows.slice(0, QUEUE_PREVIEW_ROWS) : rows;
  return (
    <section aria-label="업로드 대기열" className="bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass overflow-hidden">
      <div className="p-space-md bg-surface-container-low flex flex-wrap items-center justify-between gap-space-sm">
        <div className="flex items-center gap-space-sm">
          <Icon name="queue_play_next" className="text-primary" size={20} />
          <h2 className="font-headline-sm text-headline-sm text-on-surface">업로드 대기열</h2>
          <span className="px-space-xs py-0.5 rounded-lg bg-surface-container text-on-surface-variant font-label-sm text-label-sm">총 {rows.length}개 파일</span>
          {badRows.length > 0 && <span className="font-label-sm text-label-sm text-status-err">제외 {badRows.length}개</span>}
        </div>
        <div className="flex items-center gap-space-sm">
          {badRows.length > 0 && (
            <Button icon="playlist_remove" disabled={busy} onClick={queue.clearBad}>제외 파일 일괄 제거</Button>
          )}
          <Button icon="close" disabled={busy} onClick={queue.clear}>대기열 비우기</Button>
          <button type="button" disabled={!okRows.length || busy} onClick={() => void queue.start()} className={btnClass('primary')}>
            <Icon name={busy ? 'progress_activity' : 'play_arrow'} size={16} className={busy ? 'animate-spin' : ''} />
            <span>{busy ? '올리는 중…' : `업로드 후 처리 시작 (${okRows.length}개)`}</span>
          </button>
        </div>
      </div>
      {queue.failed !== null && (
        <p aria-live="polite" className="px-space-md py-space-sm bg-status-review-soft flex items-center gap-space-sm font-body-md-bold text-body-md-bold text-on-surface">
          <Icon name="warning" className="text-status-review" size={18} />
          {`올리지 못한 파일 ${queue.failed}개가 목록에 남았습니다. 다시 누르면 남은 파일만 올립니다.`}
        </p>
      )}
      {error && <div className="px-space-md pt-space-sm"><ErrorBanner error={error} /></div>}
      <div className="overflow-x-auto">
        <table id={listId} className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-panel-head text-outline font-label-md text-label-md">
              <th className="py-space-sm px-space-md w-12 text-center">NO</th>
              <th className="py-space-sm px-space-md">파일</th>
              <th className="py-space-sm px-space-md w-48">협력사</th>
              <th className="py-space-sm px-space-md w-44">협력사 품번 (선택)</th>
              <th className="py-space-sm px-space-md w-24 text-right">크기</th>
              <th className="py-space-sm px-space-md w-48">형식 확인</th>
              <th className="py-space-sm px-space-md w-16 text-center">관리</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-container-low font-body-md text-body-md text-on-surface">
            {shown.map((f, i) => (
              <QueueLine key={f.id} row={f} no={i + 1} busy={busy} suppliers={suppliers}
                onChange={(p) => queue.update(f.id, p)} onRemove={() => queue.remove(f.id)} />
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > QUEUE_PREVIEW_ROWS && (
        <div className="flex justify-center border-t border-surface-container">
          <button type="button" aria-expanded={expanded} aria-controls={listId} onClick={() => setExpanded((v) => !v)}
            className="w-full py-space-xs flex items-center justify-center gap-1 font-body-sm text-body-sm text-primary hover:bg-surface-container-low">
            {expanded ? '접기' : `전체 ${rows.length}개 보기`}
            <Icon name={expanded ? 'expand_less' : 'expand_more'} size={16} />
          </button>
        </div>
      )}
    </section>
  );
}

function QueueLine({ row: f, no, busy, suppliers, onChange, onRemove }: {
  row: Row; no: number; busy: boolean; suppliers: SupplierView[];
  onChange: (p: Pick<Partial<Row>, 'supplier' | 'supplierPartNo'>) => void; onRemove: () => void;
}) {
  const batchType = f.kind === 'file' ? null : BATCH_TYPES[f.kind];
  const t = batchType ? { ...batchType, cls: 'bg-primary/10 text-primary' } : TYPES[f.ext];
  const sub = f.kind === 'folder' ? `${BATCH_TYPES.folder.label} · 파일 ${f.entries.length}개` : f.err ?? (t ? t.label : '');
  return (
    <tr className={f.ok && !f.failure ? 'hover:bg-slate-bg transition-colors' : 'bg-status-err-soft/30 hover:bg-status-err-soft/50 transition-colors'}>
      <td className="py-space-sm px-space-md text-center font-tabular-data text-tabular-data text-outline">{String(no).padStart(2, '0')}</td>
      <td className="py-space-sm px-space-md">
        <div className="flex items-center gap-space-sm">
          <div className={`w-7 h-7 rounded-xl flex items-center justify-center shrink-0 ${t ? t.cls : 'bg-status-err/10 text-status-err'}`}><Icon name={t ? t.icon : 'warning'} /></div>
          <div className="flex flex-col min-w-0">
            <span className={`font-body-md-bold text-body-md-bold truncate ${f.ok ? 'text-on-surface' : 'text-error line-through'}`}>{f.name}</span>
            <span className={`font-label-sm text-label-sm ${f.ok ? 'text-outline' : 'text-status-err'}`}>{sub}</span>
          </div>
        </div>
      </td>
      <td className="py-space-sm px-space-md">
        <select aria-label={`${f.name} 협력사`} disabled={!f.ok || busy} value={f.supplier ?? ''}
          onChange={(e) => onChange({ supplier: e.target.value || null })}
          className="w-full h-8 px-2 rounded-xl border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40">
          <option value="">사내 문서 (협력사 없음)</option>
          {suppliers.map((s) => <option key={s.code} value={s.code}>{s.name} ({s.code})</option>)}
        </select>
      </td>
      <td className="py-space-sm px-space-md">
        <input aria-label={`${f.name} 협력사 품번`} disabled={!f.ok || !f.supplier || !!batchType || busy} value={f.supplierPartNo}
          title={batchType ? BATCH_PART_NO : undefined}
          onChange={(e) => onChange({ supplierPartNo: e.target.value })}
          placeholder={batchType ? BATCH_PART_NO : f.supplier ? '없으면 문서에서 읽음' : '협력사 선택 후'}
          className="w-full h-8 px-2 rounded-xl border-0 bg-surface font-tabular-data text-label-md text-on-surface shadow-sm placeholder:text-outline focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40" />
      </td>
      <td className={`py-space-sm px-space-md text-right font-tabular-data text-tabular-data ${f.ok ? 'text-on-surface' : 'text-outline'}`}>{formatSize(f.size)}</td>
      <td className="py-space-sm px-space-md">
        {f.failure ? (
          <div className="flex flex-col gap-0.5">
            <span className="inline-flex self-start px-space-xs py-0.5 rounded-lg bg-status-err-soft text-status-err font-label-sm text-label-sm items-center gap-1"><Icon name="cancel" size={12} />올리기 실패</span>
            <span className="font-label-sm text-label-sm text-status-err">{f.failure}</span>
          </div>
        ) : batchType ? (
          <span className="inline-flex px-space-xs py-0.5 rounded-lg bg-status-proc-soft text-status-proc font-label-sm text-label-sm items-center gap-1"><Icon name="cloud_sync" size={12} />묶음 · 서버에서 확인</span>
        ) : f.ok ? (
          <span className="inline-flex px-space-xs py-0.5 rounded-lg bg-status-ok-soft text-status-ok font-label-sm text-label-sm items-center gap-1"><Icon name="check_circle" size={12} />업로드 가능</span>
        ) : (
          <span className="inline-flex px-space-xs py-0.5 rounded-lg bg-status-err-soft text-status-err font-label-sm text-label-sm items-center gap-1"><Icon name="cancel" size={12} />{f.err === SIZE_ERROR ? '크기 초과' : '지원하지 않는 형식'}</span>
        )}
      </td>
      <td className="py-space-sm px-space-md text-center">
        <button type="button" title="항목 삭제" aria-label={`${f.name} 빼기`} disabled={busy} aria-disabled={busy} onClick={onRemove}
          className="text-outline hover:text-error transition-colors p-1 rounded-xl hover:bg-status-err-soft disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:bg-transparent">
          <Icon name="delete" />
        </button>
      </td>
    </tr>
  );
}
