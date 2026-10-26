import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { processDocument, uploadDocument } from '../api/client.js';
import { ErrorBanner, ScreenHeader, useToast } from '../components/ui.jsx';

const ALLOWED = ['pdf', 'xlsx', 'xls', 'csv'];
const TYPE_ERROR = '지원하지 않는 형식입니다. PDF, XLSX, XLS, CSV 파일만 올릴 수 있어요.';

// 실제 파일이 없어도 흐름을 볼 수 있게 넣어 두는 예시 파일
const SAMPLES = [
  ['HP-3000_사양서.pdf', 2516582],
  ['MV-50_밸브_스펙.xlsx', 88064],
  ['조립도면.dwg', 5347737]
];
const fakeFile = ([name, size]) => new File([new Uint8Array(Math.min(size, 1024))], name);

const formatSize = (bytes) => (bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.ceil(bytes / 1024)} KB`);

function checkFile(file, size) {
  const ext = file.name.split('.').pop().toLowerCase();
  return { file, size: size ?? file.size, ok: ALLOWED.includes(ext), err: ALLOWED.includes(ext) ? null : TYPE_ERROR };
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
    <>
      <ScreenHeader id="S-01" title="문서 업로드" sub="제품 사양서(PDF), 스펙시트(Excel), BOM 파일을 올리면 속성을 자동으로 추출합니다." />
      <ErrorBanner error={error} />
      <div
        className={`drop ${dragOver ? 'over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => { e.preventDefault(); setDragOver(false); add(e.dataTransfer.files); }}
      >
        <span className="ph" aria-hidden="true" />
        <strong>파일을 끌어다 놓거나 선택하세요</strong>
        <span className="hint">PDF · XLSX · XLS · CSV. 파일 이름에 HP-3000이 들어가면 펌프, 그 밖에는 밸브 예시 결과가 나옵니다.</span>
        <div className="btns">
          <button type="button" className="btn" onClick={() => input.current.click()}>파일 선택</button>
          <input ref={input} type="file" multiple hidden onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
        </div>
      </div>
      <div className="box">
        <div className="tbl-wrap">
          <table>
            <thead><tr><th>파일</th><th>크기</th><th>확인 결과</th><th /></tr></thead>
            <tbody>
              {files.length === 0 && <tr><td colSpan={4} className="hint">선택한 파일이 없습니다.</td></tr>}
              {files.map((f, i) => (
                <tr key={`${f.file.name}-${i}`}>
                  <td>{f.file.name}</td>
                  <td className="tnum">{formatSize(f.size)}</td>
                  <td>{f.ok ? <span className="chip c-ok">올릴 수 있음</span> : <><span className="chip c-fail">제외</span> <span className="hint">{f.err}</span></>}</td>
                  <td><button type="button" className="btn link" onClick={() => setFiles(files.filter((_, j) => j !== i))}>빼기</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="btns">
        <button type="button" className="btn primary" disabled={!okFiles.length || busy} onClick={start}>
          {busy ? '올리는 중…' : `업로드 후 처리 시작 (${okFiles.length}개)`}
        </button>
        <span className="hint">{okFiles.length ? '제외된 파일은 올라가지 않습니다.' : '올릴 수 있는 파일이 없습니다.'}</span>
      </div>
    </>
  );
}
