/**
 * 可靠性校核（照原型 rel-checks.html / rel-check-detail.html）。
 *
 * GET /api/mateval/rel/checks?dataset_id&status&page&page_size
 * GET /api/mateval/rel/checks/{id}
 * GET /api/mateval/rel/checks/{id}/violations
 */
import { Download, ListChecks, RefreshCw, Search, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtNum, fmtScore, taskStatusInfo } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useRelCheck, useRelCheckAnalysis, useRelChecks, useRelChecksSummary, useRelViolations, useRerunRelCheck } from "@/queries/modules";
import type { RelCheckAnalysis, RelCheckItem, RelViolationItem } from "@/queries/modules";

const PAGE_SIZE = 15;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "succeeded", label: "已完成" },
  { value: "running", label: "进行中" },
  { value: "failed", label: "失败" },
  { value: "not_evaluable", label: "不可评" },
];

function checkStatusInfo(status: string | undefined): { label: string; tone: "ok" | "main" | "err" | "gray" } {
  if (status === "not_evaluable") return { label: "不可评", tone: "gray" };
  const info = taskStatusInfo(status);
  return { label: info.label, tone: info.tone as "ok" | "main" | "err" | "gray" };
}

export function RelChecks() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [statusInput, setStatusInput] = useState("");
  const [datasetInput, setDatasetInput] = useState("");
  const [applied, setApplied] = useState<{ status: string; dataset: string }>({ status: "", dataset: "" });
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");

  const query = useRelChecks({
    page,
    pageSize: PAGE_SIZE,
    status: applied.status || undefined,
    datasetId: applied.dataset || undefined,
    keyword: keyword || undefined,
  });
  const summary = useRelChecksSummary();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const exportChecks = () => {
    void apiDownload(`${API_BASE}/rel/checks/export`, "rel-checks.csv", {
      dataset_id: applied.dataset || undefined,
      status: applied.status || undefined,
    })
      .then(() => toast.success("校核清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const columns: DataColumn<RelCheckItem>[] = [
    {
      key: "check",
      header: "校核编号",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.check_id}</div>
          <div className="mono text-[11px] text-gray-500">{row.dataset_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "ruleset",
      header: "规则集",
      render: (row) => (
        <div>
          <div className="text-[12px]">{row.rule_set_id ?? "—"}</div>
          <div className="text-[11px] text-muted-foreground">v{row.rule_set_version ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "records",
      header: "检查记录",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => `${fmtNum(row.checked_records)} / ${fmtNum(row.total_records)}`,
    },
    {
      key: "violations",
      header: "错误 / 警告",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (
        <span>
          <span className={row.violation_count_error ? "font-medium text-error-600" : ""}>{fmtNum(row.violation_count_error)}</span>
          <span className="text-muted-foreground"> / </span>
          <span className={row.violation_count_warn ? "font-medium text-warn-700" : ""}>{fmtNum(row.violation_count_warn)}</span>
        </span>
      ),
    },
    {
      key: "score",
      header: "得分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtScore(row.score ?? undefined),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = checkStatusInfo(row.status);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "time",
      header: "完成时间",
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
          <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate(`/rel/checks/${row.check_id}`)}>
            详情
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ShieldCheck}
        title="可靠性校核"
        subtitle="可信度评价 / 规则集校核、违规明细与不可评原因"
        actions={
          <button type="button" className="btn btn-outline btn-sm" onClick={exportChecks}>
            <Download />
            导出
          </button>
        }
      />

      <StatRow>
        <StatCard icon={ShieldCheck} tone="gray" label="全部校核" value={fmtNum(summary.data?.all)} />
        <StatCard icon={ShieldCheck} tone="ok" label="已完成" value={fmtNum(summary.data?.succeeded)} />
        <StatCard icon={ShieldCheck} tone="main" label="进行中" value={fmtNum(summary.data?.running)} />
        <StatCard icon={ShieldCheck} tone="err" label="失败" value={fmtNum(summary.data?.failed)} />
        <StatCard icon={ShieldCheck} tone="gray" label="不可评" value={fmtNum(summary.data?.not_evaluable)} />
      </StatRow>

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
                setApplied({ status: statusInput, dataset: datasetInput.trim() });
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="校核状态" value={statusInput} onChange={setStatusInput} options={STATUS_OPTIONS} width="w-[120px]" />
          <input
            className="input w-[190px]"
            placeholder="校核号 / 规则包 / 数据集"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(1);
                setKeyword(keywordInput.trim());
              }
            }}
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setKeyword(keywordInput.trim());
              setApplied({ status: statusInput, dataset: datasetInput.trim() });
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
              setStatusInput("");
              setKeywordInput("");
              setKeyword("");
              setPage(1);
              setApplied({ status: "", dataset: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          校核在工作流实现阶段执行；规则集版本随报告锁定，违规明细只追加。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">校核记录</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.check_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={ShieldCheck}
                title="校核记录加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={ShieldCheck} title="暂无校核记录" hint="评价任务执行后在此展示规则集校核结果" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}

export function RelCheckDetail() {
  const params = useParams();
  const id = params.id ?? "";
  const detail = useRelCheck(id || undefined);
  const analysis = useRelCheckAnalysis(id || undefined);
  const rerun = useRerunRelCheck();
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const violations = useRelViolations(id || undefined, { page, pageSize: PAGE_SIZE });
  const row = detail.data;
  const vRows = violations.data?.items ?? [];
  const vTotal = violations.data?.total ?? 0;
  const stats: RelCheckAnalysis["summary"] = analysis.data?.summary;
  const byRule = analysis.data?.by_rule ?? [];
  const referenceRows = analysis.data?.reference_comparison ?? [];
  const ruleTotal = byRule.reduce((sum, item) => sum + item.count, 0) || 1;

  const exportViolations = () => {
    void apiDownload(`${API_BASE}/rel/checks/${encodeURIComponent(id)}/violations/export`, "rel-violations.csv")
      .then(() => toast.success("违规明细已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const runRerun = () => {
    rerun.mutate(id, {
      onSuccess: (data) => {
        toast.success("已按原数据集与规则包重新校核，新记录已生成");
        const newId = (data as RelCheckItem | undefined)?.check_id;
        if (newId && newId !== id) void navigate(`/rel/checks/${newId}`);
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "重新校核失败"),
    });
  };

  const columns: DataColumn<RelViolationItem>[] = [
    { key: "rule", header: "规则", render: (r) => <Pill tone="gray">{r.rule_id ?? "—"}</Pill> },
    { key: "severity", header: "级别", render: (r) => <Pill tone={r.severity === "error" ? "err" : "warn"}>{r.severity ?? "—"}</Pill> },
    {
      key: "field",
      header: "字段",
      render: (r) => <span className="mono text-[12px]">{r.field_path ?? "—"}</span>,
    },
    {
      key: "record",
      header: "记录指纹",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (r) => <span className="mono block max-w-[200px] break-all text-[11px]">{r.record_fingerprint ?? "—"}</span>,
    },
    {
      key: "compare",
      header: "观测 / 期望",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (r) => (
        <span className="mono text-[11px]">
          {r.observed === null || r.observed === undefined ? "—" : String(r.observed)}
          <span className="text-muted-foreground"> / </span>
          {r.expected === null || r.expected === undefined ? "—" : String(r.expected)}
        </span>
      ),
    },
    {
      key: "message",
      header: "说明",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (r) => (
        <span className="block max-w-[260px] text-[11px] text-muted-foreground">{r.message ?? "—"}</span>
      ),
    },
    { key: "occurred", header: "发生时间", className: "px-3 py-2 tabular-nums", render: (r) => fmtDateTime(r.occurred_at) },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ListChecks}
        title="可靠性校核"
        backTo="/rel/checks"
        backLabel="返回校核列表"
        subtitle={row ? `${row.check_id} · ${row.dataset_id ?? ""}` : id}
        extras={
          row ? <Pill tone={checkStatusInfo(row.status).tone}>{checkStatusInfo(row.status).label}</Pill> : null
        }
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportViolations}>
              <Download />
              导出违规明细（CSV）
            </button>
            {can("mateval:evaluate") && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={rerun.isPending}
                onClick={runRerun}
              >
                <RefreshCw />
                {rerun.isPending ? "校核中…" : "重新校核"}
              </button>
            )}
          </>
        }
      />

      <StatRow>
        <StatCard icon={ShieldCheck} tone="err" label="错误" value={fmtNum(stats?.error_count ?? row?.violation_count_error)} />
        <StatCard icon={ShieldCheck} tone="warn" label="警告" value={fmtNum(stats?.warn_count ?? row?.violation_count_warn)} />
        <StatCard icon={ListChecks} tone="main" label="REL 得分" value={fmtScore((stats?.rel_score ?? row?.score) ?? undefined)} />
        <StatCard
          icon={ListChecks}
          tone="gray"
          label="检查记录"
          value={`${fmtNum(stats?.checked_records ?? row?.checked_records)} / ${fmtNum(stats?.total_records ?? row?.total_records)}`}
        />
        <StatCard
          icon={ListChecks}
          tone="gray"
          label="校核耗时"
          value={stats?.elapsed_seconds == null ? "—" : `${stats.elapsed_seconds.toFixed(1)} 秒`}
        />
      </StatRow>

      {detail.isLoading ? (
        <div className="rounded-lg border border-border bg-card p-6 text-[13px] text-muted-foreground">加载中…</div>
      ) : detail.isError ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={ListChecks}
            title="校核加载失败"
            hint={detail.error instanceof Error ? detail.error.message : "请稍后重试"}
          />
        </div>
      ) : (
        <>
          <div className="mb-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex items-center gap-2 border-b border-border px-4 py-2">
                <ListChecks className="size-4 text-main-600" />
                <span className="text-[13px] font-semibold">违规分布</span>
                <span className="text-[12px] text-muted-foreground">按规则聚合 · 共 {fmtNum(ruleTotal)} 条</span>
              </div>
              {byRule.length === 0 ? (
                <div className="px-4 py-6 text-center text-[13px] text-muted-foreground">无违规规则。</div>
              ) : (
                <table className="w-full text-[13px]">
                  <thead>
                    <tr className="border-b border-border bg-gray-25">
                      <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">规则</th>
                      <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">级别</th>
                      <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">占比</th>
                      <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">条数</th>
                    </tr>
                  </thead>
                  <tbody>
                    {byRule.map((item) => (
                      <tr key={`${item.rule_id}-${item.severity}`} className="border-b border-border last:border-0">
                        <td className="mono px-3 py-2 text-[12px]">{item.rule_id}</td>
                        <td className="px-3 py-2">
                          <Pill tone={item.severity === "error" ? "err" : "warn"}>{item.severity ?? "—"}</Pill>
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-2">
                            <div className="h-1.5 w-24 overflow-hidden rounded-full bg-muted">
                              <div
                                className="h-full rounded-full bg-main-500"
                                style={{ width: `${Math.round((item.count / ruleTotal) * 100)}%` }}
                              />
                            </div>
                            <span className="text-[11px] text-muted-foreground tabular-nums">
                              {((item.count / ruleTotal) * 100).toFixed(1)}%
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">{fmtNum(item.count)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">校核信息</div>
              <dl className="desc-grid">
                <dt>数据集</dt>
                <dd className="mono min-w-0 break-all">{row?.dataset_id ?? "—"}</dd>
                <dt>规则集</dt>
                <dd>
                  {row?.rule_set_id ?? "—"}@v{row?.rule_set_version ?? "—"}
                </dd>
                <dt>检查项</dt>
                <dd>{(row?.checks ?? []).join("、") || "—"}</dd>
                <dt>证据来源</dt>
                <dd>{row?.evidence_source === "data_snapshot" ? "数据快照扫描" : "复现偏差复核"}</dd>
                {row?.snapshot_id && (
                  <>
                    <dt>快照编号</dt>
                    <dd className="mono min-w-0 break-all">{row.snapshot_id}</dd>
                  </>
                )}
                <dt>不可评原因</dt>
                <dd>{row?.reason ?? "—"}</dd>
                <dt>完成时间</dt>
                <dd className="tabular-nums">{fmtDateTime(row?.finished_at)}</dd>
              </dl>
              <div className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
                重新校核按原数据集与规则包新建一条记录，历史只追加；规则集版本随评价报告锁定。
              </div>
            </div>
          </div>

          <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <ListChecks className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">参考值比对</span>
              <span className="text-[12px] text-muted-foreground">观测 vs 期望 · 共 {referenceRows.length} 项</span>
            </div>
            {referenceRows.length === 0 ? (
              <div className="px-4 py-6 text-center text-[13px] text-muted-foreground">
                本次校核未命中参考值比对规则。
              </div>
            ) : (
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border bg-gray-25">
                    <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">规则</th>
                    <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">字段</th>
                    <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">观测</th>
                    <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">期望</th>
                    <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">说明</th>
                  </tr>
                </thead>
                <tbody>
                  {referenceRows.map((item, index) => (
                    <tr key={`${item.rule_id}-${item.record_fingerprint}-${index}`} className="border-b border-border last:border-0">
                      <td className="mono px-3 py-2 text-[12px]">{item.rule_id ?? "—"}</td>
                      <td className="mono px-3 py-2 text-[11px]">{item.field_path ?? "—"}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.observed == null ? "—" : String(item.observed)}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.expected == null ? "—" : String(item.expected)}
                      </td>
                      <td className="px-3 py-2 text-[11px] text-muted-foreground">{item.message ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
              <div className="text-[13px] font-semibold">违规明细</div>
              <span className="text-[12px] text-muted-foreground">共 {vTotal} 条</span>
            </div>
            <DataTable
              columns={columns}
              rows={vRows}
              loading={violations.isLoading}
              rowKey={(r) => r.violation_id}
              empty={<EmptyState icon={ShieldCheck} title="无违规记录" hint="规则集校核未发现违规" />}
              footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={vTotal} onPageChange={setPage} />}
            />
          </div>
        </>
      )}
    </div>
  );
}
