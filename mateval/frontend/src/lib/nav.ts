/**
 * 导航配置（EAI-CUSTOM）。
 *
 * 结构与条目照原型 assets/shell.js 的 NAV 改写；图标 data-icon 名映射为
 * lucide-react v1 组件（v1 移除了旧别名，如 more-horizontal→Ellipsis）。
 */
import {
  Activity,
  BadgeCheck,
  Blocks,
  BookBookmark,
  CalendarClock,
  ChartColumn,
  ClipboardCheck,
  Database,
  FileText,
  FlaskConical,
  Gauge,
  Gavel,
  GitBranch,
  GitCommitHorizontal,
  LayoutDashboard,
  ListChecks,
  Repeat,
  ScanSearch,
  ScrollText,
  Server,
  ShieldCheck,
  SlidersHorizontal,
  TableProperties,
  Trophy,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export interface NavItem {
  label: string;
  path: string;
  icon: LucideIcon;
  /** 原型交互稿文件名（占位页提示用）；新功能页可省略。 */
  design?: string;
}

export interface NavGroup {
  /** null 表示首组（工作台）不显示分组标题。 */
  label: string | null;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: null,
    items: [{ label: "工作台", path: "/", icon: LayoutDashboard, design: "index.html" }],
  },
  {
    label: "可信度评价",
    items: [
      { label: "数据集", path: "/datasets", icon: Database, design: "datasets.html" },
      { label: "评价任务", path: "/eval/tasks", icon: ListChecks, design: "eval-tasks.html" },
      { label: "评价报告", path: "/eval/reports", icon: FileText, design: "eval-reports.html" },
      { label: "榜单", path: "/leaderboard", icon: Trophy, design: "leaderboard.html" },
    ],
  },
  {
    label: "溯源认证",
    items: [
      { label: "血缘图", path: "/trace/lineage", icon: GitBranch, design: "trace-lineage.html" },
      { label: "血缘事件", path: "/trace/events", icon: GitCommitHorizontal, design: "trace-events.html" },
      { label: "来源凭证", path: "/trace/credentials", icon: BadgeCheck, design: "trace-credentials.html" },
      { label: "存证核验", path: "/trace/proofs", icon: ShieldCheck, design: "trace-proofs.html" },
    ],
  },
  {
    label: "专项评估",
    items: [
      { label: "AI 生成鉴定", path: "/gen/assays", icon: ScanSearch, design: "gen-assays.html" },
      { label: "可靠性校核", path: "/rel/checks", icon: FlaskConical, design: "rel-checks.html" },
      { label: "复现评测", path: "/repro/tasks", icon: Repeat, design: "repro-tasks.html" },
      { label: "价值评估", path: "/value/assessments", icon: Gauge, design: "value-assessments.html" },
    ],
  },
  {
    label: "待办与争议",
    items: [
      { label: "复核任务", path: "/reviews", icon: ClipboardCheck, design: "reviews.html" },
      { label: "申诉仲裁", path: "/disputes", icon: Gavel, design: "disputes.html" },
    ],
  },
  {
    label: "运营",
    items: [
      { label: "节点接入", path: "/ops/nodes", icon: Server, design: "ops-nodes.html" },
      { label: "贡献计量", path: "/ops/contributions", icon: ChartColumn, design: "ops-contributions.html" },
      { label: "复评与排程", path: "/ops/schedules", icon: CalendarClock, design: "ops-schedules.html" },
      { label: "运营看板", path: "/ops/dashboard", icon: Activity, design: "ops-dashboard.html" },
      { label: "审计日志", path: "/ops/audit", icon: ScrollText, design: "ops-audit.html" },
    ],
  },
  {
    label: "规则治理",
    items: [
      { label: "指标卡", path: "/config/indicators", icon: BookBookmark, design: "config-indicators.html" },
      { label: "算子", path: "/config/operators", icon: Blocks, design: "config-operators.html" },
      { label: "配置集", path: "/config/profiles", icon: SlidersHorizontal, design: "config-profiles.html" },
      { label: "数据字典", path: "/config/dict-items", icon: TableProperties },
      { label: "参考值库", path: "/config/reference-values", icon: TableProperties, design: "config-reference-values.html" },
    ],
  },
];

export interface FlatNavItem extends NavItem {
  group: string;
}

export const NAV_FLAT: FlatNavItem[] = NAV_GROUPS.flatMap((group) =>
  group.items.map((item) => ({ ...item, group: group.label || "工作台" })),
);

/** 按当前路径解析菜单项：列表页精确匹配，详情页按前缀回退。 */
export function matchNav(pathname: string): { item: FlatNavItem; group: string } | null {
  const exact = NAV_FLAT.find((item) => item.path === pathname);
  if (exact) return { item: exact, group: exact.group };
  const prefixed = NAV_FLAT.filter((item) => item.path !== "/" && pathname.startsWith(`${item.path}/`)).sort(
    (a, b) => b.path.length - a.path.length,
  )[0];
  if (prefixed) return { item: prefixed, group: prefixed.group };
  return null;
}

/** 详情页归属的父级菜单（面包屑用）。 */
export function parentNav(pathname: string): { item: FlatNavItem; group: string } | null {
  return matchNav(pathname);
}
