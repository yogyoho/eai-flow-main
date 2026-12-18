/**
 * P-13 训练与推理任务看板（原型 p-13-training-board.html）。
 *
 * 任务状态、GPU 占用与产物登记率来自后端；产物未登记指纹的模型不可被注册引用。
 */
import { Activity, Cpu, FileCheck2, FlaskConical, Plus, RefreshCw, RotateCcw, XCircle } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum, fmtPercent1 } from "@/lib/format";
import {
  useCancelTrainingJob,
  useCreateTrainingJob,
  useRegisterTrainingArtifact,
  useRetryTrainingJob,
  useTrainingJobs,
  useTrainingSummary,
} from "@/queries/aiops";
import type { TrainingJob } from "@/queries/aiops";

const PAGE_SIZE = 20;

const STATUS_INFO: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" | "info" }> = {
  queued: { label: "排队", tone: "warn" },
  running: { label: "运行中", tone: "info" },
  failed: { label: "失败", tone: "err" },
  completed: { label: "已完成", tone: "ok" },
  cancelled: { label: "已取消", tone: "gray" },
};

export function TrainingBoard() {
  const [page, setPage] = useState(1);
  const [jobType, setJobType] = useState("");
  const [status, setStatus] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [artifactJob, setArtifactJob] = useState<TrainingJob | null>(null);
  const [form, setForm] = useState({ model_ref: "mpformer-base@3.1.1", dataset_id: "urn:mat:ds:steel:0042", job_type: "train" as "train" | "inference", gpu_count: 8 });
  const [artifact, setArtifact] = useState({ uri: "", fingerprint: "", metrics: '{"val_mae": 0.081}' });
  const jobs = useTrainingJobs({ page, pageSize: PAGE_SIZE, jobType: jobType || undefined, status: status || undefined });
  const summary = useTrainingSummary();
  const create = useCreateTrainingJob();
  const retry = useRetryTrainingJob();
  const cancel = useCancelTrainingJob();
  const register = useRegisterTrainingArtifact();

  const doCreate = () => {
    create.mutate(
      {
        model_ref: form.model_ref.trim(),
        dataset_id: form.dataset_id.trim() || null,
        job_type: form.job_type,
        gpu_count: form.gpu_count,
      },
      {
        onSuccess: () => {
          toast.success("训练任务已提交，按 GPU 配额排队");
          setDialogOpen(false);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
      },
    );
  };

  const doRetry = (job: TrainingJob) => {
    retry.mutate(job.job_id, {
      onSuccess: () => toast.success("已按原快照重试"),
      onError: (error) => toast.error(error instanceof Error ? error.message : "重试失败"),
    });
  };

  const doCancel = (job: TrainingJob) => {
    cancel.mutate(job.job_id, {
      onSuccess: () => toast.success("任务已取消"),
      onError: (error) => toast.error(error instanceof Error ? error.message : "取消失败"),
    });
  };

  const doRegister = () => {
    if (!artifactJob) return;
    let metrics: Record<string, unknown> = {};
    try {
      metrics = JSON.parse(artifact.metrics) as Record<string, unknown>;
    } catch {
      toast.error("指标摘要必须是合法 JSON");
      return;
    }
    register.mutate(
      {
        jobId: artifactJob.job_id,
        artifactUri: artifact.uri.trim(),
        fingerprint: artifact.fingerprint.trim(),
        metrics,
      },
      {
        onSuccess: () => {
          toast.success("产物指纹已登记");
          setArtifactJob(null);
          setArtifact({ uri: "", fingerprint: "", metrics: '{"val_mae": 0.081}' });
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
      },
    );
  };

  const columns: DataColumn<TrainingJob>[] = [
    {
      key: "job",
      header: "任务",
      render: (row) => (
        <div>
          <div className="mono text-[12px] font-medium">{row.job_id}</div>
          <div className="text-[10px] text-muted-foreground">{fmtDateTime(row.submitted_at)}</div>
        </div>
      ),
    },
    { key: "type", header: "类型", render: (row) => <Pill tone="gray">{row.job_type === "train" ? "训练" : "推理"}</Pill> },
    {
      key: "model",
      header: "模型 / 数据集",
      render: (row) => (
        <div>
          <div className="mono text-[11px]">{row.model_ref}</div>
          <div className="truncate text-[10px] text-muted-foreground">{row.dataset_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => (
        <div>
          <Pill tone={(STATUS_INFO[row.status] ?? { tone: "gray" }).tone}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>
          {row.status === "running" && <div className="mt-1 h-1 w-20 overflow-hidden rounded-full bg-gray-150"><i className="block h-full rounded-full bg-main-500" style={{ width: `${row.progress}%` }} /></div>}
          {row.failure_reason && <div className="mt-1 max-w-[220px] truncate text-[10px] text-error-700" title={row.failure_reason}>{row.failure_reason}</div>}
        </div>
      ),
    },
    { key: "gpu", header: "GPU", render: (row) => <span className="tabular-nums">{row.gpu_count}</span> },
    { key: "duration", header: "耗时", render: (row) => (row.duration_minutes ? `${row.duration_minutes} min` : "—") },
    {
      key: "artifact",
      header: "产物指纹",
      render: (row) => (
        <span className="mono text-[11px]">{row.artifact_fingerprint ? short(row.artifact_fingerprint) : row.status === "completed" ? <Pill tone="warn">待登记</Pill> : "—"}</span>
      ),
    },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <div className="flex items-center gap-1">
          {row.status === "failed" && <button type="button" className="btn btn-ghost btn-text text-[12px]" disabled={retry.isPending} onClick={() => doRetry(row)}><RotateCcw className="size-3.5" />重试</button>}
          {(row.status === "queued" || row.status === "running") && <button type="button" className="btn btn-ghost btn-text text-[12px]" disabled={cancel.isPending} onClick={() => doCancel(row)}><XCircle className="size-3.5" />取消</button>}
          {row.status === "completed" && <button type="button" className="btn btn-ghost btn-text text-[12px]" onClick={() => { setArtifactJob(row); setArtifact({ uri: row.artifact_uri ?? "", fingerprint: row.artifact_fingerprint ?? "", metrics: JSON.stringify(row.metrics ?? {}, null, 0) }); }}><FileCheck2 className="size-3.5" />登记</button>}
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Cpu}
        title="训练与推理任务看板"
        extras={<Pill tone="gray">P-13</Pill>}
        subtitle="模型服务 / 任务队列 · GPU 配额 · 失败重试 · 产物指纹登记"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void jobs.refetch()}>
              <RefreshCw />
              刷新
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogOpen(true)}>
              <Plus />
              新建训练任务
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={Activity} tone="info" label="运行中" value={fmtNum(summary.data?.counts?.running)} />
        <StatCard icon={FlaskConical} tone="warn" label="排队" value={fmtNum(summary.data?.counts?.queued)} />
        <StatCard icon={Cpu} tone="main" label="GPU 占用" value={fmtNum(summary.data?.gpu_in_use)} />
        <StatCard icon={XCircle} tone={summary.data?.counts?.failed ? "err" : "ok"} label="失败" value={fmtNum(summary.data?.counts?.failed)} />
        <StatCard icon={FileCheck2} tone="ok" label="产物登记率" value={fmtPercent1(summary.data?.artifact_rate)} />
      </StatRow>

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card px-3 py-2">
        <Select ariaLabel="类型" value={jobType} onChange={(value) => { setJobType(value); setPage(1); }} options={[{ value: "", label: "全部类型" }, { value: "train", label: "训练" }, { value: "inference", label: "推理" }]} width="w-[120px]" />
        <Select ariaLabel="状态" value={status} onChange={(value) => { setStatus(value); setPage(1); }} options={[{ value: "", label: "全部状态" }, ...Object.entries(STATUS_INFO).map(([value, info]) => ({ value, label: info.label }))]} width="w-[120px]" />
        <span className="flex-1" />
        <span className="text-[11px] text-muted-foreground">按提交时间排序，运行中优先；排队任务在配额释放后启动</span>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2">
          <span className="text-sm font-semibold">任务队列</span>
          <span className="text-[11px] text-muted-foreground">产物未登记指纹的模型在下游模型选择器中不可见</span>
        </div>
        <DataTable
          columns={columns}
          rows={jobs.data?.items ?? []}
          loading={jobs.isLoading}
          rowKey={(row) => row.job_id}
          empty={<EmptyState icon={Cpu} title="暂无训练任务" hint="新建训练任务后在此查看队列与产物登记状态" />}
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={jobs.data?.total ?? 0} onPageChange={setPage} />}
        />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2">
            <span className="text-sm font-semibold">失败与重试</span>
            <Pill tone={summary.data?.failures?.length ? "err" : "ok"}>{summary.data?.failures?.length ?? 0} 条</Pill>
          </div>
          <div className="divide-y divide-border">
            {(summary.data?.failures ?? []).length === 0 ? (
              <div className="px-4 py-4 text-[12px] text-muted-foreground">暂无失败任务</div>
            ) : (
              summary.data?.failures.map((row) => (
                <div key={row.job_id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-[12px]">
                  <span className="mono">{row.job_id}</span>
                  <span className="min-w-0 flex-1 truncate text-muted-foreground" title={row.failure_reason ?? ""}>{row.failure_reason ?? "未记录原因"}</span>
                  <span className="text-muted-foreground">重试 {row.retry_count}</span>
                  <button type="button" className="btn btn-outline btn-sm" disabled={retry.isPending} onClick={() => doRetry(row)}>重试</button>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2 text-sm font-semibold">产物登记</div>
          <div className="space-y-2 p-4 text-[12px] leading-relaxed text-muted-foreground">
            <p>产物指纹是下游准入条件：训练完成后必须登记 <span className="mono">artifact.fingerprint</span>，否则模型注册与评估无法选择该产物。</p>
            <p>指纹为产物内容的 SHA-256，登记后不可修改；重训请新建任务。</p>
            <div className="rounded-md bg-gray-25 px-2 py-1.5">
              {summary.data?.note ?? "产物登记率来自已完成任务中有指纹的任务占比。"}
            </div>
          </div>
        </section>
      </div>

      {dialogOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">新建训练任务</div>
            <div className="grid gap-3 p-4 sm:grid-cols-2">
              <label className="text-[12px] sm:col-span-2">训练数据集<input className="input mt-1 w-full" value={form.dataset_id} onChange={(e) => setForm((prev) => ({ ...prev, dataset_id: e.target.value }))} placeholder="urn:mat:ds:steel:0042" /></label>
              <label className="text-[12px]">基础模型<input className="input mt-1 w-full" value={form.model_ref} onChange={(e) => setForm((prev) => ({ ...prev, model_ref: e.target.value }))} /></label>
              <label className="text-[12px]">类型<Select ariaLabel="类型" value={form.job_type} onChange={(value) => setForm((prev) => ({ ...prev, job_type: value as "train" | "inference" }))} options={[{ value: "train", label: "训练" }, { value: "inference", label: "推理" }]} width="w-full" /></label>
              <label className="text-[12px]">GPU 数量<input className="input mt-1 w-full" type="number" value={form.gpu_count} onChange={(e) => setForm((prev) => ({ ...prev, gpu_count: Number(e.target.value) }))} /></label>
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setDialogOpen(false)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={create.isPending} onClick={doCreate}>{create.isPending ? "提交中…" : "提交任务"}</button>
            </div>
          </div>
        </div>
      )}

      {artifactJob && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">登记产物指纹 · {artifactJob.job_id}</div>
            <div className="grid gap-3 p-4">
              <label className="text-[12px]">产物路径 *<input className="input mt-1 w-full" value={artifact.uri} onChange={(e) => setArtifact((prev) => ({ ...prev, uri: e.target.value }))} placeholder="s3://models/mpformer-base/3.1.0" /></label>
              <label className="text-[12px]">产物指纹 *<input className="input mt-1 w-full" value={artifact.fingerprint} onChange={(e) => setArtifact((prev) => ({ ...prev, fingerprint: e.target.value }))} placeholder="sha256:..." /></label>
              <label className="text-[12px]">指标摘要 JSON<textarea className="input mt-1 min-h-[80px] w-full font-mono text-[11px]" value={artifact.metrics} onChange={(e) => setArtifact((prev) => ({ ...prev, metrics: e.target.value }))} /></label>
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setArtifactJob(null)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={register.isPending} onClick={doRegister}>{register.isPending ? "登记中…" : "登记"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function short(value: string): string {
  return value.length > 18 ? `${value.slice(0, 12)}…${value.slice(-4)}` : value;
}
