/**
 * 血缘事件（照原型 trace-events.html）。
 *
 * GET  /api/mateval/trace/lineage/events?dataset_id&event_type&source&page&page_size
 * POST /api/mateval/trace/lineage/edges/{edge_id}/void  补偿作废（只打标不删除）
 */
import { GitCommitHorizontal, Plus, Search, Upload, X } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDatasets, useIngestLineageEvents } from "@/queries/datasets";
import { useLineageEventSummary, useLineageEvents, useVoidLineageEdge } from "@/queries/trace";
import type { LineageEventItem } from "@/queries/trace";

const PAGE_SIZE = 20;

const EVENT_LABELS: Record<string, string> = {
  collect: "采集",
  extract: "提取",
  clean: "清洗",
  crop: "裁剪",
  denoise: "去噪",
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

const PROOF_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "anchored", label: "已入链" },
  { value: "missing", label: "存证缺失" },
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
  const { can } = usePermissions();
  const [params] = useSearchParams();
  const initialDataset = params.get("dataset_id") ?? "";
  const initialProof = params.get("proof_status") ?? "";
  const [page, setPage] = useState(1);
  const [datasetInput, setDatasetInput] = useState(initialDataset);
  const [typeInput, setTypeInput] = useState("");
  const [sourceInput, setSourceInput] = useState("");
  const [proofInput, setProofInput] = useState(initialProof);
  const [fromInput, setFromInput] = useState("");
  const [toInput, setToInput] = useState("");
  const [keywordInput, setKeywordInput] = useState("");
  const [applied, setApplied] = useState<{
    dataset: string;
    type: string;
    source: string;
    proof: string;
    from: string;
    to: string;
    keyword: string;
  }>({
    dataset: initialDataset,
    type: "",
    source: "",
    proof: initialProof,
    from: "",
    to: "",
    keyword: "",
  });
  const [detail, setDetail] = useState<LineageEventItem | null>(null);
  const [reportOpen, setReportOpen] = useState(false);

  const query = useLineageEvents({
    page,
    pageSize: PAGE_SIZE,
    datasetId: applied.dataset || undefined,
    eventType: applied.type || undefined,
    source: applied.source || undefined,
    proofStatus: applied.proof || undefined,
    keyword: applied.keyword || undefined,
    occurredFrom: applied.from ? new Date(`${applied.from}T00:00:00`).toISOString() : undefined,
    occurredTo: applied.to ? new Date(`${applied.to}T23:59:59`).toISOString() : undefined,
  });
  const summary = useLineageEventSummary({ datasetId: applied.dataset || undefined });
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const voidEdge = useVoidLineageEdge();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const datasetTitles = new Map((datasets.data?.items ?? []).map((item) => [item.dataset_id, item.title]));

  const applyFilters = () => {
    setPage(1);
    setApplied({
      dataset: datasetInput.trim(),
      type: typeInput,
      source: sourceInput,
      proof: proofInput,
      from: fromInput,
      to: toInput,
      keyword: keywordInput.trim(),
    });
  };

  const exportEvents = () => {
    void apiDownload(`${API_BASE}/trace/lineage/events/export`, "lineage-events.jsonl", {
      dataset_id: applied.dataset || undefined,
      event_type: applied.type || undefined,
      source: applied.source || undefined,
      proof_status: applied.proof || undefined,
      keyword: applied.keyword || undefined,
      occurred_from: applied.from ? new Date(`${applied.from}T00:00:00`).toISOString() : undefined,
      occurred_to: applied.to ? new Date(`${applied.to}T23:59:59`).toISOString() : undefined,
    })
      .then(() => toast.success("血缘事件已导出（JSON Lines）"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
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
          {!row.voided && can("mateval:trace") && (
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
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportEvents}>
              <Upload className="rotate-180" />
              导出
            </button>
            {can("mateval:trace") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setReportOpen(true)}>
                <Plus />
                批量上报
              </button>
            )}
          </>
        }
      />

      <StatRow>
        <StatCard icon={GitCommitHorizontal} tone="gray" label="全部事件" value={summary.data?.total ?? total} />
        <StatCard icon={GitCommitHorizontal} tone="ok" label="已入链" value={summary.data?.anchored ?? 0} />
        <StatCard icon={GitCommitHorizontal} tone="err" label="存证缺失" value={summary.data?.missing_proof ?? 0} />
        <StatCard icon={GitCommitHorizontal} tone="err" label="指纹断点" value={summary.data?.broken ?? 0} />
        <StatCard icon={GitCommitHorizontal} tone="warn" label="人工补录" value={summary.data?.manual ?? 0} />
        <StatCard icon={GitCommitHorizontal} tone="gray" label="已作废" value={summary.data?.voided ?? 0} />
      </StatRow>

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
          <span className="text-[13px] text-muted-foreground">存证状态：</span>
          <Select ariaLabel="存证状态" value={proofInput} onChange={setProofInput} options={PROOF_OPTIONS} width="w-[120px]" />
          <span className="text-[13px] text-muted-foreground">时间范围：</span>
          <input
            className="input w-[136px] tabular-nums"
            type="date"
            aria-label="开始日期"
            value={fromInput}
            onChange={(e) => setFromInput(e.target.value)}
          />
          <span className="text-[13px] text-muted-foreground">至</span>
          <input
            className="input w-[136px] tabular-nums"
            type="date"
            aria-label="结束日期"
            value={toInput}
            onChange={(e) => setToInput(e.target.value)}
          />
          <input
            className="input w-[170px]"
            placeholder="事件 ID / 算子 / 操作者"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") applyFilters();
            }}
          />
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
              setProofInput("");
              setFromInput("");
              setToInput("");
              setKeywordInput("");
              setPage(1);
              setApplied({ dataset: "", type: "", source: "", proof: "", from: "", to: "", keyword: "" });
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
          {(summary.data?.manual ?? 0) > 0 && <Pill tone="warn">人工补录 {summary.data?.manual}</Pill>}
          {(summary.data?.broken ?? 0) > 0 && <Pill tone="err">断点 {summary.data?.broken}</Pill>}
          {(summary.data?.missing_proof ?? 0) > 0 && <Pill tone="err">存证缺失 {summary.data?.missing_proof}</Pill>}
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
      {reportOpen && <LineageReportDialog onClose={() => setReportOpen(false)} />}
    </div>
  );
}

/** 批量上报血缘事件：粘贴 JSON 数组，逐行校验，坏行由后端单独拒绝。 */
export function LineageReportDialog({ onClose }: { onClose: () => void }) {
  const mutation = useIngestLineageEvents();
  const [text, setText] = useState("");

  const submit = () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch {
      toast.error("JSON 解析失败，请检查格式");
      return;
    }
    if (!Array.isArray(parsed) || parsed.length === 0) {
      toast.error("请粘贴非空事件数组");
      return;
    }
    mutation.mutate(parsed as Array<Record<string, unknown>>, {
      onSuccess: (data) => {
        const rejected = data?.rejected ?? [];
        if (rejected.length > 0) {
          toast.error(`已受理 ${data?.accepted ?? 0} 条，拒绝 ${rejected.length} 条：${rejected[0]?.reason ?? ""}`);
        } else {
          toast.success(`已上报 ${data?.accepted ?? parsed.length} 条血缘事件`);
        }
        onClose();
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "上报失败"),
    });
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-report-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-report-title">
            批量上报血缘事件
          </div>
          <div className="dialog-description">JSON 数组，逐行校验；edge_id + payload_hash 幂等，重复上报会被跳过。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <textarea
            className="textarea h-64 w-full font-mono text-[12px]"
            placeholder='[{"edge_id":"edge-…","dataset_id":"urn:mat:ds:…","event_type":"transform","from_ref":"…","to_ref":"…","operator":"…","operator_version":"1.0.0","actor":"…","source":"pipeline","input_fingerprint":"sha256:…","output_fingerprint":"sha256:…"}]'
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="text-[11px] text-muted-foreground">
            必填：edge_id、dataset_id、event_type、from_ref、to_ref、operator、operator_version、actor、输入/输出指纹。
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={mutation.isPending} onClick={submit}>
            {mutation.isPending ? "上报中…" : "上报"}
          </button>
        </div>
      </div>
    </div>
  );
}
