/** P-17 记录级明细入口：选择评价任务后进入逐记录结果。 */
import { TableProperties } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { fmtDateTime, taskStatusInfo } from "@/lib/format";
import { useEvalTasks } from "@/queries/eval";
import type { EvalTaskItem } from "@/queries/eval";

const PAGE_SIZE = 20;

export function EvalRecordsIndex() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const tasks = useEvalTasks({ page, pageSize: PAGE_SIZE });

  const columns: DataColumn<EvalTaskItem>[] = [
    {
      key: "task",
      header: "评价任务",
      render: (row) => (
        <div>
          <div className="mono text-[12px] font-medium">{row.task_id}</div>
          <div className="text-[10px] text-muted-foreground">{fmtDateTime(row.created_at)}</div>
        </div>
      ),
    },
    { key: "dataset", header: "数据集", render: (row) => <span className="text-[12px]">{row.dataset_title ?? row.dataset_id ?? "—"}</span> },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = taskStatusInfo(row.status);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "actions",
      header: "记录级明细",
      render: (row) => (
        <button type="button" className="btn btn-outline btn-sm" onClick={() => void navigate(`/eval/tasks/${row.task_id}/records`)}>
          查看记录
        </button>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={TableProperties}
        title="记录级结果与异常明细"
        extras={<Pill tone="gray">P-17</Pill>}
        subtitle="可信度评价 / 选择评价任务查看 A/B 口径、三态明细、等级上限与 N/A 原因"
      />
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <DataTable
          columns={columns}
          rows={tasks.data?.items ?? []}
          loading={tasks.isLoading}
          rowKey={(row) => row.task_id}
          empty={<EmptyState icon={TableProperties} title="暂无评价任务" hint="先在任务发起页创建评价任务" />}
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={tasks.data?.total ?? 0} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}
