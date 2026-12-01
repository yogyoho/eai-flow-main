import {
  Atom,
  BookMarked,
  BookOpen,
  Bot,
  ClipboardCheck,
  ClipboardList,
  Factory,
  FileOutput,
  FileText,
  FolderCheck,
  Gavel,
  Languages,
  LayoutDashboard,
  LibraryBig,
  Map,
  PackageSearch,
  Settings2,
  ShieldCheck,
  Users,
  Workflow,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

/** Maps DB-stored icon_name strings to Lucide React components. */
export const ICON_MAP: Record<string, LucideIcon> = {
  // EAI-CUSTOM (2026-11-14 materials): 材料学计算（app_definitions seed icon="atom"）
  atom: Atom,
  "layout-dashboard": LayoutDashboard,
  map: Map,
  bot: Bot,
  "clipboard-list": ClipboardList,
  // EAI-CUSTOM (2026-09 样例库迁出): 煤矿环评报告样例库（app_definitions seed icon="library-big"）
  "library-big": LibraryBig,
  // EAI-CUSTOM (bug-3109 v4): 投标资料管理（app_definitions seed icon="book-marked"）
  "book-marked": BookMarked,
  // EAI-CUSTOM (2026-10-29 bid-review): 投标方案审查（app_definitions seed icon="clipboard-check"）
  "clipboard-check": ClipboardCheck,
  "folder-check": FolderCheck,
  factory: Factory,
  "book-open": BookOpen,
  "file-output": FileOutput,
  "package-search": PackageSearch,
  "settings-2": Settings2,
  "file-text": FileText,
  // EAI-CUSTOM (2026-11-27 mateval): 数据可信评价（app_definitions seed icon="shield-check"）
  "shield-check": ShieldCheck,
  users: Users,
  workflow: Workflow,
  gavel: Gavel,
  // EAI-CUSTOM (translation 一期): 文档翻译工作台（app_definitions seed icon="languages"）
  languages: Languages,
};

/** Fallback icon when icon_name is unknown. */
export const DEFAULT_ICON = LayoutDashboard;

/** Resolve an icon name to a Lucide component, with fallback. */
export function resolveIcon(iconName: string): LucideIcon {
  return ICON_MAP[iconName] ?? DEFAULT_ICON;
}
