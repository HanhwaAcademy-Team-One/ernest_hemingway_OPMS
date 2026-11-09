// 표 칸 설정 단추와 목록(KAN-114). 고정 칸은 끌 수 없게 보이기만 한다. 바깥을 누르거나 Esc면 닫는다
import { useEffect, useId, useRef, useState } from 'react';
import { Icon, btnClass } from '../../components/ui';
import type { Columns } from '../../lib/columns';

export function ColumnMenu<K extends string>({ columns }: { columns: Columns<K> }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const listId = useId();
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);
  return (
    <div ref={box} className="relative">
      <button type="button" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((v) => !v)} className={btnClass('secondary', 'h-7')}>
        <Icon name="view_column" size={16} /><span>칸</span>
      </button>
      {open && (
        <div id={listId} role="group" aria-label="보일 칸"
          className="absolute right-0 top-full mt-space-xs z-20 w-52 p-space-sm rounded-lg bg-surface-container-lowest shadow-lg border border-surface-container flex flex-col gap-0.5">
          {columns.defs.map((c) => (
            <label key={c.key} className={`flex items-center gap-space-sm px-space-xs py-1 rounded font-body-md text-body-md ${c.fixed ? 'text-outline' : 'text-on-surface cursor-pointer hover:bg-surface-container-low'}`}>
              <input type="checkbox" className="accent-primary" checked={columns.shown(c.key)} disabled={c.fixed} onChange={() => columns.toggle(c.key)} />
              <span className="truncate">{c.label}</span>
              {c.fixed && <span className="ml-auto font-label-sm text-label-sm">고정</span>}
            </label>
          ))}
          <div className="mt-space-xs pt-space-xs border-t border-surface-container flex items-center justify-between gap-space-sm">
            <span className="font-label-sm text-label-sm text-outline">이 브라우저에만 기억</span>
            <button type="button" disabled={columns.isDefault} onClick={columns.reset}
              className="font-body-sm text-body-sm text-primary hover:underline disabled:text-outline disabled:no-underline disabled:cursor-not-allowed">
              기본값으로
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
