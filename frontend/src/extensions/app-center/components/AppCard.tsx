"use client";

import { Star } from "lucide-react";
import Link from "next/link";
import { memo, useMemo } from "react";

import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import {
  ACCENT_STYLES,
  getDomainAccent,
  getDomainLabel,
  STAGE_LABELS,
} from "../config/categories";
import { resolveIcon } from "../config/icons";
import type { AppDefinition } from "../types";

interface AppCardProps {
  app: AppDefinition;
  isFavorite: boolean;
  onToggleFavorite: (appId: string) => void;
  /** 业务域首次出现顺序（用于 accent 确定性分配） */
  domainOrder: string[];
  /** 领域列表（来自 API，用于标签查找） */
  domains?: Array<{ key: string; label: string; accentColor: string }>;
}

function AppCardImpl({
  app,
  isFavorite,
  onToggleFavorite,
  domainOrder,
  domains,
}: AppCardProps) {
  const Icon = resolveIcon(app.iconName);
  const accentColor = useMemo(
    () => getDomainAccent(app.businessDomain, domainOrder, domains),
    [app.businessDomain, domainOrder, domains],
  );
  const accent = ACCENT_STYLES[accentColor];
  const domainLabel =
    app.domainLabel ?? getDomainLabel(app.businessDomain, domains);
  const stageLabel = app.stageTag ? STAGE_LABELS[app.stageTag] : null;

  const handleFavoriteClick = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    onToggleFavorite(app.id);
  };

  // EAI-CUSTOM (2026-10-30): 投标方案审查与材料学计算均为独立子系统(无 EAI
  // 壳/左侧导航),应用中心卡片新 tab 打开,不做站内软导航(用户指定)。
  const openInNewTab =
    app.path === "/bid-review" ||
    app.path === "/materials" ||
    app.path === "/mateval";

  return (
    <Link
      href={app.path}
      role="link"
      aria-label={`${app.name} — ${app.description}`}
      target={openInNewTab ? "_blank" : undefined}
      rel={openInNewTab ? "noopener" : undefined}
      className={cn(
        "group border-border bg-card relative flex flex-col gap-3 rounded-2xl border p-5 shadow-sm transition-all",
        "hover:border-primary/30 hover:bg-accent/40 hover:shadow-primary/5 hover:-translate-y-1 hover:shadow-lg",
        "focus-visible:ring-ring focus-visible:ring-offset-background focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none",
        isFavorite && "border-primary/40 ring-primary/10 ring-1",
      )}
    >
      {/* 收藏按钮 */}
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={handleFavoriteClick}
            aria-label={
              isFavorite ? `取消收藏 ${app.name}` : `收藏 ${app.name}`
            }
            aria-pressed={isFavorite}
            className={cn(
              "absolute top-3 right-3 z-10 flex size-7 items-center justify-center rounded-full transition-all",
              "opacity-0 group-hover:opacity-100 focus-visible:opacity-100",
              isFavorite && "opacity-100",
              "hover:scale-110 active:scale-95",
              isFavorite
                ? "text-amber-500 hover:bg-amber-500/10 dark:text-amber-400"
                : "text-muted-foreground hover:bg-accent hover:text-foreground",
            )}
          >
            <Star
              className="size-4 transition-all"
              fill={isFavorite ? "currentColor" : "none"}
              strokeWidth={isFavorite ? 0 : 2}
            />
          </button>
        </TooltipTrigger>
        <TooltipContent side="top">
          {isFavorite ? "取消收藏" : "添加到收藏"}
        </TooltipContent>
      </Tooltip>

      {/* 图标容器 */}
      <div
        className={cn(
          "flex size-11 shrink-0 items-center justify-center rounded-xl ring-1 transition-transform group-hover:scale-105",
          accent.container,
        )}
      >
        <Icon className={cn("size-5", accent.icon)} />
      </div>

      {/* 文本区 */}
      <div className="flex min-w-0 flex-col gap-1">
        <h3 className="text-foreground truncate text-sm font-semibold">
          {app.name}
        </h3>
        <p className="text-muted-foreground line-clamp-2 text-xs leading-relaxed">
          {app.description}
        </p>
      </div>

      {/* 标签行：业务域角标 + 功能阶段徽章 */}
      <div className="mt-auto flex items-center gap-1.5 pt-1">
        <span
          className={cn(
            "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
            accent.tag,
          )}
        >
          {domainLabel}
        </span>
        {stageLabel && (
          <span className="border-border bg-muted/50 text-muted-foreground inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10px]">
            {stageLabel}
          </span>
        )}
      </div>
    </Link>
  );
}

export const AppCard = memo(AppCardImpl);
