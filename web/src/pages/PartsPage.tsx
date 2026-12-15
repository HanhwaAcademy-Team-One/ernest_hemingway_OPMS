// S-04 부품 목록·상세. 왼쪽 목록에서 고르면 오른쪽에 상세가 열린다. (/parts, /parts/:partNo)
import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { downloadDocumentSource, exportPart, getPart, listClasses, listParts, searchParts } from '../api/client';
import type { ClassNode, CriterionError, PartPage, PartSearchPage, PartView } from '../contract.gen';
import { ClassFilterBar } from '../components/ClassPicker';
import { Button, DownloadButton, ErrorBanner, Icon, PageHeader, asError, btnClass, formatDate, useToast, type ShownError } from '../components/ui';
import { partPath } from '../lib/paths';
import PartSources from './parts/PartSources';
import PartSupplies from './parts/PartSupplies';
import { MatchCell, SearchPanel, SearchSummary, criterionErrors } from './parts/SearchPanel';
import { clearSearch, readCriteria, readMode, readPage, searchBody, withPage, writeSearch, type CriterionIn, type SearchMode } from './parts/searchQuery';
import { TABLE_PAGE_SIZE } from '../lib/paging';

const PREVIEW_ONLY = import.meta.env.VITE_ROUTER === 'memory'; // 미리보기 페이지에서는 파일 저장이 막혀 있다

export default function PartsPage() {
  const { partNo } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const cls = params.get('class') || 'ALL';
  const q = params.get('q') || '';
  const [qInput, setQInput] = useState(q);
  const [data, setData] = useState<PartPage | PartSearchPage | null>(null);
  const [fieldErrors, setFieldErrors] = useState<CriterionError[]>([]);
  const [tree, setTree] = useState<ClassNode[]>([]);
  const [error, setError] = useState<ShownError | null>(null);
  // 사이드바 '모든 분류…'가 router state로 트리 패널을 열어 달라고 하면(CF5) 필터 막대를 새로 그려 패널을 연 채로 시작하고 state를 지운다
  const [pickerOpens, setPickerOpens] = useState(0);

  useEffect(() => setQInput(q), [q]);

  useEffect(() => {
    if ((location.state as { openClassPicker?: boolean } | null)?.openClassPicker !== true) return;
    setPickerOpens((n) => n + 1);
    navigate(`${location.pathname}${location.search}`, { replace: true, state: null });
  }, [location.state, location.pathname, location.search, navigate]);

  useEffect(() => {
    listClasses().then(setTree, () => setTree([])); // A-15 (필터 버튼과 개수)
  }, [partNo]);

  // 속성 조건(주소의 c.*)이 있으면 A-22, 없으면 A-08(CR-005 PS17). 분류가 'ALL'이면 속성 조건을 쓰지 않는다(A-22는 분류가 필수)
  const paramsKey = params.toString();
  const search = useMemo(() => {
    const p = new URLSearchParams(paramsKey);
    const criteria = cls === 'ALL' ? [] : readCriteria(p);
    const mode = readMode(p);
    return { criteria, mode, body: searchBody(cls, criteria, mode, readPage(p)) };
  }, [paramsKey, cls]);
  const searching = search.body !== null;
  const listPage = readPage(new URLSearchParams(paramsKey)); // 속성 조건이 없을 때의 목록(A-08)도 쪽 번호를 주소에 둔다

  useEffect(() => {
    let alive = true;
    const body = search.body;
    const req: Promise<PartPage | PartSearchPage> = body
      ? searchParts({ ...body, size: TABLE_PAGE_SIZE }) // A-22
      : listParts({ q, class: cls === 'ALL' ? undefined : cls, page: listPage === 1 ? undefined : listPage, size: TABLE_PAGE_SIZE }); // A-08
    req.then(
      (r) => { if (!alive) return; setData(r); setError(null); setFieldErrors([]); },
      (e: unknown) => {
        if (!alive) return;
        setError(asError(e));
        if (body) { setData(null); setFieldErrors(criterionErrors(e)); } // 검색이 실패하면 이전 결과를 새 조건과 함께 보이지 않는다
      }
    );
    return () => { alive = false; };
  }, [q, cls, partNo, search.body, listPage]);

  // 검색어는 잠깐 멈춘 뒤 주소에 반영
  useEffect(() => {
    if (qInput === q) return;
    const t = setTimeout(() => {
      const next = new URLSearchParams(params);
      if (qInput.trim()) next.set('q', qInput.trim()); else next.delete('q');
      next.delete('page'); // 검색어가 바뀌면 1쪽부터
      setParams(next, { replace: true });
    }, 250);
    return () => clearTimeout(t);
  }, [qInput]); // eslint-disable-line react-hooks/exhaustive-deps

  const setCls = (code: string) => {
    const next = clearSearch(params); // 분류를 바꾸면 속성 조건·방식·쪽을 지운다(조건은 그 분류의 검색 칸에 묶여 있다)
    if (code === 'ALL') next.delete('class'); else next.set('class', code);
    navigate(`${partNo ? partPath(partNo) : '/parts'}?${next}`);
  };
  const open = (id: string) => navigate(`${partPath(id)}${params.toString() ? `?${params}` : ''}`);
  const go = (next: URLSearchParams) => navigate(`${partNo ? partPath(partNo) : '/parts'}${next.toString() ? `?${next}` : ''}`);
  const runSearch = (criteria: CriterionIn[], mode: SearchMode) => go(writeSearch(params, criteria, mode));
  const result = data && 'criteria' in data ? data : null; // A-22 응답이면 해석한 조건·일치 칸·쪽 넘김을 보인다
  const cols = result ? 5 : 4;

  return (
    <div className="flex flex-col w-full gap-space-lg">
      <PageHeader title="부품 목록 및 상세 사양">
        <div className="px-space-md py-space-xs rounded-xl bg-surface-container-low flex flex-col items-end">
          <span className="font-label-sm text-label-sm text-on-surface-variant uppercase">검색 결과</span>
          <span className="font-tabular-data text-headline-sm text-primary font-bold">{data?.total ?? '-'} <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">개</span></span>
        </div>
        <Link to="/documents" className={btnClass('primary', 'h-9')}><Icon name="add_circle" /><span>새 문서 등록</span></Link>
      </PageHeader>

      <div className="flex flex-col lg:flex-row items-stretch lg:items-center justify-between gap-space-md bg-surface-container-lowest p-space-md rounded-panel border border-glass-edge shadow-glass">
        <div className="flex-1 min-w-0">
          <ClassFilterBar key={pickerOpens} tree={tree} value={cls} onChange={setCls} openInitially={pickerOpens > 0} />
        </div>
        <div className="relative flex items-center flex-1 lg:max-w-md">
          <Icon name="filter_alt" className="absolute left-space-md text-outline" />
          <input id="part-search" type="search" value={qInput} onChange={(e) => setQInput(e.target.value)} aria-label="부품 검색"
            placeholder="품번 또는 규격 (예: P-00000000001, M8)" disabled={searching} aria-describedby={searching ? 'part-search-off' : undefined}
            className="w-full h-8 pl-9 pr-space-md bg-surface-container-low rounded-xl border-0 text-body-sm font-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed" />
        </div>
      </div>
      {searching && (
        <p id="part-search-off" className="-mt-space-md font-label-sm text-label-sm text-on-surface-variant lg:text-right">속성 조건을 지우면 품번·규격 검색을 쓸 수 있습니다</p>
      )}

      <SearchPanel classCode={cls} criteria={search.criteria} mode={search.mode} errors={fieldErrors}
        onSearch={runSearch} onClear={() => go(clearSearch(params))} />

      <ErrorBanner error={error} />

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-space-lg items-start">
        <div className="xl:col-span-6 flex flex-col bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass overflow-hidden">
          <div className="p-space-md bg-surface-container flex items-center justify-between gap-space-sm">
            <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
              <Icon name="table_rows" className="text-primary" /><span>등록 부품 ({data?.total ?? 0}건)</span>
            </div>
            <span className="font-label-sm text-label-sm text-on-surface-variant">행을 누르면 상세가 열립니다</span>
          </div>
          {result && (
            <div className="p-space-md flex flex-col gap-space-xs">
              <span className="font-label-sm text-label-sm text-on-surface-variant">{result.mode === 'similar' ? '비슷한 부품(일부 조건만 맞아도)' : '모든 조건 일치'}</span>
              <SearchSummary criteria={result.criteria} />
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="bg-panel-head text-outline font-label-sm text-label-sm">
                  <th className="py-space-sm px-space-md">품번</th>
                  <th className="py-space-sm px-space-md">부품</th>
                  <th className="py-space-sm px-space-md">분류</th>
                  {result && <th className="py-space-sm px-space-md">일치</th>}
                  <th className="py-space-sm px-space-md text-right">등록일</th>
                </tr>
              </thead>
              <tbody className="font-body-sm text-body-sm">
                {!data && !error && <tr><td colSpan={cols} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
                {!data && error && <tr><td colSpan={cols} className="py-space-lg px-space-md text-center text-on-surface-variant">목록을 불러오지 못했습니다. 위의 오류를 확인하세요.</td></tr>}
                {data?.items.length === 0 && (
                  <tr><td colSpan={cols} className="py-space-lg px-space-md text-center text-on-surface-variant">
                    {result ? '조건에 맞는 부품이 없습니다. 속성 조건을 바꾸거나 비슷한 부품도 보기를 켜 보세요.' : '조건에 맞는 부품이 없습니다. 검색어나 분류를 바꿔 보세요.'}
                  </td></tr>
                )}
                {data?.items.map((p) => {
                  const on = p.part_no === partNo;
                  return (
                    <tr key={p.part_no} tabIndex={0} onClick={() => open(p.part_no)}
                      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(p.part_no); } }}
                      className={`cursor-pointer transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${on ? 'bg-primary/10' : 'hover:bg-surface-container-low'}`}>
                      <td className={`py-space-sm px-space-md font-tabular-data text-primary whitespace-nowrap ${on ? 'font-bold' : 'font-medium'}`}>
                        <span className="inline-flex items-center gap-0.5">{on && <Icon name="arrow_right" size={14} />}{p.part_no}</span>
                      </td>
                      <td className={`py-space-sm px-space-md font-body-md-bold min-w-[12rem] ${on ? 'text-primary' : 'text-on-surface'}`}>{p.label}</td>
                      <td className="py-space-sm px-space-md">
                        <span title={p.path_labels.join(' › ')} className={`inline-block max-w-[10rem] truncate align-bottom px-space-xs py-0.5 rounded-lg font-label-sm text-label-sm ${on ? 'bg-status-proc-soft text-status-proc font-semibold' : 'bg-surface-container text-on-surface-variant'}`}>{p.class_label}</span>
                      </td>
                      {result && <td className="py-space-sm px-space-md align-top">{'matched' in p && <MatchCell hit={p} criteria={result.criteria} mode={result.mode} />}</td>}
                      <td className="py-space-sm px-space-md text-right font-tabular-data text-outline whitespace-nowrap">{formatDate(p.created_at).slice(0, 10)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {data && (result || data.total > data.size) && <Pager page={data.page} size={data.size} total={data.total} onPage={(n) => go(withPage(params, n))} />}
        </div>

        <div className="xl:col-span-6 flex flex-col gap-space-md">
          {partNo ? <PartDetail partNo={partNo} /> : (
            <div className="bg-surface-container-lowest rounded-panel shadow-glass p-space-xl flex flex-col items-center justify-center text-center gap-space-sm min-h-[240px] border-[1.5px] border-dashed border-slate-line">
              <Icon name="ads_click" className="text-outline" size={32} />
              <span className="font-body-md-bold text-body-md-bold text-on-surface">부품을 고르세요</span>
              <span className="font-body-sm text-body-sm text-on-surface-variant">왼쪽 목록에서 부품을 누르면 속성값, 연결 문서, 원문이 여기에 표시됩니다.</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/** 목록·검색 결과 쪽 넘김. 쪽 수는 서버 total·page·size 그대로 */
function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (page: number) => void }) {
  const last = Math.max(1, Math.ceil(total / size));
  return (
    <nav aria-label="검색 결과 쪽" className="p-space-sm flex items-center justify-end gap-space-sm bg-surface-container">
      <span className="font-tabular-data text-label-sm text-on-surface-variant">{page} / {last}쪽</span>
      <Button variant="soft" icon="chevron_left" disabled={page <= 1} onClick={() => onPage(page - 1)}>이전</Button>
      <Button variant="soft" icon="chevron_right" disabled={page * size >= total} onClick={() => onPage(page + 1)}>다음</Button>
    </nav>
  );
}

// 연결 문서가 없을 때의 문구. 서버가 준 출처(origin)의 문구 표일 뿐 판단하지 않는다(CR-002 D10). 그 밖(review)은 기본 문구
// 상세 단추 글자는 낱말 단위로만 줄을 바꾼다('JSON 복/사'처럼 낱말 가운데서 끊기지 않게). 두 줄이면 높이를 늘린다
const BTN_TEXT = '!h-auto min-h-8 py-1 break-keep text-center leading-tight';

/** 보이지 않는 글 상자에 넣어 선택한 뒤 execCommand('copy')로 복사한다. 클립보드 API가 막힌 브라우저용 */
function copyBySelection(text: string): boolean {
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.left = '-9999px';
  document.body.appendChild(area);
  area.select();
  try {
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

const ORIGIN_NOTE: Partial<Record<PartView['origin'], string>> = { seed: '초기 등록 데이터', import: '들여온 데이터' };

function PartDetail({ partNo }: { partNo: string }) {
  const [p, setP] = useState<PartView | null>(null);
  const [json, setJson] = useState<string | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const toast = useToast();

  useEffect(() => {
    let alive = true; // 다른 품번을 고른 뒤 도착한 이전 품번의 응답이 상세·내보낼 JSON을 덮지 않게
    setP(null);
    setJson(null);
    setError(null);
    getPart(partNo).then((v) => { if (alive) setP(v); }, (e: unknown) => { if (alive) setError(asError(e)); }); // A-09
    exportPart(partNo).then((j) => { if (alive) setJson(JSON.stringify(j, null, 2)); }, () => {}); // A-10
    return () => { alive = false; };
  }, [partNo]);

  async function copy() {
    if (!json) return;
    try {
      await navigator.clipboard.writeText(json);
      toast('JSON을 복사했습니다');
    } catch {
      // 클립보드 API가 막혔으면(권한·비보안 주소) 보이지 않는 글 상자에 JSON을 넣어 선택한 뒤 예전 방식으로 복사해 본다
      toast(copyBySelection(json) ? 'JSON을 복사했습니다' : '복사하지 못했습니다. 표준 내보내기로 내려받으세요', 'warn');
    }
  }

  function download() {
    if (!json) return;
    const url = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${partNo}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  if (error) return <ErrorBanner error={error} />;
  if (!p) return <div className="bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass p-space-lg text-on-surface-variant">불러오는 중…</div>;

  return (
    <div className="bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass overflow-hidden p-space-lg flex flex-col gap-space-md">
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-space-sm pb-space-sm">
        <div className="flex flex-col gap-space-xs min-w-0">
          <div className="flex items-center gap-space-xs flex-wrap font-label-sm text-label-sm text-on-surface-variant">
            <span>온톨로지 분류</span>
            {p.path_labels.map((s, i, arr) => (
              <span key={s} className="inline-flex items-center gap-space-xs">
                <Icon name="chevron_right" size={12} className="text-outline" />
                <span className={`px-space-xs py-0.5 rounded-lg ${i === arr.length - 1 ? 'bg-status-proc-soft text-status-proc font-medium' : 'bg-surface-container text-on-surface'}`}>{s}</span>
              </span>
            ))}
          </div>
          <div className="flex items-center gap-space-sm pt-space-xs flex-wrap">
            <span className="px-space-sm py-0.5 rounded-lg bg-primary-container text-on-primary-container font-label-md text-label-md font-bold">{p.part_no}</span>
            <h2 className="font-headline-md text-headline-md text-on-surface">{p.label}</h2>
          </div>
        </div>
        <div className="flex items-center gap-space-xs self-start">
          <Button variant="soft" icon="content_copy" className={BTN_TEXT} onClick={() => void copy()} disabled={!json}>JSON 복사</Button>
          {!PREVIEW_ONLY && <Button variant="primary" icon="file_download" className={BTN_TEXT} onClick={download} disabled={!json}>표준 내보내기</Button>}
        </div>
      </div>

      <div className="flex flex-col gap-space-xs">
        <span className="font-body-md-bold text-body-md-bold text-on-surface">속성값</span>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-space-xs">
          {p.values.map((v) => (
            <div key={v.prop_key} className="p-space-sm rounded-xl bg-surface-container-low flex flex-col gap-1 min-w-0">
              <span className="font-label-sm text-label-sm text-outline">{v.label}</span>
              <span className="font-tabular-data text-body-md-bold text-on-surface break-words">{v.display}</span>
            </div>
          ))}
        </div>
      </div>

      <PartSupplies groups={p.supplies} total={p.supplies_total} />

      <div className="flex flex-col gap-space-xs">
        <div className="flex items-center gap-space-xs">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">연결 문서</span>
          <span className="px-space-xs py-0.5 rounded-lg bg-surface-container text-on-surface-variant font-label-sm text-label-sm">{p.documents.length}건</span>
        </div>
        {p.documents.length === 0 && (
          <span className="font-body-sm text-body-sm text-on-surface-variant">
            {ORIGIN_NOTE[p.origin] ?? '연결된 문서가 없습니다'} · 등록 {formatDate(p.created_at)}
          </span>
        )}
        {p.documents.map((d) => (
          <div key={d.doc_id} className="p-space-sm rounded-xl bg-surface-container-low flex items-center gap-space-sm">
            <Icon name="description" className="text-primary" size={20} />
            <div className="flex flex-col min-w-0 flex-1">
              <span className="font-body-md-bold text-body-md-bold text-on-surface truncate">{d.filename}</span>
              <span className="font-label-sm text-label-sm text-on-surface-variant">{d.doc_no} · 검토 {d.review_no} · 연결 {formatDate(d.linked_at)}</span>
            </div>
            {d.source_kind !== null && <DownloadButton label={`${d.filename} 원본 내려받기`} fetcher={() => downloadDocumentSource(d.doc_id)} />}
          </div>
        ))}
      </div>

      <PartSources documents={p.documents} />
    </div>
  );
}
