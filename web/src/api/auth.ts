// 로그인 API(KAN-124). /api/v1 밖(/api/auth)이라 client.ts의 BASE와 따로 둔다. 쿠키(HttpOnly)는 브라우저가 붙이므로
// 화면은 토큰을 보지도 저장하지도 않는다. 오류는 client.ts의 ApiError로 던져 서버 문장을 그대로 보인다.
import type { ErrorBody, LoginIn, MeView } from '../contract.gen';
import { ApiError } from './client';

const API_V1 = import.meta.env.VITE_API_BASE || '/api/v1';
/** /api/v1 → /api/auth(개발에서 VITE_API_BASE로 API를 바로 부를 때도 같은 서버) */
export const AUTH_BASE = API_V1.replace(/\/v1\/?$/, '/auth');

async function call<T>(method: 'GET' | 'POST', path: string, body?: LoginIn): Promise<T> {
  const res = await fetch(AUTH_BASE + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined
  });
  const data: unknown = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const error = data && typeof data === 'object' && 'error' in data ? (data as { error: Partial<ErrorBody> }).error : null;
    throw new ApiError(res.status, error);
  }
  return data as T;
}

export const login = (body: LoginIn) => call<MeView>('POST', '/login', body);
export const fetchMe = () => call<MeView>('GET', '/me');
export const logout = () => call<null>('POST', '/logout');
