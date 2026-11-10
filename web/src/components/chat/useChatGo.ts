// 챗봇의 화면 이동. 같은 화면(SPA)에서 이동하므로 창·대화는 유지된다.
// 검토 상세(/review/...)는 저장하지 않은 입력이 있을 수 있는 유일한 화면이라 이동 전에 확인한다
// (앱에 이동 가드가 없고 BrowserRouter라 useBlocker를 쓸 수 없다).
import { useCallback, type MouseEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { ChatLinkTarget } from '../../contract.gen';
import { chatTargetPath } from '../../lib/paths';

/** 이동을 확인할 현재 경로의 접두사 */
export const GUARDED_PREFIX = '/review/';
export const LEAVE_REVIEW_CONFIRM = '검토 화면을 벗어납니다. 저장하지 않은 입력은 사라질 수 있습니다. 이동할까요?';

export interface ChatGo {
  /** 대상 화면으로 이동한다. 확인에서 취소하면 false */
  go: (target: ChatLinkTarget) => boolean;
  /** `<Link>`의 onClick: 확인에서 취소하면 기본 이동을 막는다(새 탭·보조 클릭은 확인하지 않는다) */
  guardClick: (e: MouseEvent<HTMLAnchorElement>, target: ChatLinkTarget) => void;
}

export function useChatGo(): ChatGo {
  const navigate = useNavigate();
  const { pathname } = useLocation();

  const confirmed = useCallback((to: string): boolean => {
    if (!pathname.startsWith(GUARDED_PREFIX)) return true;
    if (to === pathname) return true; // 같은 화면이면 잃을 것이 없다
    return window.confirm(LEAVE_REVIEW_CONFIRM);
  }, [pathname]);

  const go = useCallback((target: ChatLinkTarget): boolean => {
    const to = chatTargetPath(target);
    if (!confirmed(to)) return false;
    navigate(to);
    return true;
  }, [confirmed, navigate]);

  const guardClick = useCallback((e: MouseEvent<HTMLAnchorElement>, target: ChatLinkTarget) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if (!confirmed(chatTargetPath(target))) e.preventDefault();
  }, [confirmed]);

  return { go, guardClick };
}
