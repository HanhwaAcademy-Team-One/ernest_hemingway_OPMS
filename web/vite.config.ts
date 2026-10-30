/// <reference types="vitest" />
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    port: 5173,
    // /api 요청은 FastAPI(데모 백엔드 REGISTRY_BACKEND=gold 또는 실제 API)로 넘긴다
    proxy: { '/api': 'http://127.0.0.1:8000' }
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    restoreMocks: true
  }
});
