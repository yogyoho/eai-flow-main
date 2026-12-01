/**
 * 页头（详情页带返回按钮 / 列表页带动作区）。
 * 标记照原型 datasets.html / eval-report-detail.html 页头区块。
 */
import { ArrowLeft } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";

export interface PageHeaderProps {
  icon: LucideIcon;
  title: ReactNode;
  /** 标题旁的状态胶囊（pill 类已由调用方写好）。 */
  extras?: ReactNode;
  subtitle?: ReactNode;
  /** 返回按钮：传入则渲染于最左。 */
  backTo?: string;
  backLabel?: string;
  actions?: ReactNode;
}

export function PageHeader({ icon: Icon, title, extras, subtitle, backTo, backLabel, actions }: PageHeaderProps) {
  const navigate = useNavigate();
  return (
    <div className="mb-4 flex items-center gap-3">
      {backTo && (
        <button
          type="button"
          className="btn btn-ghost btn-icon-sm"
          aria-label={backLabel ?? "返回"}
          onClick={() => void navigate(backTo)}
        >
          <ArrowLeft />
        </button>
      )}
      <div className={`flex size-9 items-center justify-center rounded-lg bg-main-100 text-main-600${backTo ? " shrink-0" : ""}`}>
        <Icon className="size-5" />
      </div>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h2 className="truncate text-base font-semibold leading-tight">{title}</h2>
          {extras}
        </div>
        {subtitle !== undefined && <div className="truncate text-xs text-muted-foreground">{subtitle}</div>}
      </div>
      {actions && <div className="ml-auto flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}
