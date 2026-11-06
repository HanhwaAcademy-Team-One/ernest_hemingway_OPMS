/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** API 접두사. 기본 /api/v1(개발 서버가 127.0.0.1:8000으로 넘긴다) */
  readonly VITE_API_BASE?: string;
  /** 'true'면 확장 기능(제품·BOM) 화면을 보인다. 뼈대에서는 숨긴다(D8) */
  readonly VITE_FEATURE_PRODUCTS?: string;
  /** 'true'면 협력사 표시·입력을 보인다. 기본은 숨긴다(KAN-105) */
  readonly VITE_FEATURE_SUPPLIERS?: string;
  /** 'memory'면 MemoryRouter(단일 HTML 미리보기) */
  readonly VITE_ROUTER?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
