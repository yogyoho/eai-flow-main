/**
 * P-20 抽样方案配置（照原型 p-20-sampling-plan.html）。
 *
 * 样本量、分层分配与告警全部取服务端 /preview 结果；页面只负责编辑参数。
 * 未发布方案不能被评价任务引用；发布后修改需新增版本。
 */
import {
  Calculator,
  Database,
  Flag,
  Layers,
  Lock,
  Percent,
  Play,
  Plus,
  Save,
  Send,
  TableProperties,
  Target,
  TriangleAlert,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum, fmtPercent, fmtPercent1 } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useCreateSamplingPlan,
  useDeprecateSamplingPlan,
  useExecuteSamplingPlan,
  usePreviewSamplingPlan,
  useReviewSamplingPlan,
  useSamplingPlan,
  useSamplingPlans,
  useSamplingStats,
  useSubmitSamplingPlan,
  useUpdateSamplingPlan,
} from "@/queries/sampling";
import type { SamplingPlanBody, SamplingPlanItem, SamplingPreview } from "@/queries/sampling";

const DIMENSION_OPTIONS = [
  { value: "label", label: "牌号 label" },
  { value: "batch", label: "批次 batch" },
  { value: "source", label: "来源 source" },
  { value: "instrument", label: "仪器 instrument" },
  { value: "quarter", label: "采集时间（季度）" },
];

const METHOD_OPTIONS = [
  { value: "stratified_random", label: "分层随机" },
  { value: "simple_random", label: "简单随机" },
];

const CONFIDENCE_OPTIONS = [
  { value: "0.9", label: "90%" },
  { value: "0.95", label: "95%" },
  { value: "0.99", label: "99%" },
];

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "draft", label: "草稿" },
  { value: "in_review", label: "审核中" },
  { value: "published", label: "已发布" },
  { value: "rejected", label: "已驳回" },
  { value: "deprecated", label: "已弃用" },
];

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  draft: { label: "草稿", tone: "gray" },
  in_review: { label: "审核中", tone: "info" },
  published: { label: "已发布", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  deprecated: { label: "已弃用", tone: "gray" },
};

interface StratumForm {
  key: string;
  population: string;
  exception_note: string;
}

interface KeyItemForm {
  item: string;
  field: string;
  rule: string;
  weight: string;
  required: boolean;
}

interface FormState {
  name: string;
  domain: string;
  linkedIndicator: string;
  method: string;
  roundNo: string;
  population: string;
  confidence: string;
  marginPct: string;
  minPer: string;
  extra: string;
  dims: string[];
  strata: StratumForm[];
  keyItems: KeyItemForm[];
  note: string;
}

function formFromPlan(plan: SamplingPlanItem): FormState {
  return {
    name: plan.name,
    domain: plan.domain ?? "",
    linkedIndicator: plan.linked_indicator ?? "",
    method: plan.sampling_method,
    roundNo: plan.round_no ?? "",
    population: plan.population_size ? String(plan.population_size) : "",
    confidence: String(plan.confidence),
    marginPct: String(Math.round(plan.margin * 1000) / 10),
    minPer: String(plan.min_per_stratum),
    extra: String(plan.extra_samples),
    dims: [...(plan.strata_dimensions ?? [])],
    strata: (plan.strata ?? []).map((item) => ({
      key: item.key,
      population: String(item.population),
      exception_note: item.exception_note ?? "",
    })),
    keyItems: (plan.key_items ?? []).map((item) => ({
      item: item.item,
      field: item.field ?? "",
      rule: item.rule ?? "",
      weight: String(item.weight ?? 1),
      required: item.required !== false,
    })),
    note: plan.note ?? "",
  };
}

function previewFromPlan(plan: SamplingPlanItem): SamplingPreview {
  return {
    strata_dimensions: plan.strata_dimensions ?? [],
    strata: plan.strata ?? [],
    key_items: plan.key_items ?? [],
    population_size: plan.population_size ?? null,
    confidence: plan.confidence,
    margin: plan.margin,
    z: 0,
    n0: 0,
    min_per_stratum: plan.min_per_stratum,
    extra_samples: plan.extra_samples,
    sample_size: plan.sample_size,
    total_samples: plan.total_samples,
    ratio: plan.ratio ?? null,
    warnings: (plan.strata ?? [])
      .filter((item) => item.sufficient === false)
      .map((item) => `${item.key} 分配 ${item.allocated ?? 0} 条低于最小要求 ${item.min_required ?? 0} 条`),
  };
}

function bodyFromForm(form: FormState): SamplingPlanBody {
  return {
    name: form.name.trim() || "未命名抽样方案",
    domain: form.domain.trim() || null,
    linked_indicator: form.linkedIndicator.trim() || null,
    sampling_method: form.method,
    round_no: form.roundNo.trim() || null,
    population_size: Number(form.population) > 0 ? Number(form.population) : null,
    confidence: Number(form.confidence),
    margin: Number(form.marginPct) / 100,
    min_per_stratum: Number(form.minPer) || 30,
    extra_samples: Number(form.extra) || 0,
    strata_dimensions: form.dims,
    strata: form.strata
      .filter((item) => item.key.trim() && Number(item.population) > 0)
      .map((item) => ({
        key: item.key.trim(),
        population: Number(item.population),
        exception_note: item.exception_note.trim() || null,
      })),
    key_items: form.keyItems
      .filter((item) => item.item.trim())
      .map((item) => ({
        item: item.item.trim(),
        field: item.field.trim() || null,
        rule: item.rule.trim() || null,
        weight: Number(item.weight) || 0,
        required: item.required,
      })),
    note: form.note.trim() || null,
  };
}

function CreatePlanDialog({ onCreated }: { onCreated: (plan: SamplingPlanItem) => void }) {
  const create = useCreateSamplingPlan();
  const [planId, setPlanId] = useState("");
  const [version, setVersion] = useState("v1");
  const [name, setName] = useState("");
  const [domain, setDomain] = useState("");
  const [population, setPopulation] = useState("");
  const [confidence, setConfidence] = useState("0.95");
  const [marginPct, setMarginPct] = useState("5");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={() => onCreated({} as SamplingPlanItem)} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-plan-new">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-plan-new">
            新建抽样方案
          </div>
          <div className="dialog-description">新建方案为草稿；参数与分层可在保存后继续编辑。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">方案编号 *</span>
              <input className="input w-full mono" placeholder="sp-strength-2026-4" value={planId} onChange={(e) => setPlanId(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">版本 *</span>
              <input className="input w-full mono" value={version} onChange={(e) => setVersion(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">方案名 *</span>
              <input className="input w-full" value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">领域</span>
              <input className="input w-full" placeholder="steel" value={domain} onChange={(e) => setDomain(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">总体规模 N</span>
              <input className="input w-full tabular-nums" value={population} onChange={(e) => setPopulation(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">置信水平</span>
              <Select ariaLabel="置信水平" value={confidence} onChange={setConfidence} options={CONFIDENCE_OPTIONS} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">允许误差 e (%)</span>
              <input className="input w-full tabular-nums" value={marginPct} onChange={(e) => setMarginPct(e.target.value)} />
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={() => onCreated({} as SamplingPlanItem)}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={create.isPending}
            onClick={() => {
              if (!planId.trim() || !version.trim() || !name.trim()) {
                toast.error("方案编号、版本与方案名必填");
                return;
              }
              create.mutate(
                {
                  plan_id: planId.trim(),
                  version: version.trim(),
                  name: name.trim(),
                  domain: domain.trim() || null,
                  sampling_method: "stratified_random",
                  population_size: Number(population) > 0 ? Number(population) : null,
                  confidence: Number(confidence),
                  margin: Number(marginPct) / 100,
                  min_per_stratum: 30,
                  extra_samples: 0,
                  strata_dimensions: [],
                  strata: [],
                  key_items: [],
                  note: null,
                },
                {
                  onSuccess: (plan) => {
                    toast.success(`已创建草稿 ${plan.plan_id}@${plan.version}`);
                    onCreated(plan);
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "创建失败"),
                },
              );
            }}
          >
            <Plus className="size-3.5" />
            创建草稿
          </button>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon-sm absolute top-2 right-2"
          onClick={() => onCreated({} as SamplingPlanItem)}
          aria-label="关闭"
        >
          <X />
        </button>
      </div>
    </div>
  );
}

export function ConfigSamplingPlans() {
  const { can } = usePermissions();
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedKey, setSelectedKey] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState<FormState | null>(null);
  const [preview, setPreview] = useState<SamplingPreview | null>(null);

  const list = useSamplingPlans({ page: 1, pageSize: 100, status: statusFilter || undefined });
  const stats = useSamplingStats();
  const plans = list.data?.items ?? [];

  useEffect(() => {
    if (selectedKey) return;
    const first = plans[0];
    if (first) setSelectedKey(`${first.plan_id}@${first.version}`);
  }, [plans, selectedKey]);

  const splitIndex = selectedKey.indexOf("@");
  const planId = splitIndex > 0 ? selectedKey.slice(0, splitIndex) : "";
  const version = splitIndex > 0 ? selectedKey.slice(splitIndex + 1) : "";
  const detail = useSamplingPlan(planId || undefined, version || undefined);

  useEffect(() => {
    if (!detail.data) return;
    setForm(formFromPlan(detail.data));
    setPreview(previewFromPlan(detail.data));
  }, [detail.data]);

  const previewMut = usePreviewSamplingPlan();
  const updateMut = useUpdateSamplingPlan();
  const submitMut = useSubmitSamplingPlan();
  const reviewMut = useReviewSamplingPlan();
  const deprecateMut = useDeprecateSamplingPlan();
  const executeMut = useExecuteSamplingPlan();

  const plan = detail.data;
  const status = plan?.status ?? "draft";
  const editable = Boolean(form) && (status === "draft" || status === "rejected");
  const insufficient = useMemo(
    () => (preview?.strata ?? []).filter((item) => item.sufficient === false),
    [preview],
  );

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((prev) => (prev ? { ...prev, [key]: value } : prev));

  const setStratum = (index: number, patch: Partial<StratumForm>) =>
    setForm((prev) =>
      prev
        ? { ...prev, strata: prev.strata.map((item, i) => (i === index ? { ...item, ...patch } : item)) }
        : prev,
    );

  const setKeyItem = (index: number, patch: Partial<KeyItemForm>) =>
    setForm((prev) =>
      prev
        ? { ...prev, keyItems: prev.keyItems.map((item, i) => (i === index ? { ...item, ...patch } : item)) }
        : prev,
    );

  const runPreview = () => {
    if (!form) return;
    previewMut.mutate(bodyFromForm(form), {
      onSuccess: (data) => {
        setPreview(data);
        toast.success("试算完成，分层预览已刷新");
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "试算失败"),
    });
  };

  const saveDraft = () => {
    if (!form || !planId || !version) return;
    updateMut.mutate(
      { planId, version, body: bodyFromForm(form) },
      {
        onSuccess: () => toast.success("草稿已保存"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "保存失败"),
      },
    );
  };

  const submit = () => {
    if (!planId || !version) return;
    submitMut.mutate(
      { planId, version, note: form?.note || undefined },
      {
        onSuccess: () => toast.success("已提交审核"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
      },
    );
  };

  const review = (approve: boolean) => {
    if (!planId || !version) return;
    const note = window.prompt(approve ? "审核说明（可选）" : "驳回原因（必填）", "") ?? "";
    if (!approve && !note.trim()) return;
    reviewMut.mutate(
      { planId, version, approve, note: note.trim() || undefined },
      {
        onSuccess: () => toast.success(approve ? "方案已发布" : "方案已驳回"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "审核失败"),
      },
    );
  };

  const execute = () => {
    if (!planId || !version) return;
    const datasetId = window.prompt("输入要执行抽样的数据集 ID", plan?.dataset_id ?? "")?.trim() ?? "";
    if (!datasetId) return;
    executeMut.mutate(
      { planId, version, datasetId },
      {
        onSuccess: (data) => {
          const key = data.key_item_results?.[0];
          toast.success(
            `抽样完成：${data.sample_size} 条${key ? ` · ${key.item ?? "关键项"} ${key.passed}/${key.checked}` : ""}`,
          );
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "抽样执行失败"),
      },
    );
  };

  const deprecate = () => {
    if (!planId || !version) return;
    const reason = window.prompt("弃用理由（必填）", "");
    if (!reason?.trim()) return;
    deprecateMut.mutate(
      { planId, version, reason: reason.trim() },
      {
        onSuccess: () => toast.success("方案已弃用"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "弃用失败"),
      },
    );
  };

  const stratumColumns: DataColumn<StratumForm>[] = [
    {
      key: "key",
      header: "分层",
      render: (row, index) => (
        <input
          className="input mono h-7 w-[170px]"
          value={row.key}
          disabled={!editable}
          onChange={(event) => setStratum(index, { key: event.target.value })}
        />
      ),
    },
    {
      key: "population",
      header: "总体",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row, index) => (
        <input
          className="input h-7 w-[92px] text-right tabular-nums"
          value={row.population}
          disabled={!editable}
          onChange={(event) => setStratum(index, { population: event.target.value })}
        />
      ),
    },
    {
      key: "allocated",
      header: "分配样本",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (_row, index) => preview?.strata?.[index]?.allocated ?? "—",
    },
    {
      key: "min",
      header: "最小要求",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (_row, index) => preview?.strata?.[index]?.min_required ?? "—",
    },
    {
      key: "state",
      header: "状态",
      render: (_row, index) => {
        const item = preview?.strata?.[index];
        if (!item) return <Pill tone="gray">待试算</Pill>;
        return item.sufficient ? <Pill tone="ok">充足</Pill> : <Pill tone="warn">低于最小要求</Pill>;
      },
    },
    {
      key: "exception",
      header: "例外说明",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row, index) => (
        <input
          className="input h-7 w-[220px]"
          placeholder={preview?.strata?.[index]?.sufficient === false ? "样本不足必填" : "可选"}
          value={row.exception_note}
          disabled={!editable}
          onChange={(event) => setStratum(index, { exception_note: event.target.value })}
        />
      ),
    },
    {
      key: "remove",
      header: "",
      render: (_row, index) =>
        editable ? (
          <button
            type="button"
            className="btn btn-ghost btn-text text-error-600"
            onClick={() =>
              setForm((prev) =>
                prev ? { ...prev, strata: prev.strata.filter((_item, i) => i !== index) } : prev,
              )
            }
          >
            移除
          </button>
        ) : null,
    },
  ];

  const keyItemColumns: DataColumn<KeyItemForm>[] = [
    {
      key: "item",
      header: "关键项",
      render: (row, index) => (
        <input
          className="input h-7 w-[120px]"
          value={row.item}
          disabled={!editable}
          onChange={(event) => setKeyItem(index, { item: event.target.value })}
        />
      ),
    },
    {
      key: "field",
      header: "字段 / 规则",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row, index) => (
        <div className="flex gap-1.5">
          <input
            className="input mono h-7 w-[150px]"
            placeholder="composition.*.unit"
            value={row.field}
            disabled={!editable}
            onChange={(event) => setKeyItem(index, { field: event.target.value })}
          />
          <input
            className="input mono h-7 w-[150px]"
            placeholder="RULE-STL-UNIT-07"
            value={row.rule}
            disabled={!editable}
            onChange={(event) => setKeyItem(index, { rule: event.target.value })}
          />
        </div>
      ),
    },
    {
      key: "weight",
      header: "权重",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row, index) => (
        <input
          className="input h-7 w-[76px] text-right tabular-nums"
          value={row.weight}
          disabled={!editable}
          onChange={(event) => setKeyItem(index, { weight: event.target.value })}
        />
      ),
    },
    {
      key: "required",
      header: "必检",
      render: (row, index) => (
        <input
          type="checkbox"
          className="checkbox size-3.5"
          checked={row.required}
          disabled={!editable}
          onChange={(event) => setKeyItem(index, { required: event.target.checked })}
        />
      ),
    },
    {
      key: "remove",
      header: "",
      render: (_row, index) =>
        editable ? (
          <button
            type="button"
            className="btn btn-ghost btn-text text-error-600"
            onClick={() =>
              setForm((prev) =>
                prev ? { ...prev, keyItems: prev.keyItems.filter((_item, i) => i !== index) } : prev,
              )
            }
          >
            移除
          </button>
        ) : null,
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Target}
        title="抽样方案配置"
        subtitle={`标准与配置 / 方案 ${planId || "未选择"}${version ? ` · ${version}` : ""} · 未发布方案不可被评价任务引用`}
        extras={<Pill tone="info">P-20</Pill>}
        actions={
          <>
            {can("mateval:config") && (
              <button type="button" className="btn btn-outline btn-sm" disabled={!form} onClick={runPreview}>
                <Calculator />
                试算预览
              </button>
            )}
            {can("mateval:config") && editable && (
              <button type="button" className="btn btn-outline btn-sm" disabled={updateMut.isPending} onClick={saveDraft}>
                <Save />
                保存草稿
              </button>
            )}
            {can("mateval:config") && (status === "draft" || status === "rejected") && plan && (
              <button type="button" className="btn btn-primary btn-sm" disabled={submitMut.isPending} onClick={submit}>
                <Send />
                提交审核
              </button>
            )}
            {can("mateval:approve") && status === "in_review" && (
              <>
                <button type="button" className="btn btn-outline btn-sm" onClick={() => review(false)}>
                  驳回
                </button>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => review(true)}>
                  审核通过并发布
                </button>
              </>
            )}
            {can("mateval:evaluate") && status === "published" && (
              <button type="button" className="btn btn-primary btn-sm" disabled={executeMut.isPending} onClick={execute}>
                <Play />
                {executeMut.isPending ? "抽样中…" : "执行抽样"}
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">方案：</span>
          <Select
            ariaLabel="抽样方案"
            value={selectedKey}
            onChange={setSelectedKey}
            options={plans.map((item) => ({
              value: `${item.plan_id}@${item.version}`,
              label: `${item.plan_id} · ${item.version} · ${item.status_label ?? item.status}`,
            }))}
            width="w-[320px]"
            placeholder="选择方案"
          />
          <Select
            ariaLabel="方案状态"
            value={statusFilter}
            onChange={setStatusFilter}
            options={STATUS_OPTIONS}
            width="w-[120px]"
          />
          <span className="text-[11px] text-muted-foreground">
            共 {stats.data?.all ?? 0} 个版本 · 已发布 {stats.data?.by_status.published ?? 0}
          </span>
          <span className="flex-1" />
          {can("mateval:config") && (
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setCreateOpen(true)}>
              <Plus />
              新建方案
            </button>
          )}
        </div>
      </div>

      {!plan || !form ? (
        <div className="rounded-lg border border-border bg-card p-10">
          <EmptyState
            icon={Target}
            title={list.isLoading ? "加载中…" : list.isError ? "抽样方案加载失败" : "暂无抽样方案"}
            hint={
              list.isError
                ? list.error instanceof Error
                  ? list.error.message
                  : "请稍后重试。"
                : "点击右上角新建方案开始配置；方案发布后才能被评价任务引用。"
            }
          />
        </div>
      ) : (
        <>
          <StatRow>
            <StatCard icon={Database} tone="main" label="总体规模 N" value={fmtNum(preview?.population_size ?? plan.population_size ?? 0)} />
            <StatCard icon={Calculator} tone="info" label="计算样本量 n" value={fmtNum(preview?.sample_size ?? plan.sample_size)} />
            <StatCard icon={Layers} tone="ok" label="总抽样" value={fmtNum(preview?.total_samples ?? plan.total_samples)} />
            <StatCard icon={Percent} tone="info" label="总量占比" value={fmtPercent1(preview?.ratio ?? plan.ratio ?? 0)} />
            <StatCard
              icon={Flag}
              tone={insufficient.length > 0 ? "warn" : "gray"}
              label={`${preview?.strata?.length ?? plan.strata.length} 层${insufficient.length > 0 ? ` · ${insufficient.length} 层样本不足` : ""}`}
              value={preview?.strata?.length ?? plan.strata.length}
            />
          </StatRow>

          {status !== "published" && (
            <div className="alert-bar alert-bar-warn mb-4">
              <TriangleAlert className="size-4" />
              <span>
                <b>未审核方案在任务发起页不可选</b>：方案通过审核并发布后，才能被评价任务引用；审核中方案仅本页可见。
              </span>
              <span className="ml-auto shrink-0">
                <Pill tone={STATUS_INFO[status]?.tone ?? "gray"}>{STATUS_INFO[status]?.label ?? status}</Pill>
              </span>
            </div>
          )}

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
            <div className="min-w-0 space-y-4">
              <div className="overflow-hidden rounded-lg border border-border bg-card">
                <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                  <Layers className="size-4 text-main-600" />
                  <span className="text-sm font-semibold">分层维度</span>
                  <span className="text-[11px] text-muted-foreground">决定样本量在各层的最小分配</span>
                  <span className="flex-1" />
                  <Pill tone="gray">{form.dims.length} 层维度</Pill>
                </div>
                <div className="space-y-3 p-4">
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px]">
                    {DIMENSION_OPTIONS.map((item) => (
                      <label key={item.value} className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          className="checkbox size-3.5"
                          checked={form.dims.includes(item.value)}
                          disabled={!editable}
                          onChange={() =>
                            set(
                              "dims",
                              form.dims.includes(item.value)
                                ? form.dims.filter((dim) => dim !== item.value)
                                : [...form.dims, item.value],
                            )
                          }
                        />
                        {item.label}
                      </label>
                    ))}
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    层内样本不足时按层提示，不允许静默合并；合并层需在例外说明中声明。
                  </div>
                  <div className="grid grid-cols-1 gap-4 border-t border-border pt-4 md:grid-cols-3">
                    <label className="space-y-1.5">
                      <span className="label text-[13px]">抽样方式</span>
                      <Select
                        ariaLabel="抽样方式"
                        value={form.method}
                        onChange={(value) => set("method", value)}
                        options={METHOD_OPTIONS}
                        width="w-full"
                        disabled={!editable}
                      />
                    </label>
                    <label className="space-y-1.5">
                      <span className="label text-[13px]">抽样轮次</span>
                      <input className="input w-full" value={form.roundNo} disabled={!editable} onChange={(e) => set("roundNo", e.target.value)} />
                    </label>
                    <label className="space-y-1.5">
                      <span className="label text-[13px]">关联指标卡</span>
                      <input
                        className="input mono w-full"
                        placeholder="REL-02@1.0.0"
                        value={form.linkedIndicator}
                        disabled={!editable}
                        onChange={(e) => set("linkedIndicator", e.target.value)}
                      />
                    </label>
                  </div>
                </div>
              </div>

              <div className="overflow-hidden rounded-lg border border-border bg-card">
                <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                  <Calculator className="size-4 text-main-600" />
                  <span className="text-sm font-semibold">样本量计算器</span>
                  <span className="text-[11px] text-muted-foreground">按比例估计，有限总体校正</span>
                  <span className="flex-1" />
                  <Pill tone="info">n = z²p(1−p)/e² 校正</Pill>
                </div>
                <div className="p-4">
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
                    <label className="space-y-1.5">
                      <span className="label text-[13px]">总体规模 N</span>
                      <input className="input tabular-nums" value={form.population} disabled={!editable} onChange={(e) => set("population", e.target.value)} />
                    </label>
                    <label className="space-y-1.5">
                      <span className="label text-[13px]">置信水平</span>
                      <Select
                        ariaLabel="置信水平"
                        value={form.confidence}
                        onChange={(value) => set("confidence", value)}
                        options={CONFIDENCE_OPTIONS}
                        width="w-full"
                        disabled={!editable}
                      />
                    </label>
                    <label className="space-y-1.5">
                      <span className="label text-[13px]">允许误差 e (%)</span>
                      <input className="input tabular-nums" value={form.marginPct} disabled={!editable} onChange={(e) => set("marginPct", e.target.value)} />
                    </label>
                    <div className="space-y-1.5">
                      <span className="label text-[13px]">计算样本量 n</span>
                      <div className="flex h-8 items-center rounded-md border border-border px-2.5 font-mono text-[13px] tabular-nums">
                        <span>{fmtNum(preview?.sample_size ?? plan.sample_size)}</span>
                        <span className="ml-auto text-[11px] text-muted-foreground">服务端</span>
                      </div>
                    </div>
                  </div>
                  <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-border pt-4">
                    <span className="text-[13px] text-muted-foreground">追加复核样本</span>
                    <input
                      className="input w-[100px] tabular-nums"
                      value={form.extra}
                      disabled={!editable}
                      onChange={(e) => set("extra", e.target.value)}
                    />
                    <span className="text-[13px] text-muted-foreground">总抽样</span>
                    <span className="mono text-base font-semibold tabular-nums">{fmtNum(preview?.total_samples ?? plan.total_samples)}</span>
                    <Pill tone="ok">占比 {fmtPercent(preview?.ratio ?? plan.ratio ?? 0)}</Pill>
                    <span className="text-[11px] text-muted-foreground">追加样本用于关键项专项核对</span>
                  </div>
                  {(preview?.warnings ?? []).length > 0 && (
                    <div className="alert-bar alert-bar-warn mt-3 !mb-0">
                      <TriangleAlert className="size-4" />
                      <span>{(preview?.warnings ?? []).join("；")}</span>
                    </div>
                  )}
                </div>
              </div>

              <div className="overflow-hidden rounded-lg border border-border bg-card">
                <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                  <Flag className="size-4 text-main-600" />
                  <span className="text-sm font-semibold">关键项清单</span>
                  <span className="text-[11px] text-muted-foreground">关键项命中后直接触发等级上限</span>
                  <span className="flex-1" />
                  <Pill tone="warn">命中即触发等级上限</Pill>
                </div>
                <DataTable
                  columns={keyItemColumns}
                  rows={form.keyItems}
                  rowKey={(_row, index) => `key-item-${index}`}
                  empty={<EmptyState icon={Flag} title="暂无关键项" hint="添加至少一个必检关键项后才能提交审核。" />}
                  footer={
                    editable ? (
                      <div className="border-t border-border px-4 py-2">
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          onClick={() =>
                            setForm((prev) =>
                              prev
                                ? {
                                    ...prev,
                                    keyItems: [...prev.keyItems, { item: "", field: "", rule: "", weight: "1", required: true }],
                                  }
                                : prev,
                            )
                          }
                        >
                          <Plus />
                          添加关键项
                        </button>
                      </div>
                    ) : null
                  }
                />
              </div>

              <div className="overflow-hidden rounded-lg border border-border bg-card">
                <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                  <TableProperties className="size-4 text-main-600" />
                  <span className="text-sm font-semibold">分层试算预览</span>
                  <span className="text-[11px] text-muted-foreground">按层内总体占比分配，最小要求 {form.minPer} 条</span>
                  <span className="flex-1" />
                  {insufficient.length > 0 ? (
                    <Pill tone="warn">{insufficient.length} 层样本不足</Pill>
                  ) : (
                    <Pill tone="ok">全部充足</Pill>
                  )}
                </div>
                <DataTable
                  columns={stratumColumns}
                  rows={form.strata}
                  rowKey={(_row, index) => `stratum-${index}`}
                  empty={<EmptyState icon={Layers} title="暂无分层" hint="添加分层键与总体，或改为不分层的简单随机。" />}
                  footer={
                    editable ? (
                      <div className="border-t border-border px-4 py-2">
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          onClick={() =>
                            setForm((prev) =>
                              prev ? { ...prev, strata: [...prev.strata, { key: "", population: "", exception_note: "" }] } : prev,
                            )
                          }
                        >
                          <Plus />
                          添加分层
                        </button>
                      </div>
                    ) : null
                  }
                />
                <div className="flex flex-wrap items-center gap-2 border-t border-border bg-gray-25 px-4 py-2 text-xs text-muted-foreground">
                  <TriangleAlert className="size-3.5 shrink-0 text-warn-700" />
                  <span>
                    {insufficient.length > 0
                      ? `${insufficient.map((item) => item.key).join("、")} 分配样本低于最小要求，可注明例外或合并层。`
                      : "各层分配均满足最小要求；样本不足层必须填写例外说明才能提交审核。"}
                  </span>
                </div>
              </div>
            </div>

            <aside className="space-y-4">
              <div className="rounded-lg border border-border bg-card p-4">
                <div className="mb-3 flex items-center gap-2">
                  <span className="text-[13px] font-semibold">方案状态</span>
                  <span className="ml-auto">
                    <Pill tone={STATUS_INFO[status]?.tone ?? "gray"}>{STATUS_INFO[status]?.label ?? status}</Pill>
                  </span>
                </div>
                <ol className="relative ml-3 border-l border-border">
                  <li className="relative ml-5 pb-5 last:pb-0">
                    <span
                      className={`absolute top-1 -left-[27px] size-2.5 rounded-full ring-4 ring-main-50 ${
                        status === "draft" ? "bg-main-600" : "bg-gray-300"
                      }`}
                    />
                    <div className="text-[13px]">
                      <span className="font-semibold">起草</span>
                      <span className="ml-2 text-[11px] text-muted-foreground">{fmtDateTime(plan.created_at)}</span>
                    </div>
                  </li>
                  <li className="relative ml-5 pb-5 last:pb-0">
                    <span
                      className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                        status === "in_review" ? "bg-main-600 ring-4 ring-main-50" : "bg-gray-300"
                      }`}
                    />
                    <div className="text-[13px]">
                      <span className="font-semibold">提交审核</span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted-foreground">
                      {plan.submitted_at ? fmtDateTime(plan.submitted_at) : "审核人：标准编制组"}
                    </div>
                  </li>
                  <li className="relative ml-5">
                    <span
                      className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                        status === "published" ? "bg-success-600 ring-4 ring-success-50" : "bg-gray-300"
                      }`}
                    />
                    <div className="text-[13px]">
                      <span className="font-semibold">发布</span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted-foreground">
                      {plan.reviewed_at ? fmtDateTime(plan.reviewed_at) : "发布后任务发起页可选"}
                    </div>
                  </li>
                </ol>
                <dl className="desc-grid mt-3 grid-cols-[88px_minmax(0,1fr)] border-t border-border pt-3">
                  <dt>方案编号</dt>
                  <dd className="mono break-all">{plan.plan_id}</dd>
                  <dt>版本</dt>
                  <dd className="mono">{plan.version}</dd>
                  <dt>关联条款</dt>
                  <dd className="mono">—</dd>
                  <dt>样本量</dt>
                  <dd className="tabular-nums">
                    {fmtNum(preview?.sample_size ?? plan.sample_size)} / 总抽样 {fmtNum(preview?.total_samples ?? plan.total_samples)}
                  </dd>
                </dl>
                {can("mateval:approve") && status !== "deprecated" && status !== "in_review" && (
                  <button type="button" className="btn btn-ghost btn-sm mt-3 w-full text-error-600" onClick={deprecate}>
                    弃用方案
                  </button>
                )}
              </div>

              {plan.previous && (
                <div className="rounded-lg border border-border bg-card p-4">
                  <div className="mb-3 flex items-center gap-2">
                    <span className="text-[13px] font-semibold">版本对比</span>
                    <span className="ml-auto text-[11px] text-muted-foreground">
                      {plan.previous.version} → {plan.version}
                    </span>
                  </div>
                  <div className="overflow-hidden rounded-lg border border-border">
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border bg-gray-25">
                          <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">项</th>
                          <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">{plan.previous.version}</th>
                          <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">{plan.version}</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr className="border-b border-border">
                          <td className="px-3 py-2">置信水平</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtPercent(plan.previous.confidence)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtPercent(plan.confidence)}</td>
                        </tr>
                        <tr className="border-b border-border">
                          <td className="px-3 py-2">允许误差</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtPercent(plan.previous.margin)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtPercent(plan.margin)}</td>
                        </tr>
                        <tr className="border-b border-border">
                          <td className="px-3 py-2">样本量</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtNum(plan.previous.sample_size)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtNum(plan.sample_size)}</td>
                        </tr>
                        <tr>
                          <td className="px-3 py-2">分层维度</td>
                          <td className="px-3 py-2 text-right tabular-nums">{plan.previous.strata_count}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{plan.strata_dimensions.length}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="alert-bar alert-bar-info !mb-0">
                <Calculator className="size-4" />
                <span>
                  <b>口径可追溯</b>
                  <br />
                  样本量计算参数、分层维度与例外说明随方案一起冻结，报告记录实际使用的方案版本。
                </span>
              </div>
              <div className="alert-bar alert-bar-warn !mb-0">
                <Lock className="size-4" />
                <span>方案发布后修改需新增版本，已发起的任务锁定原版本。</span>
              </div>
            </aside>
          </div>
        </>
      )}

      {createOpen && (
        <CreatePlanDialog
          onCreated={(plan) => {
            setCreateOpen(false);
            if (plan.plan_id) setSelectedKey(`${plan.plan_id}@${plan.version}`);
          }}
        />
      )}
    </div>
  );
}
