import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { exportProduct, getProduct } from '../api/client.js';
import { ErrorBanner, ScreenHeader, formatDate, useToast } from '../components/ui.jsx';

export default function ProductDetailPage() {
  const { productId } = useParams();
  const [p, setP] = useState(null);
  const [json, setJson] = useState(null);
  const [error, setError] = useState(null);
  const toast = useToast();

  useEffect(() => {
    setP(null);
    setJson(null);
    getProduct(productId).then(setP, setError); // A-09
  }, [productId]);

  async function toggleJson() {
    if (json) return setJson(null);
    try {
      setJson(JSON.stringify(await exportProduct(productId), null, 2)); // A-10
    } catch (e) {
      setError(e);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(json);
      toast('JSON을 복사했습니다');
    } catch {
      const r = document.createRange();
      r.selectNodeContents(document.getElementById('json-pre'));
      getSelection().removeAllRanges();
      getSelection().addRange(r);
      toast('복사가 막혀 있어 텍스트를 선택해 두었습니다');
    }
  }

  if (error && !p) return <><ScreenHeader id="S-04" title="제품 상세" /><ErrorBanner error={error} /><Link className="btn" to="/products">← 목록</Link></>;
  if (!p) return <p className="hint">불러오는 중…</p>;

  return (
    <>
      <ScreenHeader id="S-04" title="제품 상세" sub={`${p.product_id} · 등록일 ${formatDate(p.registered_at)}`}>
        <Link className="btn" to="/products">← 목록</Link>
        <button type="button" className="btn primary" onClick={toggleJson}>{json ? 'JSON 닫기' : 'JSON 내보내기'}</button>
      </ScreenHeader>
      <div>
        <h3 className="pname">{p.name}</h3>
        <div className="path">{p.ontology_class.path.map((s) => <span key={s}>{s}</span>)}</div>
      </div>
      {json && (
        <div className="box">
          <div className="card-h">표준 JSON (임시 형식) <button type="button" className="btn link" onClick={copy}>복사</button></div>
          <pre className="json" id="json-pre">{json}</pre>
        </div>
      )}
      <div className="detail">
        <div className="box">
          <div className="card-h">속성</div>
          <dl className="kv">
            <dt>모델번호</dt><dd>{p.model_number}</dd>
            <dt>제조사</dt><dd>{p.manufacturer}</dd>
            {p.attributes.map((a) => <FragmentRow key={a.key} label={a.label} value={`${a.value}${a.unit ? ` ${a.unit}` : ''}`} />)}
            <dt>원본 문서</dt>
            <dd>{p.source_document ? <span className="mono">{p.source_document.document_id} · {p.source_document.file_name}</span> : <span className="hint">초기 등록 데이터</span>}</dd>
          </dl>
        </div>
        <div className="box">
          <div className="card-h">BOM 부품 <span className="hint">{p.bom.length}종</span></div>
          <ul className="bom">
            {p.bom.map((b) => (
              <li key={b.component}>
                <span>{b.product_id ? <Link to={`/products/${b.product_id}`}>{b.component}</Link> : b.component}</span>
                <span className="tnum hint">× {b.quantity}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </>
  );
}

function FragmentRow({ label, value }) {
  return <><dt>{label}</dt><dd className="tnum">{value}</dd></>;
}
