/**
 * 榜单（照原型 leaderboard.html）。
 *
 * 数据面复用评价报告列表：GET /api/mateval/eval/reports?page&page_size
 * 直连后端未提供榜单聚合端点，本页按报告总分在前端排序（最多 100 条），
 * 价值分取自价值评估 GET /api/mateval/value/assessments。
 *
 * 门控命中的数据集保留排名并标红，但不进入交易用价值榜；评价受限的数据集不计价值分。
 */
import { BarChart3, Download, ListOrdered, Trophy } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtConf, fmtScore, gradeDistColor, gradeLabel, gradeTone, scenarioLabel } from "@/lib/format";
import { useDatasets } from "@/queries/datasets";
import { useEvalReports } from "@/queries/eval";
import type { ReportItem } from "@/queries/eval";
import { useValueAssessments } from "@/queries/modules";
import type { ValueAssessmentItem } from "@/queries/modules";

const PAGE_SIZE = 15;

type BoardTab = "trust" | "training" | "trading";

const TABS: Array<{ value: BoardTab; label: string }> = [
  { value: "trust", label: "综合可信" },
  { value: "training", label: "价值 · 训练用" },
  { value: "trading", label: "价值 · 交易用" },
];

interface BoardRow {
  report: ReportItem;
  rank: number;
  datasetTitle: string;
  nodeName?: string;
  domain?: string;
  value?: ValueAssessmentItem;
  /** 同一数据集上一份报告的总分差（无历史报告时为 undefined）。 */
  delta?: number;
}

function isUsable(report: ReportItem): boolean {
  return report.total_score !== null && report.total_score !== undefined;
}

/**
 * 同一数据集可能出具多份报告（复评、定向复算）。榜单每个数据集只占一行，
 * 保留总分最高的一份；平分时取置信度更高、时间更新的一份。
 */
function pickBetterReport(current: ReportItem, candidate: ReportItem): ReportItem {
  const cs = Number(current.total_score ?? 0);
  const ns = Number(candidate.total_score ?? 0);
  if (ns !== cs) return ns > cs ? candidate : current;
  const cc = Number(current.confidence ?? 0);
  const nc = Number(candidate.confidence ?? 0);
  if (nc !== cc) return nc > cc ? candidate : current;
  const ct = current.created_at ? Date.parse(current.created_at) : 0;
  const nt = candidate.created_at ? Date.parse(candidate.created_at) : 0;
  return nt >= ct ? candidate : current;
}

export function Leaderboard() {
  const navigate = useNavigate();
  const [tab, setTab] = useState<BoardTab>("trust");
  const [domain, setDomain] = useState("");
  const [nodeName, setNodeName] = useState("");
  const [page, setPage] = useState(1);

  const reports = useEvalReports({ page: 1, pageSize: 100 });
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const values = useValueAssessments({ page: 1, pageSize: 100 });

  const datasetMap = new Map((datasets.data?.items ?? []).map((item) => [item.dataset_id, item]));
  const domains = [...new Set((datasets.data?.items ?? []).map((item) => item.domain).filter(Boolean))] as string[];
  const nodes = [...new Set((datasets.data?.items ?? []).map((item) => item.node_name).filter(Boolean))] as string[];

  const valueByDataset = new Map<string, ValueAssessmentItem>();
  for (const item of values.data?.items ?? []) {
    if (!item.dataset_id) continue;
    if (!valueByDataset.has(item.dataset_id)) valueByDataset.set(item.dataset_id, item);
  }

  const rows = useMemo<BoardRow[]>(() => {
    const scenario = tab === "trust" ? undefined : tab;
    const filtered = (reports.data?.items ?? []).filter((report) => {
      if (!isUsable(report)) return false;
      const dataset = datasetMap.get(report.dataset_id ?? "");
      if (domain && dataset?.domain !== domain) return false;
      if (nodeName && (dataset?.node_name ?? report.node_name) !== nodeName) return false;
      if (scenario) {
        const assessment = valueByDataset.get(report.dataset_id ?? "");
        if (!assessment || assessment.scenario !== scenario) return false;
      }
      return true;
    });

    const bestByDataset = new Map<string, ReportItem>();
    const scoresByDataset = new Map<string, number[]>();
    for (const report of filtered) {
      const key = report.dataset_id ?? report.report_id;
      const prev = bestByDataset.get(key);
      bestByDataset.set(key, prev ? pickBetterReport(prev, report) : report);
      const scores = scoresByDataset.get(key) ?? [];
      scores.push(Number(report.total_score ?? 0));
      scoresByDataset.set(key, scores);
    }

    const list = [...bestByDataset.values()].sort((a, b) => {
      if (scenario) {
        const av = Number(valueByDataset.get(a.dataset_id ?? "")?.value_score ?? -1);
        const bv = Number(valueByDataset.get(b.dataset_id ?? "")?.value_score ?? -1);
        if (bv !== av) return bv - av;
      }
      const at = Number(a.total_score ?? 0);
      const bt = Number(b.total_score ?? 0);
      if (bt !== at) return bt - at;
      return Number(b.confidence ?? 0) - Number(a.confidence ?? 0);
    });
    return list.map((report, index) => {
      const scores = scoresByDataset.get(report.dataset_id ?? report.report_id) ?? [];
      const previous = scores.filter((score) => score !== Number(report.total_score ?? 0)).sort((a, b) => b - a)[0];
      return {
        report,
        rank: index + 1,
        datasetTitle: report.dataset_title ?? datasetMap.get(report.dataset_id ?? "")?.title ?? report.dataset_id ?? "—",
        nodeName: report.node_name ?? datasetMap.get(report.dataset_id ?? "")?.node_name,
        domain: datasetMap.get(report.dataset_id ?? "")?.domain,
        value: valueByDataset.get(report.dataset_id ?? ""),
        delta: previous === undefined ? undefined : Number(report.total_score ?? 0) - previous,
      };
    });
  }, [reports.data, datasetMap, domain, nodeName, tab, valueByDataset]);

  const total = rows.length;
  const pageRows = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const topRows = rows.slice(0, 10);
  const maxScore = Math.max(...topRows.map((row) => Number(row.report.total_score ?? 0)), 0.0001);
  const newCount = rows.filter((row) => row.delta === undefined).length;
  const changedCount = rows.filter((row) => row.delta !== undefined && Math.abs(row.delta) >= 0.0005).length;

  /**
   * 导出榜单：后端未提供榜单聚合端点（榜单由报告按数据集归并后排序），
   * 因此按当前筛选与排序在前端生成 CSV，口径与表格一致。
   */
  const exportBoard = () => {
    if (rows.length === 0) {
      toast.error("当前筛选下没有可导出的榜单数据");
      return;
    }
    const header = ["排名", "数据集标识", "数据集名称", "节点", "领域", "总分", "等级", "受限", "价值分", "价值场景", "置信度", "较上期"];
    const lines = rows.map((row) => [
      row.rank,
      row.report.dataset_id ?? "",
      row.datasetTitle,
      row.nodeName ?? "",
      row.domain ?? "",
      row.report.total_score ?? "",
      row.report.grade ?? "",
      row.report.limited ? "是" : "否",
      tab === "trust" ? "" : (row.value?.value_score ?? ""),
      tab === "trust" ? "" : scenarioLabel(row.value?.scenario),
      tab === "trust" ? (row.report.confidence ?? "") : (row.value?.confidence ?? ""),
      row.delta === undefined ? "" : row.delta.toFixed(3),
    ]);
    const csv = [header, ...lines]
      .map((cells) => cells.map((cell) => `"${String(cell).replaceAll('"', '""')}"`).join(","))
      .join("\r\n");
    const blob = new Blob([`\ufeff${csv}`], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mateval-leaderboard-${tab}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
    toast.success(`榜单已导出：${TABS.find((item) => item.value === tab)?.label ?? ""} · ${rows.length} 个数据集`);
  };

  const columns: DataColumn<BoardRow>[] = [
    {
      key: "rank",
      header: "排名",
      headerClassName: "w-14",
      className: "px-3 py-2 tabular-nums font-semibold",
      render: (row) => (
        <span className={row.rank <= 3 ? "text-main-600" : undefined}>
          {row.rank}
          {row.rank <= 3 && <Trophy className="ml-1 inline size-3.5" />}
        </span>
      ),
    },
    {
      key: "dataset",
      header: "数据集",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[240px] max-w-[420px]">
          <button
            type="button"
            className="truncate text-left font-medium hover:text-main-600"
            onClick={() => row.report.dataset_id && void navigate(`/datasets/${encodeURIComponent(row.report.dataset_id)}`)}
          >
            {row.datasetTitle}
          </button>
          <div className="mono truncate text-[11px] text-gray-500">{row.report.dataset_id}</div>
        </div>
      ),
    },
    {
      key: "node",
      header: "节点",
      render: (row) => (
        <div>
          <div className="text-[12px]">{row.nodeName ?? "—"}</div>
          <div className="mono text-[11px] text-muted-foreground">{row.domain ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "score",
      header: "总分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums font-semibold",
      render: (row) => (
        <span className={row.report.gate_hits && row.report.gate_hits.length > 0 ? "text-error-600" : undefined}>
          {fmtScore(row.report.total_score)}
        </span>
      ),
    },
    {
      key: "grade",
      header: "等级",
      render: (row) => (
        <span className="inline-flex items-center gap-1">
          <Pill tone={gradeTone(row.report.grade)}>{gradeLabel(row.report.grade)}</Pill>
          {row.report.limited && <Pill tone="gray">受限</Pill>}
          {row.report.gate_hits && row.report.gate_hits.length > 0 && <Pill tone="err">门控</Pill>}
        </span>
      ),
    },
    {
      key: "value",
      header: "价值分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) =>
        row.value?.value_score === null || row.value?.value_score === undefined ? (
          <Pill tone="gray">不可评</Pill>
        ) : (
          <div>
            <div className="font-medium tabular-nums">{fmtScore(row.value.value_score)}</div>
            <div className="text-[11px] text-muted-foreground">{scenarioLabel(row.value.scenario)}</div>
          </div>
        ),
    },
    {
      key: "confidence",
      header: "置信度",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtConf(tab === "trust" ? row.report.confidence : row.value?.confidence),
    },
    {
      key: "delta",
      header: "较上期",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => {
        if (row.delta === undefined) return <span className="text-muted-foreground">—</span>;
        if (Math.abs(row.delta) < 0.0005) return <span className="text-muted-foreground">持平</span>;
        return (
          <span className={row.delta > 0 ? "text-success-700" : "text-error-600"}>
            {row.delta > 0 ? "▲" : "▼"} {Math.abs(row.delta).toFixed(3)}
          </span>
        );
      },
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button
            type="button"
            className="btn btn-ghost btn-text"
            onClick={() => row.report.dataset_id && void navigate(`/datasets/${encodeURIComponent(row.report.dataset_id)}`)}
          >
            详情
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text"
            onClick={() => void navigate(`/eval/reports/${encodeURIComponent(row.report.report_id)}`)}
          >
            报告
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate("/disputes")}>
            申诉
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ListOrdered}
        title="榜单"
        subtitle="可信度评价 / 数据集可信度与价值排名 · 按生效报告总分降序"
        actions={
          <>
            <Pill tone="main">入榜 {total}</Pill>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportBoard}>
              <Download />
              导出榜单
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void navigate("/datasets")}>
              <BarChart3 />
              发起评价
            </button>
          </>
        }
      />

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <span className="text-[13px] text-muted-foreground">领域：</span>
          <Select
            ariaLabel="榜单领域"
            value={domain}
            onChange={(v) => {
              setDomain(v);
              setPage(1);
            }}
            options={[{ value: "", label: "全部领域" }, ...domains.map((d) => ({ value: d, label: d }))]}
            width="w-[130px]"
          />
          <span className="text-[13px] text-muted-foreground">节点：</span>
          <Select
            ariaLabel="榜单节点"
            value={nodeName}
            onChange={(v) => {
              setNodeName(v);
              setPage(1);
            }}
            options={[{ value: "", label: "全部节点" }, ...nodes.map((n) => ({ value: n, label: n }))]}
            width="w-[170px]"
          />
          <span className="flex-1" />
          <span className="text-[11px] text-muted-foreground">
            入榜 {total} · 新上榜 {newCount} · 较上期变动 {changedCount}
          </span>
        </div>
        <div className="flex flex-wrap items-center border-b border-border px-3">
          {TABS.map((item) => {
            const on = tab === item.value;
            return (
              <button
                key={item.value}
                type="button"
                onClick={() => {
                  setTab(item.value);
                  setPage(1);
                }}
                className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                  on ? "border-main-600 font-semibold text-main-600" : "border-transparent text-muted-foreground hover:text-foreground"
                }`}
              >
                {item.label}
              </button>
            );
          })}
          <span className="ml-auto py-1.5 text-[11px] text-muted-foreground">
            按报告总分降序，同分按置信度；门控命中的数据集保留排名并标红
          </span>
        </div>
        <div className="px-4 py-2 text-[11px] text-muted-foreground">
          清单按已加载的前 100 份报告聚合，每个数据集取总分最高的一份；评价受限的数据集不计价值分。
        </div>
      </div>

      <div className="mb-4 rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <BarChart3 className="size-4 text-main-600" />
          <div className="text-[13px] font-semibold">{TABS.find((item) => item.value === tab)?.label} · 前 10 名</div>
          <span className="text-[11px] text-muted-foreground">条长 = 分值 ÷ 1.000</span>
        </div>
        {topRows.length === 0 ? (
          <div className="px-4 py-6 text-center text-[12px] text-muted-foreground">暂无可排名数据</div>
        ) : (
          <div className="space-y-2 px-4 py-3">
            {topRows.map((row) => {
              const score =
                tab === "trust" ? Number(row.report.total_score ?? 0) : Number(row.value?.value_score ?? 0);
              const width = Math.max(2, Math.round((score / maxScore) * 100));
              return (
                <div key={row.report.report_id} className="flex items-center gap-2">
                  <span className="w-5 text-right tabular-nums text-[11px] text-muted-foreground">{row.rank}</span>
                  <span className="w-[46%] truncate text-[12px]" title={row.datasetTitle}>
                    {row.datasetTitle}
                  </span>
                  <div className="h-3 flex-1 overflow-hidden rounded-sm bg-gray-100">
                    <div className={`h-full rounded-sm ${gradeDistColor(row.report.grade ?? "")}`} style={{ width: `${width}%` }} />
                  </div>
                  <Pill tone={gradeTone(row.report.grade)}>{row.report.grade ?? "—"}</Pill>
                  <span className="w-12 text-right tabular-nums text-[12px]">{tab === "trust" ? fmtScore(row.report.total_score) : fmtScore(row.value?.value_score)}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">排名</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 个数据集</span>
        </div>
        <DataTable
          columns={columns}
          rows={pageRows}
          loading={reports.isLoading || values.isLoading}
          rowKey={(row) => row.report.report_id}
          empty={
            reports.isError ? (
              <EmptyState icon={Trophy} title="榜单加载失败" hint={reports.error instanceof Error ? reports.error.message : "请稍后重试"} />
            ) : (
              <EmptyState
                icon={Trophy}
                title="暂无可排名数据"
                hint={tab === "trust" ? "需要已出具总分的评价报告" : "需要对应场景的价值评估结果"}
              />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}
