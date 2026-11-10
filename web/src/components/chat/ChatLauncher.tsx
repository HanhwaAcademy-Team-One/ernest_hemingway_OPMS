// 우측 하단 플로팅 버튼. 토스트(bottom-20)보다 아래에 둔다.
import { forwardRef } from 'react';
import { Icon } from '../ui';
import { CHAT_AGENT_NAME } from './chatBrand';

export const CHAT_WINDOW_ID = 'chat-window';

export const ChatLauncher = forwardRef<HTMLButtonElement, { open: boolean; onToggle: () => void }>(function ChatLauncher({ open, onToggle }, ref) {
  const label = `${CHAT_AGENT_NAME} ${open ? '닫기' : '열기'}`;
  return (
    <button ref={ref} type="button" onClick={onToggle} aria-label={label} title={label} aria-expanded={open} aria-controls={CHAT_WINDOW_ID}
      className="fixed bottom-4 right-4 md:right-8 z-[55] w-12 h-12 rounded-[50%] bg-primary-container text-on-primary border border-white/40 shadow-fab hover:bg-primary transition-colors flex items-center justify-center focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-primary">
      <Icon name={open ? 'close' : 'chat'} size={24} />
    </button>
  );
});
