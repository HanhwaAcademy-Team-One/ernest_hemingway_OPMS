// K-PLM 앱 셸: kplm-frontend/assets/js/shell.js 를 React로 옮긴 것.
// 사이드바 접기(Ctrl/⌘+B), 모바일 드로어, 등록 제품 하위 분류, 메뉴 배지(가짜/실제 API 값)를 담당한다.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { isMock, listDocuments, listProducts } from '../api/client.js';
import { reset } from '../api/mockServer.js';
import { CATEGORIES, Icon, ToastProvider, usePolling } from './ui.jsx';

const NAV = [
  { to: '/upload', icon: 'cloud_upload', label: '문서 업로드', meta: 'STEP 01' },
  { to: '/documents', icon: 'sync_alt', label: '처리 현황', badge: 'processing' },
  { to: '/review', icon: 'assignment_late', label: '검토 대기', badge: 'review' }
];
const BADGE = {
  processing: { text: (n) => `처리중 ${n}`, cls: 'bg-status-proc-soft text-status-proc', dot: 'bg-status-proc' },
  review: { text: (n) => `대기 ${n}`, cls: 'bg-status-review-soft text-status-review', dot: 'bg-status-review' }
};
const ACTIVE = 'bg-primary-container text-on-primary-container font-body-md-bold';
const INACTIVE = 'text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface';
const ITEM = 'sb-item flex items-center justify-between gap-1 min-w-0 px-space-md py-space-sm rounded-lg transition-colors';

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
  const [counts, setCounts] = useState({ processing: 0, review: 0, products: {} });
  const onProducts = location.pathname.startsWith('/products');
  const [productsOpen, setProductsOpen] = useState(onProducts);
  const sidebarRef = useRef(null);
  const lastFocus = useRef(null);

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

  useEffect(() => { if (onProducts) setProductsOpen(true); }, [onProducts]);
  useEffect(() => { setDrawer(false); }, [location.pathname, location.search]);

  const toggle = useCallback(() => {
    if (mobileQuery().matches) setDrawer((d) => !d);
    else setCollapsed((c) => !c);
  }, []);

  useEffect(() => {
    const onKey = (e) => {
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
      lastFocus.current = document.activeElement;
      sidebarRef.current?.querySelector('a, button')?.focus();
    } else if (lastFocus.current) {
      lastFocus.current.focus?.();
      lastFocus.current = null;
    }
  }, [drawer]);

  const refresh = useCallback(async () => {
    try {
      const [docs, products] = await Promise.all([listDocuments({ size: 200 }), listProducts({ size: 500 })]);
      const byCat = { ALL: products.total };
      for (const c of CATEGORIES.slice(1)) byCat[c.code] = products.items.filter((p) => p.category === c.api).length;
      setCounts({
        processing: docs.items.filter((d) => d.status === 'processing').length,
        review: docs.items.filter((d) => d.status === 'review').length,
        products: byCat
      });
    } catch {
      /* 메뉴 숫자는 실패해도 화면을 막지 않는다 */
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh, location.pathname]);
  usePolling(refresh, 3000);

  const resetMock = () => {
    reset();
    navigate('/upload');
    refresh();
  };

  const currentCat = (params.get('cat') || 'ALL').toUpperCase();
  const pageLabel = onProducts ? '등록 제품 목록' : NAV.find((n) => location.pathname.startsWith(n.to))?.label || '작업 영역';

  const onProductsTrigger = () => {
    if (!mobile && collapsed) {
      setCollapsed(false);
      setProductsOpen(true);
      return;
    }
    setProductsOpen((o) => !o);
  };

  const [q, setQ] = useState('');
  const search = (e) => {
    e.preventDefault();
    navigate(`/products${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''}`);
  };

  return (
    <ToastProvider>
      <div className="sb-scrim" aria-hidden="true" onClick={() => setDrawer(false)} />
      <aside ref={sidebarRef} id="app-sidebar" aria-label="주 메뉴" inert={mobile && !drawer ? '' : undefined}
        className="shell-aside fixed left-0 top-0 h-full bg-surface-container-low shadow-[0_1px_8px_rgba(0,0,0,0.04)] z-50 flex flex-col justify-between overflow-y-auto overflow-x-hidden">
        <div className="flex flex-col min-w-0">
          <div className="sb-brand h-14 px-space-md flex items-center justify-between gap-space-sm bg-surface-container shrink-0">
            <div className="sb-brand-logo flex items-center gap-space-sm min-w-0">
              <Icon name="precision_manufacturing" className="text-primary" size={22} />
              <div className="flex flex-col min-w-0">
                <span className="font-headline-sm text-headline-sm text-on-surface leading-tight truncate">K-PLM 온톨로지</span>
                <span className="font-label-sm text-label-sm text-on-surface-variant truncate">엔지니어링 사양 등록</span>
              </div>
            </div>
            <button type="button" onClick={toggle} aria-controls="app-sidebar" aria-expanded={!collapsed}
              aria-label={collapsed ? '사이드바 펼치기' : '사이드바 접기'} title={`${collapsed ? '사이드바 펼치기' : '사이드바 접기'} (Ctrl/⌘+B)`}
              className="sb-desktop-only w-8 h-8 shrink-0 rounded flex items-center justify-center text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface transition-colors">
              <Icon name={collapsed ? 'left_panel_open' : 'left_panel_close'} size={20} />
            </button>
            <button type="button" onClick={() => setDrawer(false)} aria-label="메뉴 닫기"
              className="sb-mobile-only w-8 h-8 shrink-0 rounded flex items-center justify-center text-on-surface-variant hover:bg-surface-container-high">
              <Icon name="close" size={20} />
            </button>
          </div>
          <div className="sb-pad p-space-md">
            <div className="sb-label px-space-sm py-space-xs font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider truncate">파이프라인 모듈</div>
            <nav className="flex flex-col gap-space-xs mt-space-xs">
              {NAV.map((n) => {
                const count = n.badge ? counts[n.badge] : 0;
                const b = n.badge && BADGE[n.badge];
                const name = n.label + (count ? `, ${b.text(count)}건` : '');
                return (
                  <NavLink key={n.to} to={n.to} title={name} aria-label={name}
                    className={({ isActive }) => `${ITEM} ${isActive ? ACTIVE : INACTIVE}`}>
                    {({ isActive }) => (<>
                    <div className="flex items-center gap-space-sm min-w-0">
                      <Icon name={n.icon} />
                      <span className="sb-label font-body-md text-body-md truncate">{n.label}</span>
                    </div>
                    {b ? (count > 0 && <>
                      <span className={`sb-label px-space-xs py-0.5 rounded font-label-sm text-label-sm shrink-0 whitespace-nowrap ${b.cls}`}>{b.text(count)}</span>
                      <span className={`sb-dot ${b.dot}`} aria-hidden="true" />
                    </>) : <span className={`sb-label font-label-sm text-label-sm shrink-0 ${isActive ? 'text-on-primary-container/70' : 'text-outline'}`}>{n.meta}</span>}
                    </>)}
                  </NavLink>
                );
              })}
              <div className="flex flex-col gap-0.5 min-w-0">
                <button type="button" onClick={onProductsTrigger} title="등록 제품 목록" aria-label="등록 제품 목록"
                  aria-expanded={productsOpen} aria-controls="products-subtree"
                  className={`${ITEM} w-full text-left ${onProducts ? ACTIVE : INACTIVE}`}>
                  <div className="flex items-center gap-space-sm min-w-0">
                    <Icon name="dataset" />
                    <span className="sb-label font-body-md text-body-md truncate">등록 제품 목록</span>
                  </div>
                  <div className="sb-label flex items-center gap-1 shrink-0">
                    <span className={`px-space-xs py-0.5 rounded font-label-sm text-label-sm ${onProducts ? 'bg-white/20' : 'bg-surface-container text-on-surface-variant'}`}>{counts.products.ALL ?? '-'}</span>
                    <Icon name={productsOpen ? 'expand_less' : 'expand_more'} size={16} />
                  </div>
                </button>
                <div id="products-subtree" hidden={!productsOpen}
                  className="sb-subtree flex flex-col pl-space-md ml-3 border-l border-slate-line/60 gap-0.5 mt-0.5">
                  {CATEGORIES.map((c) => {
                    const on = onProducts && c.code === currentCat;
                    return (
                      <Link key={c.code} to={c.code === 'ALL' ? '/products' : `/products?cat=${c.code}`} aria-current={on ? 'page' : undefined}
                        className={`flex items-center justify-between gap-1 min-w-0 px-space-sm py-1 rounded text-body-sm transition-colors ${on ? 'text-primary font-body-md-bold bg-primary/10' : 'text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface'}`}>
                        <span className="truncate">{c.label}</span>
                        <span className="font-label-sm text-label-sm text-outline shrink-0">{counts.products[c.code] ?? '-'}</span>
                      </Link>
                    );
                  })}
                </div>
              </div>
            </nav>
          </div>
        </div>
        <div className="sb-pad p-space-md bg-surface-container-lowest flex flex-col gap-space-md shrink-0">
          <div className="sb-meta p-space-sm rounded bg-slate-sunk flex flex-col gap-space-xs">
            <div className="flex items-center justify-between gap-1">
              <span className="font-label-sm text-label-sm text-on-surface-variant truncate">API 연결</span>
              <span className={`flex items-center gap-1 font-label-sm text-label-sm shrink-0 ${isMock ? 'text-status-review' : 'text-status-ok'}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${isMock ? 'bg-status-review' : 'bg-status-ok'}`} />{isMock ? '가짜 API' : 'FastAPI'}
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

      <header className="shell-header fixed top-0 right-0 h-14 bg-surface/80 backdrop-blur-xl shadow-[0_1px_8px_rgba(0,0,0,0.04)] z-40 flex items-center justify-between gap-space-md px-space-md md:px-space-xl">
        <div className="flex items-center gap-space-sm min-w-0">
          <button type="button" onClick={toggle} aria-controls="app-sidebar" aria-expanded={drawer} aria-label="메뉴 열기"
            className="sb-mobile-only w-8 h-8 shrink-0 rounded flex items-center justify-center text-on-surface-variant hover:bg-surface-container">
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
            <input type="search" id="global-search" aria-label="등록 제품 검색" value={q} onChange={(e) => setQ(e.target.value)}
              placeholder="등록 제품의 이름 또는 모델번호 검색 (예: HP-3000A)"
              className="w-full h-8 pl-9 pr-space-md bg-surface-container-lowest rounded border-0 text-body-sm font-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-1 focus:ring-primary shadow-[0_1px_8px_rgba(0,0,0,0.04)]" />
          </div>
        </form>
        <div className="flex items-center gap-space-sm shrink-0">
          {isMock && (
            <button type="button" onClick={resetMock} title="예시 데이터 초기화"
              className="flex items-center gap-space-xs h-8 px-space-sm lg:px-space-md rounded bg-surface-container-lowest text-on-surface-variant hover:text-on-surface hover:bg-surface-container text-body-sm font-body-sm shadow-[0_1px_8px_rgba(0,0,0,0.04)] transition-colors">
              <Icon name="restart_alt" size={16} /><span className="hidden lg:inline">데이터 초기화</span>
            </button>
          )}
        </div>
      </header>

      <div className="shell-body">
        <main className="w-full pt-[4.5rem] pb-space-lg min-h-screen bg-surface px-space-md md:px-space-xl max-w-[1440px] mx-auto">
          <Outlet />
        </main>
      </div>
    </ToastProvider>
  );
}
