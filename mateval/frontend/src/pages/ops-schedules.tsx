/**
 * 复评与排程（照原型 ops-schedules.html）。
 *
 * GET/PUT /api/mateval/ops/reeval-policies
 * GET/POST/PUT/DELETE /api/mateval/ops/batch-schedules，POST .../{id}/run
 *
 * 领域覆写优先于通用策略；同一领域同一等级只允许一条。
 */
import { CalendarClock, Pause, Play, Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { SCOPE_DIMS, dimLabel, fmtDateTime } from "@/lib/format";
import { useDictItems } from "@/queries/dict";
import {
  useBatchScheduleSummary,
  useBatchSchedules,
  useCreateBatchSchedule,
  useDeleteBatchSchedule,
  useNodes,
  useReevalPolicies,
  useRunBatchSchedule,
  useUpdateBatchSchedule,
  useUpsertReevalPolicy,
} from "@/queries/ops";
import type { BatchScheduleItem, ReevalPolicyItem } from "@/queries/ops";

const PAGE_SIZE = 20;
const GRADES = ["A", "B", "C", "D"];

function PolicyDialog({
  editing,
  domains,
  onClose,
}: {
  editing: ReevalPolicyItem | null;
  domains: Array<{ code: string; label: string }>;
  onClose: () => void;
}) {
  const save = useUpsertReevalPolicy();
  const [domain, setDomain] = useState(editing?.domain ?? "");
  const [grade, setGrade] = useState(editing?.grade ?? "A");
  const [intervalMonths, setIntervalMonths] = useState(String(editing?.interval_months ?? 12));
  const [fingerprint, setFingerprint] = useState(editing?.fingerprint_change_reval ?? true);
  const [delayHours, setDelayHours] = useState(String(editing?.reval_delay_hours ?? 24));
  const [enabled, setEnabled] = useState(editing?.enabled ?? true);

  const submit = () => {
    const months = Number(intervalMonths);
    const delay = Number(delayHours);
    if (!Number.isInteger(months) || months < 1 || months > 36) {
      toast.error("周期须为 1–36 的整数");
      return;
    }
    if (!Number.isInteger(delay) || delay < 0) {
      toast.error("延迟窗口须为非负整数");
      return;
    }
    save.mutate(
      {
        domain: domain || null,
        grade: grade as "A" | "B" | "C" | "D",
        interval_months: months,
        fingerprint_change_reval: fingerprint,
        reval_delay_hours: delay,
        enabled,
      },
      {
        onSuccess: () => {
          toast.success("复评策略已保存");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "保存失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-policy-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-policy-title">
            {editing ? "编辑复评策略" : "新增复评策略"}
          </div>
          <div className="dialog-description">领域覆写优先于通用策略；同一领域同一等级只允许一条。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">领域</span>
              <Select
                ariaLabel="策略领域"
                value={domain}
                onChange={setDomain}
                options={[{ value: "", label: "通用" }, ...domains.map((d) => ({ value: d.code, label: d.label }))]}
                width="w-full"
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">等级</span>
              <Select ariaLabel="策略等级" value={grade} onChange={setGrade} options={GRADES.map((g) => ({ value: g, label: `${g} 级` }))} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">周期（月）</span>
              <input className="input w-full tabular-nums" value={intervalMonths} onChange={(e) => setIntervalMonths(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">延迟窗口（小时）</span>
              <input className="input w-full tabular-nums" value={delayHours} onChange={(e) => setDelayHours(e.target.value)} />
            </label>
            <label className="flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" className="checkbox size-3.5" checked={fingerprint} onChange={(e) => setFingerprint(e.target.checked)} />
              指纹变更即重评
            </label>
            <label className="flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" className="checkbox size-3.5" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
              启用
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={save.isPending} onClick={submit}>
            {save.isPending ? "保存中…" : "保存"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function ScheduleDialog({
  editing,
  nodes,
  onClose,
}: {
  editing: BatchScheduleItem | null;
  nodes: Array<{ node_id: string; name?: string }>;
  onClose: () => void;
}) {
  const create = useCreateBatchSchedule();
  const update = useUpdateBatchSchedule();
  const [name, setName] = useState(editing?.name ?? "");
  const [nodeId, setNodeId] = useState(editing?.node_id ?? "");
  const [filterText, setFilterText] = useState(JSON.stringify(editing?.filter ?? {}, null, 2));
  const [cron, setCron] = useState(editing?.cron ?? "0 9 * * *");
  const [scope, setScope] = useState<string[]>(editing?.scope ?? [...SCOPE_DIMS]);
  const [enabled, setEnabled] = useState(editing?.enabled ?? true);
  const pending = create.isPending || update.isPending;

  const submit = () => {
    if (!name.trim() || !cron.trim()) {
      toast.error("名称与 cron 必填");
      return;
    }
    let filter: Record<string, unknown>;
    try {
      filter = JSON.parse(filterText) as Record<string, unknown>;
    } catch {
      toast.error("筛选条件不是合法 JSON");
      return;
    }
    if (filter === null || typeof filter !== "object" || Array.isArray(filter)) {
      toast.error("筛选条件必须是 JSON 对象");
      return;
    }
    if (scope.length === 0) {
      toast.error("至少选择一个维度");
      return;
    }
    const body = {
      name: name.trim(),
      node_id: nodeId || undefined,
      filter,
      cron: cron.trim(),
      scope,
      enabled,
    };
    if (editing) {
      update.mutate(
        { id: editing.id, body },
        {
          onSuccess: () => {
            toast.success("排程已更新");
            onClose();
          },
          onError: (error) => toast.error(error instanceof Error ? error.message : "更新失败"),
        },
      );
    } else {
      create.mutate(body, {
        onSuccess: () => {
          toast.success("排程已创建");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "创建失败"),
      });
    }
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-sched-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-sched-title">
            {editing ? "编辑批量排程" : "新建批量排程"}
          </div>
          <div className="dialog-description">到点后按筛选条件生成评价任务，与手动发起的任务共用同一队列。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">名称 *</span>
              <input className="input w-full" value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">节点</span>
              <Select
                ariaLabel="排程节点"
                value={nodeId}
                onChange={setNodeId}
                options={[{ value: "", label: "全部节点" }, ...nodes.map((n) => ({ value: n.node_id, label: n.name ?? n.node_id }))]}
                width="w-full"
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">cron（五段式）*</span>
              <input className="input mono w-full" value={cron} onChange={(e) => setCron(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">筛选条件（JSON 对象）</span>
              <textarea className="input mono min-h-[80px] w-full" value={filterText} onChange={(e) => setFilterText(e.target.value)} spellCheck={false} />
            </label>
            <div className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">维度</span>
              <div className="flex flex-wrap gap-2">
                {SCOPE_DIMS.map((d) => {
                  const checked = scope.includes(d);
                  return (
                    <label key={d} className="flex items-center gap-1.5 text-[13px]">
                      <input
                        type="checkbox"
                        className="checkbox size-3.5"
                        checked={checked}
                        onChange={(e) => setScope(e.target.checked ? [...scope, d] : scope.filter((x) => x !== d))}
                      />
                      {dimLabel(d)}
                    </label>
                  );
                })}
              </div>
            </div>
            <label className="flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" className="checkbox size-3.5" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
              启用
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={pending} onClick={submit}>
            {pending ? "保存中…" : "保存"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function OpsSchedules() {
  const [schedulePage, setSchedulePage] = useState(1);
  const [policyDialog, setPolicyDialog] = useState<{ open: boolean; editing: ReevalPolicyItem | null }>({ open: false, editing: null });
  const [scheduleDialog, setScheduleDialog] = useState<{ open: boolean; editing: BatchScheduleItem | null }>({ open: false, editing: null });

  const policies = useReevalPolicies();
  const schedules = useBatchSchedules({ page: schedulePage, pageSize: PAGE_SIZE });
  const scheduleSummary = useBatchScheduleSummary();
  const nodes = useNodes({ page: 1, pageSize: 100 });
  const domainDict = useDictItems("domain");
  const domains = (domainDict.data?.items ?? []).map((d) => ({ code: d.item_code, label: d.item_label }));
  const savePolicy = useUpsertReevalPolicy();
  const updateSchedule = useUpdateBatchSchedule();
  const deleteSchedule = useDeleteBatchSchedule();
  const runSchedule = useRunBatchSchedule();

  const policyRows = policies.data ?? [];
  const scheduleRows = schedules.data?.items ?? [];
  const scheduleTotal = schedules.data?.total ?? 0;
  const nodeNames = new Map((nodes.data?.items ?? []).map((n) => [n.node_id, n.name ?? n.node_id]));

  const togglePolicy = (row: ReevalPolicyItem) => {
    savePolicy.mutate(
      {
        domain: row.domain ?? null,
        grade: row.grade as "A" | "B" | "C" | "D",
        interval_months: row.interval_months,
        fingerprint_change_reval: row.fingerprint_change_reval ?? true,
        reval_delay_hours: row.reval_delay_hours ?? 24,
        enabled: !row.enabled,
      },
      {
        onSuccess: () => toast.success(row.enabled ? "策略已停用" : "策略已启用"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "操作失败"),
      },
    );
  };

  const policyColumns: DataColumn<ReevalPolicyItem>[] = [
    { key: "domain", header: "领域", render: (row) => row.domain ?? <Pill tone="gray">通用</Pill> },
    { key: "grade", header: "等级", render: (row) => <Pill tone="info">{row.grade} 级</Pill> },
    { key: "interval", header: "周期（月）", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => row.interval_months },
    { key: "fingerprint", header: "指纹变更即重评", render: (row) => (row.fingerprint_change_reval ? <Pill tone="ok">是</Pill> : <Pill tone="gray">否</Pill>) },
    { key: "delay", header: "延迟窗口（小时）", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => row.reval_delay_hours ?? 24 },
    { key: "enabled", header: "启用", render: (row) => (row.enabled ? <Pill tone="ok">启用</Pill> : <Pill tone="gray">停用</Pill>) },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setPolicyDialog({ open: true, editing: row })}>
            编辑
          </button>
          <button type="button" className="btn btn-ghost btn-text" disabled={savePolicy.isPending} onClick={() => togglePolicy(row)}>
            {row.enabled ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
            {row.enabled ? "停用" : "启用"}
          </button>
        </div>
      ),
    },
  ];

  const scheduleColumns: DataColumn<BatchScheduleItem>[] = [
    {
      key: "name",
      header: "名称",
      render: (row) => (
        <div>
          <div className="font-medium">{row.name}</div>
          <div className="text-[11px] text-muted-foreground">{fmtDateTime(row.created_at)}</div>
        </div>
      ),
    },
    { key: "node", header: "节点", render: (row) => (row.node_id ? nodeNames.get(row.node_id) ?? row.node_id : "全部节点") },
    {
      key: "filter",
      header: "筛选条件",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <span className="mono block max-w-[220px] truncate text-[11px]" title={JSON.stringify(row.filter ?? {})}>
          {Object.keys(row.filter ?? {}).length === 0 ? "全部数据集" : JSON.stringify(row.filter)}
        </span>
      ),
    },
    { key: "cron", header: "cron", render: (row) => <span className="mono text-[12px]">{row.cron}</span> },
    {
      key: "scope",
      header: "维度",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="flex max-w-[160px] flex-wrap gap-1">
          {(row.scope ?? []).map((d) => (
            <Pill key={d} tone="gray">
              {d}
            </Pill>
          ))}
        </div>
      ),
    },
    { key: "enabled", header: "启用", render: (row) => (row.enabled ? <Pill tone="ok">启用</Pill> : <Pill tone="gray">停用</Pill>) },
    { key: "lastRun", header: "上次运行", className: "px-3 py-2 tabular-nums text-[11px]", render: (row) => fmtDateTime(row.last_run_at) },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setScheduleDialog({ open: true, editing: row })}>
            编辑
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text"
            disabled={updateSchedule.isPending}
            onClick={() =>
              updateSchedule.mutate(
                { id: row.id, body: { enabled: !row.enabled } },
                {
                  onSuccess: () => toast.success(row.enabled ? "排程已停用" : "排程已启用"),
                  onError: (error) => toast.error(error instanceof Error ? error.message : "操作失败"),
                },
              )
            }
          >
            {row.enabled ? "停用" : "启用"}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text"
            disabled={runSchedule.isPending}
            onClick={() =>
              runSchedule.mutate(row.id, {
                onSuccess: () => toast.success("批量任务已创建"),
                onError: (error) => toast.error(error instanceof Error ? error.message : "运行失败"),
              })
            }
          >
            立即运行
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text text-error-600"
            aria-label={`删除排程 ${row.name}`}
            title="删除排程"
            disabled={deleteSchedule.isPending}
            onClick={() => {
              if (!window.confirm(`确认删除排程「${row.name}」？`)) return;
              deleteSchedule.mutate(row.id, {
                onSuccess: () => toast.success("排程已删除"),
                onError: (error) => toast.error(error instanceof Error ? error.message : "删除失败"),
              });
            }}
          >
            <Trash2 className="size-3.5" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={CalendarClock}
        title="复评与排程"
        subtitle="运营 / 定期复评策略与批量评价排程"
        actions={
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setScheduleDialog({ open: true, editing: null })}>
            <Plus />
            新建排程
          </button>
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-[11px] text-muted-foreground">复评策略</div>
          <div className="mt-1 text-xl font-bold tabular-nums">{policyRows.length}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-[11px] text-muted-foreground">启用中的策略</div>
          <div className="mt-1 text-xl font-bold tabular-nums">{policyRows.filter((row) => row.enabled).length}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-[11px] text-muted-foreground">批量排程 / 启用</div>
          <div className="mt-1 text-xl font-bold tabular-nums">
            {scheduleSummary.data?.all ?? scheduleTotal} / {scheduleSummary.data?.enabled ?? 0}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-[11px] text-muted-foreground">最近一次排程执行</div>
          <div className="mt-1 text-[13px] font-semibold tabular-nums">
            {fmtDateTime(scheduleSummary.data?.last_run_at)}
          </div>
        </div>
      </div>

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">定期复评策略</div>
          <span className="text-[12px] text-muted-foreground">领域覆写优先于通用策略；同一领域同一等级只允许一条</span>
          <button type="button" className="btn btn-outline btn-sm ml-auto" onClick={() => setPolicyDialog({ open: true, editing: null })}>
            <Plus />
            新增策略
          </button>
        </div>
        <DataTable
          columns={policyColumns}
          rows={policyRows}
          loading={policies.isLoading}
          rowKey={(row) => String(row.id)}
          empty={
            policies.isError ? (
              <EmptyState icon={CalendarClock} title="复评策略加载失败" hint={policies.error instanceof Error ? policies.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={CalendarClock} title="暂无复评策略" hint="新增通用策略后，领域可按需覆写" />
            )
          }
        />
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">批量评价排程</div>
          <span className="text-[12px] text-muted-foreground">共 {scheduleTotal} 条</span>
          <button type="button" className="btn btn-outline btn-sm ml-auto" onClick={() => setScheduleDialog({ open: true, editing: null })}>
            <Plus />
            新建排程
          </button>
        </div>
        <DataTable
          columns={scheduleColumns}
          rows={scheduleRows}
          loading={schedules.isLoading}
          rowKey={(row) => String(row.id)}
          empty={
            schedules.isError ? (
              <EmptyState icon={CalendarClock} title="排程加载失败" hint={schedules.error instanceof Error ? schedules.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={CalendarClock} title="暂无批量排程" hint="新建排程后到点自动生成评价任务" />
            )
          }
          footer={<TablePagination page={schedulePage} pageSize={PAGE_SIZE} total={scheduleTotal} onPageChange={setSchedulePage} />}
        />
      </div>

      {policyDialog.open && (
        <PolicyDialog
          editing={policyDialog.editing}
          domains={domains}
          onClose={() => setPolicyDialog({ open: false, editing: null })}
        />
      )}
      {scheduleDialog.open && (
        <ScheduleDialog
          editing={scheduleDialog.editing}
          nodes={nodes.data?.items ?? []}
          onClose={() => setScheduleDialog({ open: false, editing: null })}
        />
      )}
    </div>
  );
}
