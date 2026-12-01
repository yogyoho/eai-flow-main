/**
 * 关键指标条：StatRow（外壳 + 横向网格）+ StatCard（单格）。
 * 标记照原型 index.html / eval-report-detail.html 统计条区块。
 */
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";

/** 统计条外壳：`mb-4 overflow-hidden rounded-lg border …`；子元素自动分格。 */
export function StatRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={className ?? "mb-4 overflow-hidden rounded-lg border border-border bg-card"}>
      <div className="grid auto-cols-fr grid-flow-col border-border [&:not(:first-child)]:border-t">{children}</div>
    </div>
  );
}

/** 图标徽章配色（完整类串照原型写死，避免动态拼接被 Tailwind 扫描漏掉）。 */
export type StatTone = "main" | "info" | "warn" | "err" | "ok" | "gray";

const TONE_CLASS: Record<StatTone, string> = {
  main: "bg-main-50 text-main-600",
  info: "bg-info-50 text-info-700",
  warn: "bg-warn-50 text-warn-700",
  err: "bg-error-50 text-error-700",
  ok: "bg-success-50 text-success-700",
  gray: "bg-gray-100 text-gray-500",
};

export interface StatCardProps {
  icon: LucideIcon;
  tone: StatTone;
  label: ReactNode;
  value: ReactNode;
  /** 传入则整格可点击跳转（照原型 data-go 行为）。 */
  to?: string;
  /** 值是否为纯文本（A 级徽标等，不强制 tabular-nums 时也兼容）。 */
  className?: string;
}

export function StatCard({ icon: Icon, tone, label, value, to, className }: StatCardProps) {
  const navigate = useNavigate();
  const inner = (
    <>
      <span className={`flex size-[26px] shrink-0 items-center justify-center rounded-[7px] ${TONE_CLASS[tone]}`}>
        <Icon className="size-3.5" />
      </span>
      <div className="min-w-0">
        <div className="text-lg font-bold leading-[1.15] tabular-nums text-gray-800">{value}</div>
        <div className="whitespace-nowrap text-[11px] leading-tight text-muted-foreground">{label}</div>
      </div>
    </>
  );
  const bodyClass = `flex items-center gap-2.5 border-l border-border px-3.5 py-2.5 first:border-l-0${className ? ` ${className}` : ""}`;
  if (to) {
    return (
      <button
        type="button"
        onClick={() => void navigate(to)}
        className={`${bodyClass} cursor-pointer text-left transition-colors hover:bg-gray-25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-main-500`}
      >
        {inner}
      </button>
    );
  }
  return <div className={bodyClass}>{inner}</div>;
}
