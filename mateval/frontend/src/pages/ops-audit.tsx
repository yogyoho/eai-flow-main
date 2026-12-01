/**
 * 审计日志（照原型 ops-audit.html）。
 *
 * GET  /api/mateval/ops/audit-logs?actor_id&action&target_type&target_id&trace_id&occurred_from&occurred_to
 * GET  /api/mateval/ops/audit-logs/stats
 * GET  /api/mateval/ops/audit-logs/export?format=csv 同筛选，CSV 下载（权限 mateval:audit）
 * POST /api/mateval/ops/audit-logs/verify-chain 重算窗口链式摘要
 */
import { Download, Link2, ScrollText, Search } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { auditActorLabel, fmtDateTime, fmtNum } from "@/lib/format";
import type { AuditLogItem } from "@/queries/ops";
import { useAuditLogs, useAuditStats, useVerifyAuditChain } from "@/queries/ops";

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

const RANGE_OPTIONS = [
  { value: "7", label: "近 7 天" },
  { value: "30", label: "近 30 天" },
  { value: "90", label: "近 90 天" },
  { value: "", label: "全部时间" },
];

/** 相对天数 → ISO 起点；空值表示不过滤。 */
function rangeToIso(days: string): string | undefined {
  if (!days) return undefined;
  const from = new Date();
  from.setDate(from.getDate() - Number(days));
  return from.toISOString();
}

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
  const [traceInput, setTraceInput] = useState("");
  const [actionInput, setActionInput] = useState("");
  const [targetTypeInput, setTargetTypeInput] = useState("");
  const [range, setRange] = useState("7");
  const [verifiedAt, setVerifiedAt] = useState<string | null>(null);
  const [applied, setApplied] = useState<{
    actor: string;
    target: string;
    trace: string;
    action: string;
    targetType: string;
    range: string;
  }>({ actor: "", target: "", trace: "", action: "", targetType: "", range: "7" });

  const query = useAuditLogs({
    page,
    pageSize: PAGE_SIZE,
    actorId: applied.actor || undefined,
    targetId: applied.target || undefined,
    traceId: applied.trace || undefined,
    action: applied.action || undefined,
    targetType: applied.targetType || undefined,
    occurredFrom: rangeToIso(applied.range),
  });
  const stats = useAuditStats();
  const verifyChain = useVerifyAuditChain();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const runVerify = () => {
    verifyChain.mutate(
      { occurred_from: rangeToIso(applied.range) ?? undefined },
      {
        onSuccess: (data) => {
          setVerifiedAt(new Date().toISOString());
          toast.success(`已重算 ${fmtNum(data.checked)} 条记录的链式摘要 ${data.tip_hash.slice(0, 12)}…`);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "校验失败"),
      },
    );
  };

  const exportCsv = () => {
    const params = new URLSearchParams({ format: "csv" });
    if (applied.actor) params.set("actor_id", applied.actor);
    if (applied.target) params.set("target_id", applied.target);
    if (applied.trace) params.set("trace_id", applied.trace);
    if (applied.action) params.set("action", applied.action);
    if (applied.targetType) params.set("target_type", applied.targetType);
    const from = rangeToIso(applied.range);
    if (from) params.set("occurred_from", from);
    void apiDownload(`${API_BASE}/ops/audit-logs/export?${params.toString()}`, "mateval-audit-logs.csv")
      .then(() => toast.success("审计日志已开始下载（本次导出已记入审计）"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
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

  const activeRangeLabel = RANGE_OPTIONS.find((item) => item.value === applied.range)?.label ?? "全部时间";

  return (
    <div className="p-5">
      <PageHeader
        icon={ScrollText}
        title="审计日志"
        subtitle="运营 / 关键操作留痕、追踪号检索与导出"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" disabled={verifyChain.isPending} onClick={runVerify}>
              <Link2 />
              {verifyChain.isPending ? "校验中…" : "校验哈希链"}
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={exportCsv}>
              <Download />
              导出
            </button>
          </>
        }
      />

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="grid grid-cols-2 divide-x divide-border lg:grid-cols-4">
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtNum(stats.data?.today ?? 0)}</div>
            <div className="text-[11px] text-muted-foreground">今日操作</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtNum(stats.data?.last_7d ?? 0)}</div>
            <div className="text-[11px] text-muted-foreground">近 7 天关键操作</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums text-warn-700">
              {fmtNum(stats.data?.last_7d_high_risk ?? 0)}
            </div>
            <div className="text-[11px] text-muted-foreground">近 7 天高危操作</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight">
              {verifiedAt ? "已重算" : "未校验"}
            </div>
            <div className="whitespace-nowrap text-[11px] text-muted-foreground">
              链式摘要 · {fmtDateTime(verifiedAt ?? stats.data?.latest_at)}
            </div>
          </div>
        </div>
      </div>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">操作者：</span>
          <input
            className="input w-[150px]"
            placeholder="用户 ID / 名称"
            value={actorInput}
            onChange={(e) => setActorInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setApplied((prev) => ({ ...prev, actor: actorInput.trim() }));
                setPage(1);
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">目标标识：</span>
          <input
            className="input w-[200px]"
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
          <span className="text-[13px] text-muted-foreground">时间范围：</span>
          <Select ariaLabel="时间范围" value={range} onChange={setRange} options={RANGE_OPTIONS} width="w-[120px]" />
          <input
            className="input mono w-[210px]"
            placeholder="追踪号 tr-…"
            value={traceInput}
            onChange={(e) => setTraceInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setApplied((prev) => ({ ...prev, trace: traceInput.trim() }));
                setPage(1);
              }
            }}
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({
                actor: actorInput.trim(),
                target: targetInput.trim(),
                trace: traceInput.trim(),
                action: actionInput,
                targetType: targetTypeInput,
                range,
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
              setTraceInput("");
              setActionInput("");
              setTargetTypeInput("");
              setRange("7");
              setPage(1);
              setApplied({ actor: "", target: "", trace: "", action: "", targetType: "", range: "7" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          审计日志只追加、不修改；CSV 每行带记录摘要，按 log_id 串成窗口链式摘要，可与上次校验的摘要比对。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">审计流水</div>
          <span className="text-[12px] text-muted-foreground">
            {activeRangeLabel} · 共 {fmtNum(total)} 条
          </span>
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
