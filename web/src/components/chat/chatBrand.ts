// 챗봇 에이전트의 이름과 첫 환영 메시지. 창 제목·런처·입력창 안내문·환영 메시지가 모두 이 상수를 쓴다.
// 이름의 원본은 서버 chat_settings.yaml의 agent_name이다. 두 값이 같은지는 tests/unit/test_chat_settings.py가 이 파일을 읽어 맞춰 본다
// (이름을 바꿀 때는 두 곳을 함께 바꾼다).

export const CHAT_AGENT_NAME = '다랑이';

const HANGUL_FIRST = 0xac00;
const HANGUL_LAST = 0xd7a3;
const JONGSEONG_SLOTS = 28; // 받침 칸 수(받침 없음 포함)

/** 이름 뒤에 서술격 '이에요/예요'를 받침에 맞춰 붙인다(한글이 아닌 끝 글자는 둘을 함께 적는다) */
export function withCopula(name: string): string {
  const code = name.length > 0 ? name.charCodeAt(name.length - 1) : 0;
  if (code < HANGUL_FIRST || code > HANGUL_LAST) return `${name}(이)에요`;
  return `${name}${(code - HANGUL_FIRST) % JONGSEONG_SLOTS === 0 ? '예요' : '이에요'}`;
}

/** 대화가 비어 있을 때 첫 말풍선으로 보이는 환영 메시지. 서버를 부르지 않고 웹이 보인다. 허용 서식은 줄바꿈과 `• ` 글머리뿐이다 */
export const CHAT_WELCOME = [
  `안녕하세요! 저는 ${withCopula(CHAT_AGENT_NAME)}.`,
  '부품 등록 시스템을 쓰다가 궁금한 걸 물어보세요.',
  '',
  '• 검토 대기·문서 처리 현황 확인',
  '• 부품과 온톨로지 정보 찾기',
  '• 화면 위치 안내와 이동 ("검토 대기 화면 열어줘")',
  '',
  '등록·승인 같은 작업은 화면에서 직접 해 주세요.'
].join('\n');
