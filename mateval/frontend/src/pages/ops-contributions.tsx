/**
 * 贡献计量（照原型 ops-contributions.html）。
 *
 * GET  /api/mateval/ops/contributions?node_id&period&page&page_size
 * POST /api/mateval/ops/contributions/recompute  {period: YYYY-MM}
 *
 * 贡献分按自然月结算；门控命中的生效报告 q=0，贡献分记 0 且不计入结算。
 */
import { Calculator, Download, HandCoins, RefreshCw, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtNum, fmtScore, gradeTone } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDatasets } from "@/queries/datasets";
import { useContributions, useContributionsSummary, useNodes, useRecomputeContributions } from "@/queries/ops";
import type { ContributionItem } from "@/queries/ops";

const PAGE_SIZE = 20;

function periodLabel(period: string | undefined): string {
  if (!period) return "—";
  return period.slice(0, 7);
}

function currentPeriod(): string {
  const now = new Date();
  const prev = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  return `${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, "0")}`;
}

export function OpsContributions() {
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [nodeId, setNodeId] = useState("");
  const [period, setPeriod] = useState("");
  const [appliedPeriod, setAppliedPeriod] = useState("");
  const [recomputeOpen, setRecomputeOpen] = useState(false);
  const [recomputePeriod, setRecomputePeriod] = useState(currentPeriod());

  const nodes = useNodes({ page: 1, pageSize: 100 });
  const query = useContributions({
    page,
    pageSize: PAGE_SIZE,
    nodeId: nodeId || undefined,
    period: appliedPeriod || undefined,
  });
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const summary = useContributionsSummary({ nodeId: nodeId || undefined, period: appliedPeriod || undefined });
  const recompute = useRecomputeContributions();

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const datasetTitles = new Map((datasets.data?.items ?? []).map((d) => [d.dataset_id, d.title]));
  const nodeNames = new Map((nodes.data?.items ?? []).map((n) => [n.node_id, n.name ?? n.node_id]));
  const topNodeName = summary.data?.top_node ? (nodeNames.get(summary.data.top_node.node_id) ?? summary.data.top_node.node_id) : null;

  const exportRows = () => {
    const params = new URLSearchParams();
    if (nodeId) params.set("node_id", nodeId);
    if (appliedPeriod) params.set("period", appliedPeriod);
    const queryString = params.toString();
    void apiDownload(
      `${API_BASE}/ops/contributions/export${queryString ? `?${queryString}` : ""}`,
      "mateval-contributions.csv",
    )
      .then(() => toast.success("贡献明细已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const columns: DataColumn<ContributionItem>[] = [
    {
      key: "node",
      header: "节点",
      render: (row) => (
        <div>
          <div className="text-[12px] font-medium">{nodeNames.get(row.node_id) ?? row.node_id}</div>
          <div className="mono text-[11px] text-muted-foreground">{row.node_id}</div>
        </div>
      ),
    },
    {
      key: "dataset",
      header: "数据集",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[220px] max-w-[340px]">
          <div className="truncate font-medium">{datasetTitles.get(row.dataset_id) ?? row.dataset_id}</div>
          <div className="mono truncate text-[11px] text-gray-500">{row.dataset_id}</div>
        </div>
      ),
    },
    { key: "period", header: "周期", render: (row) => <span className="tabular-nums">{periodLabel(row.period)}</span> },
    { key: "reuse", header: "复用", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.reuse_cnt) },
    { key: "cite", header: "引用", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.cite_cnt) },
    { key: "download", header: "下载", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.download_cnt) },
    {
      key: "gain",
      header: "模型增益",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) =>
        row.model_gain === null || row.model_gain === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          `${(Number(row.model_gain) * 100).toFixed(1)}%`
        ),
    },
    {
      key: "grade",
      header: "质量等级",
      render: (row) =>
        row.quality_grade ? (
          <span className="inline-flex items-center gap-1.5">
            <Pill tone={gradeTone(row.quality_grade)}>{row.quality_grade}</Pill>
            <span className="text-[11px] text-muted-foreground">×{fmtNum(row.quality_factor)}</span>
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "score",
      header: "贡献分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums font-semibold",
      render: (row) => (Number(row.score ?? 0) === 0 ? <Pill tone="gray">0.0</Pill> : fmtScore(row.score)),
    },
    {
      key: "computed",
      header: "计算时间",
      className: "px-3 py-2 tabular-nums text-[11px]",
      render: (row) => fmtDateTime(row.computed_at),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={HandCoins}
        title="贡献计量"
        subtitle="运营 / 各节点数据集的复用、引用、下载与模型增益贡献计量"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportRows}>
              <Download />
              导出本期
            </button>
            {can("mateval:ops") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setRecomputeOpen(true)}>
                <RefreshCw />
                重算本期贡献
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="grid grid-cols-2 divide-x divide-border lg:grid-cols-4">
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtScore(summary.data?.total_score ?? 0)}</div>
            <div className="text-[11px] text-muted-foreground">本期总贡献分</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtNum(summary.data?.nodes ?? 0)}</div>
            <div className="text-[11px] text-muted-foreground">参与节点 · {fmtNum(summary.data?.datasets ?? 0)} 个数据集</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="truncate text-lg font-bold leading-tight">{topNodeName ?? "—"}</div>
            <div className="truncate text-[11px] text-muted-foreground">
              Top 节点{summary.data?.top_node ? ` · ${summary.data.top_node.node_id}` : ""}
            </div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">
              {summary.data?.change_pct === null || summary.data?.change_pct === undefined
                ? "—"
                : `${summary.data.change_pct > 0 ? "+" : ""}${summary.data.change_pct}%`}
            </div>
            <div className="truncate text-[11px] text-muted-foreground">
              {summary.data?.previous
                ? `较上期 ${summary.data.previous.period}（${fmtScore(summary.data.previous.total_score)}）`
                : "较上期 · 无上期数据"}
            </div>
          </div>
        </div>
      </div>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">周期：</span>
          <input
            className="input w-[110px] tabular-nums"
            placeholder="YYYY-MM"
            value={period}
            onChange={(e) => setPeriod(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setAppliedPeriod(period.trim());
                setPage(1);
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">节点：</span>
          <Select
            ariaLabel="节点"
            value={nodeId}
            onChange={(v) => {
              setNodeId(v);
              setPage(1);
            }}
            options={[
              { value: "", label: "全部节点" },
              ...(nodes.data?.items ?? []).map((n) => ({ value: n.node_id, label: n.name ?? n.node_id })),
            ]}
            width="w-[180px]"
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setAppliedPeriod(period.trim());
              setPage(1);
            }}
          >
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setNodeId("");
              setPeriod("");
              setAppliedPeriod("");
              setPage(1);
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          贡献分按自然月结算；门控命中的生效报告贡献分 q=0，仅展示不计入结算。汇总卡按当前页数据统计。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">贡献明细</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条 · 按贡献分降序</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => `${row.node_id}:${row.dataset_id}:${row.period ?? ""}`}
          empty={
            query.isError ? (
              <EmptyState icon={HandCoins} title="贡献明细加载失败" hint={query.error instanceof Error ? query.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={HandCoins} title="暂无贡献记录" hint="选择已结算周期，或执行重算后查看" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {recomputeOpen && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setRecomputeOpen(false)} />
          <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-contrib-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-contrib-title">
                重算贡献
              </div>
              <div className="dialog-description">按 §7.8 公式重算并覆盖本期贡献；门控命中的生效报告 q=0。</div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <label className="block space-y-1.5">
                <span className="label text-[13px]">结算周期（YYYY-MM）*</span>
                <input className="input w-full tabular-nums" value={recomputePeriod} onChange={(e) => setRecomputePeriod(e.target.value)} />
              </label>
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setRecomputeOpen(false)}>
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={recompute.isPending}
                onClick={() => {
                  if (!/^\d{4}-\d{2}$/.test(recomputePeriod.trim())) {
                    toast.error("周期格式应为 YYYY-MM");
                    return;
                  }
                  recompute.mutate(recomputePeriod.trim(), {
                    onSuccess: () => {
                      toast.success("贡献重算完成");
                      setRecomputeOpen(false);
                    },
                    onError: (error) => toast.error(error instanceof Error ? error.message : "重算失败"),
                  });
                }}
              >
                <Calculator className="size-3.5" />
                {recompute.isPending ? "重算中…" : "开始重算"}
              </button>
            </div>
            <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={() => setRecomputeOpen(false)} aria-label="关闭">
              <X />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
