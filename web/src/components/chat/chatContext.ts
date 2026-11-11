// 챗봇 화면 컨텍스트(KAN-130): 지금 보고 있는 화면(경로)에서 화면 종류와 id를 뽑아 질문과 함께 보낸다.
// 판단이 아니라 경로 읽기다. 서버가 id를 읽기 통로로 확인한 뒤에만 계획에 쓰고, 승인 가능 여부·허용 조치 같은 판단은 서버 값만 쓴다.
// 경로의 id는 사용자 입력과 같은 신뢰 수준이라 서버가 거르지만, 계약 형식에 맞지 않는 값은 요청을 422로 만들 수 있으므로
// 형식(계약 contracts.py CHAT_CONTEXT_FORMATS와 같은 표)이 맞는 것만 보낸다. 맞지 않으면 컨텍스트 없이(null) 묻는다.
// 대화 기록(sessionStorage)에는 컨텍스트를 저장하지 않는다: 화면이 바뀌면 매 질문 시점의 경로를 쓴다.
import { matchPath } from 'react-router-dom';
import type { ChatContextIn } from '../../contract.gen';

export type ChatContextScreen = ChatContextIn['screen'];

/** id 하나의 글자 수 상한(계약 CHAT_ID_MAX) */
export const CHAT_CONTEXT_ID_MAX = 64;
/** 화면 종류별 id 형식. 서버 contracts.py의 CHAT_CONTEXT_FORMATS와 같다(시험이 계약 예시·스키마와 맞춰 본다) */
const ULID = '[0-9A-HJKMNP-TV-Z]{26}';
export const CHAT_CONTEXT_FORMATS: Record<ChatContextScreen, RegExp> = {
  review: new RegExp(`^(?:${ULID}|rv-[0-9]{1,9})$`),
  document: new RegExp(`^(?:${ULID}|doc-[0-9]{1,9})$`),
  document_split: new RegExp(`^(?:${ULID}|doc-[0-9]{1,9})$`),
  ontology_proposal: new RegExp(`^${ULID}$`),
  ontology_version: /^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$/,
  part: /^[A-Za-z0-9_.-]{1,64}$/
};

/** 입력창 위 안내에 쓰는 화면 이름 */
export const CHAT_CONTEXT_LABELS: Record<ChatContextScreen, string> = {
  review: '검토 건',
  document: '문서',
  document_split: '문서 분할 확인',
  part: '부품 상세',
  ontology_version: '스키마 버전',
  ontology_proposal: '온톨로지 제안'
};

// 대상이 하나로 정해지는 상세 화면의 경로(App.tsx 라우트와 같다). 목록 화면(/review·/documents·/parts …)은 대상이 없어 컨텍스트가 없다
const ROUTES: { path: string; screen: ChatContextScreen; param: string }[] = [
  { path: '/review/:reviewId', screen: 'review', param: 'reviewId' },
  { path: '/documents/:docId/split', screen: 'document_split', param: 'docId' },
  { path: '/documents/:docId/failure', screen: 'document', param: 'docId' },
  { path: '/parts/:partNo', screen: 'part', param: 'partNo' },
  { path: '/ontology/versions/:version', screen: 'ontology_version', param: 'version' },
  { path: '/ontology/proposals/:proposalId', screen: 'ontology_proposal', param: 'proposalId' }
];

function valid(screen: ChatContextScreen, id: string | undefined): id is string {
  return typeof id === 'string' && id.length <= CHAT_CONTEXT_ID_MAX && CHAT_CONTEXT_FORMATS[screen].test(id);
}

/** 현재 경로(pathname·search)가 가리키는 화면 대상. 목록 화면·알 수 없는 경로·계약 형식에 맞지 않는 id는 null.
 *  실패 화면(/documents/:docId/failure?review=<검토 건>)은 쿼리의 검토 건이 올바르면 그 검토 건이고, 아니면 문서다 */
export function chatContextFromLocation(pathname: string, search = ''): ChatContextIn | null {
  for (const route of ROUTES) {
    const match = matchPath({ path: route.path, end: true }, pathname);
    if (!match) continue;
    if (route.screen === 'document') {
      const review = new URLSearchParams(search).get('review') ?? undefined;
      if (valid('review', review)) return { screen: 'review', id: review };
    }
    const id = match.params[route.param];
    return valid(route.screen, id) ? { screen: route.screen, id } : null;
  }
  return null;
}

/** 요청 본문에 컨텍스트를 더한다. 컨텍스트가 없으면 키를 싣지 않는다(옛 요청 모양 그대로) */
export function withChatContext<T extends object>(body: T, context: ChatContextIn | null): T & { context?: ChatContextIn } {
  return context ? { ...body, context } : body;
}
