// 런처 + 창 + 대화 상태를 묶는다. Layout이 마운트한다(라우트가 바뀌어도 언마운트되지 않는다). 마운트 때 요청을 보내지 않는다.
import { useCallback, useRef, useState } from 'react';
import { ChatLauncher } from './ChatLauncher';
import { ChatWindow } from './ChatWindow';
import { useChat } from './useChat';

export default function ChatDock() {
  const [open, setOpen] = useState(false);
  const launcher = useRef<HTMLButtonElement>(null);
  const chat = useChat();
  const close = useCallback(() => {
    setOpen(false);
    launcher.current?.focus(); // 닫으면 런처로 초점을 돌려준다
  }, []);
  return (
    <>
      <ChatLauncher ref={launcher} open={open} onToggle={() => (open ? close() : setOpen(true))} />
      <ChatWindow open={open} chat={chat} onClose={close} />
    </>
  );
}
