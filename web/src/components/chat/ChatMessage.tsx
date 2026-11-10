// 대화 한 턴: 질문 말풍선 + 서버 답. 답은 문장·이동 버튼·경고·출처 한 줄만 그린다(표·사실 목록은 그리지 않는다).
// 판단은 서버가 했고 화면은 그리기만 한다. 서버·저장소의 문자열은 텍스트 노드로만 그린다(dangerouslySetInnerHTML 금지).
// 출처 한 줄과 경고(NON_PRODUCTION_DATA 등)는 끌 수 없다.
import type { ChatShownAnswer } from '../../lib/chatHistory';
import { ChatLinks } from './ChatLinks';
import { SourceLine } from './ChatSourceLine';
import type { ChatGo } from './useChatGo';

type Outcome = ChatShownAnswer['outcome'];
const BOX: Record<Outcome, string> = {
  found: 'bg-surface-container-lowest border border-slate-line/60',
  empty: 'bg-slate-sunk border border-dashed border-slate-line',
  unsupported: 'bg-slate-sunk border border-dashed border-slate-line',
  ambiguous: 'bg-status-review-soft/50 border border-status-review/40',
  error: 'bg-status-err-soft/60 border border-status-err/40'
};

export function ChatQuestion({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] px-space-sm py-space-xs rounded-lg bg-primary text-on-primary font-body-sm text-body-sm whitespace-pre-wrap break-words" data-testid="chat-question">{text}</p>
    </div>
  );
}

export function ChatAnswer({ answer, guardClick }: { answer: ChatShownAnswer; guardClick: ChatGo['guardClick'] }) {
  return (
    <article className={`flex flex-col gap-space-xs px-space-sm py-space-xs rounded-lg ${BOX[answer.outcome] ?? BOX.error}`} data-outcome={answer.outcome} data-testid="chat-answer">
      <p className="font-body-sm text-body-sm text-on-surface whitespace-pre-wrap break-words">{answer.answer}</p>
      <ChatLinks links={answer.links} guardClick={guardClick} />
      {answer.warnings.length > 0 && (
        <ul className="flex flex-col gap-space-xs" aria-label="경고">
          {answer.warnings.map((w, i) => (
            <li key={`${w.code}-${i}`} data-warning={w.code}
              className="px-space-xs py-0.5 rounded bg-status-review-soft text-status-review font-label-sm text-label-sm">
              {w.message}
            </li>
          ))}
        </ul>
      )}
      <SourceLine ids={answer.answer_source_ids} sources={answer.sources} />
    </article>
  );
}
