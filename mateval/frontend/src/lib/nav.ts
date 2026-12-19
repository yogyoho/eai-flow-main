/**
 * 导航配置（EAI-CUSTOM）。
 *
 * 结构与条目照原型 assets/shell.js 的 NAV 改写；图标 data-icon 名映射为
 * lucide-react v1 组件（v1 移除了旧别名，如 more-horizontal→Ellipsis）。
 */
import {
  Activity,
  AlertTriangle,
  BadgeCheck,
  Blocks,
  BookBookmark,
  BookOpen,
  Box,
  ChartColumn,
  ClipboardCheck,
  Cpu,
  Database,
  FileSearch,
  FileText,
  FlaskConical,
  Gauge,
  Gavel,
  GitBranch,
  GitCommitHorizontal,
  GitCompare,
  LayoutDashboard,
  LayoutGrid,
  Layers,
  Library,
  Link2,
  ListChecks,
  Play,
  Repeat,
  ScanLine,
  ScanSearch,
  Scale,
  ScrollText,
  Server,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TableProperties,
  Target,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export interface NavItem {
  label: string;
  path: string;
  icon: LucideIcon;
  /** 原型交互稿文件名（占位页提示用）；新功能页可省略。 */
  design?: string;
  /** 进入页面所需权限点（详细设计 §11.6/§11.8）；详情页按父级菜单继承。 */
  permission: string;
}

/** 默认读权限：未单独声明权限的页面按 mateval:read 处理。 */
export const DEFAULT_PERMISSION = "mateval:read";

export interface NavGroup {
  /** null 表示首组（工作台）不显示分组标题。 */
  label: string | null;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: null,
    items: [
      { label: "工作台首页", path: "/", icon: LayoutDashboard, design: "index.html", permission: "mateval:read" },
    ],
  },
  {
    label: "溯源认证",
    items: [
      { label: "数据集注册", path: "/datasets", icon: Database, design: "p-01-dataset-register.html", permission: "mateval:read" },
      { label: "血缘图谱", path: "/trace/lineage", icon: GitBranch, design: "trace-lineage.html", permission: "mateval:read" },
      { label: "血缘事件", path: "/trace/events", icon: GitCommitHorizontal, design: "", permission: "mateval:read" },
      { label: "版本谱系", path: "/trace/versions", icon: Layers, design: "p-04-version-lineage.html", permission: "mateval:read" },
      { label: "凭证管理", path: "/trace/credentials", icon: BadgeCheck, design: "", permission: "mateval:read" },
      { label: "证据链", path: "/trace/proofs", icon: ShieldCheck, design: "p-02-proof-chain.html", permission: "mateval:read" },
      { label: "自助验签", path: "/trace/self-verify", icon: FileSearch, design: "p-02b-self-verify.html", permission: "mateval:read" },
      { label: "交叉核验", path: "/trace/cross-checks", icon: GitCompare, design: "p-06-cross-check.html", permission: "mateval:read" },
    ],
  },
  {
    label: "可信度评价",
    items: [
      { label: "任务发起", path: "/eval/launch", icon: Play, design: "datasets.html", permission: "mateval:read" },
      { label: "任务列表", path: "/eval/tasks", icon: ListChecks, design: "eval-tasks.html", permission: "mateval:read" },
      { label: "记录级明细", path: "/eval/records", icon: TableProperties, design: "p-17-record-results.html", permission: "mateval:read" },
      { label: "报告详情", path: "/eval/reports", icon: FileText, design: "p-05-report-detail.html", permission: "mateval:read" },
      { label: "争议仲裁", path: "/disputes", icon: Gavel, design: "disputes.html", permission: "mateval:read" },
    ],
  },
  {
    label: "AI 合成鉴定",
    items: [
      { label: "样本库", path: "/gen/corpus", icon: Library, design: "p-07-sample-corpus.html", permission: "mateval:read" },
      { label: "划分配置", path: "/gen/splits", icon: LayoutGrid, design: "p-08-split-config.html", permission: "mateval:read" },
      { label: "鉴定结果", path: "/gen/assays", icon: ScanSearch, design: "gen-assay-detail.html", permission: "mateval:read" },
      { label: "异常区域", path: "/gen/anomalies", icon: ScanLine, design: "p-10-anomaly-heatmap.html", permission: "mateval:read" },
      { label: "规则集", path: "/rel/checks", icon: FlaskConical, design: "rel-checks.html", permission: "mateval:read" },
      { label: "一致性核验", path: "/gen/consistency", icon: Link2, design: "p-12-consistency-check.html", permission: "mateval:read" },
      { label: "鲁棒性报告", path: "/gen/robustness", icon: Activity, design: "p-14-robustness.html", permission: "mateval:read" },
    ],
  },
  {
    label: "可靠性复现",
    items: [
      { label: "复现要素", path: "/repro/elements", icon: Repeat, design: "p-16-repro-elements.html", permission: "mateval:read" },
      { label: "复现任务", path: "/repro/tasks", icon: ListChecks, design: "repro-tasks.html", permission: "mateval:read" },
      { label: "失败归因", path: "/repro/failures", icon: AlertTriangle, design: "repro-task-detail.html", permission: "mateval:read" },
    ],
  },
  {
    label: "价值评估",
    items: [
      { label: "价值画像", path: "/value/assessments", icon: Gauge, design: "p-22-value-profile.html", permission: "mateval:read" },
      { label: "对照实验", path: "/value/benchmarks", icon: FlaskConical, design: "p-24-benchmark-config.html", permission: "mateval:read" },
      { label: "前后对比", path: "/value/comparisons", icon: ChartColumn, design: "p-25-before-after.html", permission: "mateval:read" },
      { label: "稳定性分析", path: "/value/stability", icon: Activity, design: "p-26-stability.html", permission: "mateval:read" },
      { label: "权重配置", path: "/value/weights", icon: SlidersHorizontal, design: "p-23-value-weights.html", permission: "mateval:read" },
    ],
  },
  {
    label: "标准与配置",
    items: [
      { label: "指标卡", path: "/config/indicators", icon: BookBookmark, design: "p-18-indicator-cards.html", permission: "mateval:read" },
      { label: "条款映射", path: "/config/clauses", icon: Scale, design: "p-19-clause-registry.html", permission: "mateval:read" },
      { label: "参考值库", path: "/config/reference-values", icon: FlaskConical, design: "", permission: "mateval:read" },
      { label: "配置集(规则包/权重)", path: "/config/profiles", icon: Settings, design: "", permission: "mateval:read" },
      { label: "抽样方案", path: "/config/sampling-plans", icon: Target, design: "p-20-sampling-plan.html", permission: "mateval:read" },
      { label: "插件管理", path: "/config/plugins", icon: Blocks, design: "p-21-plugin-management.html", permission: "mateval:read" },
      { label: "数据字典", path: "/config/dict-items", icon: BookOpen, design: "", permission: "mateval:read" },
    ],
  },
  {
    label: "模型服务",
    items: [
      { label: "训练任务", path: "/models/training", icon: Cpu, design: "p-13-training-board.html", permission: "mateval:read" },
      { label: "模型注册", path: "/models", icon: Box, design: "p-27-model-registry.html", permission: "mateval:read" },
      { label: "报告留痕", path: "/eval/provenance", icon: Sparkles, design: "p-28-report-provenance.html", permission: "mateval:read" },
      { label: "低置信复核", path: "/reviews", icon: ClipboardCheck, design: "reviews.html", permission: "mateval:review" },
    ],
  },
  {
    label: "运营与审计",
    items: [
      { label: "考核指标", path: "/ops/acceptance", icon: Target, design: "p-29-acceptance-dashboard.html", permission: "mateval:read" },
      { label: "节点接入", path: "/ops/nodes", icon: Server, design: "p-30-ops-nodes.html", permission: "mateval:ops" },
      { label: "审计日志", path: "/ops/audit", icon: ScrollText, design: "ops-audit.html", permission: "mateval:audit" },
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

/** 页面所需权限点：列表页取菜单声明，详情页继承父级；未知路径按默认读权限处理。 */
export function requiredPermission(pathname: string): string {
  return matchNav(pathname)?.item.permission ?? DEFAULT_PERMISSION;
}
