/**
 * 占位页：核心 8 页之外的路由统一渲染。
 * 提示交互稿位置（docs/designs/mateval-hifi/<design>），视觉照平台空态。
 */
import { Construction } from "lucide-react";

import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";

export function PlaceholderPage({ title, design }: { title: string; design?: string }) {
  return (
    <div className="p-5">
      <PageHeader icon={Construction} title={title} subtitle="MatEval 可信评价 / 该页面待实现" />
      <div className="rounded-lg border border-border bg-card">
        <EmptyState
          icon={Construction}
          title={`${title} · 待实现`}
          hint={
            design
              ? `该页面待实现，交互稿见 docs/designs/mateval-hifi/${design}`
              : "该页面待实现，交互稿见 docs/designs/mateval-hifi/"
          }
        />
      </div>
    </div>
  );
}
