// 로그인 사용자 컨텍스트(KAN-124). 값은 서버가 준 MeView(이름·역할)이고 화면은 그리기에만 쓴다(권한 판단은 서버가 한다).
// 관문(AuthGate) 밖에서는 null이다.
import { createContext, useContext } from 'react';
import type { MeView } from '../../contract.gen';

export interface AuthValue {
  user: MeView;
  logout: () => Promise<void>;
}

export const AuthContext = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue | null {
  return useContext(AuthContext);
}
