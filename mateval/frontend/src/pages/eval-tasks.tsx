/**
 * 评价任务列表（照原型 eval-tasks.html 区块标记）。
 * GET /api/v1/eval/tasks?page&page_size&status&dataset_id。
 */
import {
  CalendarClock,
  Download,
  ListChecks,
  Plus,
  Search,
} from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { ScopePills } from "@/components/mev/evaluate-dialog";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtConf, fmtDateTime, fmtNum, stageLabel, taskStatusInfo, triggerLabel } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useEvalTasks } from "@/queries/eval";
import type { EvalTaskItem } from "@/queries/eval";

const PAGE_SIZE = 15;

const STATUS_TABS = [
  { value: "", label: "全部" },
  { value: "running", label: "进行中" },
  { value: "waiting_review", label: "待复核" },
  { value: "suspended", label: "已挂起" },
  { value: "succeeded", label: "已完成" },
  { value: "failed", label: "失败" },
];

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "running", label: "进行中" },
  { value: "waiting_review", label: "待复核" },
  { value: "suspended", label: "已挂起" },
  { value: "succeeded", label: "成功" },
  { value: "failed", label: "失败" },
  { value: "cancelled", label: "已取消" },
  { value: "timeout", label: "超时" },
];

const TRIGGER_OPTIONS = [
  { value: "", label: "全部方式" },
  { value: "manual", label: "手动" },
  { value: "ingest", label: "入库" },
  { value: "periodic", label: "定期" },
  { value: "repro", label: "复现" },
  { value: "recompute", label: "复算" },
  { value: "appeal", label: "申诉" },
];

/** 进度条颜色按状态（照原型：成功 success / 进行中 main / 待复核 warn / 挂起 gray / 失败 error）。 */
function progressColor(status: string | undefined): string {
  const info = taskStatusInfo(status);
  switch (info.tone) {
    case "ok":
      return "bg-success-500";
    case "main":
      return "bg-main-500";
    case "warn":
      return "bg-warn-700";
    case "err":
      return "bg-error-500";
    default:
      return "bg-gray-300";
  }
}

export function EvalTasks() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [statusTab, setStatusTab] = useState("");
  const [keywordInput, setKeywordInput] = useState("");
  const [statusInput, setStatusInput] = useState("");
  const [triggerInput, setTriggerInput] = useState("");
  const [applied, setApplied] = useState<{ keyword: string; status: string; trigger: string }>({
    keyword: "",
    status: "",
    trigger: "",
  });

  // 任务列表后端支持 status / trigger_type / dataset_id / keyword；关键词匹配任务号/数据集。
  const query = useEvalTasks({
    page,
    pageSize: PAGE_SIZE,
    status: statusTab || applied.status,
    keyword: applied.keyword,
    triggerType: applied.trigger,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const exportTasks = () => {
    void apiDownload(`${API_BASE}/eval/tasks/export`, "mateval-eval-tasks.csv", {
      status: statusTab || applied.status,
      keyword: applied.keyword,
      trigger_type: applied.trigger,
    })
      .then(() => toast.success("任务清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const columns: DataColumn<EvalTaskItem>[] = [
    {
      key: "task",
      header: "任务号",
      render: (row) => {
        const info = taskStatusInfo(row.status);
        return (
          <div>
            <div className="mono">{row.task_id}</div>
            <div className="mt-0.5">
              <Pill tone={info.tone}>{info.label}</Pill>
            </div>
          </div>
        );
      },
    },
    {
      key: "dataset",
      header: "数据集",
      render: (row) => (
        <div>
          <div className="font-medium">{row.dataset_title ?? "—"}</div>
          <div className="mono text-gray-500">{row.dataset_id ?? ""}</div>
        </div>
      ),
    },
    { key: "trigger", header: "触发方式", render: (row) => <Pill tone="gray">{triggerLabel(row.trigger_type)}</Pill> },
    { key: "scope", header: "范围", render: (row) => <ScopePills scope={row.scope} /> },
    {
      key: "stage",
      header: "阶段",
      render: (row) => (
        <div>
          <div className="font-medium">{stageLabel(row.stage)}</div>
          <div className="text-[11px] text-muted-foreground">{row.finished_at ? "已结束" : "进行中"}</div>
        </div>
      ),
    },
    {
      key: "progress",
      header: "进度",
      render: (row) => {
        const pct = Math.round((row.progress ?? 0) * (row.progress != null && row.progress <= 1 ? 100 : 1));
        return (
          <div className="flex items-center gap-2">
            <div className="h-2 w-[80px] overflow-hidden rounded-full bg-muted">
              <div className={`h-full rounded-full ${progressColor(row.status)}`} style={{ width: `${pct}%` }} />
            </div>
            <span className="text-[12px] tabular-nums">{pct}%</span>
          </div>
        );
      },
    },
    {
      key: "confidence",
      header: "置信度",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row) =>
        row.confidence === null || row.confidence === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          fmtConf(row.confidence)
        ),
    },
    {
      key: "time",
      header: "起止时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => (
        <div>
          <div>{fmtDateTime(row.created_at)}</div>
          <div className="text-[11px] text-muted-foreground">{fmtDateTime(row.finished_at)}</div>
        </div>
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
          <button
            type="button"
            className="btn btn-ghost btn-text"
            onClick={() => void navigate(`/eval/tasks/${row.task_id}`)}
          >
            进度
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      {/* 页头 */}
      <PageHeader
        icon={ListChecks}
        title="评价任务"
        subtitle="可信度评价 / 评价任务的执行、复核与失败补偿"
        actions={
          <>
            {can("mateval:ops") && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => void navigate("/ops/schedules")}
              >
                <CalendarClock />
                复评排程
              </button>
            )}
            {can("mateval:evaluate") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void navigate("/datasets")}>
                <Plus />
                发起评价
              </button>
            )}
          </>
        }
      />

      {/* 筛选卡 */}
      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[220px]"
            placeholder="数据集标识 / 名称"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={() =>
              setApplied({ keyword: keywordInput.trim(), status: statusInput, trigger: triggerInput })
            }
          />
          <span className="text-[13px] text-muted-foreground">触发方式：</span>
          <Select
            ariaLabel="触发方式"
            value={triggerInput}
            onChange={setTriggerInput}
            options={TRIGGER_OPTIONS}
            width="w-[120px]"
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="状态"
            value={statusInput}
            onChange={setStatusInput}
            options={STATUS_OPTIONS}
            width="w-[120px]"
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ keyword: keywordInput.trim(), status: statusInput, trigger: triggerInput });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setKeywordInput("");
              setStatusInput("");
              setTriggerInput("");
              setPage(1);
              setApplied({ keyword: "", status: "", trigger: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-muted-foreground">
            同一数据集同时只允许一个进行中的任务；失败任务 24 小时内可重试并复用原幂等键。
          </span>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" className="btn btn-outline btn-sm" onClick={exportTasks}>
              <Download />
              导出
            </button>
          </div>
        </div>
      </div>

      {/* 列表卡 */}
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">评价任务</div>
          <span className="text-[12px] text-muted-foreground">共 {fmtNum(total)} 条</span>
          <span className="flex-1" />
        </div>
        <div className="flex flex-wrap items-center border-b border-border px-3">
          {STATUS_TABS.map((tab) => {
            const on = statusTab === tab.value;
            return (
              <button
                key={tab.value}
                type="button"
                onClick={() => {
                  setStatusTab(tab.value);
                  setPage(1);
                }}
                className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                  on
                    ? "border-main-600 font-semibold text-main-600"
                    : "border-transparent text-muted-foreground hover:text-foreground"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.task_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={ListChecks}
                title="任务加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={ListChecks} title="暂无任务" hint="从数据集列表发起评价后在此展示" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {/* 发起评价入口在数据集列表；本页从任务角度消费 */}
    </div>
  );
}
