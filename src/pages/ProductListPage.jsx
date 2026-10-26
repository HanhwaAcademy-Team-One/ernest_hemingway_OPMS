import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { listProducts } from '../api/client.js';
import { ErrorBanner, ScreenHeader, formatDate } from '../components/ui.jsx';

const CATEGORIES = ['전체', '펌프', '밸브', '전동기', '감속기'];

export default function ProductListPage() {
  const [q, setQ] = useState('');
  const [category, setCategory] = useState('전체');
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const navigate = useNavigate();

  useEffect(() => {
    const t = setTimeout(() => {
      listProducts({ q, category: category === '전체' ? undefined : category }) // A-08
        .then((r) => { setData(r); setError(null); }, setError);
    }, 200);
    return () => clearTimeout(t);
  }, [q, category]);

  return (
    <>
      <ScreenHeader id="S-04" title="제품 목록" sub={data ? `검색 결과 ${data.total}개` : ' '}>
        <Link className="btn primary" to="/upload">새 문서 등록</Link>
      </ScreenHeader>
      <ErrorBanner error={error} />
      <div className="toolbar">
        <input className="search" id="product-search" type="search" placeholder="제품명 또는 모델번호" aria-label="검색"
          value={q} onChange={(e) => setQ(e.target.value)} />
        {CATEGORIES.map((c) => (
          <button key={c} type="button" className={`fchip ${category === c ? 'on' : ''}`} onClick={() => setCategory(c)}>{c}</button>
        ))}
      </div>
      <div className="box">
        <div className="tbl-wrap">
          <table>
            <thead><tr><th>ID</th><th>제품명</th><th>모델번호</th><th>제조사</th><th>분류</th><th>등록일</th></tr></thead>
            <tbody>
              {!data && <tr><td colSpan={6} className="hint">불러오는 중…</td></tr>}
              {data?.items.length === 0 && <tr><td colSpan={6} className="hint">조건에 맞는 제품이 없습니다. 검색어나 분류를 바꿔 보세요.</td></tr>}
              {data?.items.map((p) => (
                <tr key={p.product_id} className="click" tabIndex={0}
                  onClick={() => navigate(`/products/${p.product_id}`)}
                  onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), navigate(`/products/${p.product_id}`))}>
                  <td className="mono">{p.product_id}</td><td>{p.name}</td><td>{p.model_number}</td>
                  <td>{p.manufacturer}</td><td>{p.class_label}</td><td className="tnum hint">{formatDate(p.registered_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
