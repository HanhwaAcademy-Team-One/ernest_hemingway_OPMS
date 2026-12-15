// 5173번을 다른 개발 서버가 쓰고 있을 때 OPMS 웹을 다른 포트로 띄우는 임시 설정(커밋하지 않는다).
// 기본 설정의 문자열 프록시는 Host를 대상(127.0.0.1:8000)으로 바꿔 보내서, 출처(Origin)가 5173이 아닌 포트의 쓰기 요청이
// FORBIDDEN_ORIGIN으로 거절된다. Host를 그대로 두면 Host와 Origin이 같아 통과한다. settings.yaml의 허용 출처는 그대로다.
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    port: 5174,
    proxy: { '/api': { target: process.env.REGISTRY_API_URL || 'http://127.0.0.1:8000', changeOrigin: false } }
  }
});
