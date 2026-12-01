/**
 * 评价报告列表（照原型 eval-reports.html 区块标记）。
 * GET /api/v1/eval/reports?page&page_size&grade&dataset_id。
 */
import { Download, FileCheck, FileClock, FileText, Gavel, Gauge, OctagonX, Plus, Search } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtConf, fmtDateTime, fmtNum, fmtScore, reportDisplayId, reportStatusInfo } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { API_BASE, apiDownload } from "@/lib/api";
import { useEvalReports, useReportStats } from "@/queries/eval";
import type { ReportItem } from "@/queries/eval";

const PAGE_SIZE = 15;

const STATUS_TABS = [
  { value: "", label: "全部" },
  { value: "published", label: "生效" },
  { value: "draft", label: "草稿" },
  { value: "in_review", label: "复核中" },
  { value: "superseded", label: "已被替代" },
];

const GRADE_OPTIONS = [
  { value: "", label: "全部等级" },
  { value: "A", label: "A" },
  { value: "B", label: "B" },
  { value: "C", label: "C" },
  { value: "D", label: "D" },
  { value: "limited", label: "受限" },
];

export function EvalReports() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [statusTab, setStatusTab] = useState("");
  const [keywordInput, setKeywordInput] = useState("");
  const [gradeInput, setGradeInput] = useState("");
  const [applied, setApplied] = useState<{ keyword: string; grade: string }>({ keyword: "", grade: "" });

  const query = useEvalReports({
    page,
    pageSize: PAGE_SIZE,
    grade: applied.grade,
    status: statusTab,
    keyword: applied.keyword,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const publishedCount = rows.filter((r) => (r.status ?? "").toLowerCase() === "published").length;
  const stats = useReportStats();

  const exportList = () => {
    void apiDownload(
      `${API_BASE}/eval/reports/export`,
      "eval-reports.csv",
      { grade: applied.grade, status: statusTab, keyword: applied.keyword },
    )
      .then(() => toast.success("报告清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const openPdf = (row: ReportItem) => {
    window.open(`${API_BASE}/eval/reports/${encodeURIComponent(row.report_id)}/print`, "_blank");
  };

  const columns: DataColumn<ReportItem>[] = [
    {
      key: "report",
      header: "报告号",
      render: (row) => {
        const info = reportStatusInfo(row.status);
        return (
          <div>
            <div className="mono">
              {reportDisplayId(row.report_id, row.version)}
            </div>
            <div className="mt-0.5">
              <Pill tone={info.tone}>{info.label}</Pill>
            </div>
          </div>
        );
      },
    },
    {
      key: "dataset",
      header: "数据集",
      render: (row) => (
        <div>
          <div className="font-medium">{row.dataset_title ?? "—"}</div>
          <div className="mono text-gray-500">{row.dataset_id ?? ""}</div>
        </div>
      ),
    },
    { key: "version", header: "版本", render: (row) => row.version ?? "—" },
    {
      key: "score",
      header: "总分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right font-medium",
      render: (row) => fmtScore(row.total_score),
    },
    { key: "grade", header: "等级", render: (row) => <GradeBadge grade={row.limited ? "limited" : row.grade} /> },
    {
      key: "gate",
      header: "门控",
      render: (row) => {
        const hits = row.gate_hits ?? [];
        return hits.length > 0 ? <Pill tone="err">命中 {hits.length}</Pill> : <span className="text-muted-foreground">—</span>;
      },
    },
    {
      key: "confidence",
      header: "置信度",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row) => fmtConf(row.confidence),
    },
    { key: "signed", header: "签署人", render: (row) => row.signed_by_name ?? <span className="text-muted-foreground">—</span> },
    {
      key: "published",
      header: "发布时间",
      className: "px-3 py-2 tabular-nums text-muted-foreground",
      render: (row) => fmtDateTime(row.published_at),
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
            onClick={() => void navigate(`/eval/reports/${row.report_id}`)}
          >
            查看
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={() => openPdf(row)}>
            PDF
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      {/* 页头 */}
      <PageHeader
        icon={FileText}
        title="评价报告"
        subtitle="可信度评价 / 已发布报告、版本链与申诉"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportList}>
              <Download />
              导出清单
            </button>
            {can("mateval:evaluate") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void navigate("/datasets")}>
                <Plus />
                发起评价
              </button>
            )}
          </>
        }
      />

      {/* 统计条（全量口径：/eval/reports/stats） */}
      <StatRow>
        <StatCard icon={FileCheck} tone="ok" label="生效报告" value={fmtNum(stats.data?.published)} />
        <StatCard icon={FileClock} tone="gray" label="复核中" value={fmtNum(stats.data?.in_review)} />
        <StatCard icon={OctagonX} tone="err" label="近 30 天门控命中" value={fmtNum(stats.data?.gate_hits_30d)} />
        <StatCard icon={Gauge} tone="info" label="平均置信度" value={stats.data?.avg_confidence != null ? fmtConf(stats.data.avg_confidence) : "—"} />
        <StatCard icon={FileText} tone="gray" label="本页草稿" value={fmtNum(rows.filter((r) => (r.status ?? "").toLowerCase() === "draft").length)} />
      </StatRow>

      {/* 筛选卡 */}
      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[220px]"
            placeholder="数据集标识 / 名称 / 报告号"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && setApplied({ keyword: keywordInput.trim(), grade: gradeInput })}
          />
          <span className="text-[13px] text-muted-foreground">等级：</span>
          <Select
            ariaLabel="等级"
            value={gradeInput}
            onChange={setGradeInput}
            options={GRADE_OPTIONS}
            width="w-[110px]"
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ keyword: keywordInput.trim(), grade: gradeInput });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setKeywordInput("");
              setGradeInput("");
              setPage(1);
              setApplied({ keyword: "", grade: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-muted-foreground">
            已发布的报告只能被新版本替代；申诉受理后报告暂停复算与交易，直至仲裁完成。
          </span>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void navigate("/disputes")}>
              <Gavel />
              申诉仲裁
            </button>
          </div>
        </div>
      </div>

      {/* 列表卡 */}
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">评价报告</div>
          <span className="text-[12px] text-muted-foreground">共 {fmtNum(total)} 份</span>
          <span className="flex-1" />
        </div>
        <div className="flex flex-wrap items-center border-b border-border px-3">
          {STATUS_TABS.map((tab) => {
            const on = statusTab === tab.value;
            return (
              <button
                key={tab.value}
                type="button"
                onClick={() => {
                  setStatusTab(tab.value);
                  setPage(1);
                }}
                className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                  on
                    ? "border-main-600 font-semibold text-main-600"
                    : "border-transparent text-muted-foreground hover:text-foreground"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.report_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={FileText}
                title="报告加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={FileText} title="暂无报告" hint="评价任务发布后在此展示" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}

function avgConf(rows: ReportItem[]): string {
  const values = rows.map((r) => r.confidence).filter((v): v is number => v !== null && v !== undefined);
  if (values.length === 0) return "—";
  return fmtConf(values.reduce((sum, v) => sum + v, 0) / values.length);
}
