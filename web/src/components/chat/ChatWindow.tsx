// 채팅 창(비모달 dialog). 열 때 입력창에 초점, Esc로 닫으면 런처로 초점이 돌아간다(닫기는 부모가 한다).
// 닫혀 있어도 마운트를 유지해 대화·진행 중인 요청이 이어진다(hidden 속성 + 표시 클래스를 바꾼다).
// 대화 맨 위에는 항상 환영 메시지(인사와 용도 안내)가 있다. 서버를 부르지 않는 고정 문구이고 대화 기록·history에는 들어가지 않는다.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { CHAT_QUESTION_MAX } from '../../lib/chatHistory';
import { Icon } from '../ui';
import { CHAT_WINDOW_ID } from './ChatLauncher';
import { CHAT_AGENT_NAME, CHAT_WELCOME } from './chatBrand';
import { CHAT_CONTEXT_LABELS } from './chatContext';
import { ChatAnswer, ChatAnswerText, ChatQuestion } from './ChatMessage';
import type { Chat } from './useChat';
import { useChatGo } from './useChatGo';

export const CHAT_PENDING_TEXT = '답을 찾는 중이에요…';
/** 입력창 위 안내(KAN-130). 지금 보는 화면이 대상이 있는 상세 화면일 때만 보인다. 이름은 화면 종류일 뿐이고 판단은 서버가 한다 */
export const CHAT_CONTEXT_HINT = '"이 건"처럼 가리켜 물어볼 수 있어요';

export function ChatWindow({ open, chat, onClose }: { open: boolean; chat: Chat; onClose: () => void }) {
  const { go, guardClick } = useChatGo();
  const [draft, setDraft] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => { if (open) inputRef.current?.focus(); }, [open]);
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chat.turns.length, chat.pending, chat.error, open]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text || chat.pending !== null) return;
    setDraft('');
    const answer = await chat.send(text);
    if (answer === null) {
      setDraft((cur) => (cur === '' ? text : cur)); // 실패하면 다시 보낼 수 있게 되돌린다(그새 새로 쓴 글은 지키지 않는다)
      return;
    }
    // 서버가 navigate를 줄 때만 이동한다(명시적 이동 요청). 저장된 답은 다시 이동시키지 않는다
    if (answer.navigate) go(answer.navigate);
  }

  function onKeyDown(e: KeyboardEvent<HTMLElement>) {
    if (e.key !== 'Escape') return;
    e.stopPropagation(); // Layout의 전역 Esc(드로어 닫기)와 겹치지 않게
    onClose();
  }

  const hasContent = chat.turns.length > 0 || chat.pending !== null || chat.error !== null;
  return (
    <section id={CHAT_WINDOW_ID} role="dialog" aria-label={CHAT_AGENT_NAME} hidden={!open} onKeyDown={onKeyDown}
      className={`${open ? 'flex' : 'hidden'} fixed z-[55] inset-0 md:inset-auto md:bottom-20 md:right-8 md:w-[26rem] md:h-[36rem] md:max-h-[calc(100vh-6rem)] flex-col bg-surface-container-lowest md:bg-glass md:backdrop-blur-xl md:backdrop-saturate-150 md:rounded-glass md:border md:border-glass-edge shadow-xl md:shadow-float overflow-hidden`}>
      <header className="flex items-center justify-between gap-space-sm px-space-md h-12 shrink-0 bg-slate-sunk md:bg-white/40 border-b border-slate-line md:border-on-surface/[0.07]">
        <div className="flex items-center gap-space-xs min-w-0">
          <h2 className="font-body-md-bold text-body-md-bold text-on-surface truncate">{CHAT_AGENT_NAME}</h2>
          <span className="font-label-sm text-label-sm text-outline shrink-0">읽기 전용</span>
        </div>
        <div className="flex items-center gap-space-xs shrink-0">
          <button type="button" onClick={chat.reset} disabled={!hasContent}
            className="h-8 px-space-sm rounded-xl flex items-center gap-1 font-body-sm text-body-sm text-on-surface-variant hover:bg-white/70 disabled:opacity-40 disabled:hover:bg-transparent">
            <Icon name="refresh" size={16} />새 대화
          </button>
          <button type="button" onClick={onClose} aria-label="창 닫기"
            className="w-8 h-8 rounded-xl flex items-center justify-center text-on-surface-variant hover:bg-white/70">
            <Icon name="close" size={20} />
          </button>
        </div>
      </header>
      <div ref={listRef} aria-live="polite" aria-relevant="additions text" className="flex-1 min-h-0 overflow-y-auto p-space-md flex flex-col gap-space-md bg-surface md:bg-transparent">
        <div className="px-space-sm py-space-xs rounded-full bg-surface-container-lowest md:bg-white/60 border border-slate-line/60" data-testid="chat-welcome">
          <ChatAnswerText text={CHAT_WELCOME} />
        </div>
        {chat.turns.map((t, i) => (
          <div key={i} className="flex flex-col gap-space-xs">
            <ChatQuestion text={t.question} />
            <ChatAnswer answer={t.answer} guardClick={guardClick} />
          </div>
        ))}
        {chat.pending !== null && (
          <div className="flex flex-col gap-space-xs">
            <ChatQuestion text={chat.pending} />
            <p className="font-body-sm text-body-sm text-on-surface-variant animate-pulse">{CHAT_PENDING_TEXT}</p>
          </div>
        )}
      </div>
      {chat.error && (
        <div role="alert" className="shrink-0 mx-space-md mb-space-sm px-space-sm py-space-xs rounded-xl bg-status-err-soft text-status-err font-body-md-bold text-body-md-bold flex items-start gap-space-xs">
          <Icon name="error" size={16} className="mt-0.5" />
          <span>{chat.error}</span>
        </div>
      )}
      {chat.context && (
        <p data-testid="chat-context" className="shrink-0 px-space-md pb-space-xs font-label-sm text-label-sm text-outline truncate">
          지금 보는 화면: {CHAT_CONTEXT_LABELS[chat.context.screen]} · {CHAT_CONTEXT_HINT}
        </p>
      )}
      <form onSubmit={(e) => { void submit(e); }} className="shrink-0 flex items-center gap-space-xs p-space-md bg-surface-container-lowest md:bg-white/40 border-t border-slate-line md:border-on-surface/[0.07]">
        <input ref={inputRef} type="text" value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={CHAT_QUESTION_MAX}
          aria-label="질문" placeholder={`${CHAT_AGENT_NAME}에게 물어보세요`} autoComplete="off"
          className="flex-1 min-w-0 h-8 px-space-sm rounded-xl border border-slate-line md:border-glass-edge bg-surface-container-lowest md:bg-white/85 font-body-md text-body-md text-on-surface placeholder:text-outline focus:outline-none focus:ring-2 focus:ring-primary" />
        <button type="submit" disabled={!draft.trim() || chat.pending !== null} aria-label="보내기"
          className="w-8 h-8 shrink-0 rounded-xl bg-primary-container text-on-primary flex items-center justify-center hover:bg-primary transition-colors disabled:opacity-40 disabled:hover:bg-primary-container">
          <Icon name="send" size={16} />
        </button>
      </form>
    </section>
  );
}
