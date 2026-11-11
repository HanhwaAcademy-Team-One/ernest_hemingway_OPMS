// 챗봇 상태: 대화(메모리 + sessionStorage), 전송, 중복 전송 방지, 중단. 판단은 서버 답만 쓴다.
// 화면 컨텍스트(KAN-130)는 질문을 보내는 시점의 경로에서 뽑는다(저장하지 않는다). 화면이 바뀌면 다음 질문부터 새 경로를 쓴다.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { ApiError, askChat } from '../../api/client';
import type { ChatAskOut, ChatContextIn } from '../../contract.gen';
import { buildAskBody, clearTurns, loadTurns, saveTurns, toShownAnswer, type ChatTurn } from '../../lib/chatHistory';
import { chatContextFromLocation, withChatContext } from './chatContext';

export const CHAT_BUSY_TEXT = '요청이 몰려 있어요. 잠시 후 다시 시도해 주세요.';
export const CHAT_DISABLED_TEXT = '챗봇을 사용할 수 없어요.';
export const CHAT_FAILED_TEXT = '챗봇에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.';

/** 전송 실패를 사용자 문장으로. 429(CHAT_BUSY)·503(CHAT_DISABLED)는 고정 문구, 나머지 API 오류는 서버 문장 */
export function chatErrorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 429 || e.code === 'CHAT_BUSY') return CHAT_BUSY_TEXT;
    if (e.status === 503 || e.code === 'CHAT_DISABLED') return CHAT_DISABLED_TEXT;
    return e.message;
  }
  return CHAT_FAILED_TEXT;
}

const isAbort = (e: unknown) => e instanceof DOMException && e.name === 'AbortError';

export interface Chat {
  turns: ChatTurn[];
  /** 답을 기다리는 질문(없으면 null) */
  pending: string | null;
  error: string | null;
  /** 지금 보는 화면의 대상(질문과 함께 보낼 값). 목록 화면이면 null. 서버가 존재를 확인한 뒤에만 쓴다 */
  context: ChatContextIn | null;
  /** 보낸다. 빈 입력·답을 기다리는 중이면 보내지 않고 null. 성공하면 서버 답, 실패하면 null(error에 문장) */
  send: (text: string) => Promise<ChatAskOut | null>;
  /** "새 대화": 진행 중인 요청을 끊고 기록을 지운다 */
  reset: () => void;
}

export function useChat(): Chat {
  const { pathname, search } = useLocation();
  const context = useMemo(() => chatContextFromLocation(pathname, search), [pathname, search]);
  const [turns, setTurns] = useState<ChatTurn[]>(loadTurns);
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const turnsRef = useRef(turns);
  const busy = useRef(false);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const send = useCallback(async (text: string): Promise<ChatAskOut | null> => {
    const question = text.trim();
    if (!question || busy.current) return null;
    busy.current = true; // 같은 틱의 연타도 막는다(상태 갱신은 다음 렌더에 반영된다)
    const ctl = new AbortController();
    abort.current = ctl;
    setPending(question);
    setError(null);
    try {
      const body = withChatContext(buildAskBody(question, turnsRef.current), context); // 이 질문을 보내는 시점의 화면
      const answer = await askChat(body, ctl.signal);
      if (ctl.signal.aborted) return null; // "새 대화"·닫힘으로 끊은 요청의 늦은 답은 쓰지 않는다
      const next = [...turnsRef.current, { question, answer: toShownAnswer(answer) }]; // 표·사실은 화면에 그리지 않으므로 두지 않는다
      turnsRef.current = next;
      setTurns(next);
      saveTurns(next);
      return answer;
    } catch (e) {
      if (!isAbort(e)) setError(chatErrorText(e));
      return null;
    } finally {
      if (abort.current === ctl) {
        abort.current = null;
        busy.current = false;
        setPending(null);
      }
    }
  }, [context]);

  const reset = useCallback(() => {
    abort.current?.abort();
    abort.current = null;
    busy.current = false;
    turnsRef.current = [];
    setTurns([]);
    setPending(null);
    setError(null);
    clearTurns();
  }, []);

  return { turns, pending, error, context, send, reset };
}
