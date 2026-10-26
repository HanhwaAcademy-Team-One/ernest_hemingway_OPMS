import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout.jsx';
import UploadPage from './pages/UploadPage.jsx';
import StatusPage from './pages/StatusPage.jsx';
import ReviewPage from './pages/ReviewPage.jsx';
import ReviewQueuePage from './pages/ReviewQueuePage.jsx';
import ProductListPage from './pages/ProductListPage.jsx';
import ProductDetailPage from './pages/ProductDetailPage.jsx';

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Navigate to="/upload" replace />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/documents" element={<StatusPage />} />
        <Route path="/review" element={<ReviewQueuePage />} />
        <Route path="/review/:draftId" element={<ReviewPage />} />
        <Route path="/products" element={<ProductListPage />} />
        <Route path="/products/:productId" element={<ProductDetailPage />} />
        <Route path="*" element={<Navigate to="/upload" replace />} />
      </Route>
    </Routes>
  );
}
