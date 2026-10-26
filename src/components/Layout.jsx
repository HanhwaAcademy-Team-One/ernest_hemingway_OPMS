import { useCallback, useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { isMock, listDocuments } from '../api/client.js';
import { reset } from '../api/mockServer.js';
import { ToastProvider, usePolling } from './ui.jsx';

export default function Layout() {
  const location = useLocation();
  const navigate = useNavigate();
  const [counts, setCounts] = useState({ review: 0, processing: 0 });

  const refresh = useCallback(async () => {
    try {
      const { items } = await listDocuments();
      setCounts({
        review: items.filter((d) => d.status === 'review').length,
        processing: items.filter((d) => d.status === 'processing').length
      });
    } catch {
      /* 메뉴 숫자는 실패해도 화면을 막지 않는다 */
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh, location.pathname]);
  usePolling(refresh, 3000);

  const resetMock = () => {
    reset();
    navigate('/upload');
    refresh();
  };

  return (
    <ToastProvider>
      <div className="app">
        <nav className="nav" aria-label="주 메뉴">
          <div className="brand">제품 등록</div>
          <NavLink to="/upload">문서 업로드</NavLink>
          <NavLink to="/documents">
            <span>처리 현황</span>
            {counts.processing > 0 && <span className="badge">{counts.processing} 처리 중</span>}
          </NavLink>
          <NavLink to="/review">
            <span>검토 대기</span>
            {counts.review > 0 && <span className="badge">{counts.review}</span>}
          </NavLink>
          <NavLink to="/products">제품 목록</NavLink>
          {isMock && (
            <div className="mockbox">
              <span className="hint">가짜 API 사용 중</span>
              <button type="button" className="btn small" onClick={resetMock}>예시 데이터 초기화</button>
            </div>
          )}
        </nav>
        <main className="screen">
          <Outlet />
        </main>
      </div>
    </ToastProvider>
  );
}
