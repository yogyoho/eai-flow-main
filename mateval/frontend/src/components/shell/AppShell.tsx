/**
 * MatEval 应用外壳（EAI-CUSTOM）。
 *
 * 结构与类名逐项照原型 assets/shell.js 改写为 React：
 * 220px/64px 可折叠侧栏（localStorage meval_sidebar_collapsed）+ 44px 顶栏。
 * 相对原型的改造：菜单搜索 Ctrl/⌘+K（展开侧栏 + 输入过滤当前列表的简化实现）、
 * 底部"今日评价"状态卡接 /api/v1/ops/dashboard（失败显示 —）、
 * 用户区接 /api/permissions/me、返回主系统为 <a href="/">、
 * 顶栏待办铃铛为 <Link to="/reviews">。
 */
import { ChevronLeft, ChevronRight, ExternalLink, Moon, Search, ShieldCheck, Sun, BellRing } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";

import { NAV_FLAT, NAV_GROUPS, matchNav } from "@/lib/nav";
import type { NavItem } from "@/lib/nav";
import { fmtNum, fmtPercent, pickNumber } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useOpsDashboard } from "@/queries/ops";

const COLLAPSED_KEY = "meval_sidebar_collapsed";
const THEME_KEY = "meval_theme";
const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);

// ── 面包屑 crumb：详情页经 useCrumb("任务详情") 追加到面包屑末尾 ──────────────

const CrumbContext = createContext<{ crumb: string; setCrumb: (label: string) => void }>({
  crumb: "",
  setCrumb: () => {},
});

export function useCrumb(label: string): void {
  const { setCrumb } = useContext(CrumbContext);
  useEffect(() => {
    setCrumb(label);
    return () => setCrumb("");
  }, [label, setCrumb]);
}

// ── localStorage 帮手（原型 store 的等价） ───────────────────────────────────

function storeGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function storeSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // 忽略（隐私模式等）
  }
}

export function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const { can, me, loading: meLoading } = usePermissions();
  const [crumb, setCrumb] = useState("");
  const crumbContext = useMemo(() => ({ crumb, setCrumb }), [crumb]);

  // 折叠态与主题：初值读 localStorage（index.html 内联脚本已先行处理主题类）
  const [collapsed, setCollapsed] = useState(() => storeGet(COLLAPSED_KEY) === "1");
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));

  // 菜单搜索（简化：展开侧栏 + 过滤当前列表）
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlight, setHighlight] = useState(0);
  const searchInputRef = useRef<HTMLInputElement>(null);

  // 底部"今日评价"状态卡数据（失败整卡降级为 —）
  const dashboardQuery = useOpsDashboard();
  const dash = dashboardQuery.data;
  const todayCount = pickNumber(dash, ["datasets.total"]);
  const todoCount =
    (dash?.todos?.pending_reviews ?? 0) + (dash?.todos?.open_disputes ?? 0) + (dash?.todos?.overdue_reviews ?? 0);
  const gradeDist = dash?.grades?.distribution;
  const distTotal = dash?.grades?.total ?? 0;
  const progressPct =
    distTotal > 0 ? Math.round((((gradeDist?.A ?? 0) + (gradeDist?.B ?? 0)) / distTotal) * 100) : 0;

  const toggleCollapsed = useCallback(() => {
    setCollapsed((prev) => {
      storeSet(COLLAPSED_KEY, prev ? "0" : "1");
      return !prev;
    });
  }, []);

  const toggleTheme = useCallback(() => {
    const next = document.documentElement.classList.toggle("dark");
    storeSet(THEME_KEY, next ? "dark" : "light");
    setDark(next);
  }, []);

  const openSearch = useCallback(() => {
    if (storeGet(COLLAPSED_KEY) === "1") {
      setCollapsed(false);
      storeSet(COLLAPSED_KEY, "0");
    }
    setQuery("");
    setHighlight(0);
    setSearchOpen(true);
    // 等输入框挂载后聚焦
    requestAnimationFrame(() => searchInputRef.current?.focus());
  }, []);

  // Ctrl/⌘+K 打开/聚焦搜索；Esc 关闭
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (searchOpen) {
          searchInputRef.current?.focus();
        } else {
          openSearch();
        }
      } else if (event.key === "Escape" && searchOpen) {
        event.preventDefault();
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openSearch, searchOpen]);

  const filtered = query.trim()
    ? NAV_FLAT.filter(
        (item) =>
          can(item.permission) &&
          (item.label.toLowerCase().includes(query.trim().toLowerCase()) ||
            item.group.toLowerCase().includes(query.trim().toLowerCase())),
      )
    : NAV_FLAT.filter((item) => can(item.permission));

  // 菜单按权限点收敛（详细设计 §11.8）：加载中 fail-open 全展示，加载完隐藏无权限项与空分组。
  const visibleGroups = NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => can(item.permission)),
  })).filter((group) => group.items.length > 0);

  // 面包屑（照原型 shell.js：首页 › 分组 › 页面 › crumb）
  const active = matchNav(location.pathname);
  const crumbs = active
    ? active.item.path === "/"
      ? [active.item.label]
      : ["首页", active.group, active.item.label, ...(crumb ? [crumb] : [])]
    : [crumb || "工作台"];

  const navItemClass = (on: boolean) =>
    `group relative flex items-center rounded-lg text-[12.5px] transition-colors ${
      collapsed ? "mx-auto my-0.5 h-[38px] w-[42px] justify-center" : "h-[34px] gap-[9px] px-[9px]"
    } ${on ? "bg-main-50 font-semibold text-main-700" : "text-gray-800 hover:bg-gray-100 hover:text-gray-1000"}`;

  const renderNavItem = (item: NavItem) => {
    const on = active?.item.path === item.path;
    const Icon = item.icon;
    return (
      <Link
        key={item.path}
        to={item.path}
        title={collapsed ? item.label : undefined}
        className={navItemClass(Boolean(on))}
      >
        {Boolean(on) && !collapsed && <span className="absolute bottom-2 left-0 top-2 w-[3px] rounded-r bg-main-600" />}
        <Icon
          className={`size-4 shrink-0 transition-colors ${on ? "text-main-600" : "text-gray-500 group-hover:text-gray-600"}`}
        />
        {!collapsed && <span className="truncate">{item.label}</span>}
      </Link>
    );
  };

  return (
    <CrumbContext.Provider value={crumbContext}>
      <div className="flex h-screen overflow-hidden">
        {/* ── 侧栏 ── */}
        <aside
          className={`eai-sidebar relative z-40 flex shrink-0 flex-col border-r border-border bg-card ${collapsed ? "w-[64px]" : "w-[220px]"}`}
        >
          <button
            type="button"
            onClick={toggleCollapsed}
            aria-label={collapsed ? "展开侧栏" : "折叠侧栏"}
            aria-expanded={!collapsed}
            className="absolute -right-[11px] top-[27px] z-30 grid size-[22px] place-items-center rounded-full border border-border bg-card text-gray-600 opacity-70 shadow-sm transition hover:border-main-300 hover:text-main-600 hover:opacity-100"
          >
            <ChevronLeft className={`size-3 transition-transform ${collapsed ? "rotate-180" : ""}`} />
          </button>

          <div className={`flex items-center gap-2.5 ${collapsed ? "justify-center px-0 pb-2.5 pt-[15px]" : "px-4 pb-3 pt-4"}`}>
            <Link
              to="/"
              aria-label="返回首页"
              className="grid size-[34px] shrink-0 place-items-center rounded-[10px] bg-linear-to-br from-main-500 to-main-700 text-white shadow-[0_7px_15px_-8px_rgba(79,70,229,0.9)]"
            >
              <ShieldCheck className="size-[18px]" strokeWidth={1.7} />
            </Link>
            {!collapsed && (
              <div className="min-w-0">
                <div className="truncate text-[13.5px] font-semibold leading-tight text-gray-1000">
                  MatEval 可信评价
                </div>
                <div className="mt-0.5 truncate text-[9.5px] tracking-[0.02em] text-gray-500">
                  Data Credibility Platform
                </div>
              </div>
            )}
          </div>

          {/* ── 菜单搜索 ── */}
          <div className="relative z-20 px-3 pt-0.5 pb-2">
            {searchOpen ? (
              <div className="relative">
                <Search
                  strokeWidth={1.7}
                  className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-gray-500"
                />
                <input
                  ref={searchInputRef}
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setHighlight(0);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "ArrowDown") {
                      e.preventDefault();
                      setHighlight((h) => Math.min(h + 1, Math.max(0, filtered.length - 1)));
                    } else if (e.key === "ArrowUp") {
                      e.preventDefault();
                      setHighlight((h) => Math.max(h - 1, 0));
                    } else if (e.key === "Enter") {
                      const target = filtered[highlight] ?? filtered[0];
                      if (target) {
                        setSearchOpen(false);
                        void navigate(target.path);
                      }
                    }
                  }}
                  placeholder="搜索功能、数据集、报告…"
                  aria-label="搜索菜单"
                  className="h-[34px] w-full rounded-lg border border-main-400 bg-card pl-8 pr-11 text-xs text-gray-1000 outline-none ring-2 ring-main-500/15 placeholder:text-gray-500"
                />
                <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-border bg-gray-25 px-1 py-px text-[9.5px] text-gray-500">
                  ESC
                </kbd>
                <div
                  role="listbox"
                  className="eai-thin-scrollbar absolute inset-x-3 top-full z-50 max-h-[380px] overflow-y-auto rounded-xl border border-border bg-popover p-1 shadow-xl"
                >
                  {filtered.length === 0 ? (
                    <div className="px-3 py-8 text-center text-xs text-muted-foreground">
                      没有匹配的菜单，换个关键词试试
                    </div>
                  ) : (
                    filtered.map((item, index) => {
                      const Icon = item.icon;
                      const on = index === highlight;
                      return (
                        <button
                          type="button"
                          key={item.path}
                          role="option"
                          aria-selected={on}
                          onMouseEnter={() => setHighlight(index)}
                          onClick={() => {
                            setSearchOpen(false);
                            void navigate(item.path);
                          }}
                          className={`flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[13px] transition-colors ${
                            on ? "bg-main-50 text-main-700" : "text-gray-800 hover:bg-gray-50"
                          }`}
                        >
                          <Icon className={`size-4 shrink-0 ${on ? "text-main-600" : "text-gray-500"}`} />
                          <span className="truncate">{item.label}</span>
                          <span className="ml-auto max-w-[84px] shrink-0 truncate text-[10px] text-gray-500">
                            {item.group}
                          </span>
                        </button>
                      );
                    })
                  )}
                  <div className="mt-1 border-t border-border px-2.5 py-1.5 text-[10px] text-gray-500">
                    ↑↓ 选择 · Enter 打开 · Esc 关闭
                  </div>
                </div>
              </div>
            ) : (
              <button
                type="button"
                onClick={openSearch}
                aria-label="搜索菜单"
                className={`flex w-full items-center gap-2 rounded-lg border border-border bg-gray-25 text-left text-xs text-gray-500 transition-colors hover:border-gray-300 hover:text-gray-600 ${
                  collapsed ? "mx-auto h-9 w-[38px] justify-center" : "h-[34px] px-[9px]"
                }`}
              >
                <Search strokeWidth={1.7} className="size-3.5" />
                {!collapsed && (
                  <>
                    <span className="flex-1">搜索菜单</span>
                    <kbd className="rounded border border-border bg-card px-1 py-px text-[9.5px] text-gray-500">
                      {IS_MAC ? "⌘K" : "Ctrl K"}
                    </kbd>
                  </>
                )}
              </button>
            )}
          </div>

          {/* ── 主导航 ── */}
          <nav className="eai-thin-scrollbar min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-2.5 pb-2.5" aria-label="主导航">
            {visibleGroups.map((group) => (
              <div key={group.label ?? "root"} className={collapsed ? "py-[3px]" : "pt-0.5"}>
                {group.label === null ? null : collapsed ? (
                  <div className="mx-[15px] my-[9px] h-px bg-gray-200" />
                ) : (
                  <div className="flex items-center gap-1.5 px-2.5 pb-1.5 pt-3">
                    <span className="shrink-0 text-[10px] font-semibold tracking-[0.08em] text-gray-500">
                      {group.label}
                    </span>
                    <span className="h-px flex-1 bg-gray-150" />
                  </div>
                )}
                <div className={collapsed ? "space-y-0" : "space-y-0.5"}>{group.items.map(renderNavItem)}</div>
              </div>
            ))}
            {visibleGroups.length === 0 && (
              <div className="px-3 py-6 text-center text-[11px] text-gray-500">当前账号无菜单权限</div>
            )}
          </nav>

          {/* ── 底部：今日评价状态卡 + 用户区 ── */}
          <div className={`shrink-0 border-t border-border ${collapsed ? "px-0 pb-3 pt-2.5" : "px-3 pb-3 pt-2.5"}`}>
            {!collapsed && (
              <button
                type="button"
                onClick={() => void navigate("/eval/tasks")}
                className="mb-2 w-full rounded-[10px] border border-border bg-gray-25 px-2.5 py-2 text-left transition-colors hover:border-gray-300 hover:bg-gray-50"
              >
                <span className="flex items-center gap-1.5 text-[11px] font-semibold text-gray-1000">
                  <span className="size-1.5 rounded-full bg-success-500 shadow-[0_0_0_3px_rgba(34,197,94,0.15)]" />
                  今日评价
                  <span className="ml-auto text-[10px] font-normal text-gray-600">运行中</span>
                </span>
                <span className="mt-1.5 flex items-baseline justify-between">
                  <b className="text-base font-semibold tabular-nums text-gray-1000">
                    {dashboardQuery.isError || todayCount === undefined ? "—" : fmtNum(todayCount)}
                  </b>
                  <span className="text-[9.5px] text-gray-600">
                    待办 {todoCount} · 成功率{" "}
                    {dash?.metrics?.success_rate !== undefined
                      ? fmtPercent(dash.metrics.success_rate)
                      : "—"}
                  </span>
                </span>
                <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-gray-150">
                  <i
                    className="block h-full rounded-full bg-linear-to-r from-main-500 to-main-400"
                    style={{ width: `${dashboardQuery.isError ? 0 : progressPct}%` }}
                  />
                </span>
              </button>
            )}
            <div className={`flex items-center ${collapsed ? "flex-col justify-center gap-1" : "gap-2 px-0.5"}`}>
              {!collapsed && (
                <>
                  <div className="grid size-[30px] shrink-0 place-items-center rounded-full bg-linear-to-br from-main-500 to-[#8b5cf6] text-[11.5px] font-semibold text-white">
                    {me.avatarChar || "·"}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[11.5px] font-semibold text-gray-1000">
                      {meLoading ? "…" : me.fullName || "未登录"}
                    </div>
                    <div className="truncate text-[9.5px] text-gray-600">{me.deptName || "—"}</div>
                  </div>
                </>
              )}
              <div className={`flex ${collapsed ? "flex-col gap-1" : "gap-0.5"}`}>
                <button
                  type="button"
                  onClick={toggleTheme}
                  title={dark ? "切换亮色模式" : "切换暗色模式"}
                  aria-label={dark ? "切换亮色模式" : "切换暗色模式"}
                  className="grid size-7 place-items-center rounded-md text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-1000"
                >
                  {dark ? <Sun strokeWidth={1.7} className="size-3.5" /> : <Moon strokeWidth={1.7} className="size-3.5" />}
                </button>
                <a
                  href="/"
                  title="返回主系统"
                  aria-label="返回主系统"
                  className="grid size-7 place-items-center rounded-md text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-1000"
                >
                  <ExternalLink strokeWidth={1.7} className="size-3.5" />
                </a>
              </div>
            </div>
          </div>
        </aside>

        {/* ── 主区：44px 顶栏 + 内容 ── */}
        <main className="eai-thin-scrollbar min-w-0 flex-1 overflow-y-auto bg-background">
          <header className="sticky top-0 z-30 flex h-11 shrink-0 items-center gap-2 border-b border-border bg-background/95 px-4 backdrop-blur">
            <nav aria-label="面包屑" className="flex min-w-0 items-center gap-1 overflow-hidden text-[12px]">
              {crumbs.map((label, index) => {
                const last = index === crumbs.length - 1;
                return (
                  <span key={`${index}-${label}`} className="flex min-w-0 items-center gap-1">
                    {index > 0 && <ChevronRight strokeWidth={1.7} className="size-3 shrink-0 text-gray-400" />}
                    {last ? (
                      <span aria-current="page" className="truncate font-medium text-gray-1000">
                        {label}
                      </span>
                    ) : index === 0 ? (
                      <Link to="/" className="shrink-0 text-gray-500 transition-colors hover:text-main-600">
                        {label}
                      </Link>
                    ) : (
                      <span className="shrink-0 text-gray-500">{label}</span>
                    )}
                  </span>
                );
              })}
            </nav>
            <span className="flex-1" />
            <Link
              to="/reviews"
              title={`待办（${todoCount}）`}
              aria-label={`待办，${todoCount} 条`}
              className="icon-btn relative"
            >
              <BellRing />
              {todoCount > 0 && (
                <span className="absolute -right-0.5 -top-0.5 min-w-4 rounded-full bg-main-600 px-1 text-center text-[9px] leading-4 text-white">
                  {todoCount}
                </span>
              )}
            </Link>
          </header>
          <Outlet />
        </main>
      </div>
    </CrumbContext.Provider>
  );
}
