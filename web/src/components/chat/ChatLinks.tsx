// 이동 버튼. 경로는 대상(screen+id)에서 chatTargetPath가 만든다(서버가 준 URL 문자열은 쓰지 않는다).
import { Link } from 'react-router-dom';
import type { ChatLink } from '../../contract.gen';
import { chatTargetPath } from '../../lib/paths';
import { btnClass, Icon } from '../ui';
import type { ChatGo } from './useChatGo';

export function ChatLinks({ links, guardClick }: { links: readonly ChatLink[]; guardClick: ChatGo['guardClick'] }) {
  if (links.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-space-xs" aria-label="이동">
      {links.map((l, i) => (
        <li key={`${l.label}-${i}`}>
          <Link to={chatTargetPath(l.target)} onClick={(e) => guardClick(e, l.target)} className={btnClass('soft', 'max-w-full')}>
            <Icon name="arrow_forward" size={14} />
            <span className="truncate">{l.label}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
