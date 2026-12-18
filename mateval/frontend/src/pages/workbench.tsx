/**
 * 工作台（照原型 index.html 区块标记）。
 *
 * 数据：GET /api/v1/ops/dashboard（失败整卡降级为 —）+
 * GET /api/v1/eval/reports?page_size=5 最近发布。
 * dashboard 契约字段缺失时逐格兜底为 "—"。
 */
import {
  Ban,
  ChartColumn,
  ClipboardCheck,
  Database,
  FileText,
  LayoutDashboard,
  ListChecks,
  Plus,
  RefreshCw,
  TrendingUp,
} from "lucide-react";
import { toast } from "sonner";
import { useNavigate } from "react-router-dom";

import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtNum, fmtShortTime, gradeDistColor, gradeDistLabel, reportStatusInfo, type PillTone } from "@/lib/format";
import { useEvalReports } from "@/queries/eval";
import { useOpsDashboard } from "@/queries/ops";

/** 迷你折线坐标：viewBox 0 0 680 220，绘图区 x∈[44,668] y∈[14,192]。 */
function buildPoints(values: number[], max: number): string {
  if (values.length === 0) return "";
  const spanX = 668 - 44;
  const spanY = 192 - 14;
  const step = values.length > 1 ? spanX / (values.length - 1) : 0;
  const peak = max > 0 ? max : 1;
  return values
    .map((v, i) => {
      const safe = Number.isFinite(v) ? Math.max(0, v) : 0; // 后端趋势序列的空位（null/undefined）按 0 计
      const x = 44 + step * i;
      const y = 192 - (safe / peak) * spanY;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function pickSeries(trend: { series?: { name?: string; data?: number[] }[] } | undefined): {
  values: number[][];
  names: string[];
} {
  const raw = trend?.series;
  if (!Array.isArray(raw) || raw.length === 0) return { values: [], names: [] };
  const values = raw.slice(0, 2).map((s) => (s.data ?? []).map(Number));
  const names = raw.slice(0, 2).map((s, i) => s.name ?? SERIES_LABELS[i] ?? `系列 ${i + 1}`);
  return { values, names };
}

const SERIES_COLORS = ["#4f46e5", "#059669"];
const SERIES_LABELS = ["成功", "失败"];

/** 序列颜色：失败红、成功绿，其余按序号取原型固定色（靛蓝 / 绿）。 */
function seriesColor(name: string | undefined, index: number): string {
  if (name && name.includes("失败")) return "#dc2626";
  if (name && name.includes("成功")) return "#059669";
  return SERIES_COLORS[index] ?? "#4f46e5";
}

/** 纵轴刻度步长：取 1/2/5×10ⁿ 中最小的不小于 raw 的值，保证刻度是整数或一位小数。 */
function niceStep(raw: number): number {
  if (!Number.isFinite(raw) || raw <= 0) return 1;
  const exp = Math.floor(Math.log10(raw));
  const base = 10 ** exp;
  const n = raw / base;
  const mult = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return mult * base;
}

/** 横轴标签：30 天全量会互相压住，按步长抽稀并只保留 MM-DD。 */
const MAX_X_LABELS = 8;

function thinLabels(labels: string[]): Array<{ index: number; text: string }> {
  const stride = Math.max(1, Math.ceil(labels.length / MAX_X_LABELS));
  return labels
    .map((label, index) => ({ index, text: label.length === 10 ? label.slice(5) : label }))
    .filter((_, index) => index % stride === 0);
}

export function Workbench() {
  const navigate = useNavigate();
  const dashboardQuery = useOpsDashboard();
  const dash = dashboardQuery.data;
  const failed = dashboardQuery.isError;

  const reportsQuery = useEvalReports({ page: 1, pageSize: 5 });
  const recentReports = reportsQuery.data?.items ?? [];

  const datasetsTotal = dash?.datasets?.total;
  const activeTasks = dash?.datasets?.active_tasks;
  const publishedReports = dash?.grades?.total;
  const pendingReviews = dash?.todos?.pending_reviews;
  const gateHits = dash?.gate_hits?.count_30d;

  const dist = dash?.grades?.distribution;
  const distEntries: Array<[string, number]> = dist
    ? ([
        ["A", dist.A ?? 0],
        ["B", dist.B ?? 0],
        ["C", dist.C ?? 0],
        ["D", dist.D ?? 0],
        ["limited", dist.limited ?? 0],
      ] as Array<[string, number]>)
    : [];
  const distMax = Math.max(1, ...distEntries.map(([, v]) => v));
  const distTotal = distEntries.reduce((sum, [, v]) => sum + v, 0);

  const series = pickSeries(dash?.trend);
  const trendPeak = Math.max(0, ...series.values.flat());
  const trendTick = niceStep(trendPeak / 4);
  const trendMax = trendTick * 4;
  const trendLabels = dash?.trend?.labels ?? [];

  const dashValue = (v: number | undefined): string => (failed || v === undefined ? "—" : fmtNum(v));

  // 待办：优先用后端逐条明细（复核/申诉/待确认），缺失时回退为计数条。
  const todoItems: Array<{ tag: string; tone: PillTone; title: string; to: string; action_label: string }> = [];
  const todoCounts = dash?.todos;
  for (const item of todoCounts?.items ?? []) {
    if (!item.title || !item.link) continue;
    todoItems.push({
      tag: item.tag ?? "待办",
      tone: (item.tone as PillTone) ?? "warn",
      title: item.title,
      to: item.link,
      action_label: item.action_label ?? "去处理",
    });
  }
  if (todoItems.length === 0 && todoCounts) {
    if ((todoCounts.pending_reviews ?? 0) > 0) {
      todoItems.push({
        tag: "待复核",
        tone: "warn",
        title: `${todoCounts.pending_reviews} 个评价任务等待人工复核`,
        to: "/reviews",
        action_label: "去复核",
      });
    }
    if ((todoCounts.overdue_reviews ?? 0) > 0) {
      todoItems.push({
        tag: "复核超时",
        tone: "err",
        title: `${todoCounts.overdue_reviews} 个复核任务已超 SLA`,
        to: "/reviews",
        action_label: "去处理",
      });
    }
    if ((todoCounts.open_disputes ?? 0) > 0) {
      todoItems.push({
        tag: "申诉待处理",
        tone: "info",
        title: `${todoCounts.open_disputes} 个申诉待仲裁`,
        to: "/disputes",
        action_label: "去仲裁",
      });
    }
  }

  return (
    <div className="p-5">
      {/* 页头 */}
      <PageHeader
        icon={LayoutDashboard}
        title="工作台"
        subtitle="材料数据可信评价 / 数据集可信度与价值评估总览"
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => {
                void dashboardQuery.refetch();
                void reportsQuery.refetch();
                toast.success("已刷新");
              }}
            >
              <RefreshCw />
              刷新
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void navigate("/datasets")}>
              <Plus />
              发起评价
            </button>
          </>
        }
      />

      {/* 统计条：dashboard 失败或字段缺失时逐格 "—" */}
      <StatRow>
        <StatCard icon={Database} tone="main" label="已接入数据集" value={dashValue(datasetsTotal)} to="/datasets" />
        <StatCard
          icon={FileText}
          tone="info"
          label="生效报告"
          value={dashValue(publishedReports)}
          to="/eval/reports"
        />
        <StatCard icon={ListChecks} tone="main" label="进行中任务" value={dashValue(activeTasks)} to="/eval/tasks" />
        <StatCard icon={ClipboardCheck} tone="warn" label="待我复核" value={dashValue(pendingReviews)} to="/reviews" />
        <StatCard icon={Ban} tone="err" label="近 30 天门控" value={dashValue(gateHits)} to="/ops/dashboard" />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="grid gap-4 lg:grid-cols-2">
          {/* 近 30 天评价趋势（MiniLine，照原型标记） */}
          <div className="flex min-h-[220px] flex-col overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <TrendingUp className="size-4 text-main-600" />
              <span className="text-sm font-semibold">近 30 天评价趋势</span>
              <span className="flex-1" />
              <button
                type="button"
                className="btn btn-ghost btn-sm h-6 px-1.5 text-[13px] text-main-600"
                onClick={() => void navigate("/eval/tasks")}
              >
                查看全部
              </button>
            </div>
            <div className="p-3">
              {failed || series.values.length === 0 ? (
                <EmptyState
                  icon={TrendingUp}
                  title="—"
                  hint={failed ? "运营看板数据不可用，已降级显示" : "暂无趋势数据"}
                />
              ) : (
                <>
                  <svg viewBox="0 0 680 220" className="h-[220px] w-full" role="img" aria-label="趋势图">
                    <g>
                      {[0, 1, 2, 3, 4].map((tick) => {
                        const y = 192 - (tick * 178) / 4;
                        const value = trendTick * tick;
                        return (
                          <g key={tick}>
                            <line x1="44" y1={y} x2="668" y2={y} className="stroke-border" />
                            <text x="38" y={y + 4} textAnchor="end" className="fill-muted-foreground text-[10px]">
                              {Number.isInteger(value) ? String(value) : value.toFixed(1)}
                            </text>
                          </g>
                        );
                      })}
                    </g>
                    {series.values.map((values, index) => (
                      <polyline
                        key={index}
                        fill="none"
                        stroke={seriesColor(series.names[index], index)}
                        strokeWidth={2}
                        points={buildPoints(values, trendMax)}
                      />
                    ))}
                    <g className="fill-muted-foreground text-[10px]">
                      {trendLabels.length > 0 ? (
                        thinLabels(trendLabels).map(({ index, text }) => {
                          const spanX = 668 - 44;
                          const step = trendLabels.length > 1 ? spanX / (trendLabels.length - 1) : 0;
                          const x = 44 + step * index;
                          return (
                            <text key={`${index}-${text}`} x={x.toFixed(1)} y={212} textAnchor="middle">
                              {text}
                            </text>
                          );
                        })
                      ) : (
                        <text x={44} y={212} textAnchor="start">
                          —
                        </text>
                      )}
                    </g>
                  </svg>
                  <div className="mt-2 flex flex-wrap items-center justify-center gap-3 text-xs text-muted-foreground">
                    {series.values.map((_, index) => (
                      <span key={index} className="inline-flex items-center gap-1.5">
                        <span className="legend-dot" style={{ backgroundColor: seriesColor(series.names[index], index) }} />
                        {series.names[index] ?? `系列 ${index + 1}`}
                      </span>
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>

          {/* 生效报告等级分布（MiniBars，照原型标记） */}
          <div className="flex min-h-[220px] flex-col overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <ChartColumn className="size-4 text-main-600" />
              <span className="text-sm font-semibold">生效报告等级分布</span>
              <span className="flex-1" />
              <span className="text-[12px] text-muted-foreground">
                共 {failed ? "—" : fmtNum(distTotal)} 份
              </span>
            </div>
            <div className="space-y-3 p-4">
              {failed || distEntries.length === 0 ? (
                <EmptyState icon={ChartColumn} title="—" hint={failed ? "运营看板数据不可用，已降级显示" : undefined} />
              ) : (
                distEntries.map(([key, count]) => (
                  <div key={key} className="grid grid-cols-[120px_1fr_60px] items-center gap-3 text-[13px]">
                    <span className="truncate">{gradeDistLabel(key)}</span>
                    <div className="h-2 overflow-hidden rounded-full bg-muted">
                      <div
                        className={`h-full rounded-full ${gradeDistColor(key)}`}
                        style={{ width: `${Math.round((count / distMax) * 100)}%` }}
                      />
                    </div>
                    <span className="text-right tabular-nums">{fmtNum(count)}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        <div className="grid gap-4">
          {/* 我的待办（dashboard.todos） */}
          <div className="flex min-h-[220px] flex-col overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <ClipboardCheck className="size-4 text-main-600" />
              <span className="text-sm font-semibold">我的待办</span>
              <span className="flex-1" />
              <button
                type="button"
                className="btn btn-ghost btn-sm h-6 px-1.5 text-[13px] text-main-600"
                onClick={() => void navigate("/reviews")}
              >
                查看全部
              </button>
            </div>
            <div>
              {failed || todoItems.length === 0 ? (
                <EmptyState
                  icon={ClipboardCheck}
                  title={failed ? "—" : "暂无待办"}
                  hint={failed ? "运营看板数据不可用，已降级显示" : "当前没有待你处理的复核与申诉"}
                />
              ) : (
                todoItems.map((todo, index) => (
                  <div
                    key={index}
                    className="flex items-center gap-3 border-b px-4 py-2 last:border-0 hover:bg-gray-25"
                  >
                    <Pill tone={todo.tone}>{todo.tag}</Pill>
                    <span className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground" title={todo.title}>
                      {todo.title}
                    </span>
                    <button
                      type="button"
                      className="btn btn-ghost btn-text"
                      onClick={() => void navigate(todo.to)}
                    >
                      {todo.action_label}
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* 最近评价报告（/eval/reports?page_size=5） */}
          <div className="flex min-h-[220px] flex-col overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <FileText className="size-4 text-main-600" />
              <span className="text-sm font-semibold">最近评价报告</span>
              <span className="flex-1" />
              <button
                type="button"
                className="btn btn-ghost btn-sm h-6 px-1.5 text-[13px] text-main-600"
                onClick={() => void navigate("/eval/reports")}
              >
                查看全部
              </button>
            </div>
            <div>
              {reportsQuery.isLoading ? (
                <div className="px-4 py-8 text-center text-[13px] text-muted-foreground">加载中…</div>
              ) : recentReports.length === 0 ? (
                <EmptyState icon={FileText} title="暂无报告" hint="发起评价并发布后在此展示" />
              ) : (
                recentReports.map((report) => {
                  const statusInfo = reportStatusInfo(report.status);
                  return (
                    <button
                      key={report.report_id}
                      type="button"
                      className="flex w-full items-center gap-3 border-b px-4 py-2 text-left last:border-0 hover:bg-gray-25"
                      onClick={() => void navigate(`/eval/reports/${report.report_id}`)}
                    >
                      <GradeBadge grade={report.limited ? "limited" : report.grade} />
                      <span className="min-w-0 flex-1 truncate text-[13px] font-medium" title={report.dataset_title ?? report.report_id}>
                        {report.dataset_title ?? report.report_id}
                      </span>
                      <Pill tone={statusInfo.tone}>{statusInfo.label}</Pill>
                      <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
                        {fmtShortTime(report.published_at ?? report.created_at)}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
