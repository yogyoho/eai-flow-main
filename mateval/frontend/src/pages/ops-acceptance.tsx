/**
 * P-29 考核指标看板（照原型 p-29-acceptance-dashboard.html）。
 *
 * 每张卡可下钻到来源表与统计 SQL；来源未接入显示 PENDING，不伪造数值。
 */
import { Activity, Building2, Database, Download, Gauge, Globe, Network, RefreshCw, Timer, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtNum, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useAcceptance, useDailyMetrics, useSnapshotMetrics } from "@/queries/metrics";
import type { AcceptanceCard, DailyMetric } from "@/queries/metrics";

const STATUS_INFO: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" | "info" }> = {
  met: { label: "达标", tone: "ok" },
  missed: { label: "未达标", tone: "err" },
  na: { label: "N/A", tone: "gray" },
  pending_source: { label: "PENDING", tone: "info" },
  no_target: { label: "目标缺失", tone: "warn" },
};

const ICONS: Record<string, typeof Database> = {
  availability_rate: Database,
  coverage_rate: Gauge,
  adoption_rate: Activity,
  review_kappa: Gauge,
  avg_turnaround_hours: Timer,
};

const PERIODS = [
  { value: "6m", label: "近 6 月" },
  { value: "12m", label: "2026 年度" },
];

type ScopeTab = "global" | "tenant" | "node";

const SCOPES: { value: ScopeTab; label: string; icon: typeof Globe }[] = [
  { value: "global", label: "全局口径", icon: Globe },
  { value: "tenant", label: "按租户", icon: Building2 },
  { value: "node", label: "按节点", icon: Network },
];

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function formatValue(card: AcceptanceCard): string {
  if (card.value == null) return card.status === "pending_source" ? "PENDING" : "N/A";
  if (card.unit === "%") return fmtPercent(card.value);
  if (card.unit === "h") return `${fmtNum(card.value)} h`;
  return fmtNum(card.value);
}

function formatTarget(card: AcceptanceCard): string {
  if (card.target == null) return "—";
  const prefix = card.direction === "gte" ? "≥ " : "≤ ";
  if (card.unit === "%") return `${prefix}${fmtPercent(card.target)}`;
  if (card.unit === "h") return `${prefix}${fmtNum(card.target)} h`;
  return `${prefix}${fmtNum(card.target)}`;
}

function Trend({ series }: { series: DailyMetric[] }) {
  const points = series.filter((item) => item.value != null);
  if (points.length < 2) return <span className="text-[11px] text-muted-foreground">暂无趋势</span>;
  const values = points.map((item) => item.value as number);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const coords = points
    .map((item, index) => {
      const x = (index / (points.length - 1)) * 120;
      const y = 28 - ((item.value! - min) / span) * 24;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg viewBox="0 0 120 32" className="h-8 w-[120px]" role="img" aria-label="指标趋势">
      <polyline className="stroke-main-600" strokeWidth={2} fill="none" points={coords} />
    </svg>
  );
}

export function AcceptanceDashboard() {
  const { can } = usePermissions();
  const [period, setPeriod] = useState("6m");
  const [scopeTab, setScopeTab] = useState<ScopeTab>("global");
  const [defCard, setDefCard] = useState<AcceptanceCard | null>(null);

  const windowTo = useMemo(() => isoDate(new Date()), []);
  const windowFrom = useMemo(() => {
    const date = new Date(windowTo);
    date.setMonth(date.getMonth() - (period === "12m" ? 12 : 6));
    return isoDate(date);
  }, [period, windowTo]);

  const acceptance = useAcceptance(windowFrom, windowTo);
  const daily = useDailyMetrics(windowFrom, windowTo);
  const snapshot = useSnapshotMetrics();

  const data = acceptance.data;
  const cards = data?.cards ?? [];
  const missed = cards.filter((card) => card.status === "missed");
  const pendingSource = cards.filter((card) => card.status === "pending_source").length;
  const unconfirmed = cards.filter((card) => !card.confirmed).length;
  const seriesByKey = useMemo(() => {
    const map = new Map<string, DailyMetric[]>();
    for (const row of daily.data ?? []) {
      const list = map.get(row.metric_key) ?? [];
      list.push(row);
      map.set(row.metric_key, list);
    }
    return map;
  }, [daily.data]);

  const exportPackage = () => {
    const params = new URLSearchParams({ from: windowFrom, to: windowTo });
    void apiDownload(`${API_BASE}/ops/metrics/export-package?${params.toString()}`, "acceptance-metrics.csv")
      .then(() => toast.success("验收数据包已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const columns: DataColumn<AcceptanceCard>[] = [
    {
      key: "metric",
      header: "指标",
      render: (card) => (
        <div>
          <div className="font-medium">{card.label}</div>
          <div className="mono text-[11px] text-gray-500">{card.metric_key}</div>
        </div>
      ),
    },
    {
      key: "definition",
      header: "口径摘要",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (card) => <span className="block max-w-[360px] text-[12px] text-muted-foreground">{card.definition}</span>,
    },
    { key: "target", header: "目标", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: formatTarget },
    {
      key: "value",
      header: "实际",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (card) => (
        <span className={card.status === "missed" ? "text-error-700" : undefined}>{formatValue(card)}</span>
      ),
    },
    {
      key: "status",
      header: "达标",
      render: (card) => <Pill tone={STATUS_INFO[card.status]?.tone ?? "gray"}>{STATUS_INFO[card.status]?.label ?? card.status}</Pill>,
    },
    {
      key: "trend",
      header: "趋势",
      render: (card) => <Trend series={seriesByKey.get(card.metric_key) ?? []} />,
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (card) => (
        <button type="button" className="btn btn-ghost btn-text" onClick={() => setDefCard(card)}>
          口径
        </button>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Gauge}
        title="考核指标看板"
        subtitle={`运营与审计 / 统计周期 ${data?.window.from ?? windowFrom} ~ ${data?.window.to ?? windowTo} · 数据截止 ${windowTo} 24:00`}
        extras={
          <>
            <Pill tone="gray">P-29</Pill>
            {missed.length > 0 && (
              <Pill tone="err">
                <TriangleAlert className="size-3" />
                {missed.length} 项未达标
              </Pill>
            )}
          </>
        }
        actions={
          <>
            <Select ariaLabel="统计周期" value={period} onChange={setPeriod} options={PERIODS} width="w-[120px]" />
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void acceptance.refetch()}>
              <RefreshCw />
              刷新
            </button>
            {can("mateval:ops") && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={snapshot.isPending}
                onClick={() =>
                  snapshot.mutate(undefined, {
                    onSuccess: (result) => toast.success(`指标快照已写入：${result.metric_date}`),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "快照失败"),
                  })
                }
              >
                写入快照
              </button>
            )}
            <button type="button" className="btn btn-primary btn-sm" onClick={exportPackage}>
              <Download />
              导出验收数据包
            </button>
          </>
        }
      />

      <StatRow>
        {cards.length === 0
          ? [0, 1, 2, 3, 4].map((index) => (
              <StatCard key={index} icon={Gauge} tone="gray" label="加载中…" value="—" />
            ))
          : cards.map((card) => (
              <StatCard
                key={card.metric_key}
                icon={ICONS[card.metric_key] ?? Gauge}
                tone={card.status === "missed" ? "err" : card.status === "met" ? "ok" : card.status === "pending_source" ? "info" : "warn"}
                label={`${card.label}${card.target != null ? ` · 目标 ${formatTarget(card)}` : ""}`}
                value={formatValue(card)}
              />
            ))}
      </StatRow>

      {missed.length > 0 && (
        <div className="alert-bar alert-bar-warn mb-4">
          <TriangleAlert className="size-4" />
          <span>
            <b>{missed.length} 项指标未达标</b>：
            {missed.map((card) => `${card.label} ${formatValue(card)}（目标 ${formatTarget(card)}）`).join("；")}。
            验收数据包将附带未达标说明与整改计划，不允许隐藏缺口。
          </span>
        </div>
      )}
      {data?.disclaimer && (
        <div className="mb-4 text-[11px] text-muted-foreground">{data.disclaimer}</div>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
            <Gauge className="size-4 text-main-600" />
            <span className="text-sm font-semibold">验收指标</span>
            <span className="text-[11px] text-muted-foreground">点击「口径」查看定义、来源表与统计 SQL</span>
            <span className="flex-1" />
            <Pill tone="gray">
              {data ? `${data.met} 达标 / ${data.missed} 未达标 / ${data.pending} 待接入或 N/A` : "—"}
            </Pill>
          </div>
          <div className="flex items-center gap-1 overflow-x-auto px-2">
            {SCOPES.map((scope) => {
              const Icon = scope.icon;
              const active = scopeTab === scope.value;
              return (
                <button
                  key={scope.value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setScopeTab(scope.value)}
                  className={`-mb-px inline-flex h-9 shrink-0 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                    active
                      ? "border-main-600 font-semibold text-main-600"
                      : "border-transparent text-muted-foreground hover:text-gray-900"
                  }`}
                >
                  <Icon className="size-3.5" />
                  {scope.label}
                </button>
              );
            })}
          </div>
          {scopeTab === "global" ? (
            <DataTable
              columns={columns}
              rows={cards}
              loading={acceptance.isLoading}
              rowKey={(card) => card.metric_key}
              empty={
                acceptance.isError ? (
                  <EmptyState
                    icon={TriangleAlert}
                    title="考核指标加载失败"
                    hint={acceptance.error instanceof Error ? acceptance.error.message : "请稍后重试或检查 mateval:ops 权限。"}
                  />
                ) : (
                  <EmptyState icon={Gauge} title="暂无指标" hint="检查考核目标配置与数据来源。" />
                )
              }
            />
          ) : (
            <EmptyState
              icon={scopeTab === "tenant" ? Building2 : Network}
              title={scopeTab === "tenant" ? "租户维度未接入" : "节点维度未接入"}
              hint={`数据模型已按 ${scopeTab} 预留 scope_type / scope_id，当前后端只计算全局口径；接入后在此按${scopeTab === "tenant" ? "租户" : "节点"}拆分，不用全局值代替。`}
            />
          )}
          <div className="flex items-start gap-2 border-t border-border bg-gray-25 px-4 py-2 text-[11px] leading-4 text-muted-foreground">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
            <span>目标值待与考核办法确认；未接入来源的指标明确标注 PENDING，不伪造数值。</span>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 flex items-center gap-2">
              <Download className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">验收数据包</span>
            </div>
            <dl className="desc-grid grid-cols-[76px_minmax(0,1fr)] text-[11px]">
              <dt>周期</dt>
              <dd className="tabular-nums">
                {windowFrom} ~ {windowTo}
              </dd>
              <dt>范围</dt>
              <dd>全局口径 · {cards.length} 项指标</dd>
              <dt>内容</dt>
              <dd>指标值 / 目标 / 来源 / 计算时间 / 分子分母</dd>
              <dt>校验</dt>
              <dd>CSV 随附清单，接收方按清单核对字段与行数</dd>
            </dl>
            {missed.length > 0 ? (
              <div className="alert-bar alert-bar-warn mt-3 !mb-0">
                <TriangleAlert className="size-4" />
                <span>
                  数据包含 {missed.length} 项未达标指标，缺口说明不可删除。
                </span>
              </div>
            ) : (
              <div className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
                当前窗口内没有未达标指标；未接入指标不计入达标率。
              </div>
            )}
            <button type="button" className="btn btn-primary mt-3 w-full" onClick={exportPackage}>
              <Download />
              导出数据包
            </button>
            <div className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
              导出为 CSV；文件签名锚定尚未接入，接收方按清单核对来源与计算时间。
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 flex items-center gap-2">
              <TriangleAlert className="size-4 text-warn-700" />
              <span className="text-[13px] font-semibold">覆盖率缺口</span>
              <span className="flex-1" />
              <Pill tone={missed.length > 0 ? "err" : "ok"}>{missed.length} 项未达标</Pill>
            </div>
            {missed.length === 0 ? (
              <div className="text-[11px] leading-relaxed text-muted-foreground">当前窗口没有未达标指标。</div>
            ) : (
              <ul className="space-y-1.5 text-[11px] leading-relaxed">
                {missed.map((card) => (
                  <li key={card.metric_key} className="flex items-start justify-between gap-2">
                    <span className="text-muted-foreground">{card.label}</span>
                    <span className="shrink-0 tabular-nums text-error-700">
                      {formatValue(card)} / {formatTarget(card)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-3 border-t border-border pt-2.5 text-[11px] leading-relaxed text-muted-foreground">
              未接入来源 {pendingSource} 项、目标待确认 {unconfirmed} 项；这两类不计入达标率，也不能用估算值补齐。
            </div>
          </div>
        </aside>
      </div>

      {defCard && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setDefCard(null)} />
          <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-kpi-def">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-kpi-def">
                {defCard.label} · 口径
              </div>
              <div className="dialog-description mono">{defCard.metric_key}</div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
                <dt>定义</dt>
                <dd>{defCard.definition}</dd>
                <dt>目标</dt>
                <dd className="tabular-nums">
                  {formatTarget(defCard)}{" "}
                  <Pill tone={defCard.confirmed ? "ok" : "warn"}>{defCard.confirmed ? "已确认" : "待考核办法确认"}</Pill>
                </dd>
                <dt>实际</dt>
                <dd className="tabular-nums">{formatValue(defCard)}</dd>
                <dt>分子 / 分母</dt>
                <dd className="tabular-nums">
                  {defCard.numerator} / {defCard.denominator}
                </dd>
                <dt>来源表</dt>
                <dd className="mono break-all">mev_dataset / mev_eval_report / mev_eval_task / mev_usage_event</dd>
              </dl>
              <div>
                <div className="mb-1.5 text-[11px] text-muted-foreground">统计 SQL / 来源说明</div>
                <pre className="eai-thin-scrollbar overflow-x-auto rounded-lg border border-border bg-gray-25 p-3 text-[11px] leading-5 whitespace-pre-wrap">
                  {defCard.source_sql ?? "未配置来源"}
                </pre>
              </div>
              {defCard.note && <div className="alert-bar alert-bar-info !mb-0">{defCard.note}</div>}
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setDefCard(null)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
