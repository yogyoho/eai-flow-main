/** 列表卡工具条：标题 + 计数 + 右侧动作（照原型列表卡首行）。 */
import type { ReactNode } from "react";

export function Toolbar({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={`flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5${className ? ` ${className}` : ""}`}>{children}</div>;
}

/** 工具条右侧弹性占位。 */
export function ToolbarSpacer() {
  return <span className="flex-1" />;
}
