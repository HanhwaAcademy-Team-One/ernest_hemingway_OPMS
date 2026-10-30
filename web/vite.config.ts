/// <reference types="vitest" />
import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const contractsDir = fileURLToPath(new URL('../contracts', import.meta.url));

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  base: './',
  define: {
    // 가짜 API는 개발 서버·테스트에서만 번들에 들어간다. 운영 빌드에서는 false로 바뀌어 동적 import까지 사라진다.
    // 단일 HTML 미리보기(build:preview)만 VITE_PREVIEW_BUNDLE=true로 가짜 API를 넣는다.
    __MOCK_ENABLED__: JSON.stringify(mode !== 'production' || process.env.VITE_PREVIEW_BUNDLE === 'true')
  },
  server: {
    port: 5173,
    // VITE_USE_MOCK=false로 실행하면 /api 요청이 FastAPI로 넘어간다.
    proxy: { '/api': 'http://127.0.0.1:8000' },
    // 가짜 API의 예시 데이터는 ../contracts/examples(계약 예시)를 그대로 읽는다
    fs: { allow: ['.', contractsDir] }
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    restoreMocks: true
  }
}));
