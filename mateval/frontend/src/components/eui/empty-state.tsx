/** 空态：图标 + 标题 + 提示（列表无数据 / 无权限 / 占位页共用）。 */
import type { LucideIcon } from "lucide-react";

export interface EmptyStateProps {
  icon: LucideIcon;
  title: React.ReactNode;
  hint?: React.ReactNode;
  className?: string;
}

export function EmptyState({ icon: Icon, title, hint, className }: EmptyStateProps) {
  return (
    <div className={`flex flex-col items-center justify-center gap-2 px-6 py-12 text-center${className ? ` ${className}` : ""}`}>
      <div className="grid size-10 place-items-center rounded-lg bg-gray-100 text-gray-500">
        <Icon className="size-5" />
      </div>
      <div className="text-[13px] font-medium text-gray-800">{title}</div>
      {hint && <div className="max-w-md text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}
