// OPMS 앱 셸: kplm-frontend/assets/js/shell.js 를 React로 옮긴 것.
// 사이드바 접기(Ctrl/⌘+B), 모바일 드로어, 등록 부품 하위 분류(A-15 클래스 트리), 메뉴 배지(A-11)를 담당한다.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { listClasses, listDocuments } from '../api/client';
import { FEATURE_PRODUCTS } from '../api/products';
import type { ClassNode } from '../contract.gen';
import { QUICK_CLASS_COUNT, topClasses } from '../lib/classTree';
import UserMenu from './auth/UserMenu';
import ChatDock from './chat/ChatDock';
import { Icon, ToastProvider, usePolling } from './ui';
import logoUrl from '../assets/opms-mark.svg';
import { UploadQueueProvider } from '../pages/status/UploadQueue';

type BadgeKey = 'processing' | 'review';
interface NavItem {
  to: string;
  icon: string;
  label: string;
  meta?: string;
  badges?: BadgeKey[];
  also?: string[]; // 이 경로로 시작하는 화면에서도 이 메뉴를 고른 것으로 그린다
}

// 대시보드가 맨 위다(KAN-128). 업로드·검토 대기는 처리 현황 안의 업로드 창·검토 대기 보기가 됐다(KAN-114). 처리 현황 메뉴가 두 수를 함께 보이고,
// 검토 화면(/review/:id)에서도 처리 현황 메뉴를 고른 것으로 그린다
const NAV: NavItem[] = [
  { to: '/dashboard', icon: 'space_dashboard', label: '대시보드' }, // 첫 화면(KAN-128)
  { to: '/documents', icon: 'sync_alt', label: '처리 현황', badges: ['processing', 'review'], also: ['/review/'] }
];
// 메뉴 목록에 없는 화면의 머리 이름
const PAGE_LABELS: { to: string; label: string }[] = [{ to: '/review/', label: '검토' }];
const PRODUCTS_NAV: NavItem = { to: '/products', icon: 'inventory_2', label: '제품 (확장)' };
// 기준 정보(파이프라인 단계가 아닌 전역 모듈) 구역. 배지가 없다(CR-007 V16, 제안 판단은 폴링을 늘리지 않으려고 배지 없음 CR-010 X4)
const ONTOLOGY_NAV: NavItem[] = [
  { to: '/ontology/versions', icon: 'history', label: '스키마 버전' },
  { to: '/ontology/proposals', icon: 'account_tree', label: '온톨로지 제안' }
];
const BADGE: Record<BadgeKey, { text: (n: number) => string; cls: string; dot: string }> = {
  processing: { text: (n) => `처리중 ${n}`, cls: 'bg-status-proc-soft text-status-proc', dot: 'bg-status-proc' },
  review: { text: (n) => `대기 ${n}`, cls: 'bg-status-review-soft text-status-review', dot: 'bg-status-review' }
};
const ACTIVE = 'bg-primary-container text-on-primary-container font-body-md-bold';
const INACTIVE = 'text-on-surface-variant hover:bg-white/60 hover:text-on-surface';
const ITEM = 'sb-item flex items-center justify-between gap-1 min-w-0 px-space-md py-space-sm rounded-xl transition-colors';

const mobileQuery = () => window.matchMedia('(max-width: 767.98px)');
const readSaved = () => {
  try { return localStorage.getItem('kplm.sidebar') === 'collapsed'; } catch { return false; }
};

export default function Layout() {
  const location = useLocation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [collapsed, setCollapsed] = useState(readSaved);
  const [drawer, setDrawer] = useState(false);
  const [mobile, setMobile] = useState(() => mobileQuery().matches);
  const [counts, setCounts] = useState<Record<BadgeKey, number>>({ processing: 0, review: 0 });
  const [classes, setClasses] = useState<ClassNode[]>([]);
  const onParts = location.pathname.startsWith('/parts');
  const [partsOpen, setPartsOpen] = useState(onParts);
  const sidebarRef = useRef<HTMLElement>(null);
  const lastFocus = useRef<HTMLElement | null>(null);
  const nav = FEATURE_PRODUCTS ? [...NAV, PRODUCTS_NAV] : NAV;

  // 셸 CSS는 <html> 의 data 속성을 보고 폭·드로어를 바꾼다
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.sidebar = collapsed ? 'collapsed' : 'expanded';
    root.dataset.drawer = drawer ? 'open' : 'closed';
    try { localStorage.setItem('kplm.sidebar', root.dataset.sidebar); } catch { /* 저장 못 해도 동작에는 지장 없음 */ }
  }, [collapsed, drawer]);

  useEffect(() => {
    const mq = mobileQuery();
    const onChange = () => { setMobile(mq.matches); setDrawer(false); };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => { if (onParts) setPartsOpen(true); }, [onParts]);
  useEffect(() => { setDrawer(false); }, [location.pathname, location.search]);

  const toggle = useCallback(() => {
    if (mobileQuery().matches) setDrawer((d) => !d);
    else setCollapsed((c) => !c);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'b') {
        e.preventDefault();
        toggle();
      } else if (e.key === 'Escape') setDrawer(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [toggle]);

  // 드로어 열면 첫 메뉴로 포커스, 닫으면 원래 자리로
  useEffect(() => {
    if (drawer) {
      lastFocus.current = document.activeElement as HTMLElement | null;
      sidebarRef.current?.querySelector<HTMLElement>('a, button')?.focus();
    } else if (lastFocus.current) {
      lastFocus.current.focus?.();
      lastFocus.current = null;
    }
  }, [drawer]);

  const refresh = useCallback(async () => {
    try {
      // 상태로 거른 A-11의 서버 total로 센다(한 쪽 200건 안에서 세면 문서가 많을 때 숫자가 틀린다). 문서는 한 건만 받는다
      const [processing, review, tree] = await Promise.all([
        listDocuments({ status: 'processing', size: 1 }), listDocuments({ status: 'in_review', size: 1 }), listClasses() // A-11, A-15
      ]);
      setCounts({ processing: processing.total, review: review.total });
      setClasses(tree);
    } catch {
      /* 메뉴 숫자는 실패해도 화면을 막지 않는다 */
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh, location.pathname]);
  usePolling(() => { void refresh(); }, 3000);

  const currentClass = params.get('class') || 'ALL';
  const totalParts = classes.reduce((s, c) => s + c.part_count, 0);
  // 부품 화면의 필터 막대와 같은 빠른 목록(CF5). 나머지 분류는 '모든 분류…'로 부품 화면의 트리 패널을 연다
  const subtree = [{ code: 'ALL', label: '전체 부품', count: totalParts }, ...topClasses(classes, QUICK_CLASS_COUNT).map((c) => ({ code: c.code, label: c.label, count: c.part_count }))];
  const pageLabel = onParts ? '등록 부품 목록' : [...nav, ...ONTOLOGY_NAV, ...PAGE_LABELS].find((n) => location.pathname.startsWith(n.to))?.label || '작업 영역';

  const onPartsTrigger = () => {
    if (!mobile && collapsed) {
      setCollapsed(false);
      setPartsOpen(true);
      return;
    }
    setPartsOpen((o) => !o);
  };

  const [q, setQ] = useState('');
  const search = (e: FormEvent) => {
    e.preventDefault();
    navigate(`/parts${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`);
  };

  return (
    <ToastProvider>
      <div className="sb-scrim" aria-hidden="true" onClick={() => setDrawer(false)} />
      <aside ref={sidebarRef} id="app-sidebar" aria-label="주 메뉴" {...(mobile && !drawer ? { inert: '' } : {})}
        className="shell-aside fixed left-0 top-0 h-full bg-glass border border-glass-edge shadow-glass backdrop-blur-xl backdrop-saturate-150 md:rounded-panel z-50 flex flex-col overflow-hidden">
        {/* 브랜드 줄과 아래 상태 줄은 고정하고 가운데 메뉴만 따로 스크롤한다(BUG-005). 본문 스크롤과는 독립이다 */}
        <div className="flex flex-col flex-1 min-h-0 min-w-0">
          <div className="sb-brand h-14 px-space-md flex items-center justify-between gap-space-sm shrink-0">
            <div className="sb-brand-logo flex items-center gap-space-sm min-w-0">
              <img src={logoUrl} alt="" width={28} height={28} className="shrink-0" />
              <div className="flex flex-col min-w-0">
                <span className="font-headline-sm text-headline-sm text-on-surface leading-tight truncate">OPMS</span>
                <span className="font-label-sm text-label-sm text-on-surface-variant truncate">v1.0.0</span>
              </div>
            </div>
            <button type="button" onClick={toggle} aria-controls="app-sidebar" aria-expanded={!collapsed}
              aria-label={collapsed ? '사이드바 펼치기' : '사이드바 접기'} title={`${collapsed ? '사이드바 펼치기' : '사이드바 접기'} (Ctrl/⌘+B)`}
              className="sb-desktop-only w-8 h-8 shrink-0 rounded-xl flex items-center justify-center text-on-surface-variant hover:bg-white/60 hover:text-on-surface transition-colors">
              <Icon name={collapsed ? 'left_panel_open' : 'left_panel_close'} size={20} />
            </button>
            <button type="button" onClick={() => setDrawer(false)} aria-label="메뉴 닫기"
              className="sb-mobile-only w-8 h-8 shrink-0 rounded-xl flex items-center justify-center text-on-surface-variant hover:bg-surface-container-high">
              <Icon name="close" size={20} />
            </button>
          </div>
          <div id="app-sidebar-menu" className="sb-scroll sb-pad p-space-md flex-1 min-h-0 overflow-y-auto overflow-x-hidden overscroll-contain">
            <div className="sb-label px-space-sm py-space-xs font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider truncate">파이프라인 모듈</div>
            <nav className="flex flex-col gap-space-xs mt-space-xs">
              {nav.map((n) => {
                // 0인 수는 보이지 않는다. 접힌 사이드바의 점은 하나만, 검토 대기가 있으면 그 색으로(사람이 할 일이 먼저)
                const shown = (n.badges ?? []).filter((k) => counts[k] > 0);
                const dot = shown.includes('review') ? BADGE.review.dot : shown.length ? BADGE[shown[0] as BadgeKey].dot : null;
                const name = [n.label, ...shown.map((k) => `${BADGE[k].text(counts[k])}건`)].join(', ');
                const also = n.also?.some((p) => location.pathname.startsWith(p)) ?? false;
                return (
                  <NavLink key={n.to} to={n.to} title={name} aria-label={name}
                    className={({ isActive }) => `${ITEM} ${isActive || also ? ACTIVE : INACTIVE}`}>
                    {({ isActive }) => (<>
                    <div className="flex items-center gap-space-sm min-w-0">
                      <Icon name={n.icon} />
                      <span className="sb-label font-body-md text-body-md truncate">{n.label}</span>
                    </div>
                    {n.badges ? (shown.length > 0 && <>
                      <span className="sb-label flex items-center gap-1 shrink-0">
                        {shown.map((k) => (
                          <span key={k} className={`px-space-xs py-0.5 rounded-lg font-label-sm text-label-sm whitespace-nowrap ${BADGE[k].cls}`}>{BADGE[k].text(counts[k])}</span>
                        ))}
                      </span>
                      {dot && <span className={`sb-dot ${dot}`} aria-hidden="true" />}
                    </>) : <span className={`sb-label font-label-sm text-label-sm shrink-0 ${isActive || also ? 'text-on-primary-container/70' : 'text-outline'}`}>{n.meta}</span>}
                    </>)}
                  </NavLink>
                );
              })}
              <div className="flex flex-col gap-0.5 min-w-0">
                <button type="button" onClick={onPartsTrigger} title="등록 부품 목록" aria-label="등록 부품 목록"
                  aria-expanded={partsOpen} aria-controls="parts-subtree"
                  className={`${ITEM} w-full text-left ${onParts ? ACTIVE : INACTIVE}`}>
                  <div className="flex items-center gap-space-sm min-w-0">
                    <Icon name="dataset" />
                    <span className="sb-label font-body-md text-body-md truncate">등록 부품 목록</span>
                  </div>
                  <div className="sb-label flex items-center gap-1 shrink-0">
                    <span className={`px-space-xs py-0.5 rounded-lg font-label-sm text-label-sm ${onParts ? 'bg-white/20' : 'bg-surface-container text-on-surface-variant'}`}>{classes.length ? totalParts : '-'}</span>
                    <Icon name={partsOpen ? 'expand_less' : 'expand_more'} size={16} />
                  </div>
                </button>
                <div id="parts-subtree" hidden={!partsOpen}
                  className="sb-subtree flex flex-col pl-space-md ml-3 border-l border-slate-line/60 gap-0.5 mt-0.5">
                  {subtree.map((c) => {
                    const on = onParts && c.code === currentClass;
                    return (
                      <Link key={c.code} to={c.code === 'ALL' ? '/parts' : `/parts?class=${c.code}`} aria-current={on ? 'page' : undefined}
                        className={`flex items-center justify-between gap-1 min-w-0 px-space-sm py-1 rounded-xl text-body-sm transition-colors ${on ? 'text-primary font-body-md-bold bg-primary/10' : 'text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface'}`}>
                        <span className="truncate" title={c.label}>{c.label}</span>
                        <span className="font-label-sm text-label-sm text-outline shrink-0">{classes.length ? c.count : '-'}</span>
                      </Link>
                    );
                  })}
                  {classes.length > 0 && (
                    <Link to="/parts" state={{ openClassPicker: true }}
                      className="flex items-center gap-1 min-w-0 px-space-sm py-1 rounded-xl text-body-sm text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface transition-colors">
                      <Icon name="account_tree" size={14} className="text-outline shrink-0" />
                      <span className="truncate">모든 분류…</span>
                    </Link>
                  )}
                </div>
              </div>
            </nav>
            <div className="sb-label px-space-sm py-space-xs mt-space-md font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider truncate">온톨로지</div>
            <nav aria-label="온톨로지" className="flex flex-col gap-space-xs mt-space-xs">
              {ONTOLOGY_NAV.map((n) => (
                <NavLink key={n.to} to={n.to} title={n.label} aria-label={n.label}
                  className={({ isActive }) => `${ITEM} ${isActive ? ACTIVE : INACTIVE}`}>
                  {({ isActive }) => (<>
                  <div className="flex items-center gap-space-sm min-w-0">
                    <Icon name={n.icon} />
                    <span className="sb-label font-body-md text-body-md truncate">{n.label}</span>
                  </div>
                  <span className={`sb-label font-label-sm text-label-sm shrink-0 ${isActive ? 'text-on-primary-container/70' : 'text-outline'}`}>{n.meta}</span>
                  </>)}
                </NavLink>
              ))}
            </nav>
          </div>
        </div>
        <div className="sb-pad p-space-md border-t border-on-surface/[0.07] flex flex-col gap-space-md shrink-0">
          <div className="sb-meta p-space-sm rounded-xl bg-white/50 flex flex-col gap-space-xs">
            <div className="flex items-center justify-between gap-1">
              <span className="font-label-sm text-label-sm text-on-surface-variant truncate">API 연결</span>
              <span className="flex items-center gap-1 font-label-sm text-label-sm shrink-0 text-status-ok">
                <span className="w-1.5 h-1.5 rounded-full bg-status-ok" />FastAPI
              </span>
            </div>
          </div>
          <div className="sb-user flex items-center justify-between pt-space-xs gap-1">
            <div className="flex items-center gap-space-sm min-w-0" title="검토자 · PLM 사양검증팀">
              <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center shrink-0"><Icon name="person" className="text-on-primary" /></div>
              <div className="sb-label flex flex-col min-w-0">
                <span className="font-body-md-bold text-body-md-bold text-on-surface truncate">검토자</span>
                <span className="font-label-sm text-label-sm text-on-surface-variant truncate">PLM 사양검증팀</span>
              </div>
            </div>
          </div>
        </div>
      </aside>

      <header className="shell-header fixed top-0 right-0 h-14 bg-glass border border-glass-edge shadow-glass backdrop-blur-xl backdrop-saturate-150 md:rounded-xl md:h-12 z-40 flex items-center justify-between gap-space-md px-space-md md:px-space-lg">
        <div className="flex items-center gap-space-sm min-w-0">
          <button type="button" onClick={toggle} aria-controls="app-sidebar" aria-expanded={drawer} aria-label="메뉴 열기"
            className="sb-mobile-only w-8 h-8 shrink-0 rounded-xl flex items-center justify-center text-on-surface-variant hover:bg-surface-container">
            <Icon name="menu" size={20} />
          </button>
          <div className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant min-w-0">
            <Icon name="schema" size={16} />
            <span className="hidden sm:inline truncate">온톨로지 파이프라인</span>
            <Icon name="chevron_right" size={14} className="hidden sm:inline" />
            <span className="text-on-surface font-body-md-bold text-body-md-bold truncate">{pageLabel}</span>
          </div>
        </div>
        <form onSubmit={search} className="hidden md:flex items-center flex-1 max-w-xl mx-space-md">
          <div className="relative w-full flex items-center">
            <Icon name="search" className="absolute left-space-md text-outline" />
            <input type="search" id="global-search" aria-label="등록 부품 검색" value={q} onChange={(e) => setQ(e.target.value)}
              placeholder="품번 또는 규격 검색 (예: P-00000000001, M8)"
              className="w-full h-8 pl-9 pr-space-md bg-white/85 rounded-xl border-0 text-body-sm font-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-1 focus:ring-primary" />
          </div>
        </form>
        <div className="flex items-center gap-space-sm shrink-0">
          <UserMenu />
        </div>
      </header>

      <div className="shell-body">
        <main className="w-full pt-[4.5rem] md:pt-[4.75rem] pb-20 min-h-screen px-space-md md:px-[var(--shell-gap)]">
          {/* 업로드 대기열은 화면을 옮겨도 남도록 셸에 둔다(처리 현황 화면이 쓴다) */}
          <UploadQueueProvider>
            <Outlet />
          </UploadQueueProvider>
        </main>
      </div>
      <ChatDock />
    </ToastProvider>
  );
}
