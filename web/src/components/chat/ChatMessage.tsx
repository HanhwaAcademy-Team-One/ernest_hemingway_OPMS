// 대화 한 턴: 질문 말풍선 + 서버 답. 답은 문장·이동 버튼·경고만 그린다(표·사실 목록·출처 줄은 그리지 않는다. 출처는 서버 응답에만 있다).
// 판단은 서버가 했고 화면은 그리기만 한다. 서버·저장소의 문자열은 텍스트 노드로만 그린다(dangerouslySetInnerHTML 금지).
// 답 문장은 줄바꿈과 `• ` 글머리, 상세 양식의 `■ ` 섹션 제목(굵은 글씨)이 읽히게 덩어리로 그린다(lib/chatText). 경고(TRUNCATED_RESULT 등)는 작은 글씨 한 줄이고,
// 개발·평가 환경이라는 경고는 서버가 더 이상 만들지 않는다.
import type { ChatShownAnswer } from '../../lib/chatHistory';
import { CHAT_BULLET, chatTextBlocks } from '../../lib/chatText';
import { ChatLinks } from './ChatLinks';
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
      <p className="max-w-[85%] px-space-sm py-space-xs rounded-full bg-primary-container text-on-primary font-body-sm text-body-sm whitespace-pre-wrap break-words" data-testid="chat-question">{text}</p>
    </div>
  );
}

/** 답 문장: 문단 사이는 한 칸 띄우고, 섹션 제목(`■ `)은 굵게 그리고 그 아래 항목 줄은 제목에 붙여 두며,
 * 글머리 줄은 기호와 글을 나눠 줄이 바뀌어도 글이 어긋나지 않게 한다 */
export function ChatAnswerText({ text }: { text: string }) {
  return (
    <div className="font-body-sm text-body-sm leading-relaxed text-on-surface break-words" data-testid="chat-answer-text">
      {chatTextBlocks(text).map((block, i) => {
        const gap = block.gap ? 'mt-space-sm' : '';
        if (block.kind === 'heading') return <h3 key={i} className={`font-semibold ${gap}`} data-testid="chat-answer-heading">{block.text}</h3>;
        if (block.kind === 'text') return <p key={i} className={`whitespace-pre-wrap ${gap}`}>{block.text}</p>;
        return (
          <ul key={i} className={`flex flex-col ${gap}`}>
            {block.items.map((item, j) => (
              <li key={j} className="flex gap-space-xs">
                <span aria-hidden="true" className="shrink-0">{CHAT_BULLET}</span>
                <span className="min-w-0">{item}</span>
              </li>
            ))}
          </ul>
        );
      })}
    </div>
  );
}

export function ChatAnswer({ answer, guardClick }: { answer: ChatShownAnswer; guardClick: ChatGo['guardClick'] }) {
  return (
    <article className={`flex flex-col gap-space-xs px-space-sm py-space-xs rounded-full ${BOX[answer.outcome] ?? BOX.error}`} data-outcome={answer.outcome} data-testid="chat-answer">
      <ChatAnswerText text={answer.answer} />
      <ChatLinks links={answer.links} guardClick={guardClick} />
      {answer.warnings.length > 0 && (
        <ul className="flex flex-col" aria-label="경고">
          {answer.warnings.map((w, i) => (
            <li key={`${w.code}-${i}`} data-warning={w.code} className="font-label-sm text-label-sm text-outline break-words">
              {w.message}
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
