/**
 * 血缘事件（照原型 trace-events.html）。
 *
 * GET  /api/mateval/trace/lineage/events?dataset_id&event_type&source&page&page_size
 * POST /api/mateval/trace/lineage/edges/{edge_id}/void  补偿作废（只打标不删除）
 */
import { GitCommitHorizontal, Search, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtDateTime } from "@/lib/format";
import { useDatasets } from "@/queries/datasets";
import { useLineageEvents, useVoidLineageEdge } from "@/queries/trace";
import type { LineageEventItem } from "@/queries/trace";

const PAGE_SIZE = 20;

const EVENT_LABELS: Record<string, string> = {
  collect: "采集",
  parse: "解析",
  transform: "转换",
  annotate: "标注",
  evaluate: "评价",
  authorize: "授权",
  publish: "发布",
};

const EVENT_OPTIONS = [
  { value: "", label: "全部类型" },
  ...Object.entries(EVENT_LABELS).map(([value, label]) => ({ value, label })),
];

const SOURCE_OPTIONS = [
  { value: "", label: "全部来源" },
  { value: "pipeline", label: "流水线" },
  { value: "agent", label: "节点代理" },
  { value: "manual", label: "人工补录" },
];

function eventLabel(v: string | undefined): string {
  if (!v) return "—";
  return EVENT_LABELS[v.toLowerCase()] ?? v;
}

function sourceInfo(v: string | undefined): { label: string; tone: "ok" | "info" | "warn" | "gray" } {
  switch (v) {
    case "pipeline":
      return { label: "流水线", tone: "ok" };
    case "agent":
      return { label: "节点代理", tone: "info" };
    case "manual":
      return { label: "人工补录", tone: "warn" };
    default:
      return { label: v ?? "—", tone: "gray" };
  }
}

function EventDetailDialog({ row, onClose }: { row: LineageEventItem; onClose: () => void }) {
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-evt-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-evt-title">
            血缘事件详情
          </div>
          <div className="dialog-description mono break-all">{row.edge_id ?? "—"}</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <dl className="desc-grid grid-cols-[120px_minmax(0,1fr)]">
            <dt>数据集</dt>
            <dd className="mono min-w-0 break-all">{row.dataset_id ?? "—"}</dd>
            <dt>事件类型</dt>
            <dd>{eventLabel(row.event_type)}</dd>
            <dt>来源</dt>
            <dd>
              <Pill tone={sourceInfo(row.source).tone}>{sourceInfo(row.source).label}</Pill>
            </dd>
            <dt>算子@版本</dt>
            <dd className="mono">
              {row.operator ?? "—"}@{row.operator_version ?? "—"}
            </dd>
            <dt>操作者</dt>
            <dd>{row.actor ?? "—"}</dd>
            <dt>上游引用</dt>
            <dd className="mono min-w-0 break-all">{row.from_ref ?? "—"}</dd>
            <dt>下游引用</dt>
            <dd className="mono min-w-0 break-all">{row.to_ref ?? "—"}</dd>
            <dt>输入指纹</dt>
            <dd className="mono min-w-0 break-all">{row.input_fingerprint ?? "—"}</dd>
            <dt>输出指纹</dt>
            <dd className="mono min-w-0 break-all">{row.output_fingerprint ?? "—"}</dd>
            <dt>载荷哈希</dt>
            <dd className="mono min-w-0 break-all">{row.payload_hash ?? "—"}</dd>
            <dt>存证序号</dt>
            <dd className="tabular-nums">{row.proof_seq ?? "—"}</dd>
            <dt>连续性</dt>
            <dd>
              <Pill tone={row.continuity_broken ? "err" : "ok"}>{row.continuity_broken ? "指纹断点" : "衔接一致"}</Pill>
            </dd>
            <dt>发生时间</dt>
            <dd className="tabular-nums">{fmtDateTime(row.occurred_at)}</dd>
            <dt>接收时间</dt>
            <dd className="tabular-nums">{fmtDateTime(row.received_at)}</dd>
            {row.voided && (
              <>
                <dt>作废状态</dt>
                <dd>
                  <Pill tone="gray">已作废</Pill>
                </dd>
                <dt>作废理由</dt>
                <dd>{row.void_reason ?? "—"}</dd>
              </>
            )}
          </dl>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            关闭
          </button>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon-sm absolute top-2 right-2"
          onClick={onClose}
          aria-label="关闭"
        >
          <X />
        </button>
      </div>
    </div>
  );
}

export function TraceEvents() {
  const [page, setPage] = useState(1);
  const [datasetInput, setDatasetInput] = useState("");
  const [typeInput, setTypeInput] = useState("");
  const [sourceInput, setSourceInput] = useState("");
  const [applied, setApplied] = useState<{ dataset: string; type: string; source: string }>({
    dataset: "",
    type: "",
    source: "",
  });
  const [detail, setDetail] = useState<LineageEventItem | null>(null);

  const query = useLineageEvents({
    page,
    pageSize: PAGE_SIZE,
    datasetId: applied.dataset || undefined,
    eventType: applied.type || undefined,
    source: applied.source || undefined,
  });
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const voidEdge = useVoidLineageEdge();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const datasetTitles = new Map((datasets.data?.items ?? []).map((item) => [item.dataset_id, item.title]));

  const brokenCount = rows.filter((row) => row.continuity_broken && !row.voided).length;
  const missingProof = rows.filter((row) => row.proof_seq === null || row.proof_seq === undefined).length;
  const manualCount = rows.filter((row) => row.source === "manual" && !row.voided).length;

  const applyFilters = () => {
    setPage(1);
    setApplied({ dataset: datasetInput.trim(), type: typeInput, source: sourceInput });
  };

  const columns: DataColumn<LineageEventItem>[] = [
    {
      key: "id",
      header: "事件 ID",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.edge_id ?? "—"}</div>
          <div className="text-[11px] text-muted-foreground tabular-nums">#{row.edge_seq ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "dataset",
      header: "数据集",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[220px] max-w-[320px]">
          <div className="truncate font-medium">{datasetTitles.get(row.dataset_id ?? "") ?? row.dataset_id ?? "—"}</div>
          <div className="mono text-[11px] text-gray-500">{row.dataset_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "type",
      header: "事件类型",
      render: (row) => (
        <span className="inline-flex items-center gap-1.5">
          <Pill tone="gray">{row.event_type ?? "—"}</Pill>
          <span className="text-muted-foreground">{eventLabel(row.event_type)}</span>
        </span>
      ),
    },
    {
      key: "source",
      header: "来源",
      render: (row) => {
        const info = sourceInfo(row.source);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "operator",
      header: "算子@版本",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.operator ?? "—"}</div>
          <div className="text-[11px] text-muted-foreground">@{row.operator_version ?? "—"}</div>
        </div>
      ),
    },
    { key: "actor", header: "操作者", render: (row) => <span className="text-[12px]">{row.actor ?? "—"}</span> },
    {
      key: "occurred",
      header: "发生时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.occurred_at),
    },
    {
      key: "proof",
      header: "存证",
      render: (row) =>
        row.proof_seq === null || row.proof_seq === undefined ? (
          <Pill tone="err">未入链</Pill>
        ) : (
          <div>
            <Pill tone="main">已入链</Pill>
            <div className="text-[11px] text-muted-foreground tabular-nums">#{row.proof_seq}</div>
          </div>
        ),
    },
    {
      key: "continuity",
      header: "连续性",
      render: (row) =>
        row.continuity_broken ? <Pill tone="err">指纹断点</Pill> : <Pill tone="gray">正常</Pill>,
    },
    {
      key: "voided",
      header: "作废",
      render: (row) =>
        row.voided ? (
          <div>
            <Pill tone="gray">已作废</Pill>
            <div className="max-w-[160px] truncate text-[11px] text-muted-foreground" title={row.void_reason ?? ""}>
              {row.void_reason ?? ""}
            </div>
          </div>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setDetail(row)}>
            详情
          </button>
          {!row.voided && (
            <button
              type="button"
              className="btn btn-ghost btn-text text-error-600"
              disabled={voidEdge.isPending}
              onClick={() => {
                const reason = window.prompt("作废理由（必填，只打标不删除）", "");
                if (!reason?.trim() || !row.edge_id) return;
                voidEdge.mutate(
                  { edgeId: row.edge_id, reason: reason.trim() },
                  {
                    onSuccess: () => toast.success("事件已作废"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "作废失败"),
                  },
                );
              }}
            >
              作废
            </button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={GitCommitHorizontal}
        title="血缘事件"
        subtitle="溯源认证 / 采集、加工、评价与发布事件的指纹衔接与存证状态"
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[260px]"
            placeholder="数据集标识（留空为全部）"
            value={datasetInput}
            onChange={(e) => setDatasetInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") applyFilters();
            }}
          />
          <span className="text-[13px] text-muted-foreground">事件类型：</span>
          <Select ariaLabel="事件类型" value={typeInput} onChange={setTypeInput} options={EVENT_OPTIONS} width="w-[120px]" />
          <span className="text-[13px] text-muted-foreground">来源：</span>
          <Select ariaLabel="事件来源" value={sourceInput} onChange={setSourceInput} options={SOURCE_OPTIONS} width="w-[120px]" />
          <button type="button" className="btn btn-primary h-8" onClick={applyFilters}>
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setDatasetInput("");
              setTypeInput("");
              setSourceInput("");
              setPage(1);
              setApplied({ dataset: "", type: "", source: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          指纹不衔接的事件会被受理并标记断点，计入 TRU-04 扣分；作废只打标不删除，原事件保留可追溯。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">血缘事件</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
          {manualCount > 0 && <Pill tone="warn">人工补录 {manualCount}</Pill>}
          {brokenCount > 0 && <Pill tone="err">断点 {brokenCount}</Pill>}
          {missingProof > 0 && <Pill tone="err">存证缺失 {missingProof}</Pill>}
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => `${row.edge_id ?? row.edge_seq ?? "edge"}`}
          empty={
            query.isError ? (
              <EmptyState
                icon={GitCommitHorizontal}
                title="血缘事件加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={GitCommitHorizontal} title="暂无血缘事件" hint="数据接入或节点上报后在此展示事件流水" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {detail && <EventDetailDialog row={detail} onClose={() => setDetail(null)} />}
    </div>
  );
}
