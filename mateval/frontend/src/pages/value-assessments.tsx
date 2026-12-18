/**
 * 价值评估（照原型 value-assessments.html）。
 *
 * GET  /api/mateval/value/assessments?dataset_id&scenario&status&page&page_size
 * GET  /api/mateval/value/assessments/{assess_id}
 * POST /api/mateval/value/assessments  引用已发布 A/B 级质量报告发起评估
 */
import {
  Award,
  Calculator,
  Coins,
  Download,
  Gauge,
  GitBranch,
  Plus,
  Scale,
  Search,
  Target,
  TrendingUp,
  Trophy,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtConf, fmtDateTime, fmtNum, fmtScore, scenarioLabel, valueDimLabel, valueStatusInfo } from "@/lib/format";
import { useDatasets } from "@/queries/datasets";
import { useEvalReports } from "@/queries/eval";
import { useCreateValueAssessment, useValueAssessment, useValueAssessments } from "@/queries/modules";
import type { ValueAssessmentItem, ValuePeerItem } from "@/queries/modules";
import { usePermissions } from "@/lib/permissions";

const PAGE_SIZE = 15;

const SCENARIO_OPTIONS = [
  { value: "", label: "全部场景" },
  { value: "training", label: "模型训练" },
  { value: "trading", label: "数据交易" },
  { value: "regulation", label: "监管评估" },
];

function datasetShort(id: string | undefined): string {
  if (!id) return "—";
  return id.length > 40 ? `${id.slice(0, 40)}…` : id;
}

interface AttributionRow {
  dimension?: string;
  label?: string;
  weight?: number;
  score?: number;
  contribution?: number;
  note?: string;
  evidence?: unknown;
}

function attributionRows(row: ValueAssessmentItem | undefined): AttributionRow[] {
  if (!row) return [];
  if (Array.isArray(row.attribution) && row.attribution.length > 0) {
    return row.attribution as AttributionRow[];
  }
  if (row.dims && !Array.isArray(row.dims)) {
    return Object.entries(row.dims).map(([key, value]) => ({ dimension: key, score: Number(value) }));
  }
  return [];
}

export function ValueAssessments() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [scenarioInput, setScenarioInput] = useState("");
  const [statusInput, setStatusInput] = useState("");
  const [datasetInput, setDatasetInput] = useState("");
  const [applied, setApplied] = useState<{ scenario: string; status: string; dataset: string }>({
    scenario: "",
    status: "",
    dataset: "",
  });
  const [createOpen, setCreateOpen] = useState(false);

  const query = useValueAssessments({
    page,
    pageSize: PAGE_SIZE,
    scenario: applied.scenario || undefined,
    status: applied.status || undefined,
    datasetId: applied.dataset || undefined,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const columns: DataColumn<ValueAssessmentItem>[] = [
    {
      key: "assess",
      header: "评估编号",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.assess_id}</div>
          <div className="mono text-[11px] text-gray-500" title={row.dataset_id}>
            {datasetShort(row.dataset_id)}
          </div>
        </div>
      ),
    },
    { key: "scenario", header: "场景", render: (row) => <Pill tone="gray">{scenarioLabel(row.scenario)}</Pill> },
    {
      key: "quality",
      header: "质量等级",
      render: (row) => (
        <div className="flex items-center gap-1.5">
          <Pill tone={row.quality_grade === "A" ? "ok" : "main"}>{row.quality_grade ?? "—"}</Pill>
          <span className="tabular-nums text-[12px] text-muted-foreground">{fmtScore(row.quality_score)}</span>
        </div>
      ),
    },
    {
      key: "value",
      header: "价值分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums font-medium",
      render: (row) => fmtScore(row.value_score ?? undefined),
    },
    {
      key: "confidence",
      header: "置信度",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (
        <span className="inline-flex items-center gap-1.5">
          {fmtConf(row.confidence)}
          {row.low_confidence && <Pill tone="warn">低置信</Pill>}
        </span>
      ),
    },
    {
      key: "peer",
      header: "同类排名",
      className: "px-3 py-2 tabular-nums",
      render: (row) =>
        row.peer_rank === null || row.peer_rank === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          `${row.peer_rank} / ${row.peer_total ?? "—"}`
        ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = valueStatusInfo(row.status);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "created",
      header: "评估时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.finished_at ?? row.created_at),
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
            onClick={() => void navigate(`/value/assessments/${row.assess_id}`)}
          >
            详情
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Scale}
        title="价值评估"
        subtitle="可信度评价 / 引用已发布 A/B 级质量报告，按场景计算数据集价值分"
        actions={
          can("mateval:value") ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
              <Plus />
              发起评估
            </button>
          ) : undefined
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[260px]"
            placeholder="数据集标识"
            value={datasetInput}
            onChange={(e) => setDatasetInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(1);
                setApplied({ scenario: scenarioInput, status: statusInput, dataset: datasetInput.trim() });
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">场景：</span>
          <Select ariaLabel="评估场景" value={scenarioInput} onChange={setScenarioInput} options={SCENARIO_OPTIONS} width="w-[120px]" />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="评估状态"
            value={statusInput}
            onChange={setStatusInput}
            options={[
              { value: "", label: "全部状态" },
              { value: "succeeded", label: "已完成" },
              { value: "failed", label: "失败" },
            ]}
            width="w-[120px]"
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ scenario: scenarioInput, status: statusInput, dataset: datasetInput.trim() });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setDatasetInput("");
              setScenarioInput("");
              setStatusInput("");
              setPage(1);
              setApplied({ scenario: "", status: "", dataset: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          价值分只引用已发布且等级 A/B 的质量报告；窗口内无复用事件时标注低置信，不阻断评估。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">价值评估记录</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.assess_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={Scale}
                title="价值评估加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={Scale} title="暂无价值评估" hint="发起评估后在此查看七维得分与同类对标" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {createOpen && <CreateAssessmentDialog onClose={() => setCreateOpen(false)} />}
    </div>
  );
}

function CreateAssessmentDialog({ onClose }: { onClose: () => void }) {
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const [datasetId, setDatasetId] = useState("");
  const [reportId, setReportId] = useState("");
  const [scenario, setScenario] = useState<"training" | "trading" | "regulation">("training");
  const [windowMonths, setWindowMonths] = useState("12");
  const [benchmarkId, setBenchmarkId] = useState("");
  const create = useCreateValueAssessment();

  const reports = useEvalReports({ page: 1, pageSize: 100, datasetId: datasetId || undefined, status: "published" });
  const reportOptions = useMemo(() => {
    const items = (reports.data?.items ?? []).filter((item) => item.grade === "A" || item.grade === "B");
    return [
      { value: "", label: items.length === 0 ? "无可用 A/B 级报告" : "选择质量报告" },
      ...items.map((item) => ({
        value: item.report_id,
        label: `${item.report_id} · ${item.grade ?? "—"} 级 · ${fmtScore(item.total_score)}`,
      })),
    ];
  }, [reports.data]);

  const submit = () => {
    if (!datasetId) {
      toast.error("请选择数据集");
      return;
    }
    if (!reportId) {
      toast.error("请选择已发布的 A/B 级质量报告");
      return;
    }
    create.mutate(
      {
        dataset_id: datasetId,
        quality_report_id: reportId,
        scenario,
        window_months: Number(windowMonths) || 12,
        benchmark_id: benchmarkId.trim() || null,
      },
      {
        onSuccess: () => {
          toast.success("价值评估已完成");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "发起评估失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-value-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-value-title">
            发起价值评估
          </div>
          <div className="dialog-description">同步计算一期七维口径；评估结果一经生成只追加不修改。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="label text-[13px]">数据集</div>
            <Select
              ariaLabel="选择数据集"
              value={datasetId}
              onChange={(value) => {
                setDatasetId(value);
                setReportId("");
              }}
              options={[
                { value: "", label: "选择数据集" },
                ...(datasets.data?.items ?? []).map((item) => ({
                  value: item.dataset_id,
                  label: `${item.title ?? item.dataset_id}（${item.dataset_id}）`,
                })),
              ]}
              width="w-full"
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">质量报告</div>
            <Select
              ariaLabel="选择质量报告"
              value={reportId}
              onChange={setReportId}
              options={reportOptions}
              width="w-full"
            />
            <div className="text-[11px] text-muted-foreground">
              仅列出该数据集已发布、等级 A/B 的报告；报告未发布或等级不足会被后端拒绝。
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">对照实验 ID（可选）</div>
            <input
              className="input mono w-full"
              placeholder="br-2026-12-0091；填写后按已完成贡献标记已验证/预期"
              value={benchmarkId}
              onChange={(event) => setBenchmarkId(event.target.value)}
            />
            <div className="text-[11px] text-muted-foreground">不填只能出“预期价值”；填写已完成的对照实验后才允许标记为已验证价值。</div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">评估场景</div>
              <Select
                ariaLabel="评估场景"
                value={scenario}
                onChange={(value) => setScenario(value as "training" | "trading" | "regulation")}
                options={[
                  { value: "training", label: "模型训练" },
                  { value: "trading", label: "数据交易" },
                  { value: "regulation", label: "监管评估" },
                ]}
                width="w-full"
              />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">统计窗口（月）</div>
              <input
                className="input w-full"
                type="number"
                min={1}
                max={60}
                value={windowMonths}
                onChange={(e) => setWindowMonths(e.target.value)}
              />
            </div>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            <Calculator className="size-3.5" />
            {create.isPending ? "评估中…" : "开始评估"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function ValueAssessmentDetail() {
  const params = useParams();
  const navigate = useNavigate();
  const id = params.id ?? "";
  const detail = useValueAssessment(id || undefined);
  const row = detail.data;
  const rows = attributionRows(row);
  const statusInfo = valueStatusInfo(row?.status);
  const peers = row?.peers ?? [];
  const usage = row?.usage;
  const enablement = row?.enablement;

  return (
    <div className="p-5">
      <PageHeader
        icon={Scale}
        title="价值评估"
        backTo="/value/assessments"
        backLabel="返回价值评估列表"
        subtitle={
          row
            ? `${row.dataset_title ?? datasetShort(row.dataset_id)} · ${row.assess_id} · ${fmtDateTime(row.finished_at ?? row.created_at)}`
            : id
        }
        extras={
          row ? (
            <>
              <Pill tone={statusInfo.tone}>{statusInfo.label}</Pill>
              <Pill tone="main">{scenarioLabel(row.scenario)}</Pill>
              <Pill tone={row.value_basis === "verified" ? "ok" : "warn"}>
                {row.value_basis === "verified" ? "已验证价值" : "预期价值"}
              </Pill>
            </>
          ) : null
        }
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() =>
                toast.info("评分卡导出按 A4 打印交付：请在报告详情使用“打印 / 另存为 PDF”，价值评估沿用同一口径")
              }
            >
              <Download />
              导出评分卡
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() =>
                toast.info("赋能成效由课题三治理流水线经服务令牌回传（POST /value/feedback），本页只读展示")
              }
            >
              <TrendingUp />
              上报赋能成效
            </button>
          </>
        }
      />

      {row?.disclaimer && (
        <div className="mb-4 rounded-lg border border-info-200 bg-info-50 px-3 py-2 text-[12px] text-info-800">
          {row.disclaimer}；价值分受统计窗口与场景权重影响，不作为唯一交易定价依据。
        </div>
      )}

      <StatRow>
        <StatCard icon={Coins} tone="gray" label="价值分" value={fmtScore(row?.value_score ?? undefined)} />
        <StatCard icon={Target} tone="info" label="场景" value={scenarioLabel(row?.scenario)} />
        <StatCard
          icon={Award}
          tone="ok"
          label={`质量分${row?.quality_grade ? ` · ${row.quality_grade} 级` : ""}`}
          value={fmtScore(row?.quality_score)}
        />
        <StatCard
          icon={Trophy}
          tone="gray"
          label="同类排名"
          value={
            row?.peer_rank == null
              ? "—"
              : `${row.peer_rank}${row.peer_total != null ? ` / ${row.peer_total}` : ""}`
          }
        />
        <StatCard
          icon={Gauge}
          tone={row?.low_confidence ? "warn" : "ok"}
          label={`置信度${row?.low_confidence ? " · 低" : ""}`}
          value={fmtConf(row?.confidence)}
        />
      </StatRow>

      {detail.isLoading ? (
        <div className="rounded-lg border border-border bg-card p-6 text-[13px] text-muted-foreground">加载中…</div>
      ) : detail.isError ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={Scale}
            title="价值评估加载失败"
            hint={detail.error instanceof Error ? detail.error.message : "请稍后重试"}
          />
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="space-y-4">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-3">
                <div className="text-[13px] font-semibold">七维构成</div>
                <span className="text-[12px] text-muted-foreground">
                  价值分 {fmtScore(row?.value_score ?? undefined)}
                </span>
              </div>
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border bg-gray-25">
                    <th className="px-2 py-2 text-left text-xs font-medium text-muted-foreground">维度</th>
                    <th className="px-2 py-2 text-right text-xs font-medium text-muted-foreground">权重</th>
                    <th className="px-2 py-2 text-right text-xs font-medium text-muted-foreground">得分</th>
                    <th className="px-2 py-2 text-right text-xs font-medium text-muted-foreground">贡献</th>
                    <th className="px-2 py-2 text-left text-xs font-medium text-muted-foreground">说明</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-2 py-4 text-center text-muted-foreground">
                        无维度明细
                      </td>
                    </tr>
                  ) : (
                    rows.map((item) => (
                      <tr key={item.dimension ?? item.label} className="border-b border-border last:border-0">
                        <td className="px-2 py-2 whitespace-nowrap">{item.label ?? valueDimLabel(item.dimension)}</td>
                        <td className="px-2 py-2 text-right tabular-nums">
                          {item.weight === undefined ? "—" : item.weight.toFixed(3)}
                        </td>
                        <td className="px-2 py-2">
                          <div className="flex items-center justify-end gap-2">
                            <div className="h-1.5 w-24 overflow-hidden rounded-full bg-muted">
                              <div
                                className={`h-full rounded-full ${(item.score ?? 0) < 60 ? "bg-warn-600" : "bg-main-500"}`}
                                style={{ width: `${Math.max(0, Math.min(100, item.score ?? 0))}%` }}
                              />
                            </div>
                            <span className="w-10 text-right tabular-nums">{fmtScore(item.score)}</span>
                          </div>
                        </td>
                        <td className="px-2 py-2 text-right tabular-nums">
                          {item.contribution === undefined ? "—" : item.contribution.toFixed(2)}
                        </td>
                        <td className="px-2 py-2 text-[11px] text-muted-foreground">{item.note ?? "—"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                <Trophy className="size-4 text-main-600" />
                <span className="text-[13px] font-semibold">同类对标</span>
                <span className="text-[12px] text-muted-foreground">
                  {row?.dataset_domain ? `${row.dataset_domain} · ` : ""}
                  {scenarioLabel(row?.scenario)} · 共 {row?.peer_stats?.total ?? peers.length} 个数据集
                </span>
                <span className="flex-1" />
                <span className="text-[12px] text-muted-foreground tabular-nums">
                  同类均值 {fmtScore(row?.peer_stats?.mean ?? undefined)} · 中位数{" "}
                  {fmtScore(row?.peer_stats?.median ?? undefined)}
                </span>
              </div>
              {peers.length === 0 ? (
                <div className="px-4 py-6 text-center text-[13px] text-muted-foreground">
                  暂无同类对标快照；得分为本数据集首次评估时仅按自身口径计算。
                </div>
              ) : (
                <table className="w-full text-[13px]">
                  <thead>
                    <tr className="border-b border-border bg-gray-25">
                      <th className="w-14 px-3 py-2 text-left text-xs font-medium text-muted-foreground">排名</th>
                      <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">数据集</th>
                      <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">价值分</th>
                      <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">质量等级</th>
                      <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">置信度</th>
                      <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {peers.map((peer: ValuePeerItem) => (
                      <tr
                        key={`${peer.cohort}-${peer.dataset_id}`}
                        className={`border-b border-border last:border-0 ${peer.is_self ? "bg-main-50/50" : ""}`}
                      >
                        <td className={`px-3 py-2 tabular-nums ${peer.is_self ? "font-semibold text-main-600" : "text-muted-foreground"}`}>
                          {peer.rank}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          <span className={peer.is_self ? "font-semibold" : "font-medium"}>
                            {peer.dataset_title ?? peer.dataset_id}
                          </span>
                          {peer.is_self && <Pill tone="main" className="ml-2">本数据集</Pill>}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">{fmtScore(peer.value_score ?? undefined)}</td>
                        <td className="px-3 py-2">
                          <Pill tone={peer.quality_grade === "A" ? "ok" : "main"}>{peer.quality_grade ?? "—"}</Pill>
                        </td>
                        <td className={`px-3 py-2 tabular-nums ${peer.confidence != null && peer.confidence < 0.6 ? "text-warn-700" : "text-muted-foreground"}`}>
                          {fmtConf(peer.confidence)}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            className="btn btn-ghost btn-text"
                            onClick={() => void navigate(`/datasets/${encodeURIComponent(peer.dataset_id)}`)}
                          >
                            详情
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <div className="border-t border-border px-4 py-2 text-[11px] text-muted-foreground">
                同类 = 相同材料大类与相同场景的已生效评估；排名按价值分降序，低置信评估参与排名但不参与均值计算。
              </div>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <TrendingUp className="size-4 text-main-600" />
                <span className="text-[13px] font-semibold">赋能成效</span>
                <Pill tone={(enablement?.count ?? 0) > 0 ? "ok" : "gray"}>
                  {(enablement?.count ?? 0) > 0 ? "已回传" : "待回传"}
                </Pill>
                <span className="flex-1" />
                <span className="text-[12px] text-muted-foreground">
                  统计窗口 {usage?.window_start ?? "—"} 至 {usage?.window_end ?? "—"}
                </span>
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <TrendingUp className="size-3.5" />
                    模型增益
                  </div>
                  <div className="mt-1 text-lg font-bold leading-[1.15] tabular-nums">
                    {enablement?.model_gain == null
                      ? "—"
                      : `${enablement.model_gain > 0 ? "+" : ""}${(enablement.model_gain * 100).toFixed(1)}`}
                    <span className="ml-0.5 text-sm font-medium text-muted-foreground">pp</span>
                  </div>
                  <div className="mt-1 text-[11px] leading-4 text-muted-foreground">
                    {enablement?.latest_at ? `最近回传 ${fmtDateTime(enablement.latest_at)}` : "暂无反馈记录"}
                  </div>
                </div>
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <Gauge className="size-3.5" />
                    研发周期缩短
                  </div>
                  <div className="mt-1 text-lg font-bold leading-[1.15] tabular-nums">
                    {enablement?.cycle_shortening == null ? "—" : (enablement.cycle_shortening * 100).toFixed(1)}
                    <span className="ml-0.5 text-sm font-medium text-muted-foreground">%</span>
                  </div>
                  <div className="mt-1 text-[11px] leading-4 text-muted-foreground">来自课题三治理流水线</div>
                </div>
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <GitBranch className="size-3.5" />
                    来源
                  </div>
                  <div className="mt-1 text-[13px] font-semibold leading-[1.3]">
                    {enablement?.sources?.length ? enablement.sources.join(" / ") : "暂无"}
                  </div>
                  <div className="mt-1 text-[11px] leading-4 text-muted-foreground">
                    共 {enablement?.count ?? 0} 条反馈 · 计入下一次计算
                  </div>
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-2 text-[13px] font-semibold">经济参考值</div>
              <pre className="mono max-h-48 overflow-auto rounded-md bg-gray-25 p-2 text-[11px] whitespace-pre-wrap break-all">
                {JSON.stringify(row?.econ_reference ?? {}, null, 2)}
              </pre>
            </div>
          </div>

          <div className="space-y-4">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">评估信息</div>
              <dl className="desc-grid">
                <dt>数据集</dt>
                <dd className="mono min-w-0 break-all">{row?.dataset_id ?? "—"}</dd>
                <dt>质量报告</dt>
                <dd className="mono min-w-0 break-all">{row?.quality_report_id ?? "—"}</dd>
                <dt>质量等级</dt>
                <dd>
                  <Pill tone={row?.quality_grade === "A" ? "ok" : "main"}>{row?.quality_grade ?? "—"}</Pill>
                </dd>
                <dt>质量分</dt>
                <dd className="tabular-nums">{fmtScore(row?.quality_score)}</dd>
                <dt>场景</dt>
                <dd>{scenarioLabel(row?.scenario)}</dd>
                <dt>权重配置</dt>
                <dd>
                  {row?.weight_profile_id ?? "—"}@v{row?.weight_profile_version ?? "—"}
                </dd>
                <dt>统计窗口</dt>
                <dd className="tabular-nums">{row?.window_months ?? "—"} 个月</dd>
                <dt>置信度</dt>
                <dd className="tabular-nums">
                  {fmtConf(row?.confidence)}
                  {row?.low_confidence ? "（低置信）" : ""}
                </dd>
                <dt>同类</dt>
                <dd>{row?.peer_cohort ?? row?.cohort_effective ?? "—"}</dd>
                <dt>同类排名</dt>
                <dd className="tabular-nums">
                  {row?.peer_rank === null || row?.peer_rank === undefined
                    ? "—"
                    : `${row.peer_rank} / ${row.peer_total ?? "—"}`}
                </dd>
                <dt>评估时间</dt>
                <dd className="tabular-nums">{fmtDateTime(row?.finished_at ?? row?.created_at)}</dd>
              </dl>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">复用事件数</div>
              <div className="grid grid-cols-3 gap-3">
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="text-[11px] text-muted-foreground">下载</div>
                  <div className="text-lg font-bold tabular-nums">{fmtNum(usage?.download ?? 0)}</div>
                </div>
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="text-[11px] text-muted-foreground">引用</div>
                  <div className="text-lg font-bold tabular-nums">{fmtNum(usage?.cite ?? 0)}</div>
                </div>
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="text-[11px] text-muted-foreground">复用</div>
                  <div className="text-lg font-bold tabular-nums">{fmtNum(usage?.reuse ?? 0)}</div>
                </div>
              </div>
              <div className="mt-3 space-y-1.5 text-[12px]">
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">浏览</span>
                  <span className="tabular-nums">{fmtNum(usage?.view ?? 0)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">训练作业</span>
                  <span className="tabular-nums">{fmtNum(usage?.train_job ?? 0)}</span>
                </div>
                <div className="flex items-center justify-between border-t border-border pt-1.5">
                  <span className="text-muted-foreground">合计</span>
                  <span className="font-semibold tabular-nums">{fmtNum(usage?.total ?? 0)}</span>
                </div>
              </div>
              <div className="mt-3 border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
                置信度由统计窗口内的复用事件数决定：0 次为低，1–9 次为中，10 次及以上为高。
              </div>
            </div>

            {row?.disclaimer && (
              <div className="rounded-lg border border-warn-200 bg-warn-50 p-4 text-[12px] text-warn-800">
                {row.disclaimer}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
