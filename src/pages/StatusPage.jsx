import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { listDocuments, processDocument } from '../api/client.js';
import { ErrorBanner, STAGE_LABELS, ScreenHeader, StageBar, StatusChip, formatDate, usePolling } from '../components/ui.jsx';

const REJECT_LABELS = { DUPLICATE: '기존 제품과 중복', LOW_QUALITY: '문서 품질이 낮아 추출 불가', NOT_PRODUCT: '제품 문서가 아님', OTHER: '기타' };

function stageText(d) {
  if (d.status === 'processing') return `${STAGE_LABELS[d.current_stage]} 중`;
  if (d.status === 'failed') return d.error?.message;
  if (d.status === 'rejected') return `반려 사유: ${REJECT_LABELS[d.error?.code] || d.error?.code}${d.error?.message ? ` (${d.error.message})` : ''}`;
  if (d.status === 'uploaded') return '처리 대기';
  return '5단계 완료';
}

export default function StatusPage() {
  const [docs, setDocs] = useState(null);
  const [error, setError] = useState(null);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    try {
      const { items } = await listDocuments(); // A-11
      setDocs(items);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  // 처리 중인 문서가 있는 동안만 2초마다 다시 조회한다. (A-03을 문서마다 부르는 대신 목록으로 한 번에)
  usePolling(load, 2000, !!docs?.some((d) => d.status === 'processing'));

  async function retry(d) {
    try {
      await processDocument(d.document_id, d.error?.stage); // A-02 다시 처리
      load();
    } catch (e) {
      setError(e);
    }
  }

  return (
    <>
      <ScreenHeader id="S-02" title="처리 현황" sub="단계: 업로드 → 파싱 → 속성 추출 → 온톨로지 매핑 → 검증. 처리 중인 문서는 자동으로 갱신됩니다.">
        <Link className="btn" to="/upload">문서 더 올리기</Link>
      </ScreenHeader>
      <ErrorBanner error={error} />
      <div className="box">
        <div className="tbl-wrap">
          <table>
            <thead><tr><th>ID</th><th>문서</th><th>진행 단계</th><th>상태</th><th>올린 시각</th><th /></tr></thead>
            <tbody>
              {!docs && <tr><td colSpan={6} className="hint">불러오는 중…</td></tr>}
              {docs?.map((d) => (
                <tr key={d.document_id}>
                  <td className="mono">{d.document_id}</td>
                  <td>{d.file_name}</td>
                  <td><StageBar stages={d.stages} /><div className="stepname">{stageText(d)}</div></td>
                  <td><StatusChip status={d.status} /></td>
                  <td className="tnum hint">{formatDate(d.created_at)}</td>
                  <td>
                    {d.status === 'review' && <button type="button" className="btn primary" onClick={() => navigate(`/review/${d.draft_id}`)}>검토하기</button>}
                    {d.status === 'failed' && <button type="button" className="btn" onClick={() => retry(d)}>다시 처리</button>}
                    {d.status === 'registered' && <Link className="btn link" to={`/products/${d.product_id}`}>제품 보기</Link>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
