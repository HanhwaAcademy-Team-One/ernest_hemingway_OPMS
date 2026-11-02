// 확장 기능: 제품 목록·상세(팀 목업 S-04 원본). VITE_FEATURE_PRODUCTS=false인 동안 라우트와 메뉴에서 숨긴다(D8).
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { PRODUCT_CATEGORIES as CATEGORIES, exportProduct, getProduct, listProducts, type ProductPage, type ProductView } from '../api/products';
import { Button, ErrorBanner, Icon, asError, btnClass, formatDate, useToast, type ShownError } from '../components/ui';
import { productPath } from '../lib/paths';

const PREVIEW_ONLY = import.meta.env.VITE_ROUTER === 'memory'; // 미리보기 페이지에서는 파일 저장이 막혀 있다

export default function ProductsPage() {
  const { productId } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const cat = (params.get('cat') || 'ALL').toUpperCase();
  const q = params.get('q') || '';
  const [qInput, setQInput] = useState(q);
  const [data, setData] = useState<ProductPage | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState<ShownError | null>(null);

  useEffect(() => setQInput(q), [q]);

  // 분류별 개수 (필터 버튼 배지)
  useEffect(() => {
    listProducts({ size: 500 }).then((r) => {
      const c: Record<string, number> = { ALL: r.total };
      for (const x of CATEGORIES.slice(1)) c[x.code] = r.items.filter((p) => p.category === x.api).length;
      setCounts(c);
    }, () => {});
  }, [productId]);

  useEffect(() => {
    const api = CATEGORIES.find((c) => c.code === cat)?.api;
    listProducts({ q, category: api }) // A-08
      .then((r) => { setData(r); setError(null); }, (e: unknown) => setError(asError(e)));
  }, [q, cat, productId]);

  // 검색어는 잠깐 멈춘 뒤 주소에 반영
  useEffect(() => {
    if (qInput === q) return;
    const t = setTimeout(() => {
      const next = new URLSearchParams(params);
      if (qInput.trim()) next.set('q', qInput.trim()); else next.delete('q');
      setParams(next, { replace: true });
    }, 250);
    return () => clearTimeout(t);
  }, [qInput]); // eslint-disable-line react-hooks/exhaustive-deps

  const setCat = (code: string) => {
    const next = new URLSearchParams(params);
    if (code === 'ALL') next.delete('cat'); else next.set('cat', code);
    navigate(`${productId ? productPath(productId) : '/products'}?${next}`);
  };
  const open = (id: string) => navigate(`${productPath(id)}${params.toString() ? `?${params}` : ''}`);

  return (
    <div className="flex flex-col w-full gap-space-lg">
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-space-md bg-surface-container-lowest p-space-lg rounded-xl shadow-sm">
        <div className="flex flex-col gap-space-xs">
          <div className="flex items-center gap-space-sm flex-wrap">
            <span className="px-space-sm py-0.5 rounded bg-primary-container text-on-primary-container font-label-sm text-label-sm">S-04</span>
            <h1 className="font-headline-md text-headline-md text-on-surface">제품 목록 및 상세 사양</h1>
          </div>
          <p className="font-body-sm text-body-sm text-on-surface-variant">검토를 거쳐 등록된 제품과 BOM 부품을 조회하고 표준 JSON으로 내보냅니다.</p>
        </div>
        <div className="flex items-center gap-space-sm self-stretch md:self-auto justify-end">
          <div className="px-space-md py-space-xs rounded bg-surface-container-low flex flex-col items-end">
            <span className="font-label-sm text-label-sm text-on-surface-variant uppercase">검색 결과</span>
            <span className="font-tabular-data text-headline-sm text-primary font-bold">{data?.total ?? '-'} <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">개</span></span>
          </div>
          <Link to="/upload" className={btnClass('primary', 'h-9')}><Icon name="add_circle" /><span>새 문서 등록</span></Link>
        </div>
      </div>

      <div className="flex flex-col lg:flex-row items-stretch lg:items-center justify-between gap-space-md bg-surface-container-lowest p-space-md rounded-xl shadow-sm">
        <div className="flex items-center gap-space-xs overflow-x-auto pb-1 lg:pb-0">
          <span className="font-label-sm text-label-sm text-outline px-space-xs uppercase tracking-wider whitespace-nowrap">분류</span>
          {CATEGORIES.map((c) => {
            const on = c.code === cat;
            return (
              <button key={c.code} type="button" onClick={() => setCat(c.code)} aria-pressed={on}
                className={`flex items-center gap-1.5 h-8 px-space-md rounded font-label-md text-label-md transition-all whitespace-nowrap ${on ? 'bg-primary text-on-primary shadow-sm' : 'bg-surface-container hover:bg-surface-container-high text-on-surface-variant'}`}>
                <span>{c.short}</span>
                <span className={`px-1.5 rounded-full text-[10px] ${on ? 'bg-white/20' : 'bg-surface-container-highest text-on-surface'}`}>{counts[c.code] ?? '-'}</span>
              </button>
            );
          })}
        </div>
        <div className="relative flex items-center flex-1 lg:max-w-md">
          <Icon name="filter_alt" className="absolute left-space-md text-outline" />
          <input id="product-search" type="search" value={qInput} onChange={(e) => setQInput(e.target.value)} aria-label="제품 검색"
            placeholder="제품명 또는 모델번호 (예: HP-3000A)"
            className="w-full h-8 pl-9 pr-space-md bg-surface-container-low rounded border-0 text-body-sm font-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-1 focus:ring-primary" />
        </div>
      </div>

      <ErrorBanner error={error} />

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-space-lg items-start">
        <div className="xl:col-span-6 flex flex-col bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
          <div className="p-space-md bg-surface-container flex items-center justify-between gap-space-sm">
            <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
              <Icon name="table_rows" className="text-primary" /><span>등록 제품 ({data?.total ?? 0}건)</span>
            </div>
            <span className="font-label-sm text-label-sm text-on-surface-variant">행을 누르면 상세가 열립니다</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="bg-slate-sunk text-outline font-label-sm text-label-sm">
                  <th className="py-space-sm px-space-md">ID</th>
                  <th className="py-space-sm px-space-md">제품명</th>
                  <th className="py-space-sm px-space-md">모델번호</th>
                  <th className="py-space-sm px-space-md">제조사</th>
                  <th className="py-space-sm px-space-md">분류</th>
                  <th className="py-space-sm px-space-md text-right">등록일</th>
                </tr>
              </thead>
              <tbody className="font-body-sm text-body-sm">
                {!data && <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
                {data?.items.length === 0 && <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">조건에 맞는 제품이 없습니다. 검색어나 분류를 바꿔 보세요.</td></tr>}
                {data?.items.map((p) => {
                  const on = p.product_id === productId;
                  return (
                    <tr key={p.product_id} tabIndex={0} onClick={() => open(p.product_id)}
                      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(p.product_id); } }}
                      className={`cursor-pointer transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${on ? 'bg-primary/10' : 'hover:bg-surface-container-low'}`}>
                      <td className={`py-space-sm px-space-md font-tabular-data text-primary whitespace-nowrap ${on ? 'font-bold' : 'font-medium'}`}>
                        <span className="inline-flex items-center gap-0.5">{on && <Icon name="arrow_right" size={14} />}{p.product_id}</span>
                      </td>
                      <td className={`py-space-sm px-space-md font-body-md-bold min-w-[11rem] ${on ? 'text-primary' : 'text-on-surface'}`}>{p.name}</td>
                      <td className="py-space-sm px-space-md font-tabular-data text-on-surface-variant whitespace-nowrap">{p.model_number}</td>
                      <td className="py-space-sm px-space-md text-on-surface whitespace-nowrap">{p.manufacturer}</td>
                      <td className="py-space-sm px-space-md">
                        <span className={`px-space-xs py-0.5 rounded font-label-sm text-label-sm whitespace-nowrap ${on ? 'bg-status-proc-soft text-status-proc font-semibold' : 'bg-surface-container text-on-surface-variant'}`}>{p.category}/{p.class_label}</span>
                      </td>
                      <td className="py-space-sm px-space-md text-right font-tabular-data text-outline whitespace-nowrap">{formatDate(p.registered_at).slice(0, 10)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="xl:col-span-6 flex flex-col gap-space-md">
          {productId ? <ProductDetail productId={productId} /> : (
            <div className="bg-surface-container-lowest rounded-xl shadow-sm p-space-xl flex flex-col items-center justify-center text-center gap-space-sm min-h-[240px] border-[1.5px] border-dashed border-slate-line">
              <Icon name="ads_click" className="text-outline" size={32} />
              <span className="font-body-md-bold text-body-md-bold text-on-surface">제품을 고르세요</span>
              <span className="font-body-sm text-body-sm text-on-surface-variant">왼쪽 목록에서 제품을 누르면 속성, BOM, 표준 JSON이 여기에 표시됩니다.</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function ProductDetail({ productId }: { productId: string }) {
  const [p, setP] = useState<ProductView | null>(null);
  const [json, setJson] = useState<string | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const toast = useToast();

  useEffect(() => {
    setP(null);
    setJson(null);
    setError(null);
    getProduct(productId).then(setP, (e: unknown) => setError(asError(e))); // A-09
    exportProduct(productId).then((j) => setJson(JSON.stringify(j, null, 2)), () => {}); // A-10
  }, [productId]);

  async function copy() {
    if (!json) return;
    try {
      await navigator.clipboard.writeText(json);
      toast('JSON을 복사했습니다');
    } catch {
      const pre = document.getElementById('json-pre');
      const sel = getSelection();
      if (pre && sel) {
        const r = document.createRange();
        r.selectNodeContents(pre);
        sel.removeAllRanges();
        sel.addRange(r);
      }
      toast('복사가 막혀 있어 텍스트를 선택해 두었습니다', 'warn');
    }
  }

  function download() {
    if (!json) return;
    const url = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${productId}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  if (error) return <ErrorBanner error={error} />;
  if (!p) return <div className="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg text-on-surface-variant">불러오는 중…</div>;

  return (
    <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden p-space-lg flex flex-col gap-space-md">
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-space-sm pb-space-sm">
        <div className="flex flex-col gap-space-xs min-w-0">
          <div className="flex items-center gap-space-xs flex-wrap font-label-sm text-label-sm text-on-surface-variant">
            <span>온톨로지 분류</span>
            {p.ontology_class.path.map((s, i, arr) => (
              <span key={s} className="inline-flex items-center gap-space-xs">
                <Icon name="chevron_right" size={12} className="text-outline" />
                <span className={`px-space-xs py-0.5 rounded ${i === arr.length - 1 ? 'bg-status-proc-soft text-status-proc font-medium' : 'bg-surface-container text-on-surface'}`}>{s}</span>
              </span>
            ))}
          </div>
          <div className="flex items-center gap-space-sm pt-space-xs flex-wrap">
            <span className="px-space-sm py-0.5 rounded bg-primary-container text-on-primary-container font-label-md text-label-md font-bold">{p.product_id}</span>
            <h2 className="font-headline-md text-headline-md text-on-surface">{p.name}</h2>
          </div>
        </div>
        <div className="flex items-center gap-space-xs self-start">
          <Button variant="soft" icon="content_copy" onClick={() => void copy()} disabled={!json}>JSON 복사</Button>
          {!PREVIEW_ONLY && <Button variant="primary" icon="file_download" onClick={download} disabled={!json}>표준 내보내기</Button>}
        </div>
      </div>

      <div className="p-space-md bg-surface-container-low rounded-lg flex flex-col gap-space-xs">
        <span className="font-label-sm text-label-sm text-outline uppercase tracking-wider">원본 문서</span>
        {p.source_document ? (
          <div className="flex items-center gap-space-sm pt-1">
            <Icon name="description" className="text-primary" size={24} />
            <div className="flex flex-col">
              <span className="font-body-md-bold text-body-md-bold text-on-surface">{p.source_document.file_name}</span>
              <span className="font-label-sm text-label-sm text-on-surface-variant">문서 {p.source_document.document_id} · 등록 {formatDate(p.registered_at)}</span>
            </div>
          </div>
        ) : (
          <span className="font-body-sm text-body-sm text-on-surface-variant">초기 등록 데이터 · 등록 {formatDate(p.registered_at)}</span>
        )}
      </div>

      <div className="flex flex-col gap-space-xs">
        <span className="font-body-md-bold text-body-md-bold text-on-surface">속성</span>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-space-xs">
          {[['모델번호', p.model_number], ['제조사', p.manufacturer]].map(([k, v]) => (
            <div key={k} className="p-space-sm rounded bg-surface-container-low flex flex-col gap-1 min-w-0">
              <span className="font-label-sm text-label-sm text-outline">{k}</span>
              <span className="font-body-md-bold text-body-md-bold text-on-surface break-words">{v}</span>
            </div>
          ))}
          {p.attributes.map((a) => (
            <div key={a.key} className="p-space-sm rounded bg-surface-container-low flex flex-col gap-1 min-w-0">
              <span className="font-label-sm text-label-sm text-outline">{a.label}</span>
              <span className="font-tabular-data text-body-md-bold text-on-surface">{a.value}{a.unit && <span className="font-body-sm text-body-sm font-normal"> {a.unit}</span>}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-space-xs">
        <div className="flex items-center gap-space-xs">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">BOM 부품</span>
          <span className="px-space-xs py-0.5 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm">{p.bom.length}종</span>
        </div>
        <div className="flex flex-col gap-space-xs">
          {p.bom.map((b) => (
            <div key={b.component} className={`p-space-sm rounded flex items-center justify-between gap-space-sm ${b.product_id ? 'bg-primary-fixed/30' : 'bg-surface-container-low'}`}>
              <div className="flex items-center gap-space-sm min-w-0 flex-wrap">
                <Icon name={b.product_id ? 'link' : 'settings'} className={b.product_id ? 'text-primary' : 'text-outline'} />
                <span className="font-body-md-bold text-body-md-bold text-on-surface">{b.component}</span>
                {b.product_id && (
                  <Link to={productPath(b.product_id)} className="flex items-center gap-0.5 px-space-xs py-0.5 rounded bg-primary text-on-primary font-label-sm text-label-sm hover:underline">
                    {b.product_id} 보기
                  </Link>
                )}
              </div>
              <span className="font-tabular-data text-body-sm text-on-surface-variant whitespace-nowrap">수량 <span className="font-bold text-on-surface">{b.quantity}</span></span>
            </div>
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-space-xs">
        <div className="flex items-center justify-between">
          <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider">표준 JSON 미리보기 (임시 형식)</span>
          <span className="font-label-sm text-label-sm text-outline">A-10</span>
        </div>
        <div className="bg-slate-ink p-space-md rounded-lg overflow-x-auto">
          <pre id="json-pre" className="font-tabular-data text-[11px] leading-relaxed text-slate-300 m-0 max-h-80 overflow-auto">{json || '불러오는 중…'}</pre>
        </div>
      </div>
    </div>
  );
}
