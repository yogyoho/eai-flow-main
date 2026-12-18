/**
 * P-24 四臂对照实验列表与新建（照原型 p-24-benchmark-config.html）。
 *
 * 四要素：参考模型 / 独立测试集 / 训练流程 / 预算；四臂：before / after / same_size_ctrl / quality_ctrl。
 */
import { CheckCircle2, FlaskConical, Plus, Play, Repeat2, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDatasets } from "@/queries/datasets";
import {
  useBenchmarkRuns,
  useCreateBenchmarkRun,
  useRecheckBenchmarkRun,
  useStartBenchmarkRun,
} from "@/queries/value-chain";
import type { BenchmarkRun } from "@/queries/value-chain";

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  draft: { label: "草稿", tone: "gray" },
  checked: { label: "预检通过", tone: "ok" },
  running: { label: "运行中", tone: "info" },
  completed: { label: "已完成", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
};

const ARM_DEFS = [
  { key: "before", label: "before", hint: "基线（不含目标数据集）" },
  { key: "after", label: "after", hint: "加入目标数据集" },
  { key: "same_size_ctrl", label: "same_size_ctrl", hint: "同样本量对照（净贡献基准）" },
  { key: "quality_ctrl", label: "quality_ctrl", hint: "同量低质量数据对照" },
];

interface CreateForm {
  datasetId: string;
  referenceModel: string;
  testSplitId: string;
  testSplitFrozen: boolean;
  testSplitNote: string;
  trainPipeline: string;
  gpuHours: string;
  hours: string;
  cost: string;
  sampleSize: string;
  beforeSize: string;
  enabledArms: string[];
  repeatCnt: string;
  randomSeed: string;
  metrics: string;
}

const INITIAL: CreateForm = {
  datasetId: "",
  referenceModel: "mpformer-base@3.1.0",
  testSplitId: "",
  testSplitFrozen: false,
  testSplitNote: "",
  trainPipeline: "trainpipe-strength@2.4",
  gpuHours: "48",
  hours: "6",
  cost: "1800",
  sampleSize: "5000",
  beforeSize: "5000",
  enabledArms: ARM_DEFS.map((arm) => arm.key),
  repeatCnt: "5",
  randomSeed: "20261215",
  metrics: "MAE / 准确率 / F1 / 方差 / 空白格覆盖",
};

function CreateDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (run: BenchmarkRun) => void }) {
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const create = useCreateBenchmarkRun();
  const [form, setForm] = useState<CreateForm>(INITIAL);
  const set = <K extends keyof CreateForm>(key: K, value: CreateForm[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-bench-new">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-bench-new">
            新建对照实验组
          </div>
          <div className="dialog-description">四要素强制约束；四臂同模型、同预算、同种子。提交前由服务端运行一致性预检。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">数据集 *</span>
              <input
                className="input mono w-full"
                list="bench-dataset-options"
                placeholder="urn:mat:ds:..."
                value={form.datasetId}
                onChange={(event) => set("datasetId", event.target.value)}
              />
              <datalist id="bench-dataset-options">
                {(datasets.data?.items ?? []).map((item) => (
                  <option key={item.dataset_id} value={item.dataset_id}>
                    {item.title ?? item.dataset_id}
                  </option>
                ))}
              </datalist>
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">参考模型 *（四臂同模型）</span>
              <input className="input mono w-full" value={form.referenceModel} onChange={(event) => set("referenceModel", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">训练流程 *（禁止 latest）</span>
              <input className="input mono w-full" value={form.trainPipeline} onChange={(event) => set("trainPipeline", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">独立测试集 *</span>
              <input className="input mono w-full" placeholder="split-strength-2026Q4-test" value={form.testSplitId} onChange={(event) => set("testSplitId", event.target.value)} />
            </label>
            <div className="space-y-1.5">
              <span className="label text-[13px]">测试集冻结</span>
              <label className="flex h-8 items-center gap-2 text-[13px]">
                <input
                  type="checkbox"
                  className="checkbox size-3.5"
                  checked={form.testSplitFrozen}
                  onChange={(event) => set("testSplitFrozen", event.target.checked)}
                />
                已冻结（P-08 冻结证明）
              </label>
            </div>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">冻结说明</span>
              <input className="input w-full" placeholder="冻结证明号 / 泄漏校验结论" value={form.testSplitNote} onChange={(event) => set("testSplitNote", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">总 GPU·h</span>
              <input className="input tabular-nums w-full" value={form.gpuHours} onChange={(event) => set("gpuHours", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">总时长 (h)</span>
              <input className="input tabular-nums w-full" value={form.hours} onChange={(event) => set("hours", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">费用上限 (元)</span>
              <input className="input tabular-nums w-full" value={form.cost} onChange={(event) => set("cost", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">after 样本数</span>
              <input className="input tabular-nums w-full" value={form.sampleSize} onChange={(event) => set("sampleSize", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">before 样本数</span>
              <input className="input tabular-nums w-full" value={form.beforeSize} onChange={(event) => set("beforeSize", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">随机种子（四臂一致）</span>
              <input className="input mono w-full" value={form.randomSeed} onChange={(event) => set("randomSeed", event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">重复次数（≥3 才算已验证）</span>
              <input className="input tabular-nums w-full" value={form.repeatCnt} onChange={(event) => set("repeatCnt", event.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">评测指标</span>
              <input className="input w-full" value={form.metrics} onChange={(event) => set("metrics", event.target.value)} />
            </label>
          </div>

          <div className="space-y-2">
            <div className="text-[13px] font-semibold">实验臂</div>
            {ARM_DEFS.map((arm) => (
              <label key={arm.key} className="flex items-start gap-2 rounded-lg border border-border bg-gray-25 px-3 py-2 text-[13px]">
                <input
                  type="checkbox"
                  className="checkbox mt-0.5 size-3.5"
                  checked={form.enabledArms.includes(arm.key)}
                  onChange={(event) =>
                    set(
                      "enabledArms",
                      event.target.checked
                        ? [...form.enabledArms, arm.key]
                        : form.enabledArms.filter((item) => item !== arm.key),
                    )
                  }
                />
                <span>
                  <span className="mono font-semibold">{arm.label}</span> · {arm.hint}
                </span>
              </label>
            ))}
          </div>
          <div className="alert-bar alert-bar-warn !mb-0">
            <FlaskConical className="size-4" />
            <span>四臂缺一不可；缺臂时实验保持草稿，不能提交运行。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={create.isPending}
            onClick={() => {
              if (!form.datasetId.trim() || !form.testSplitId.trim()) {
                toast.error("数据集与独立测试集必填");
                return;
              }
              const size = Number(form.sampleSize) || 0;
              const beforeSize = Number(form.beforeSize) || size;
              const arms: Record<string, { sample_size: number }> = {};
              for (const arm of ARM_DEFS) {
                if (!form.enabledArms.includes(arm.key)) continue;
                arms[arm.key] = { sample_size: arm.key === "before" ? beforeSize : size };
              }
              create.mutate(
                {
                  dataset_id: form.datasetId.trim(),
                  scenario: "training",
                  reference_model: form.referenceModel.trim(),
                  test_split_id: form.testSplitId.trim(),
                  test_split_frozen: form.testSplitFrozen,
                  test_split_note: form.testSplitNote.trim() || null,
                  train_pipeline: form.trainPipeline.trim(),
                  budget: {
                    gpu_h: Number(form.gpuHours) || 0,
                    hours: Number(form.hours) || 0,
                    cost: Number(form.cost) || 0,
                  },
                  arms,
                  repeat_cnt: Number(form.repeatCnt) || 1,
                  random_seed: form.randomSeed.trim(),
                  metrics: form.metrics
                    .split(/[\/、,，]/)
                    .map((item) => item.trim())
                    .filter(Boolean),
                },
                {
                  onSuccess: (run) => {
                    if (run.check_result?.passed) {
                      toast.success("实验已创建，一致性预检通过");
                    } else {
                      toast.warning("实验已创建，但一致性预检未通过，请补齐缺失项");
                    }
                    onCreated(run);
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "创建失败"),
                },
              );
            }}
          >
            <Plus className="size-3.5" />
            创建实验组
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ValueBenchmarks() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [status, setStatus] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const list = useBenchmarkRuns({ page: 1, pageSize: 100, status: status || undefined });
  const recheck = useRecheckBenchmarkRun();
  const start = useStartBenchmarkRun();

  const rows = list.data?.items ?? [];

  const columns: DataColumn<BenchmarkRun>[] = [
    {
      key: "id",
      header: "实验组",
      render: (row) => (
        <button type="button" className="mono text-left text-[12px] font-medium hover:text-main-600" onClick={() => navigate(`/value/benchmarks/${row.benchmark_id}`)}>
          {row.benchmark_id}
        </button>
      ),
    },
    { key: "dataset", header: "数据集", render: (row) => <span className="mono text-[11px]">{row.dataset_id}</span> },
    { key: "model", header: "参考模型", render: (row) => <span className="mono text-[11px]">{row.reference_model}</span> },
    { key: "repeat", header: "重复", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => row.repeat_cnt },
    {
      key: "precheck",
      header: "预检",
      render: (row) => (
        <Pill tone={row.check_result?.passed ? "ok" : "err"}>{row.check_result?.passed ? "通过" : "未通过"}</Pill>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={STATUS_INFO[row.status]?.tone ?? "gray"}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>,
    },
    { key: "created", header: "创建时间", render: (row) => <span className="mono text-[11px] text-gray-500">{fmtDateTime(row.created_at)}</span> },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => navigate(`/value/benchmarks/${row.benchmark_id}`)}>
            详情
          </button>
          {row.status === "draft" && can("mateval:value") && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() =>
                recheck.mutate(row.benchmark_id, {
                  onSuccess: (data) => toast[data.check_result?.passed ? "success" : "warning"]("一致性预检已重跑"),
                  onError: (error) => toast.error(error instanceof Error ? error.message : "校验失败"),
                })
              }
            >
              <ShieldCheck className="size-3.5" />
              校验
            </button>
          )}
          {row.status === "checked" && can("mateval:value") && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() =>
                start.mutate(row.benchmark_id, {
                  onSuccess: () => toast.success("实验已提交运行"),
                  onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
                })
              }
            >
              <Play className="size-3.5" />
              提交
            </button>
          )}
        </div>
      ),
    },
  ];

  const failed = rows.filter((row) => row.check_result && row.check_result.passed === false).length;
  const completed = rows.filter((row) => row.status === "completed").length;
  const repeated = rows.filter((row) => (row.repeat_cnt ?? 0) >= 3).length;

  return (
    <div className="p-5">
      <PageHeader
        icon={FlaskConical}
        title="四臂对照实验"
        subtitle="价值评估 / 四要素强制约束，四臂同模型、同预算、同种子 · 净贡献 = after − same_size_ctrl"
        extras={<Pill tone="gray">P-24</Pill>}
        actions={
          can("mateval:value") ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
              <Plus />
              新建实验组
            </button>
          ) : null
        }
      />

      {failed > 0 && (
        <div className="alert-bar alert-bar-err mb-4">
          <ShieldCheck className="size-4" />
          <span>
            <b>{failed} 个实验组一致性预检未通过</b>：补齐缺失臂或冻结测试集后才能提交运行。
          </span>
        </div>
      )}

      <StatRow>
        <StatCard icon={FlaskConical} tone="main" label="实验组" value={list.data?.total ?? rows.length} />
        <StatCard icon={ShieldCheck} tone={failed > 0 ? "err" : "ok"} label="预检未通过" value={failed} />
        <StatCard icon={CheckCircle2} tone="ok" label="已完成" value={completed} />
        <StatCard icon={Repeat2} tone="info" label="重复 ≥ 3" value={repeated} />
      </StatRow>
      <div className="mb-2 text-[11px] text-muted-foreground">统计基于当前状态筛选的 {rows.length} 个实验组；重复次数 ≥ 3 才进入已验证口径。</div>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="实验状态"
            value={status}
            onChange={setStatus}
            options={[
              { value: "", label: "全部状态" },
              { value: "draft", label: "草稿" },
              { value: "checked", label: "预检通过" },
              { value: "running", label: "运行中" },
              { value: "completed", label: "已完成" },
            ]}
            width="w-[130px]"
          />
          <span className="flex-1" />
          <Pill tone="gray">共 {list.data?.total ?? 0} 个</Pill>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          重复次数 &lt; 3 时只显示「预期价值」，不进入已验证口径；CI 跨 0 只能「增益不确定」。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <FlaskConical className="size-4 text-main-600" />
          <span className="text-[13px] font-semibold">实验组清单</span>
          <span className="text-[12px] text-muted-foreground">四臂缺一不得写贡献</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={list.isLoading}
          rowKey={(row) => row.benchmark_id}
          empty={
            list.isError ? (
              <EmptyState icon={FlaskConical} title="实验加载失败" hint={list.error instanceof Error ? list.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={FlaskConical} title="暂无对照实验" hint="新建实验组并完成四臂配置后提交运行。" />
            )
          }
        />
      </div>

      {createOpen && (
        <CreateDialog
          onClose={() => setCreateOpen(false)}
          onCreated={(run) => {
            setCreateOpen(false);
            navigate(`/value/benchmarks/${run.benchmark_id}`);
          }}
        />
      )}
    </div>
  );
}
