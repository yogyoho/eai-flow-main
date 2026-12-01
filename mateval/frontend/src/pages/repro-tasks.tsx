/**
 * 复现评测（照原型 repro-tasks.html / repro-task-detail.html）。
 *
 * GET /api/mateval/repro/tasks?dataset_id&status&page&page_size
 * GET /api/mateval/repro/tasks/{id}/result  任务 + 逐条偏差
 */
import { Download, RefreshCw, Repeat2, Search } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtConf, fmtDateTime, fmtDuration, fmtNum, stageStatusInfo, taskStatusInfo, verdictInfo } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useReproResult, useReproTasks, useReproTimeline } from "@/queries/modules";
import type { ReproDeviationItem, ReproStageItem, ReproTaskItem } from "@/queries/modules";

const PAGE_SIZE = 15;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "running", label: "进行中" },
  { value: "succeeded", label: "已完成" },
  { value: "failed", label: "失败" },
  { value: "cancelled", label: "已取消" },
];

function fmtDeviation(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return Number(v).toFixed(4);
}

export function ReproTasks() {
  const { can } = usePermissions();
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [statusInput, setStatusInput] = useState("");
  const [datasetInput, setDatasetInput] = useState("");
  const [applied, setApplied] = useState<{ status: string; dataset: string }>({ status: "", dataset: "" });

  const query = useReproTasks({
    page,
    pageSize: PAGE_SIZE,
    status: applied.status || undefined,
    datasetId: applied.dataset || undefined,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const columns: DataColumn<ReproTaskItem>[] = [
    {
      key: "task",
      header: "复现任务",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.task_id}</div>
          <div className="mono text-[11px] text-gray-500">{row.dataset_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "profile",
      header: "容差配置",
      render: (row) => (
        <div>
          <div className="text-[12px]">{row.tolerance_profile_id ?? "—"}</div>
          <div className="text-[11px] text-muted-foreground">v{row.tolerance_profile_version ?? "—"}</div>
        </div>
      ),
    },
    { key: "executor", header: "执行器", render: (row) => <Pill tone="gray">{row.executor ?? "—"}</Pill> },
    {
      key: "progress",
      header: "进度",
      render: (row) => {
        const pct = Math.round(row.progress ?? 0);
        return (
          <div className="flex items-center gap-2">
            <div className="h-2 w-[80px] overflow-hidden rounded-full bg-muted">
              <div
                className={`h-full rounded-full ${row.status === "succeeded" ? "bg-success-500" : row.status === "failed" ? "bg-error-500" : "bg-main-500"}`}
                style={{ width: `${pct}%` }}
              />
            </div>
            <span className="text-[12px] tabular-nums">{pct}%</span>
          </div>
        );
      },
    },
    {
      key: "success",
      header: "成功率",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtConf(row.success_rate),
    },
    {
      key: "deviation",
      header: "平均偏差",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtDeviation(row.deviation_mean),
    },
    {
      key: "verdict",
      header: "结论",
      render: (row) => {
        const info = verdictInfo(row.verdict);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = taskStatusInfo(row.status);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "time",
      header: "完成时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.finished_at),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate(`/repro/tasks/${row.task_id}`)}>
            详情
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Repeat2}
        title="复现评测"
        subtitle="可信度评价 / 按容差配置复跑样本并回传逐条偏差"
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() =>
                void apiDownload(`${API_BASE}/repro/tasks/export`, "repro-tasks.csv", {
                  status: applied.status || undefined,
                })
                  .then(() => toast.success("复现任务已导出"))
                  .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"))
              }
            >
              <Download />
              导出
            </button>
            {can("mateval:evaluate") && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void navigate("/datasets")}
              >
                <RefreshCw />
                发起复现
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[260px]"
            placeholder="数据集标识"
            value={datasetInput}
            onChange={(e) => setDatasetInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(1);
                setApplied({ status: statusInput, dataset: datasetInput.trim() });
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="复现状态" value={statusInput} onChange={setStatusInput} options={STATUS_OPTIONS} width="w-[120px]" />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ status: statusInput, dataset: datasetInput.trim() });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setDatasetInput("");
              setStatusInput("");
              setPage(1);
              setApplied({ status: "", dataset: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          复现结果回传后自动触发复现维度的重新评价；偏差超出容差会写入失败分类。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">复现任务</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.task_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={Repeat2}
                title="复现任务加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={Repeat2} title="暂无复现任务" hint="从数据集详情登记快照并发起复现后在此展示" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}

export function ReproTaskDetail() {
  const params = useParams();
  const id = params.id ?? "";
  const [page, setPage] = useState(1);
  const detail = useReproResult(id || undefined);
  const timeline = useReproTimeline(id || undefined);
  const row = detail.data;
  const deviations = row?.deviations ?? [];
  const pageSize = PAGE_SIZE;
  const pageRows = deviations.slice((page - 1) * pageSize, page * pageSize);

  const columns: DataColumn<ReproDeviationItem>[] = [
    {
      key: "record",
      header: "记录指纹",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (d) => <span className="mono block max-w-[200px] break-all text-[11px]">{d.record_fingerprint ?? "—"}</span>,
    },
    { key: "metric", header: "指标字段", render: (d) => <span className="mono text-[12px]">{d.metric ?? "—"}</span> },
    {
      key: "original",
      header: "原始值",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (d) => fmtDeviation(d.original_value),
    },
    {
      key: "reproduced",
      header: "复现值",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (d) => fmtDeviation(d.reproduced_value),
    },
    {
      key: "tolerance",
      header: "容差",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (d) => fmtDeviation(d.tolerance),
    },
    {
      key: "within",
      header: "是否在容差内",
      render: (d) => (
        <Pill tone={d.within_tolerance ? "ok" : "err"}>{d.within_tolerance ? "是" : "否"}</Pill>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Repeat2}
        title="复现详情"
        backTo="/repro/tasks"
        backLabel="返回复现列表"
        subtitle={row ? `${row.task_id} · ${row.dataset_id ?? ""}` : id}
        extras={
          row ? <Pill tone={taskStatusInfo(row.status).tone}>{taskStatusInfo(row.status).label}</Pill> : null
        }
      />

      {detail.isLoading ? (
        <div className="rounded-lg border border-border bg-card p-6 text-[13px] text-muted-foreground">加载中…</div>
      ) : detail.isError ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={Repeat2}
            title="复现任务加载失败"
            hint={detail.error instanceof Error ? detail.error.message : "请稍后重试"}
          />
        </div>
      ) : (
        <>
          <div className="mb-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <span className="text-[13px] font-semibold">执行时间线</span>
                <span className="text-[12px] text-muted-foreground">
                  心跳 {timeline.data?.heartbeat_count ?? 0} 次
                  {timeline.data?.max_interval_seconds != null
                    ? ` · 最长间隔 ${fmtDuration(timeline.data.max_interval_seconds)}`
                    : ""}
                </span>
                <span className="flex-1" />
                <span className="text-[11px] text-muted-foreground tabular-nums">
                  最近心跳 {fmtDateTime(timeline.data?.last_heartbeat_at ?? row?.heartbeat_at)}
                </span>
              </div>
              {timeline.isLoading ? (
                <div className="text-[13px] text-muted-foreground">时间线加载中…</div>
              ) : (timeline.data?.stages ?? []).length === 0 ? (
                <div className="text-[13px] text-muted-foreground">暂无阶段记录。</div>
              ) : (
                <ol className="space-y-3">
                  {(timeline.data?.stages ?? []).map((stage: ReproStageItem, index) => {
                    const info = stageStatusInfo(stage.status);
                    return (
                      <li key={`${stage.stage}-${index}`} className="relative ml-5 border-l border-border pl-4 last:border-transparent">
                        <span
                          className={`absolute top-1 -left-[5px] size-2.5 rounded-full ring-4 ring-main-50 ${
                            stage.status === "running" ? "bg-main-600" : stage.status === "succeeded" ? "bg-success-500" : "bg-gray-300"
                          }`}
                        />
                        <div className="flex flex-wrap items-center gap-2 text-[13px]">
                          <span className="font-semibold">{stage.stage}</span>
                          <Pill tone={info.tone}>{info.label}</Pill>
                          {stage.progress != null && <span className="text-[11px] text-muted-foreground">进度 {Math.round(stage.progress)}%</span>}
                          <span className="text-[11px] text-muted-foreground tabular-nums">{fmtDateTime(stage.at)}</span>
                        </div>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">心跳与超时</div>
              <dl className="desc-grid">
                <dt>心跳次数</dt>
                <dd className="tabular-nums">{timeline.data?.heartbeat_count ?? 0}</dd>
                <dt>最近心跳</dt>
                <dd className="tabular-nums">{fmtDateTime(timeline.data?.last_heartbeat_at ?? row?.heartbeat_at)}</dd>
                <dt>开始时间</dt>
                <dd className="tabular-nums">{fmtDateTime(row?.started_at)}</dd>
                <dt>超时配置</dt>
                <dd className="tabular-nums">{row?.timeout_minutes ?? "—"} 分钟</dd>
              </dl>
              <div className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
                超过 2 个心跳周期未上报视为执行异常，可在复现列表按任务状态发起重跑；偏差明细回传后自动触发复现维度重评。
              </div>
            </div>
          </div>

          <div className="mb-4 rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">复现信息</div>
            <dl className="desc-grid">
              <dt>数据集</dt>
              <dd className="mono min-w-0 break-all">{row?.dataset_id ?? "—"}</dd>
              <dt>快照</dt>
              <dd className="mono">{row?.snapshot_id ?? "—"}</dd>
              <dt>容差配置</dt>
              <dd>
                {row?.tolerance_profile_id ?? "—"}@v{row?.tolerance_profile_version ?? "—"}
              </dd>
              <dt>执行器</dt>
              <dd>{row?.executor ?? "—"}</dd>
              <dt>抽样比例</dt>
              <dd className="tabular-nums">{row?.sample_ratio ?? "—"}</dd>
              <dt>成功率</dt>
              <dd className="tabular-nums">{fmtConf(row?.success_rate)}</dd>
              <dt>平均偏差</dt>
              <dd className="tabular-nums">{fmtDeviation(row?.deviation_mean)}</dd>
              <dt>结论</dt>
              <dd>
                <Pill tone={verdictInfo(row?.verdict).tone}>{verdictInfo(row?.verdict).label}</Pill>
              </dd>
              <dt>完成时间</dt>
              <dd className="tabular-nums">{fmtDateTime(row?.finished_at)}</dd>
            </dl>
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
              <div className="text-[13px] font-semibold">逐条偏差</div>
              <span className="text-[12px] text-muted-foreground">共 {fmtNum(deviations.length)} 条</span>
            </div>
            <DataTable
              columns={columns}
              rows={pageRows}
              loading={detail.isLoading}
              rowKey={(d, index) => `${d.record_fingerprint ?? "rec"}-${d.metric ?? "m"}-${index}`}
              empty={<EmptyState icon={Repeat2} title="无逐条偏差" hint="复现任务尚未回传偏差明细" />}
              footer={
                <TablePagination page={page} pageSize={pageSize} total={deviations.length} onPageChange={setPage} />
              }
            />
          </div>
        </>
      )}
    </div>
  );
}
