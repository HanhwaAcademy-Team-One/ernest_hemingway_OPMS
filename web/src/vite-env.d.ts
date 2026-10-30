/// <reference types="vite/client" />

/** vite.config.ts의 define. 운영 빌드에서는 false라 가짜 API가 번들에 들어가지 않는다. */
declare const __MOCK_ENABLED__: boolean;

interface ImportMetaEnv {
  /** 'false'면 개발 서버에서도 가짜 API 대신 실제 API를 부른다 */
  readonly VITE_USE_MOCK?: string;
  /** 실제 API 접두사. 기본 /api/v1 */
  readonly VITE_API_BASE?: string;
  /** 'true'면 확장 기능(제품·BOM) 화면을 보인다. 뼈대에서는 숨긴다(D8) */
  readonly VITE_FEATURE_PRODUCTS?: string;
  /** 'memory'면 MemoryRouter(단일 HTML 미리보기) */
  readonly VITE_ROUTER?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
