// 검토자 이름(CR-010 J9). 로그인이 없어(T7) 화면에서 이름을 받고 브라우저 저장소에 기억한다. 본인 확인은 하지 않는다.
// 검토 화면의 모든 재개 요청(A-05·A-06·A-07·A-12·A-13·A-17·A-19)과 제안 판단(A-35)이 이 값을 reviewer로 보낸다.
// 저장소는 개인 창·차단 설정에서 없거나 예외를 던질 수 있다. 읽기·쓰기 모두 try/catch이고 실패해도 입력은 그대로 동작한다.
// 화면 검사는 '비었는지'뿐이다. 길이·금지 문자 판정은 서버의 Reviewer 검증(422)이 하고 화면은 그 메시지를 보인다.
import { useCallback, useRef, useState, type RefObject } from 'react';

/** 브라우저 저장소 키 */
export const REVIEWER_STORAGE_KEY = 'kplm.reviewer';
/** 이름 글자 상한. 계약 Reviewer의 maxLength(200)와 같다(src/test/reviewerName.test.tsx가 스키마와 비교한다) */
export const REVIEWER_MAX_LEN = 200;
/** 이름이 비었을 때 요청을 막으며 보이는 문장 */
export const REVIEWER_REQUIRED = '검토자 이름을 입력해야 요청할 수 있습니다';

/** 저장한 이름. 없거나 공백뿐이거나 저장소를 읽지 못하면 null */
export function readReviewerName(): string | null {
  try {
    const v = localStorage.getItem(REVIEWER_STORAGE_KEY);
    return v && v.trim() ? v : null;
  } catch {
    return null;
  }
}

/** 이름을 저장한다. 공백뿐이면 지운다. 저장소에 쓰지 못해도 조용히 넘어간다(입력값은 화면 상태에 남는다) */
export function saveReviewerName(name: string): void {
  try {
    if (name.trim()) localStorage.setItem(REVIEWER_STORAGE_KEY, name);
    else localStorage.removeItem(REVIEWER_STORAGE_KEY);
  } catch {
    /* 저장하지 못해도 이번 화면에서는 입력값으로 동작한다 */
  }
}

export interface ReviewerName {
  /** 입력 칸의 값(입력 그대로) */
  value: string;
  /** 입력이 바뀌면 부른다. 바로 저장소에도 쓴다 */
  setValue: (v: string) => void;
  /** 공백을 뺀 값이 비었는지 */
  empty: boolean;
  /** 요청을 막은 뒤 '이름을 입력하세요'를 보일지 */
  missing: boolean;
  inputRef: RefObject<HTMLInputElement>;
  /** 요청 직전에 부른다. 비었으면 문장을 켜고 이름 칸에 초점을 준 뒤 null, 아니면 앞뒤 공백을 뺀 이름 */
  require: () => string | null;
}

/** 이름 칸 상태. 저장값으로 시작한다 */
export function useReviewerName(): ReviewerName {
  const [value, setRaw] = useState<string>(() => readReviewerName() ?? '');
  const [missing, setMissing] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const empty = !value.trim();
  const setValue = useCallback((v: string) => {
    setRaw(v);
    saveReviewerName(v);
    if (v.trim()) setMissing(false);
  }, []);
  const require = useCallback(() => {
    const name = value.trim();
    if (name) return name;
    setMissing(true);
    inputRef.current?.focus();
    return null;
  }, [value]);
  return { value, setValue, empty, missing, inputRef, require };
}
