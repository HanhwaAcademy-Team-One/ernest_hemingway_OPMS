// 부품 목록의 분류 필터(CR-005 CF1~CF6, 이슈 #14). '전체' + 부품 수가 많은 리프 몇 개 + '분류 더보기' 트리 패널.
// 분류 트리와 부품 수는 서버 값(A-15)을 그대로 쓴다. 부품 수 순서는 표시 순서일 뿐 판단이 아니다.
import { useEffect, useRef, useState } from 'react';
import type { ClassNode } from '../contract.gen';
import { Icon } from './ui';

/** 빠른 버튼 수(CF2). 화면 밀도 값이라 서버 규칙(settings.yaml)이 아니다.
 * 1280px에서 라벨 10rem × 6 + '전체'·'분류 더보기'가 한 줄에 들어가고, 모바일에서는 두세 줄이 된다 */
export const QUICK_CLASS_COUNT = 6;

const PANEL_ID = 'class-tree-panel';
const LABEL_MAX = 'max-w-[10rem] truncate';

/** 트리의 리프를 순서대로. Layout.leafClasses와 같은 순회지만, Layout과 서로 import하지 않으려고 여기 따로 둔다 */
function leaves(nodes: ClassNode[]): ClassNode[] {
  return nodes.flatMap((n) => (n.leaf ? [n] : leaves(n.children)));
}

/** 부품 수 내림차순 리프 n개. 동점이면 라벨의 한국어 순서(CF1) */
export function topClasses(tree: ClassNode[], n: number): ClassNode[] {
  return [...leaves(tree)]
    .sort((a, b) => b.part_count - a.part_count || a.label.localeCompare(b.label, 'ko'))
    .slice(0, Math.max(0, n));
}

/** 뿌리부터 code 노드까지의 경로. 없으면 null */
export function findPath(tree: ClassNode[], code: string): ClassNode[] | null {
  for (const node of tree) {
    if (node.code === code) return [node];
    const rest = findPath(node.children, code);
    if (rest) return [node, ...rest];
  }
  return null;
}

/** 라벨·코드 부분 일치(대소문자 무시)인 노드와 그 조상만 남긴다. 맞은 노드는 하위를 모두 남긴다(하위를 고를 수 있게).
 * 빈 글이면 트리 그대로. 표시 목록만 줄인다 */
export function filterTree(tree: ClassNode[], text: string): ClassNode[] {
  const needle = text.trim().toLocaleLowerCase();
  if (!needle) return tree;
  const hit = (n: ClassNode) => n.label.toLocaleLowerCase().includes(needle) || n.code.toLocaleLowerCase().includes(needle);
  return tree.flatMap((n) => {
    if (hit(n)) return [n];
    const children = filterTree(n.children, needle);
    return children.length ? [{ ...n, children }] : [];
  });
}

const total = (tree: ClassNode[]) => tree.reduce((s, c) => s + c.part_count, 0);

/** 처음 펼칠 노드: 뿌리들과 선택한 분류의 조상 */
function initialExpanded(tree: ClassNode[], value: string): Set<string> {
  const path = findPath(tree, value) ?? [];
  return new Set([...tree.map((n) => n.code), ...path.slice(0, -1).map((n) => n.code)]);
}

interface FilterProps {
  tree: ClassNode[];
  value: string; // 'ALL' 또는 분류 코드
  onChange: (code: string) => void;
  openInitially?: boolean;
}

export function ClassFilterBar({ tree, value, onChange, openInitially = false }: FilterProps) {
  const [open, setOpen] = useState(openInitially);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const loaded = tree.length > 0;
  const quick = topClasses(tree, QUICK_CLASS_COUNT);
  const selected = value === 'ALL' ? null : findPath(tree, value)?.at(-1) ?? null;
  const showChip = value !== 'ALL' && !quick.some((c) => c.code === value);

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  // Esc·바깥 클릭이면 닫고 포커스를 '분류 더보기'로 돌린다(CF3)
  useEffect(() => {
    if (!open) return;
    const shut = () => {
      setOpen(false);
      triggerRef.current?.focus();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') shut();
    };
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) shut();
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDown);
    };
  }, [open]);

  const pick = (code: string) => {
    onChange(code);
    if (open) close();
  };

  return (
    <div ref={rootRef} className="relative flex flex-wrap items-center gap-space-xs min-w-0">
      <span className="font-label-sm text-label-sm text-outline px-space-xs uppercase tracking-wider whitespace-nowrap">분류</span>
      <QuickButton label="전체" count={loaded ? total(tree) : null} on={value === 'ALL'} onClick={() => pick('ALL')} />
      {quick.map((c) => (
        <QuickButton key={c.code} label={c.label} count={c.part_count} on={c.code === value} onClick={() => pick(c.code)} />
      ))}
      {showChip && (
        <span className="flex items-center gap-1.5 h-8 pl-space-md pr-space-xs rounded bg-primary text-on-primary shadow-sm font-label-md text-label-md">
          <span className={LABEL_MAX} title={selected?.label ?? value}>{selected?.label ?? value}</span>
          {selected && <span className="px-1.5 rounded-full text-[10px] bg-white/20">{selected.part_count}</span>}
          <button type="button" onClick={() => pick('ALL')} aria-label="분류 선택 해제" title="분류 선택 해제"
            className="w-6 h-6 rounded flex items-center justify-center hover:bg-white/20 transition-colors">
            <Icon name="close" size={14} />
          </button>
        </span>
      )}
      {loaded && (
        <button ref={triggerRef} type="button" onClick={() => (open ? close() : setOpen(true))}
          aria-expanded={open} aria-controls={PANEL_ID}
          className={`flex items-center gap-1 h-8 px-space-md rounded font-label-md text-label-md transition-all whitespace-nowrap border border-slate-line ${open ? 'bg-surface-container-high text-on-surface' : 'bg-surface-container-lowest hover:bg-surface-container-high text-on-surface-variant'}`}>
          <Icon name="account_tree" size={16} />
          <span>분류 더보기</span>
          <Icon name={open ? 'expand_less' : 'expand_more'} size={16} />
        </button>
      )}
      {open && loaded && <ClassTreePanel tree={tree} value={value} onPick={pick} />}
    </div>
  );
}

function QuickButton({ label, count, on, onClick }: { label: string; count: number | null; on: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={on} title={label}
      className={`flex items-center gap-1.5 h-8 px-space-md rounded font-label-md text-label-md transition-all whitespace-nowrap ${on ? 'bg-primary text-on-primary shadow-sm' : 'bg-surface-container hover:bg-surface-container-high text-on-surface-variant'}`}>
      <span className={LABEL_MAX}>{label}</span>
      <span className={`px-1.5 rounded-full text-[10px] ${on ? 'bg-white/20' : 'bg-surface-container-highest text-on-surface'}`}>{count ?? '-'}</span>
    </button>
  );
}

function ClassTreePanel({ tree, value, onPick }: { tree: ClassNode[]; value: string; onPick: (code: string) => void }) {
  const [text, setText] = useState('');
  const [expanded, setExpanded] = useState(() => initialExpanded(tree, value));
  const inputRef = useRef<HTMLInputElement>(null);
  const shown = filterTree(tree, text);
  const filtering = text.trim() !== '';

  useEffect(() => { inputRef.current?.focus(); }, []);

  const toggle = (code: string) => setExpanded((prev) => {
    const next = new Set(prev);
    if (next.has(code)) next.delete(code); else next.add(code);
    return next;
  });

  return (
    <div id={PANEL_ID} role="dialog" aria-label="분류 선택"
      className="absolute left-0 top-full z-20 mt-space-xs w-[min(28rem,calc(100vw-2rem))] max-h-80 overflow-y-auto bg-surface-container-lowest border border-slate-line rounded-lg shadow-sm p-space-sm flex flex-col gap-space-sm">
      <div className="relative flex items-center">
        <Icon name="filter_alt" className="absolute left-space-sm text-outline" size={16} />
        <input ref={inputRef} type="search" value={text} onChange={(e) => setText(e.target.value)} aria-label="분류 거르기"
          placeholder="분류 이름 또는 코드"
          className="w-full h-8 pl-8 pr-space-sm bg-surface-container-low rounded border-0 text-body-sm font-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-1 focus:ring-primary" />
      </div>
      {shown.length === 0
        ? <span className="px-space-sm py-space-xs font-body-sm text-body-sm text-on-surface-variant">맞는 분류가 없습니다.</span>
        : <TreeRows nodes={shown} depth={0} value={value} isOpen={(c) => filtering || expanded.has(c)} onToggle={toggle} onPick={onPick} />}
    </div>
  );
}

interface RowsProps {
  nodes: ClassNode[];
  depth: number;
  value: string;
  isOpen: (code: string) => boolean;
  onToggle: (code: string) => void;
  onPick: (code: string) => void;
}

function TreeRows({ nodes, depth, value, isOpen, onToggle, onPick }: RowsProps) {
  // 하위 단계는 DESIGN.md의 점선 왼쪽 선(BOM 트리)으로 들여쓴다
  const cls = depth ? 'ml-space-md pl-space-sm border-l border-dotted border-slate-line flex flex-col gap-0.5' : 'flex flex-col gap-0.5';
  return (
    <ul className={cls}>
      {nodes.map((n) => {
        const on = n.code === value;
        const hasChildren = n.children.length > 0;
        const opened = hasChildren && isOpen(n.code);
        return (
          <li key={n.code} className="flex flex-col gap-0.5">
            <div className="flex items-center gap-space-xs min-w-0">
              {hasChildren ? (
                <button type="button" onClick={() => onToggle(n.code)} aria-expanded={opened}
                  aria-label={`${n.label} 하위 분류 ${opened ? '접기' : '펼치기'}`}
                  className="w-6 h-6 shrink-0 rounded flex items-center justify-center text-on-surface-variant hover:bg-surface-container-high">
                  <Icon name={opened ? 'expand_more' : 'chevron_right'} size={16} />
                </button>
              ) : <span className="w-6 h-6 shrink-0" aria-hidden="true" />}
              <button type="button" onClick={() => onPick(n.code)} aria-current={on ? 'true' : undefined}
                className={`flex-1 min-w-0 flex items-center justify-between gap-space-sm px-space-sm py-1 rounded text-left text-body-sm transition-colors ${on ? 'bg-primary/10 text-primary font-body-md-bold' : 'text-on-surface hover:bg-surface-container-high'}`}>
                <span className="flex items-center gap-space-xs min-w-0">
                  <span className={LABEL_MAX} title={n.label}>{n.label}</span>
                  <span className="font-label-sm text-label-sm text-outline truncate">{n.code}</span>
                </span>
                <span className="font-label-sm text-label-sm text-outline shrink-0">{n.part_count}</span>
              </button>
            </div>
            {opened && <TreeRows nodes={n.children} depth={depth + 1} value={value} isOpen={isOpen} onToggle={onToggle} onPick={onPick} />}
          </li>
        );
      })}
    </ul>
  );
}
