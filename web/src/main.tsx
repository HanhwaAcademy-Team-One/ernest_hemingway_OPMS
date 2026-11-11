import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter, MemoryRouter } from 'react-router-dom';
import App from './App';
import AuthGate from './components/auth/AuthGate';
import './index.css';

// 미리보기용 단일 HTML 빌드에서는 주소창을 쓸 수 없어 MemoryRouter를 쓴다.
const Router = import.meta.env.VITE_ROUTER === 'memory' ? MemoryRouter : BrowserRouter;
const root = document.getElementById('root');
if (!root) throw new Error('#root 요소가 없습니다');

ReactDOM.createRoot(root).render(
  <React.StrictMode>
    <Router>
      {/* KAN-124. 로그인하지 않았으면 앱 대신 로그인 화면 */}
      <AuthGate>
        <App />
      </AuthGate>
    </Router>
  </React.StrictMode>
);
