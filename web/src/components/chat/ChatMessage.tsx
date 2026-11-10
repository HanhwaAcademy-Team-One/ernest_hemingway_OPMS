// 대화 한 턴: 질문 말풍선 + 서버 답. outcome별로 모양이 다르다(판단은 서버가 했고 화면은 그리기만 한다).
// 서버·저장소의 문자열은 텍스트 노드로만 그린다(dangerouslySetInnerHTML 금지).
// 출처 배지와 경고(NON_PRODUCTION_DATA 등)는 끌 수 없다.
import type { ChatAskOut } from '../../contract.gen';
import { Icon } from '../ui';
import { ChatLinks } from './ChatLinks';
import { CellValue, ChatTable } from './ChatTable';
import { SourceBadges } from './ChatSourceBadges';
import type { ChatGo } from './useChatGo';

type Outcome = ChatAskOut['outcome'];
const LOOK: Record<Outcome, { icon: string; label: string; box: string; iconCls: string }> = {
  found: { icon: 'check_circle', label: '조회 결과', box: 'bg-surface-container-lowest border border-slate-line/60', iconCls: 'text-status-ok' },
  empty: { icon: 'search_off', label: '결과 없음', box: 'bg-slate-sunk border border-dashed border-slate-line', iconCls: 'text-outline' },
  unsupported: { icon: 'block', label: '도와드릴 수 없는 질문', box: 'bg-slate-sunk border border-dashed border-slate-line', iconCls: 'text-outline' },
  ambiguous: { icon: 'help', label: '확인이 필요합니다', box: 'bg-status-review-soft/50 border border-status-review/40', iconCls: 'text-status-review' },
  error: { icon: 'error', label: '조회하지 못했습니다', box: 'bg-status-err-soft/60 border border-status-err/40', iconCls: 'text-status-err' }
};

export function ChatQuestion({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] px-space-md py-space-sm rounded-full bg-primary-container text-on-primary font-body-md text-body-md whitespace-pre-wrap break-words" data-testid="chat-question">{text}</p>
    </div>
  );
}

export function ChatAnswer({ answer, guardClick }: { answer: ChatAskOut; guardClick: ChatGo['guardClick'] }) {
  const look = LOOK[answer.outcome] ?? LOOK.error;
  return (
    <article className={`flex flex-col gap-space-sm p-space-md rounded-full ${look.box}`} data-outcome={answer.outcome} data-testid="chat-answer">
      <div className="flex items-center gap-space-xs">
        <Icon name={look.icon} size={16} className={look.iconCls} />
        <span className="font-label-sm text-label-sm text-on-surface-variant uppercase">{look.label}</span>
      </div>
      <p className="font-body-md text-body-md text-on-surface whitespace-pre-wrap break-words">{answer.answer}</p>
      <div className="flex flex-wrap items-center gap-space-xs">
        <span className="font-label-sm text-label-sm text-outline">출처</span>
        <SourceBadges ids={answer.answer_source_ids} sources={answer.sources} />
      </div>
      {answer.warnings.length > 0 && (
        <ul className="flex flex-col gap-space-xs" aria-label="경고">
          {answer.warnings.map((w, i) => (
            <li key={`${w.code}-${i}`} data-warning={w.code}
              className="flex items-start gap-space-xs px-space-sm py-space-xs rounded-lg bg-status-review-soft text-status-review font-body-sm text-body-sm">
              <Icon name="warning" size={14} className="mt-0.5" />
              <span>{w.message}</span>
            </li>
          ))}
        </ul>
      )}
      {answer.facts.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-space-md gap-y-space-xs font-body-sm text-body-sm">
          {answer.facts.map((f, i) => (
            <div key={`${f.label}-${i}`} className="contents">
              <dt className="font-label-sm text-label-sm text-outline uppercase">{f.label}</dt>
              <dd className="text-on-surface min-w-0 break-words"><CellValue cell={f.value} sources={answer.sources} /></dd>
            </div>
          ))}
        </dl>
      )}
      {answer.tables.map((t, i) => <ChatTable key={`${t.title}-${i}`} table={t} sources={answer.sources} />)}
      <ChatLinks links={answer.links} guardClick={guardClick} />
    </article>
  );
}
