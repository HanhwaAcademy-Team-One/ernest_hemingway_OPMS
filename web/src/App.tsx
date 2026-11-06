import { Navigate, Route, Routes } from 'react-router-dom';
import { FEATURE_PRODUCTS } from './api/products';
import Layout from './components/Layout';
import DiffPage from './pages/ontology/DiffPage';
import ProposalReviewPage from './pages/ontology/proposals/ProposalReviewPage';
import ProposalsPage from './pages/ontology/proposals/ProposalsPage';
import VersionPage from './pages/ontology/VersionPage';
import VersionsPage from './pages/ontology/VersionsPage';
import PartsPage from './pages/PartsPage';
import ProductsPage from './pages/ProductsPage';
import ReviewPage from './pages/ReviewPage';
import ReviewQueuePage from './pages/ReviewQueuePage';
import SplitPage from './pages/SplitPage';
import StatusPage from './pages/StatusPage';
import UploadPage from './pages/UploadPage';

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Navigate to="/upload" replace />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/documents" element={<StatusPage />} />
        <Route path="/documents/:docId/split" element={<SplitPage />} />
        <Route path="/review" element={<ReviewQueuePage />} />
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
        <Route path="*" element={<Navigate to="/upload" replace />} />
      </Route>
    </Routes>
  );
}
