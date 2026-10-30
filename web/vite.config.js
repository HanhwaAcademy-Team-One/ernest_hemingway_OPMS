import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    port: 5173,
    // 백엔드(FastAPI)와 붙일 때: VITE_USE_MOCK=false 로 실행하면 /api 요청이 아래로 넘어간다.
    proxy: { '/api': 'http://localhost:8000' }
  }
});
