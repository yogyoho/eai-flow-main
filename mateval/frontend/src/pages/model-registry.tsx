/**
 * P-27 模型注册与评估（照原型 p-27-model-registry.html）。
 *
 * ECE ≤ 0.08 → 主用；否则只能辅助，且不能手工提升为​​主用。版本与产物指纹不可重复。
 */
import { BadgeCheck, Box, Calculator, Plus, ShieldCheck, TrendingUp, TriangleAlert, X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useCreateModel,
  useEvaluateModel,
  useModel,
  useModelStats,
  useModels,
  usePublishModel,
  useRetireModel,
} from "@/queries/models";
import type { ModelItem } from "@/queries/models";

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  draft: { label: "草稿", tone: "gray" },
  evaluated: { label: "已评估", tone: "info" },
  published: { label: "已发布", tone: "ok" },
  retired: { label: "已退役", tone: "gray" },
};

interface RegisterForm {
  modelId: string;
  version: string;
  name: string;
  kind: string;
  trainingJobRef: string;
  testSplitId: string;
  artifactUri: string;
  artifactDigest: string;
  mae: string;
  accuracy: string;
  f1: string;
  auc: string;
}

const EMPTY_REGISTER: RegisterForm = {
  modelId: "",
  version: "",
  name: "",
  kind: "Transformer",
  trainingJobRef: "",
  testSplitId: "split-strength-2026Q4-test",
  artifactUri: "",
  artifactDigest: "",
  mae: "",
  accuracy: "",
  f1: "",
  auc: "",
};

function RegisterDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateModel();
  const [form, setForm] = useState<RegisterForm>(EMPTY_REGISTER);
  const set = <K extends keyof RegisterForm>(key: K, value: RegisterForm[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-model-register">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-model-register">
            注册模型
          </div>
          <div className="dialog-description">版本不可覆盖；同一产物指纹不可重复注册。发布前必须完成留出测试评估。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">模型标识 *</span>
              <input className="input mono w-full" placeholder="mpformer-base" value={form.modelId} onChange={(e) => set("modelId", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">版本 *</span>
              <input className="input mono w-full" placeholder="v3.1.1" value={form.version} onChange={(e) => set("version", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">名称 *</span>
              <input className="input w-full" value={form.name} onChange={(e) => set("name", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">架构</span>
              <input className="input w-full" value={form.kind} onChange={(e) => set("kind", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">训练任务</span>
              <input className="input mono w-full" placeholder="tr-2026-1201" value={form.trainingJobRef} onChange={(e) => set("trainingJobRef", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">独立测试集</span>
              <input className="input mono w-full" value={form.testSplitId} onChange={(e) => set("testSplitId", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">产物指纹 *（sha256:&lt;64 hex&gt;）</span>
              <input className="input mono w-full" value={form.artifactDigest} onChange={(e) => set("artifactDigest", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">产物地址</span>
              <input className="input mono w-full" value={form.artifactUri} onChange={(e) => set("artifactUri", e.target.value)} />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {(
              [
                ["mae", "MAE"],
                ["accuracy", "准确率"],
                ["f1", "F1"],
                ["auc", "AUC"],
              ] as const
            ).map(([key, label]) => (
              <label key={key} className="space-y-1">
                <span className="label text-[11px]">{label}</span>
                <input className="input h-7 w-full tabular-nums" value={form[key]} onChange={(e) => set(key, e.target.value)} />
              </label>
            ))}
          </div>
          <div className="alert-bar alert-bar-info !mb-0">
            <ShieldCheck className="size-4" />
            <span>注册后为草稿；留出测试评估写入 ECE / Brier / 规则一致率并决定使用模式。</span>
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
              if (!form.modelId.trim() || !form.version.trim() || !form.name.trim() || !form.artifactDigest.trim()) {
                toast.error("模型标识、版本、名称与产物指纹必填");
                return;
              }
              if (!/^sha256:[0-9a-f]{64}$/.test(form.artifactDigest.trim())) {
                toast.error("产物指纹格式应为 sha256:<64 hex>");
                return;
              }
              const metrics: Record<string, number> = {};
              for (const key of ["mae", "accuracy", "f1", "auc"] as const) {
                if (form[key].trim() !== "") metrics[key] = Number(form[key]);
              }
              create.mutate(
                {
                  model_id: form.modelId.trim(),
                  version: form.version.trim(),
                  name: form.name.trim(),
                  kind: form.kind.trim() || null,
                  training_job_ref: form.trainingJobRef.trim() || null,
                  test_split_id: form.testSplitId.trim() || null,
                  artifact_uri: form.artifactUri.trim() || null,
                  artifact_digest: form.artifactDigest.trim(),
                  metrics,
                },
                {
                  onSuccess: () => {
                    toast.success("模型已注册（草稿）");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "注册失败"),
                },
              );
            }}
          >
            <Plus className="size-3.5" />
            注册
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function EvaluateDialog({ model, onClose }: { model: ModelItem; onClose: () => void }) {
  const evaluate = useEvaluateModel();
  const [ece, setEce] = useState("");
  const [brier, setBrier] = useState("");
  const [rule, setRule] = useState("");
  const [mae, setMae] = useState("");
  const [accuracy, setAccuracy] = useState("");
  const [f1, setF1] = useState("");
  const [auc, setAuc] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-model-eval">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-model-eval">
            发起评估
          </div>
          <div className="dialog-description">
            <span className="mono">{model.model_id}</span> {model.version} · ECE ≤ 0.08 才可主用
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid grid-cols-3 gap-2">
            <label className="space-y-1">
              <span className="label text-[11px]">ECE *</span>
              <input className="input h-7 w-full tabular-nums" value={ece} onChange={(e) => setEce(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="label text-[11px]">Brier</span>
              <input className="input h-7 w-full tabular-nums" value={brier} onChange={(e) => setBrier(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="label text-[11px]">规则一致率</span>
              <input className="input h-7 w-full tabular-nums" value={rule} onChange={(e) => setRule(e.target.value)} />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {(
              [
                [mae, setMae, "MAE"],
                [accuracy, setAccuracy, "准确率"],
                [f1, setF1, "F1"],
                [auc, setAuc, "AUC"],
              ] as const
            ).map(([value, setter, label]) => (
              <label key={label} className="space-y-1">
                <span className="label text-[11px]">{label}</span>
                <input className="input h-7 w-full tabular-nums" value={value} onChange={(e) => setter(e.target.value)} />
              </label>
            ))}
          </div>
          <div className="alert-bar alert-bar-warn !mb-0">
            <TriangleAlert className="size-4" />
            <span>ECE &gt; 0.08 时系统自动置为辅助模式，且不能手工提升为主用。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={evaluate.isPending}
            onClick={() => {
              const eceNum = Number(ece);
              if (!Number.isFinite(eceNum) || eceNum < 0 || eceNum > 1) {
                toast.error("ECE 必须在 0–1 之间");
                return;
              }
              const metrics: Record<string, number> = {};
              for (const [value, key] of [
                [mae, "mae"],
                [accuracy, "accuracy"],
                [f1, "f1"],
                [auc, "auc"],
              ] as const) {
                if (value.trim() !== "") metrics[key] = Number(value);
              }
              evaluate.mutate(
                {
                  modelId: model.model_id,
                  version: model.version,
                  body: {
                    ece: eceNum,
                    brier: brier.trim() === "" ? null : Number(brier),
                    rule_consistency: rule.trim() === "" ? null : Number(rule),
                    metrics,
                  },
                },
                {
                  onSuccess: (data) => {
                    toast.success(
                      `评估完成：${data.usage_mode === "primary" ? "主用" : "辅助"}模式（ECE ${fmtNum(data.ece)}）`,
                    );
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "评估失败"),
                },
              );
            }}
          >
            写入评估
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ModelRegistry() {
  const { can } = usePermissions();
  const [usageMode, setUsageMode] = useState("");
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [selected, setSelected] = useState("");
  const [registerOpen, setRegisterOpen] = useState(false);
  const [evalTarget, setEvalTarget] = useState<ModelItem | null>(null);

  const list = useModels({ page: 1, pageSize: 100, usageMode: usageMode || undefined, status: status || undefined, keyword: keyword || undefined });
  const stats = useModelStats();
  const rows = list.data?.items ?? [];

  useEffect(() => {
    if (selected) return;
    const first = rows[0];
    if (first) setSelected(`${first.model_id}@${first.version}`);
  }, [rows, selected]);

  const split = selected.indexOf("@");
  const focusId = split > 0 ? selected.slice(0, split) : "";
  const focusVersion = split > 0 ? selected.slice(split + 1) : "";
  const detail = useModel(focusId || undefined, focusVersion || undefined);
  const focus = detail.data ?? rows.find((row) => `${row.model_id}@${row.version}` === selected) ?? null;
  const latestEval = focus?.evals?.[0] ?? null;

  const publish = usePublishModel();
  const retire = useRetireModel();

  const fail = (error: unknown, fallback: string) => toast.error(error instanceof Error ? error.message : fallback);

  const columns: DataColumn<ModelItem>[] = [
    {
      key: "model",
      header: "模型",
      render: (row) => (
        <button type="button" className="text-left" onClick={() => setSelected(`${row.model_id}@${row.version}`)}>
          <div className="font-medium hover:text-main-600">{row.name}</div>
          <div className="mono text-[11px] text-gray-500">
            {row.model_id} · {row.version}
          </div>
        </button>
      ),
    },
    { key: "kind", header: "架构", render: (row) => row.kind ?? "—" },
    { key: "job", header: "训练任务", render: (row) => <span className="mono text-[11px]">{row.training_job_ref ?? "—"}</span> },
    { key: "digest", header: "产物指纹", render: (row) => <span className="mono text-[11px]">{row.artifact_digest.slice(-8)}</span> },
    {
      key: "ece",
      header: "ECE",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (
        <span className={row.ece != null ? (row.ece <= 0.08 ? "text-success-700" : "text-error-700") : "text-muted-foreground"}>
          {row.ece != null ? fmtNum(row.ece) : "—"}
        </span>
      ),
    },
    { key: "brier", header: "Brier", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => (row.brier != null ? fmtNum(row.brier) : "—") },
    {
      key: "rule",
      header: "规则一致率",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (row.rule_consistency != null ? fmtPercent(row.rule_consistency) : "—"),
    },
    {
      key: "mode",
      header: "使用模式",
      render: (row) => (
        <Pill tone={row.usage_mode === "primary" ? "ok" : "warn"}>
          {row.usage_mode === "primary" ? "主用" : row.ece != null ? "辅助（校准未达标）" : "辅助"}
        </Pill>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={STATUS_INFO[row.status]?.tone ?? "gray"}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>,
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          {["draft", "evaluated"].includes(row.status) && can("mateval:config") && (
            <button type="button" className="btn btn-ghost btn-text" onClick={() => setEvalTarget(row)}>
              {row.status === "evaluated" ? "复评" : "评估"}
            </button>
          )}
          {row.status === "evaluated" && can("mateval:approve") && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() =>
                publish.mutate(
                  { modelId: row.model_id, version: row.version },
                  { onSuccess: () => toast.success("模型已发布"), onError: (error) => fail(error, "发布失败") },
                )
              }
            >
              发布
            </button>
          )}
          {row.status === "published" && can("mateval:approve") && (
            <button
              type="button"
              className="btn btn-ghost btn-text text-error-600"
              onClick={() => {
                const reason = window.prompt("退役理由（必填）", "");
                if (!reason?.trim()) return;
                retire.mutate(
                  { modelId: row.model_id, version: row.version, reason: reason.trim() },
                  { onSuccess: () => toast.success("模型已退役"), onError: (error) => fail(error, "退役失败") },
                );
              }}
            >
              退役
            </button>
          )}
        </div>
      ),
    },
  ];

  const thresholds = stats.data?.thresholds;

  return (
    <div className="p-5">
      <PageHeader
        icon={Box}
        title="模型注册与评估"
        subtitle="模型服务 / 留出测试 · ECE / Brier 校准 · 规则一致率 · 校准未达标的模型只能以辅助模式使用"
        extras={<Pill tone="gray">P-27</Pill>}
        actions={
          can("mateval:config") ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setRegisterOpen(true)}>
              <Plus />
              注册模型
            </button>
          ) : null
        }
      />

      <StatRow>
        <StatCard icon={Box} tone="main" label="已注册模型版本" value={stats.data?.all ?? 0} />
        <StatCard icon={BadgeCheck} tone="ok" label={`校准达标（ECE ≤ ${thresholds?.ece_max ?? 0.08}）`} value={stats.data?.calibrated ?? 0} />
        <StatCard icon={TriangleAlert} tone="warn" label="校准未达标" value={stats.data?.uncalibrated ?? 0} />
        <StatCard icon={ShieldCheck} tone="gray" label="仅辅助模式可用" value={stats.data?.by_mode.assistant ?? 0} />
        <StatCard icon={Calculator} tone="info" label="主用 / 辅助判定阈值" value={`${thresholds?.primary ?? 0.5} / ${thresholds?.assistant ?? 0.65}`} />
      </StatRow>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">使用模式：</span>
          <Select
            ariaLabel="使用模式"
            value={usageMode}
            onChange={setUsageMode}
            options={[
              { value: "", label: "全部" },
              { value: "primary", label: "主用" },
              { value: "assistant", label: "辅助" },
            ]}
            width="w-[110px]"
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="模型状态"
            value={status}
            onChange={setStatus}
            options={[
              { value: "", label: "全部" },
              { value: "draft", label: "草稿" },
              { value: "evaluated", label: "已评估" },
              { value: "published", label: "已发布" },
              { value: "retired", label: "已退役" },
            ]}
            width="w-[110px]"
          />
          <input
            className="input w-[220px]"
            placeholder="模型名 / 版本 / 指纹"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
          <span className="flex-1" />
          <Pill tone="gray">{(list.data?.total ?? 0)} 个版本</Pill>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          判定阈值随使用模式联动；切换模式需审批，不能手动把未达标模型提升为主用。
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
              <Box className="size-4 text-main-600" />
              <div className="text-[13px] font-semibold">模型版本</div>
              <span className="text-[12px] text-muted-foreground">版本不可覆盖，同一指纹不可重复注册</span>
              <span className="flex-1" />
              <Pill tone="gray">{list.data?.total ?? 0} 个版本</Pill>
            </div>
            <DataTable
              columns={columns}
              rows={rows}
              loading={list.isLoading}
              rowKey={(row) => `${row.model_id}@${row.version}`}
              empty={
                list.isError ? (
                  <EmptyState
                    icon={TriangleAlert}
                    title="模型版本加载失败"
                    hint={list.error instanceof Error ? list.error.message : "请稍后重试或检查权限。"}
                  />
                ) : (
                  <EmptyState icon={Box} title="暂无模型" hint="注册模型并完成留出测试评估后发布。" />
                )
              }
            />
            <div className="flex items-start gap-2 border-t border-border bg-gray-25 px-4 py-2 text-[11px] leading-4 text-muted-foreground">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
              <span>ECE &gt; 0.08 的模型只能以「辅助」模式参与，不可手动提升为主用；规则一致率 &lt; 90% 时需人工复核全部输出。</span>
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <TrendingUp className="size-4 text-main-600" />
              <span className="text-sm font-semibold">留出测试结果</span>
              <span className="text-[11px] text-muted-foreground">
                {focus ? `${focus.model_id}@${focus.version} · ${latestEval?.test_split_id ?? focus.test_split_id ?? "—"}` : "未选择模型"}
              </span>
              <span className="flex-1" />
              <Pill tone={latestEval ? (latestEval.passed ? "ok" : "warn") : "gray"}>{latestEval ? (latestEval.passed ? "校准达标" : "校准未达标") : "暂无评估"}</Pill>
            </div>
            <div className="p-4">
              {latestEval ? (
                <>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {Object.entries(latestEval.metrics ?? {}).slice(0, 4).map(([key, value]) => (
                      <div key={key} className="rounded-lg border border-border bg-gray-25 p-2.5">
                        <div className="text-[11px] text-muted-foreground">{key.toUpperCase()}</div>
                        <div className="text-base font-semibold tabular-nums text-gray-800">{fmtNum(value)}</div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 grid gap-4 md:grid-cols-3">
                    <div>
                      <div className="text-[11px] text-muted-foreground">ECE</div>
                      <div className={`text-lg font-semibold tabular-nums ${(latestEval.ece ?? 1) <= 0.08 ? "text-success-700" : "text-error-700"}`}>
                        {fmtNum(latestEval.ece)}
                      </div>
                    </div>
                    <div>
                      <div className="text-[11px] text-muted-foreground">Brier</div>
                      <div className="text-lg font-semibold tabular-nums">{fmtNum(latestEval.brier)}</div>
                    </div>
                    <div>
                      <div className="text-[11px] text-muted-foreground">规则一致率</div>
                      <div className={`text-lg font-semibold tabular-nums ${(latestEval.rule_consistency ?? 1) < 0.9 ? "text-warn-700" : ""}`}>
                        {latestEval.rule_consistency != null ? fmtPercent(latestEval.rule_consistency) : "—"}
                      </div>
                    </div>
                  </div>
                </>
              ) : (
                <EmptyState icon={TrendingUp} title="暂无留出测试结果" hint="选择模型并发起评估后在此展示 ECE / Brier / 规则一致率。" />
              )}
            </div>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">阈值说明</span>
              <Pill tone="warn" className="ml-auto">
                强制
              </Pill>
            </div>
            <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
              <dt>主用上限</dt>
              <dd className="tabular-nums">ECE ≤ {thresholds?.ece_max ?? 0.08}</dd>
              <dt>规则复核线</dt>
              <dd className="tabular-nums">一致率 ≥ {fmtPercent(thresholds?.rule_review_min ?? 0.9)}</dd>
              <dt>判定阈值</dt>
              <dd className="tabular-nums">
                {thresholds?.primary ?? 0.5} / {thresholds?.assistant ?? 0.65}
              </dd>
              <dt>版本策略</dt>
              <dd>不可覆盖，升级需新版本</dd>
            </dl>
            <div className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
              未登记产物指纹的模型不出现在下游选择器；发布后冻结，重训需升版。
            </div>
          </div>

          {focus && (
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">评估记录</div>
              {(focus.evals ?? []).length === 0 ? (
                <div className="text-[12px] text-muted-foreground">暂无评估。</div>
              ) : (
                <div className="space-y-2 text-[12px]">
                  {(focus.evals ?? []).slice(0, 5).map((item) => (
                    <div key={item.eval_id} className="flex items-center gap-2 border-b border-border pb-2 last:border-0 last:pb-0">
                      <span className="mono text-[11px] text-muted-foreground">{fmtDateTime(item.evaluated_at)}</span>
                      <span className="flex-1" />
                      <span className="tabular-nums">ECE {fmtNum(item.ece)}</span>
                      <Pill tone={item.passed ? "ok" : "warn"}>{item.passed ? "达标" : "未达标"}</Pill>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="alert-bar alert-bar-warn !mb-0">
            <TriangleAlert className="size-4" />
            <span>校准未达标的模型只能以辅助模式参与；切换使用模式需审批，不能手工提升。</span>
          </div>
        </aside>
      </div>

      {registerOpen && <RegisterDialog onClose={() => setRegisterOpen(false)} />}
      {evalTarget && <EvaluateDialog model={evalTarget} onClose={() => setEvalTarget(null)} />}
    </div>
  );
}
