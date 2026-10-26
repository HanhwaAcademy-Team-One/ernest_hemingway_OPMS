import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { listDocuments } from '../api/client.js';
import { ErrorBanner, ScreenHeader } from '../components/ui.jsx';

export default function ReviewQueuePage() {
  const [docs, setDocs] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    listDocuments({ status: 'review' }).then((r) => setDocs(r.items), setError); // A-11
  }, []);

  return (
    <>
      <ScreenHeader id="S-03" title="검토" sub="검토할 문서를 고르세요." />
      <ErrorBanner error={error} />
      {docs && docs.length === 0 && (
        <div className="banner ok">검토 대기 중인 문서가 없습니다. <Link className="btn link" to="/documents">처리 현황 보기</Link></div>
      )}
      {docs && docs.length > 0 && (
        <div className="box">
          <div className="tbl-wrap">
            <table>
              <thead><tr><th>ID</th><th>문서</th><th /></tr></thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.document_id}>
                    <td className="mono">{d.document_id}</td>
                    <td>{d.file_name}</td>
                    <td><Link className="btn primary" to={`/review/${d.draft_id}`}>검토하기</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}
