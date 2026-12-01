/**
 * 运营看板（照原型 ops-dashboard.html）。
 *
 * GET /api/mateval/ops/dashboard   任务/等级/门控/待办/趋势/告警
 * GET /api/mateval/ops/metrics/overview
 * GET /api/mateval/ops/gate-hits/stats
 */
import { BarChart3, Download, RefreshCw, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { API_BASE, apiGet } from "@/lib/api";
import {
  fmtDateTime,
  fmtDuration,
  fmtNum,
  fmtPercent,
  gradeDistColor,
  gradeDistLabel,
} from "@/lib/format";
import { useGateHitStats, useOpsDashboard } from "@/queries/ops";
import type { GateHitStatsItem } from "@/queries/ops";

const PAGE_SIZE = 15;

function buildPolyline(values: number[], max: number, width = 640, height = 120): string {
  if (values.length === 0) return "";
  const step = values.length > 1 ? width / (values.length - 1) : width;
  return values
    .map((value, index) => {
      const x = index * step;
      const y = height - (max > 0 ? (value / max) * height : 0);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export function OpsDashboardPage() {
  const navigate = useNavigate();
  const dashQuery = useOpsDashboard();
  const gateQuery = useGateHitStats();
  const [reportBusy, setReportBusy] = useState(false);
  const dash = dashQuery.data;
  const failed = dashQuery.isError;

  const metrics = dash?.metrics;
  const gradeDist = dash?.grades?.distribution ?? {};
  const gradeTotal = dash?.grades?.total ?? 0;
  const todos = dash?.todos;
  const trend = dash?.trend;

  const trendData = useMemo(() => {
    const series = (trend?.series ?? []).map((item) => ({ name: item.name ?? "", values: item.data ?? [] }));
    const max = Math.max(1, ...series.flatMap((item) => item.values));
    return { series, max, labels: trend?.labels ?? [] };
  }, [trend]);

  const gateRows = gateQuery.data?.by_gate ?? [];
  const gateTotal = gateQuery.data?.total ?? 0;

  const gateColumns: DataColumn<GateHitStatsItem>[] = [
    { key: "gate", header: "门控", render: (row) => <Pill tone="err">{String(row.gate ?? "—")}</Pill> },
    {
      key: "count",
      header: "命中次数",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtNum(Number(row.count ?? 0)),
    },
  ];

  const downloadReport = async () => {
    setReportBusy(true);
    try {
      const data = await apiGet<Record<string, unknown> & { generated_at?: string }>(`${API_BASE}/ops/dashboard/report`);
      const stamp = String(data.generated_at ?? new Date().toISOString()).slice(0, 10);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `mateval-daily-report-${stamp}.json`;
      anchor.click();
      URL.revokeObjectURL(url);
      toast.success("运营日报已生成并开始下载");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "生成运营日报失败");
    } finally {
      setReportBusy(false);
    }
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={BarChart3}
        title="运营看板"
        subtitle="运营管理 / 任务、等级、门控与待办的集中视图"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" disabled={reportBusy} onClick={() => void downloadReport()}>
              <Download />
              {reportBusy ? "生成中…" : "运营日报"}
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void dashQuery.refetch()}>
              <RefreshCw />
              刷新
            </button>
          </>
        }
      />

      {/* 指标卡 */}
      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: "近 30 天任务", value: failed ? "—" : fmtNum(metrics?.tasks?.total), hint: `成功 ${fmtNum(metrics?.tasks?.succeeded)} · 失败 ${fmtNum(metrics?.tasks?.failed)}` },
          { label: "任务成功率", value: failed ? "—" : fmtPercent(metrics?.success_rate), hint: "近 30 天已结束任务" },
          { label: "平均耗时", value: failed ? "—" : fmtDuration(metrics?.avg_duration_seconds), hint: "成功任务均值（分:秒）" },
          { label: "门控命中", value: failed ? "—" : fmtNum(dash?.gate_hits?.count_30d), hint: `近 30 天命中率 ${fmtPercent(metrics?.gate_hit_rate)}` },
        ].map((card) => (
          <div key={card.label} className="rounded-lg border border-border bg-card px-4 py-3">
            <div className="text-[12px] text-muted-foreground">{card.label}</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-gray-900">{card.value}</div>
            <div className="mt-0.5 text-[11px] text-muted-foreground">{card.hint}</div>
          </div>
        ))}
      </div>

      <div className="mb-4 grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        {/* 趋势 */}
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 flex items-center gap-2">
            <div className="text-[13px] font-semibold">近 30 天评价任务趋势</div>
            <span className="flex-1" />
            {trendData.series.map((item, index) => (
              <span key={item.name} className="flex items-center gap-1 text-[11px] text-muted-foreground">
                <span
                  className="inline-block size-2 rounded-full"
                  style={{ backgroundColor: item.name.includes("失败") ? "#dc2626" : index === 0 ? "#059669" : "#4f46e5" }}
                />
                {item.name}
              </span>
            ))}
          </div>
          {trendData.series.length === 0 ? (
            <div className="py-12 text-center text-[13px] text-muted-foreground">暂无趋势数据</div>
          ) : (
            <svg viewBox="0 0 640 120" preserveAspectRatio="none" className="h-[140px] w-full">
              {[0, 0.25, 0.5, 0.75, 1].map((ratio) => (
                <line key={ratio} x1="0" y1={120 - ratio * 120} x2="640" y2={120 - ratio * 120} stroke="#e5e7eb" strokeWidth="1" />
              ))}
              {trendData.series.map((item, index) => (
                <polyline
                  key={item.name}
                  fill="none"
                  stroke={item.name.includes("失败") ? "#dc2626" : index === 0 ? "#059669" : "#4f46e5"}
                  strokeWidth="2"
                  points={buildPolyline(item.values, trendData.max)}
                />
              ))}
            </svg>
          )}
          <div className="mt-1 flex justify-between text-[10px] text-muted-foreground">
            {trendData.labels.length > 0 && (
              <>
                <span>{trendData.labels[0]}</span>
                <span>{trendData.labels[trendData.labels.length - 1]}</span>
              </>
            )}
          </div>
        </div>

        {/* 等级分布 + 待办 */}
        <div className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <div className="text-[13px] font-semibold">生效报告等级分布</div>
              <span className="text-[12px] text-muted-foreground">共 {failed ? "—" : fmtNum(gradeTotal)} 份</span>
            </div>
            {["A", "B", "C", "D", "limited"].map((key) => {
              const count = gradeDist[key] ?? 0;
              const pct = gradeTotal > 0 ? Math.round((count / gradeTotal) * 100) : 0;
              return (
                <div key={key} className="mb-2 last:mb-0">
                  <div className="flex items-center justify-between text-[12px]">
                    <span>{gradeDistLabel(key)}</span>
                    <span className="tabular-nums text-muted-foreground">{count}</span>
                  </div>
                  <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-gray-150">
                    <i className={`block h-full rounded-full ${gradeDistColor(key)}`} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">我的待办</div>
            <div className="space-y-2 text-[13px]">
              {[
                { label: "待复核", value: todos?.pending_reviews, to: "/reviews" },
                { label: "超时复核", value: todos?.overdue_reviews, to: "/reviews" },
                { label: "未结申诉", value: todos?.open_disputes, to: "/disputes" },
              ].map((item) => (
                <button
                  key={item.label}
                  type="button"
                  className="flex w-full items-center justify-between rounded-md px-1 py-1 text-left hover:bg-gray-25"
                  onClick={() => void navigate(item.to)}
                >
                  <span className="text-muted-foreground">{item.label}</span>
                  <span className="tabular-nums font-medium">{failed ? "—" : fmtNum(item.value ?? 0)}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="mb-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        {/* 告警 */}
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 flex items-center gap-2">
            <TriangleAlert className="size-4 text-warn-700" />
            <div className="text-[13px] font-semibold">告警</div>
            <span className="text-[12px] text-muted-foreground">{(dash?.alerts ?? []).length} 条</span>
          </div>
          {(dash?.alerts ?? []).length === 0 ? (
            <div className="py-6 text-center text-[13px] text-muted-foreground">暂无告警</div>
          ) : (
            <ul className="space-y-2">
              {(dash?.alerts ?? []).map((alert, index) => (
                <li key={`${alert.kind}-${alert.id}-${index}`} className="rounded-lg border border-border px-3 py-2">
                  <div className="flex items-center gap-2">
                    <Pill tone={alert.severity === "critical" ? "err" : "warn"}>
                      {alert.severity === "critical" ? "严重" : "警告"}
                    </Pill>
                    <span className="min-w-0 flex-1 truncate text-[13px]">{alert.title ?? "—"}</span>
                  </div>
                  <div className="mt-1 text-[11px] text-muted-foreground">
                    {alert.detail ?? ""} · {fmtDateTime(alert.at)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* 门控命中统计 */}
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
            <div className="text-[13px] font-semibold">门控命中统计</div>
            <span className="text-[12px] text-muted-foreground">近 30 天</span>
          </div>
          <DataTable
            columns={gateColumns}
            rows={gateRows}
            loading={gateQuery.isLoading}
            rowKey={(row, index) => `${row.gate ?? "gate"}-${index}`}
            empty={<EmptyState icon={BarChart3} title="暂无门控命中" hint="G1–G5 命中后会在此汇总" />}
            footer={
              <div className="border-t border-border bg-gray-25 px-4 py-2 text-xs text-muted-foreground">
                近 {gateQuery.data?.window_days ?? 90} 天共 {fmtNum(gateTotal)} 次命中
              </div>
            }
          />
        </div>
      </div>
    </div>
  );
}
