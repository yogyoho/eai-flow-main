/**
 * P-25 前后对比视图（照原型 p-25-before-after.html）。
 *
 * Δ = after − before；净贡献 = after − same_size_ctrl；CI 跨 0 只能“增益不确定”。
 */
import { ArrowLeft, Ban, Calculator, FlaskConical, Play, ShieldCheck, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useBenchmarkRun,
  useCompleteBenchmarkRun,
  useRecheckBenchmarkRun,
  useStartBenchmarkRun,
} from "@/queries/value-chain";
import type { ContributionItem, MetricResultBody } from "@/queries/value-chain";

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  draft: { label: "草稿", tone: "gray" },
  checked: { label: "预检通过", tone: "ok" },
  running: { label: "运行中", tone: "info" },
  completed: { label: "已完成", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
};

const CONCLUSION_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  confirmed: { label: "增益确认", tone: "ok" },
  uncertain: { label: "增益不确定", tone: "warn" },
  expected: { label: "预期价值", tone: "gray" },
  stable: { label: "稳定性改善", tone: "ok" },
  coverage_added: { label: "新增覆盖", tone: "ok" },
};

interface MetricForm {
  metric: string;
  direction: "lower_better" | "higher_better";
  before: string;
  after: string;
  sameSize: string;
  quality: string;
  ciLow: string;
  ciHigh: string;
}

function CompleteDialog({ benchmarkId, metrics, onClose }: { benchmarkId: string; metrics: string[]; onClose: () => void }) {
  const complete = useCompleteBenchmarkRun();
  const [rows, setRows] = useState<MetricForm[]>(
    (metrics.length > 0 ? metrics : ["MAE"]).map((metric) => ({
      metric,
      direction: /var|std|方差|波动/i.test(metric) ? "lower_better" : /覆盖|coverage|空白/i.test(metric) ? "higher_better" : metric === "准确率" || metric === "F1" ? "higher_better" : "lower_better",
      before: "",
      after: "",
      sameSize: "",
      quality: "",
      ciLow: "",
      ciHigh: "",
    })),
  );
  const setRow = (index: number, patch: Partial<MetricForm>) =>
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)));

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-complete">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-complete">
            回传四臂结果
          </div>
          <div className="dialog-description">四臂数值必须齐全；净贡献由 after 与同规模对照计算，写入后不可修改。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="space-y-3">
            {rows.map((row, index) => (
              <div key={`${row.metric}-${index}`} className="rounded-lg border border-border p-3">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <input
                    className="input h-7 w-[130px]"
                    value={row.metric}
                    onChange={(event) => setRow(index, { metric: event.target.value })}
                  />
                  <Select
                    ariaLabel="指标方向"
                    value={row.direction}
                    onChange={(value) => setRow(index, { direction: value as MetricForm["direction"] })}
                    options={[
                      { value: "lower_better", label: "越低越好" },
                      { value: "higher_better", label: "越高越好" },
                    ]}
                    width="w-[110px]"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {(
                    [
                      ["before", "before"],
                      ["after", "after"],
                      ["sameSize", "same_size_ctrl"],
                      ["quality", "quality_ctrl"],
                    ] as const
                  ).map(([field, label]) => (
                    <label key={field} className="space-y-1">
                      <span className="label text-[11px]">{label}</span>
                      <input
                        className="input h-7 w-full tabular-nums"
                        value={row[field]}
                        onChange={(event) => setRow(index, { [field]: event.target.value } as Partial<MetricForm>)}
                      />
                    </label>
                  ))}
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <label className="space-y-1">
                    <span className="label text-[11px]">95% CI 下限（可选）</span>
                    <input className="input h-7 w-full tabular-nums" value={row.ciLow} onChange={(event) => setRow(index, { ciLow: event.target.value })} />
                  </label>
                  <label className="space-y-1">
                    <span className="label text-[11px]">95% CI 上限（可选）</span>
                    <input className="input h-7 w-full tabular-nums" value={row.ciHigh} onChange={(event) => setRow(index, { ciHigh: event.target.value })} />
                  </label>
                </div>
              </div>
            ))}
          </div>
          <div className="alert-bar alert-bar-info !mb-0">
            <Calculator className="size-4" />
            <span>重复 &lt; 3 只写「预期价值」；CI 跨 0 只写「增益不确定」；结论写入后不可修改。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={complete.isPending}
            onClick={() => {
              const payload: MetricResultBody[] = [];
              for (const row of rows) {
                if (!row.metric.trim()) continue;
                const values = [row.before, row.after, row.sameSize, row.quality];
                if (values.some((value) => value.trim() === "")) {
                  toast.error(`指标 ${row.metric} 四臂数值必须齐全`);
                  return;
                }
                payload.push({
                  metric: row.metric.trim(),
                  direction: row.direction,
                  before: Number(row.before),
                  after: Number(row.after),
                  same_size_ctrl: Number(row.sameSize),
                  quality_ctrl: Number(row.quality),
                  ci_low: row.ciLow.trim() === "" ? null : Number(row.ciLow),
                  ci_high: row.ciHigh.trim() === "" ? null : Number(row.ciHigh),
                });
              }
              if (payload.length === 0) {
                toast.error("至少回传一条指标");
                return;
              }
              complete.mutate(
                { benchmarkId, metrics: payload },
                {
                  onSuccess: () => {
                    toast.success("四臂结果与贡献记录已写入");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "回传失败"),
                },
              );
            }}
          >
            写入贡献记录
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ValueBenchmarkDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { can } = usePermissions();
  const run = useBenchmarkRun(id);
  const recheck = useRecheckBenchmarkRun();
  const start = useStartBenchmarkRun();
  const [completeOpen, setCompleteOpen] = useState(false);

  const data = run.data;
  const contributions = data?.contributions ?? [];
  const budget = data?.budget ?? {};
  const perArm = useMemo(
    () => ({
      gpu: (Number(budget.gpu_h) || 0) / 4,
      hours: (Number(budget.hours) || 0) / 4,
      cost: (Number(budget.cost) || 0) / 4,
    }),
    [budget],
  );

  const netOf = (metric: string) => contributions.find((item) => item.metric === metric)?.net_contribution ?? null;

  const columns: DataColumn<ContributionItem>[] = [
    {
      key: "metric",
      header: "指标",
      render: (row) => (
        <div>
          <div className="font-medium">{row.metric}</div>
          <div className="text-[11px] text-muted-foreground">{row.direction === "lower_better" ? "越低越好" : "越高越好"}</div>
        </div>
      ),
    },
    { key: "before", header: "before", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.before) },
    { key: "after", header: "after", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.after) },
    {
      key: "delta",
      header: "Δ",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => {
        // 颜色按“是否改善”判断：越高越好看正增、越低越好看负增；0 不着色。
        const value = row.delta ?? 0;
        const improved = row.direction === "lower_better" ? value < 0 : value > 0;
        return <span className={improved ? "text-success-700" : value !== 0 ? "text-error-700" : ""}>{fmtNum(row.delta)}</span>;
      },
    },
    { key: "ctrl", header: "同规模对照", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.same_size_ctrl) },
    {
      key: "quality",
      header: "质量对照",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtNum(row.quality_ctrl),
    },
    {
      key: "net",
      header: "净贡献",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right font-medium tabular-nums",
      render: (row) => {
        // 净贡献同样是 after − ctrl，方向由指标决定：越低越好的指标负净贡献才是改善。
        const value = row.net_contribution ?? 0;
        const improved = row.direction === "lower_better" ? value < 0 : value > 0;
        return (
          <span className={improved ? "text-success-700" : value !== 0 ? "text-error-700" : ""}>
            {fmtNum(row.net_contribution)}
          </span>
        );
      },
    },
    {
      key: "ci",
      header: "95% CI",
      render: (row) => <span className="mono whitespace-nowrap">[{fmtNum(row.ci_low)}, {fmtNum(row.ci_high)}]</span>,
    },
    {
      key: "conclusion",
      header: "结论",
      render: (row) => <Pill tone={CONCLUSION_INFO[row.conclusion]?.tone ?? "gray"}>{CONCLUSION_INFO[row.conclusion]?.label ?? row.conclusion}</Pill>,
    },
  ];

  if (run.isLoading) {
    return (
      <div className="p-5">
        <PageHeader icon={FlaskConical} title="四臂对照实验" backTo="/value/benchmarks" backLabel="返回实验列表" />
        <div className="rounded-lg border border-border bg-card p-10">
          <EmptyState icon={FlaskConical} title="加载中…" />
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="p-5">
        <PageHeader icon={FlaskConical} title="四臂对照实验" backTo="/value/benchmarks" backLabel="返回实验列表" />
        <div className="rounded-lg border border-border bg-card p-10">
          <EmptyState icon={FlaskConical} title="实验不存在" hint={run.error instanceof Error ? run.error.message : "请返回列表重新选择。"} />
        </div>
      </div>
    );
  }

  return (
    <div className="p-5">
      <PageHeader
        icon={FlaskConical}
        title="前后对比视图"
        backTo="/value/benchmarks"
        backLabel="返回实验列表"
        extras={
          <>
            <Pill tone={STATUS_INFO[data.status]?.tone ?? "gray"}>{STATUS_INFO[data.status]?.label ?? data.status}</Pill>
            <Pill tone={contributions.length === 4 ? "ok" : "gray"}>{contributions.length > 0 ? `${contributions.length} 条贡献` : "待回传"}</Pill>
          </>
        }
        subtitle={`实验组 ${data.benchmark_id} · ${data.reference_model} · 重复 ${data.repeat_cnt} 次 · 种子 ${data.random_seed}`}
        actions={
          <>
            {data.status === "draft" && can("mateval:value") && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() =>
                  recheck.mutate(data.benchmark_id, {
                    onSuccess: (next) => toast[next.check_result?.passed ? "success" : "warning"]("一致性预检已重跑"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "校验失败"),
                  })
                }
              >
                <ShieldCheck />
                一致性校验
              </button>
            )}
            {data.status === "checked" && can("mateval:value") && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() =>
                  start.mutate(data.benchmark_id, {
                    onSuccess: () => toast.success("实验已提交运行"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
                  })
                }
              >
                <Play />
                提交实验
              </button>
            )}
            {data.status === "running" && can("mateval:value") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setCompleteOpen(true)}>
                <Calculator />
                回传四臂结果
              </button>
            )}
            <button type="button" className="btn btn-outline btn-sm" onClick={() => navigate("/value/benchmarks")}>
              <ArrowLeft />
              列表
            </button>
          </>
        }
      />

      {data.check_result?.passed === false && (
        <div className="alert-bar alert-bar-err mb-4">
          <Ban className="size-4" />
          <span>
            <b>禁止提交</b>：一致性预检未通过
            {(data.check_result?.missing_arms ?? []).length > 0
              ? `（缺失臂：${(data.check_result?.missing_arms ?? []).join("、")}）`
              : "（请检查测试集冻结、预算与样本量一致性）"}
            。
          </span>
        </div>
      )}

      <StatRow>
        <StatCard icon={Calculator} tone="main" label="MAE 净贡献" value={fmtNum(netOf("MAE"))} />
        <StatCard icon={Calculator} tone="ok" label="准确率净贡献" value={fmtNum(netOf("准确率"))} />
        <StatCard icon={Calculator} tone="info" label="空白格覆盖净增" value={fmtNum(netOf("空白格覆盖"))} />
        <StatCard icon={ShieldCheck} tone={data.check_result?.passed ? "ok" : "err"} label="一致性预检" value={data.check_result?.passed ? "通过" : "未通过"} />
        <StatCard icon={FlaskConical} tone="gray" label="重复次数" value={data.repeat_cnt} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <Calculator className="size-4 text-main-600" />
              <span className="text-sm font-semibold">指标对比</span>
              <span className="text-[11px] text-muted-foreground">Δ = after − before；净贡献 = after − same_size_ctrl</span>
              <span className="flex-1" />
              <Pill tone={data.repeat_cnt >= 3 ? "ok" : "warn"}>{data.repeat_cnt >= 3 ? "已验证口径" : "预期价值"}</Pill>
            </div>
            <DataTable
              columns={columns}
              rows={contributions}
              rowKey={(row) => row.contribution_id}
              empty={
                <EmptyState
                  icon={Calculator}
                  title={data.status === "running" ? "实验运行中，待回传四臂结果" : "暂无贡献记录"}
                  hint="回传四臂结果后写入贡献，记录只追加、不可修改。"
                />
              }
            />
            <div className="flex items-start gap-2 border-t border-border bg-gray-25 px-4 py-2 text-[11px] leading-4 text-muted-foreground">
              <Ban className="mt-0.5 size-3.5 shrink-0" />
              <span>置信区间跨 0 的指标只能得出「增益不确定」，不得在价值画像中计为已验证贡献。</span>
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <FlaskConical className="size-4 text-main-600" />
              <span className="text-sm font-semibold">实验配置</span>
            </div>
            <div className="p-4">
              <dl className="desc-grid grid-cols-[110px_minmax(0,1fr)]">
                <dt>数据集</dt>
                <dd className="mono break-all">{data.dataset_id}</dd>
                <dt>参考模型</dt>
                <dd className="mono">{data.reference_model}</dd>
                <dt>训练流程</dt>
                <dd className="mono">{data.train_pipeline}</dd>
                <dt>测试集</dt>
                <dd className="mono">
                  {data.test_split_id} <Pill tone={data.test_split_frozen ? "ok" : "err"}>{data.test_split_frozen ? "已冻结" : "未冻结"}</Pill>
                </dd>
                <dt>随机种子</dt>
                <dd className="mono">{data.random_seed}</dd>
                <dt>创建时间</dt>
                <dd className="tabular-nums">{fmtDateTime(data.created_at)}</dd>
                <dt>完成时间</dt>
                <dd className="tabular-nums">{fmtDateTime(data.completed_at)}</dd>
              </dl>
            </div>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">四要素预检</span>
              <span className="ml-auto">
                <Pill tone={data.check_result?.passed ? "ok" : "err"}>{data.check_result?.passed ? "通过" : "未通过"}</Pill>
              </span>
            </div>
            <div className="space-y-2 text-[13px]">
              {(data.check_result?.checks ?? []).map((check) => (
                <div key={check.key} className="flex items-start gap-2">
                  <ShieldCheck className={`mt-0.5 size-4 shrink-0 ${check.passed ? "text-success-700" : "text-error-700"}`} />
                  <span>
                    {check.label}
                    <span className="mt-0.5 block text-[11px] text-muted-foreground">{check.detail}</span>
                  </span>
                </div>
              ))}
              {(data.check_result?.checks ?? []).length === 0 && <div className="text-muted-foreground">暂无预检明细。</div>}
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <Calculator className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">预算分配</span>
              <span className="ml-auto">
                <Pill tone="gray">四臂等额</Pill>
              </span>
            </div>
            <dl className="desc-grid grid-cols-[96px_minmax(0,1fr)]">
              <dt>单臂 GPU·h</dt>
              <dd className="tabular-nums">{fmtNum(perArm.gpu)}</dd>
              <dt>单臂时长</dt>
              <dd className="tabular-nums">{fmtNum(perArm.hours)} h</dd>
              <dt>单臂费用</dt>
              <dd className="tabular-nums">{fmtNum(perArm.cost)} 元</dd>
              <dt>总计</dt>
              <dd className="tabular-nums">
                {fmtNum(budget.gpu_h)} GPU·h / {fmtNum(budget.cost)} 元
              </dd>
            </dl>
          </div>

          <div className="alert-bar alert-bar-info !mb-0">
            <Calculator className="size-4" />
            <span>重复次数 &lt; 3 时，结果面板只显示「预期价值」灰条，不进入已验证口径。</span>
          </div>
          <div className="alert-bar alert-bar-warn !mb-0">
            <Ban className="size-4" />
            <span>
              <b>四臂缺一不可</b>
              <br />
              缺臂或数值不全时写入贡献返回 42301，需补齐后重新回传。
            </span>
          </div>
        </aside>
      </div>

      {completeOpen && (
        <CompleteDialog benchmarkId={data.benchmark_id} metrics={data.metrics} onClose={() => setCompleteOpen(false)} />
      )}
    </div>
  );
}
