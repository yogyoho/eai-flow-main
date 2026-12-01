/**
 * 审计日志（照原型 ops-audit.html）。
 *
 * GET /api/mateval/ops/audit-logs?actor_id&action&target_type&target_id&page&page_size
 * GET /api/mateval/ops/audit-logs/export 同筛选，JSON 下载（权限 mateval:audit）
 */
import { Download, ScrollText, Search } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE } from "@/lib/api";
import { auditActorLabel, fmtDateTime } from "@/lib/format";
import type { AuditLogItem } from "@/queries/ops";
import { useAuditLogs } from "@/queries/ops";

const PAGE_SIZE = 20;

const ACTION_OPTIONS = [
  { value: "", label: "全部动作" },
  { value: "eval.task.create", label: "发起评价" },
  { value: "eval.task.cancel", label: "取消任务" },
  { value: "eval.report.publish", label: "发布报告" },
  { value: "eval.report.recompute", label: "报告复算" },
  { value: "review.decision", label: "复核结论" },
  { value: "credential.create", label: "登记凭证" },
  { value: "credential.revoke", label: "吊销凭证" },
  { value: "node.register", label: "注册节点" },
  { value: "node.token.rotate", label: "重签令牌" },
  { value: "dataset.register", label: "登记数据集" },
  { value: "audit.export", label: "导出审计" },
];

const TARGET_OPTIONS = [
  { value: "", label: "全部目标" },
  { value: "eval_task", label: "评价任务" },
  { value: "eval_report", label: "评价报告" },
  { value: "review_task", label: "复核任务" },
  { value: "dataset", label: "数据集" },
  { value: "credential", label: "凭证" },
  { value: "node", label: "节点" },
  { value: "dispute", label: "申诉" },
];

function detailText(detail: unknown): string {
  if (detail === null || detail === undefined) return "—";
  if (typeof detail === "string") return detail;
  try {
    return JSON.stringify(detail);
  } catch {
    return String(detail);
  }
}

export function OpsAudit() {
  const [page, setPage] = useState(1);
  const [actorInput, setActorInput] = useState("");
  const [targetInput, setTargetInput] = useState("");
  const [actionInput, setActionInput] = useState("");
  const [targetTypeInput, setTargetTypeInput] = useState("");
  const [applied, setApplied] = useState<{
    actor: string;
    target: string;
    action: string;
    targetType: string;
  }>({ actor: "", target: "", action: "", targetType: "" });

  const query = useAuditLogs({
    page,
    pageSize: PAGE_SIZE,
    actorId: applied.actor || undefined,
    targetId: applied.target || undefined,
    action: applied.action || undefined,
    targetType: applied.targetType || undefined,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const exportJson = async () => {
    const params = new URLSearchParams();
    if (applied.actor) params.set("actor_id", applied.actor);
    if (applied.target) params.set("target_id", applied.target);
    if (applied.action) params.set("action", applied.action);
    if (applied.targetType) params.set("target_type", applied.targetType);
    try {
      const response = await fetch(`${API_BASE}/ops/audit-logs/export?${params.toString()}`, { credentials: "include" });
      if (!response.ok) throw new Error(`导出失败（HTTP ${response.status}）`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "mateval-audit-logs.json";
      anchor.click();
      URL.revokeObjectURL(url);
      toast.success("审计日志已导出");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "导出失败");
    }
  };

  const columns: DataColumn<AuditLogItem>[] = [
    {
      key: "time",
      header: "时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.occurred_at),
    },
    {
      key: "actor",
      header: "操作人",
      render: (row) => (
        <div>
          <div>{row.actor_name ?? row.actor_id ?? "—"}</div>
          <div className="text-[11px] text-muted-foreground">{auditActorLabel(row.actor_type)}</div>
        </div>
      ),
    },
    {
      key: "action",
      header: "动作",
      render: (row) => <Pill tone="main">{row.action ?? "—"}</Pill>,
    },
    {
      key: "target",
      header: "目标",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[180px] max-w-[280px]">
          <div className="text-[12px] text-muted-foreground">{row.target_type ?? "—"}</div>
          <div className="mono break-all text-[12px]">{row.target_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "detail",
      header: "详情",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <span className="mono block max-w-[360px] truncate text-[11.5px] text-gray-600" title={detailText(row.detail)}>
          {detailText(row.detail)}
        </span>
      ),
    },
    {
      key: "node",
      header: "节点",
      render: (row) => <span className="mono text-[12px]">{row.node_id ?? "—"}</span>,
    },
    {
      key: "ip",
      header: "来源 IP",
      render: (row) => <span className="mono text-[12px]">{row.ip ?? "—"}</span>,
    },
    {
      key: "trace",
      header: "Trace",
      render: (row) => <span className="mono text-[11px] text-muted-foreground">{row.trace_id ?? "—"}</span>,
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ScrollText}
        title="审计日志"
        subtitle="运营管理 / 评价、复核、发布、凭证与节点操作的全量留痕"
        actions={
          <button type="button" className="btn btn-outline btn-sm" onClick={() => void exportJson()}>
            <Download />
            导出 JSON
          </button>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">操作人：</span>
          <input
            className="input w-[180px]"
            placeholder="用户 ID / 名称"
            value={actorInput}
            onChange={(e) => setActorInput(e.target.value)}
          />
          <span className="text-[13px] text-muted-foreground">目标标识：</span>
          <input
            className="input w-[220px]"
            placeholder="任务 / 报告 / 数据集标识"
            value={targetInput}
            onChange={(e) => setTargetInput(e.target.value)}
          />
          <span className="text-[13px] text-muted-foreground">动作：</span>
          <Select ariaLabel="审计动作" value={actionInput} onChange={setActionInput} options={ACTION_OPTIONS} width="w-[140px]" />
          <span className="text-[13px] text-muted-foreground">目标类型：</span>
          <Select
            ariaLabel="目标类型"
            value={targetTypeInput}
            onChange={setTargetTypeInput}
            options={TARGET_OPTIONS}
            width="w-[120px]"
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({
                actor: actorInput.trim(),
                target: targetInput.trim(),
                action: actionInput,
                targetType: targetTypeInput,
              });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setActorInput("");
              setTargetInput("");
              setActionInput("");
              setTargetTypeInput("");
              setPage(1);
              setApplied({ actor: "", target: "", action: "", targetType: "" });
            }}
          >
            重置
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">审计流水</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.log_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={ScrollText}
                title="审计日志加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={ScrollText} title="暂无审计记录" hint="系统操作会自动留痕，可调整筛选条件" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}
