// 표 칸 보이기·숨기기(KAN-114). 사용자 편의 설정이라 이 브라우저(localStorage)에만 기억한다.
// 저장소를 못 쓰면(사생활 보호 창, 차단) 기본값(모두 보임)으로 동작한다. 화면 표시만 정하고 서버 요청은 바꾸지 않는다
import { useCallback, useState } from 'react';

export interface ColumnDef<K extends string> {
  key: K;
  label: string;
  fixed?: boolean; // 숨길 수 없는 칸(행을 알아보거나 작업 단추를 누르는 칸)
}

export const COLUMNS_STORAGE_PREFIX = 'kplm.columns.';

/** 저장된 숨김 칸. 모르는 칸·고정 칸·깨진 값은 버린다(칸 목록이 바뀌어도 화면이 깨지지 않게) */
function readHidden<K extends string>(storageKey: string, defs: readonly ColumnDef<K>[]): Set<K> {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(COLUMNS_STORAGE_PREFIX + storageKey) ?? '[]');
    if (!Array.isArray(raw)) return new Set();
    const hideable = new Set(defs.filter((d) => !d.fixed).map((d) => d.key as string));
    return new Set(raw.filter((k): k is K => typeof k === 'string' && hideable.has(k)));
  } catch {
    return new Set();
  }
}

function writeHidden(storageKey: string, hidden: ReadonlySet<string>): void {
  try {
    if (hidden.size) localStorage.setItem(COLUMNS_STORAGE_PREFIX + storageKey, JSON.stringify([...hidden]));
    else localStorage.removeItem(COLUMNS_STORAGE_PREFIX + storageKey);
  } catch { /* 저장 못 해도 이번 화면에서는 그대로 쓴다 */ }
}

export interface Columns<K extends string> {
  defs: readonly ColumnDef<K>[];
  shown: (key: K) => boolean;
  count: number; // 보이는 칸 수(빈 행·소제목 행의 colSpan)
  toggle: (key: K) => void;
  reset: () => void;
  isDefault: boolean;
}

/** storageKey마다(보기마다) 따로 기억한다 */
export function useColumns<K extends string>(storageKey: string, defs: readonly ColumnDef<K>[]): Columns<K> {
  const [hidden, setHidden] = useState<Set<K>>(() => readHidden(storageKey, defs));
  const update = useCallback((next: Set<K>) => {
    setHidden(next);
    writeHidden(storageKey, next);
  }, [storageKey]);
  const toggle = useCallback((key: K) => {
    if (defs.find((d) => d.key === key)?.fixed) return;
    const next = new Set(hidden);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    update(next);
  }, [defs, hidden, update]);
  const reset = useCallback(() => update(new Set()), [update]);
  return {
    defs,
    shown: (key) => !hidden.has(key),
    count: defs.length - hidden.size,
    toggle,
    reset,
    isDefault: hidden.size === 0
  };
}
