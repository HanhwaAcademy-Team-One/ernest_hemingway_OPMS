// 화면 기능 플래그. 빌드 때 .env의 값으로 정해진다. 화면에서 보이거나 입력하는 것만 정하고, 계약·서버 동작은 바꾸지 않는다.

/** 협력사 표시·입력(KAN-105). 'true'일 때만 보인다.
 *  끄면 업로드는 협력사 없이(사내 문서) 가고, 이미 협력사가 붙은 문서·부품도 화면에 협력사를 보이지 않는다 */
export const FEATURE_SUPPLIERS = import.meta.env.VITE_FEATURE_SUPPLIERS === 'true';
