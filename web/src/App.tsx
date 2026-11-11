import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { FEATURE_PRODUCTS } from './api/products';
import Layout from './components/Layout';
import DashboardPage from './pages/DashboardPage';
import DiffPage from './pages/ontology/DiffPage';
import ProposalReviewPage from './pages/ontology/proposals/ProposalReviewPage';
import ProposalsPage from './pages/ontology/proposals/ProposalsPage';
import VersionPage from './pages/ontology/VersionPage';
import VersionsPage from './pages/ontology/VersionsPage';
import PartsPage from './pages/PartsPage';
import ProductsPage from './pages/ProductsPage';
import ReviewPage from './pages/ReviewPage';
import FailurePage from './pages/FailurePage';
import SplitPage from './pages/SplitPage';
import StatusPage from './pages/StatusPage';

/** 예전 검토 대기 주소(/review?…)는 쿼리를 그대로 두고 처리 현황의 검토 대기 보기로 넘긴다(KAN-114) */
function ReviewQueueRedirect() {
  const params = new URLSearchParams(useLocation().search);
  params.set('view', 'queue');
  return <Navigate to={`/documents?${params.toString()}`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        {/* 첫 화면은 대시보드(KAN-128 결정 1A) */}
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        {/* 업로드 화면은 처리 현황의 업로드 대기열이 됐다(KAN-114). 예전 주소는 처리 현황으로 */}
        <Route path="/upload" element={<Navigate to="/documents" replace />} />
        <Route path="/documents" element={<StatusPage />} />
        <Route path="/documents/:docId/split" element={<SplitPage />} />
        <Route path="/documents/:docId/failure" element={<FailurePage />} />
        <Route path="/review" element={<ReviewQueueRedirect />} />
        <Route path="/review/:reviewId" element={<ReviewPage />} />
        <Route path="/parts" element={<PartsPage />} />
        <Route path="/parts/:partNo" element={<PartsPage />} />
        {FEATURE_PRODUCTS && <Route path="/products" element={<ProductsPage />} />}
        {FEATURE_PRODUCTS && <Route path="/products/:productId" element={<ProductsPage />} />}
        <Route path="/ontology/versions" element={<VersionsPage />} />
        <Route path="/ontology/versions/:version" element={<VersionPage />} />
        <Route path="/ontology/versions/:base/diff/:target" element={<DiffPage />} />
        <Route path="/ontology/proposals" element={<ProposalsPage />} />
        <Route path="/ontology/proposals/:proposalId" element={<ProposalReviewPage />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
