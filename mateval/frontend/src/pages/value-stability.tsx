/**
 * P-26 结论稳定性分析（照原型 p-26-stability.html）。
 *
 * 等级一致率 < 80% 时结论强制“不确定”；异常运行保留但不计入均值。
 */
import { Activity, Download, Gauge, Plus, RefreshCw, Target, TriangleAlert, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtNum, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useValueAssessments } from "@/queries/modules";
import { useRecordRerun, useRerunStats, useRerunSummary } from "@/queries/value-chain";
import type { RerunStat } from "@/queries/value-chain";

const STABILITY_INFO: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" }> = {
  stable: { label: "稳定", tone: "ok" },
  moderate: { label: "中等（临界）", tone: "warn" },
  unstable: { label: "不稳定", tone: "err" },
  insufficient: { label: "样本不足", tone: "gray" },
};

function RecordDialog({
  assessId,
  nextRunNo,
  onClose,
}: {
  assessId: string;
  nextRunNo: number;
  onClose: () => void;
}) {
  const record = useRecordRerun();
  const [runNo, setRunNo] = useState(String(nextRunNo));
  const [score, setScore] = useState("");
  const [outlier, setOutlier] = useState(false);
  const [reason, setReason] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-rerun">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-rerun">
            登记重跑
          </div>
          <div className="dialog-description">等级由服务端按价值分计算；异常运行保留在明细中，但不计入均值与一致率。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1.5">
              <span className="label text-[13px]">重跑序号 *</span>
              <input className="input tabular-nums w-full" value={runNo} onChange={(event) => setRunNo(event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">价值分（0–100）*</span>
              <input className="input tabular-nums w-full" value={score} onChange={(event) => setScore(event.target.value)} />
            </label>
          </div>
          <label className="flex items-center gap-2 text-[13px]">
            <input type="checkbox" className="checkbox size-3.5" checked={outlier} onChange={(event) => setOutlier(event.target.checked)} />
            标记为异常运行（保留追溯，排除出均值）
          </label>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">排除理由</span>
            <input className="input w-full" value={reason} onChange={(event) => setReason(event.target.value)} placeholder="异常原因（标记异常时建议填写）" />
          </label>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={record.isPending}
            onClick={() => {
              const scoreNum = Number(score);
              if (!Number.isFinite(scoreNum) || scoreNum < 0 || scoreNum > 100) {
                toast.error("请填写 0–100 的价值分");
                return;
              }
              record.mutate(
                {
                  assess_id: assessId,
                  run_no: Number(runNo) || nextRunNo,
                  value_score: scoreNum,
                  outlier,
                  excluded_reason: reason.trim() || null,
                },
                {
                  onSuccess: () => {
                    toast.success("重跑已登记");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
                },
              );
            }}
          >
            登记
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ValueStability() {
  const { can } = usePermissions();
  const assessments = useValueAssessments({ page: 1, pageSize: 100 });
  const [assessId, setAssessId] = useState("");
  const [recordOpen, setRecordOpen] = useState(false);

  useEffect(() => {
    if (assessId) return;
    const first = (assessments.data?.items ?? [])[0];
    if (first) setAssessId(first.assess_id);
  }, [assessments.data, assessId]);

  const reruns = useRerunStats(assessId || undefined);
  const summary = useRerunSummary(assessId || undefined);
  const data = summary.data;
  const rows = reruns.data ?? [];
  const nextRunNo = useMemo(() => (rows.length > 0 ? Math.max(...rows.map((row) => row.run_no)) + 1 : 1), [rows]);

  const meanLine = data?.mean ?? 0;
  const band = data ? { low: (data.mean ?? 0) - (data.std ?? 0), high: (data.mean ?? 0) + (data.std ?? 0) } : null;

  const exportCsv = () => {
    if (!assessId) return;
    void apiDownload(
      `${API_BASE}/value/rerun-stats/export?assess_id=${encodeURIComponent(assessId)}`,
      "value-rerun-stats.csv",
    )
      .then(() => toast.success("稳定性明细已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const columns: DataColumn<RerunStat>[] = [
    { key: "no", header: "重跑序号", render: (row) => <span className="mono">#{row.run_no}</span> },
    { key: "score", header: "价值分", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.value_score) },
    { key: "grade", header: "等级", render: (row) => <Pill tone={row.grade === "A" ? "ok" : row.grade === "B" ? "main" : row.grade === "C" ? "warn" : "err"}>{row.grade}</Pill> },
    {
      key: "outlier",
      header: "状态",
      render: (row) => (row.outlier ? <Pill tone="err">异常</Pill> : <Pill tone="ok">正常</Pill>),
    },
    { key: "reason", header: "排除理由", className: "px-3 py-2 align-middle whitespace-normal", render: (row) => <span className="text-[11px] text-muted-foreground">{row.excluded_reason ?? "—"}</span> },
    { key: "run_at", header: "重跑时间", render: (row) => <span className="mono text-[11px] text-gray-500">{fmtDateTime(row.run_at)}</span> },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Activity}
        title="结论稳定性分析"
        subtitle={`价值评估 ${assessId || "未选择"} · 同配置、同种子集重跑 · 一致率 < 80% 强制“不确定”`}
        extras={
          data ? (
            <Pill tone={STABILITY_INFO[data.stability]?.tone ?? "gray"}>{STABILITY_INFO[data.stability]?.label ?? data.stability}</Pill>
          ) : null
        }
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportCsv} disabled={!assessId}>
              <Download />
              导出明细
            </button>
            {can("mateval:value") && (
              <button type="button" className="btn btn-primary btn-sm" disabled={!assessId} onClick={() => setRecordOpen(true)}>
                <Plus />
                发起重跑登记
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">价值评估：</span>
          <Select
            ariaLabel="价值评估"
            value={assessId}
            onChange={setAssessId}
            options={(assessments.data?.items ?? []).map((item) => ({
              value: item.assess_id,
              label: `${item.assess_id} · ${item.dataset_id ?? ""}`,
            }))}
            width="w-[420px]"
            placeholder="选择价值评估"
          />
          <span className="flex-1" />
          <button type="button" className="btn btn-outline btn-sm" onClick={() => void reruns.refetch().then(() => summary.refetch())}>
            <RefreshCw />
            刷新
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          只列出已完成的价值评估；异常运行保留在明细中供追溯，但不计入均值与等级一致率。
        </div>
      </div>

      <StatRow>
        <StatCard icon={Gauge} tone="main" label="有效重跑均值（价值分）" value={data?.mean != null ? fmtNum(data.mean) : "—"} />
        <StatCard
          icon={Activity}
          tone="warn"
          label={`标准差 · 变异系数 ${data?.cv != null ? fmtPercent(data.cv) : "—"}`}
          value={data?.std != null ? fmtNum(data.std) : "—"}
        />
        <StatCard
          icon={Target}
          tone={data ? (data.grade_consistency < 0.8 ? "err" : "ok") : "gray"}
          label="等级一致率 · 临界阈值 80%"
          value={data ? fmtPercent(data.grade_consistency) : "—"}
        />
        <StatCard
          icon={TriangleAlert}
          tone={data && data.outlier_runs > 0 ? "err" : "gray"}
          label="异常运行 · 已排除出均值"
          value={data?.outlier_runs ?? 0}
        />
      </StatRow>

      {data?.stability === "unstable" && (
        <div className="alert-bar alert-bar-err mb-4">
          <TriangleAlert className="size-4" />
          <span>
            <b>稳定性判定：不稳定</b>：等级一致率 {fmtPercent(data.grade_consistency)} 低于 80%，价值结论强制降级为「不确定」，画像页不得显示 A / B 等级。
          </span>
        </div>
      )}
      {data?.stability === "moderate" && (
        <div className="alert-bar alert-bar-warn mb-4">
          <TriangleAlert className="size-4" />
          <span>
            <b>稳定性判定：中等（临界）</b>：等级一致率 {fmtPercent(data.grade_consistency)}，若低于 80% 将强制「不确定」。
          </span>
        </div>
      )}
      {data?.stability === "insufficient" && (
        <div className="alert-bar alert-bar-warn mb-4">
          <TriangleAlert className="size-4" />
          <span>
            <b>有效运行不足 3 次</b>：不出具稳定/不稳定结论；请补充重跑后复核。
          </span>
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <Activity className="size-4 text-main-600" />
              <span className="text-sm font-semibold">重跑得分分布</span>
              <span className="text-[11px] text-muted-foreground">
                灰带为 μ ± 1σ {band ? `（${fmtNum(band.low)} – ${fmtNum(band.high)}）` : ""}
              </span>
              <span className="flex-1" />
              <Pill tone="gray">{data?.effective_runs ?? 0} 次有效 / {data?.total_runs ?? 0} 次</Pill>
            </div>
            <div className="space-y-2 p-4">
              {rows.length === 0 ? (
                <EmptyState icon={Activity} title="暂无重跑记录" hint="登记至少 3 次重跑后才能判断稳定性。" />
              ) : (
                rows.map((row) => {
                  const width = Math.max(2, Math.min(100, row.value_score));
                  return (
                    <div key={row.rerun_id} className="flex items-center gap-3 text-[13px]">
                      <span className="w-8 shrink-0 text-right mono text-[11px] text-muted-foreground">{String(row.run_no).padStart(2, "0")}</span>
                      <div className="relative h-2.5 flex-1 overflow-hidden rounded-full bg-muted">
                        <div
                          className={`h-full rounded-full ${row.outlier ? "bg-error-500" : "bg-main-500"}`}
                          style={{ width: `${width}%` }}
                        />
                        {data?.mean != null && (
                          <span
                            className="absolute top-0 h-full w-px bg-gray-700/70"
                            style={{ left: `${Math.max(0, Math.min(100, meanLine))}%` }}
                          />
                        )}
                      </div>
                      <span className="w-14 shrink-0 text-right tabular-nums">{fmtNum(row.value_score)}</span>
                      <span className="w-10 shrink-0 text-right">
                        <Pill tone={row.grade === "A" ? "ok" : row.grade === "B" ? "main" : row.grade === "C" ? "warn" : "err"}>{row.grade}</Pill>
                      </span>
                    </div>
                  );
                })
              )}
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <Activity className="size-4 text-main-600" />
              <span className="text-sm font-semibold">重跑明细</span>
              <span className="text-[11px] text-muted-foreground">异常运行保留供追溯，不计入均值</span>
              <span className="flex-1" />
              <Pill tone="gray">{rows.length} 条</Pill>
            </div>
            <DataTable
              columns={columns}
              rows={rows}
              rowKey={(row) => row.rerun_id}
              empty={
                reruns.isError ? (
                  <EmptyState
                    icon={Activity}
                    title="重跑明细加载失败"
                    hint={reruns.error instanceof Error ? reruns.error.message : "请稍后重试。"}
                  />
                ) : (
                  <EmptyState icon={Activity} title="暂无重跑记录" hint="登记重跑后在此查看明细。" />
                )
              }
            />
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">稳定性口径</span>
              <span className="ml-auto">
                <Pill tone={data ? (STABILITY_INFO[data.stability]?.tone ?? "gray") : "gray"}>
                  {data ? STABILITY_INFO[data.stability]?.label ?? data.stability : "未计算"}
                </Pill>
              </span>
            </div>
            <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
              <dt>有效运行</dt>
              <dd className="tabular-nums">{data?.effective_runs ?? 0}</dd>
              <dt>异常运行</dt>
              <dd className="tabular-nums">{data?.outlier_runs ?? 0}</dd>
              <dt>众数等级</dt>
              <dd className="tabular-nums">{data?.mode_grade ?? "—"}</dd>
              <dt>等级一致率</dt>
              <dd className="tabular-nums">{data ? fmtPercent(data.grade_consistency) : "—"}</dd>
              <dt>最低 / 最高</dt>
              <dd className="tabular-nums">
                {data?.min_score != null ? `${fmtNum(data.min_score)} / ${fmtNum(data.max_score)}` : "—"}
              </dd>
            </dl>
            {data?.conclusion_forced_uncertain && (
              <div className="alert-bar alert-bar-err mt-3 !mb-0">
                <TriangleAlert className="size-4" />
                <span>一致率低于 80%，价值结论强制“不确定”。</span>
              </div>
            )}
          </div>

          <div className="alert-bar alert-bar-info !mb-0">
            <Activity className="size-4" />
            <span>标准差与一致率只统计正常运行；异常运行必须保留排除理由，便于复核。</span>
          </div>
        </aside>
      </div>

      {recordOpen && assessId && <RecordDialog assessId={assessId} nextRunNo={nextRunNo} onClose={() => setRecordOpen(false)} />}
    </div>
  );
}
