// 로그인 만료 알림(KAN-124). API 요청이 401을 받으면 client.ts가 알리고, 로그인 관문(AuthGate)이 듣고 로그인 화면으로 바꾼다.
// 관문 밖에서 그린 화면(테스트 등)에는 듣는 쪽이 없어 아무 일도 일어나지 않는다.
type Listener = () => void;

const listeners = new Set<Listener>();

/** 401을 받았다. 듣는 쪽을 모두 부른다 */
export function notifyUnauthenticated(): void {
  for (const listen of [...listeners]) listen();
}

/** 듣기 시작한다. 돌려준 함수로 그만 듣는다 */
export function onUnauthenticated(listen: Listener): () => void {
  listeners.add(listen);
  return () => listeners.delete(listen);
}
