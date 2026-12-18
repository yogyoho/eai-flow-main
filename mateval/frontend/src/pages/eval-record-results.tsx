/**
 * P-17 记录级结果与异常明细（契约见
 * docs/designs/2026-12-16-mateval-p17-record-results-contract.md）。
 *
 * 数据源：GET /api/v1/eval/tasks/{id}/records?indicator_id=...
 * A/B 由服务端按记录去重计算；证据不足不计 B，N/A 不显示为 0 分。
 */
import { CheckCircle2, CircleX, Download, FileJson, MinusCircle, Search, ShieldAlert, TableProperties } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum, fmtScore } from "@/lib/format";
import { useEvalTask, useRecordResult, useRecordResults } from "@/queries/eval";
import type { RecordResultItem } from "@/queries/eval";

const PAGE_SIZE = 50;

const EXCEPTION_LABELS: Record<string, string> = {
  abnormal: "异常",
  key_missing: "关键字段缺失",
  insufficient: "证据不足",
};

const EXCEPTION_OPTIONS = [
  { value: "", label: "全部异常" },
  { value: "abnormal", label: "异常" },
  { value: "key_missing", label: "关键字段缺失" },
  { value: "insufficient", label: "证据不足" },
];

function exceptionTone(value: string | null | undefined): "err" | "warn" | "gray" {
  if (value === "abnormal") return "err";
  if (value === "key_missing") return "warn";
  return "gray";
}

function fmtJson(value: unknown): string {
  if (value === null || value === undefined) return "—";
  try {
    return typeof value === "string" ? value : JSON.stringify(value);
  } catch {
    return "—";
  }
}

function downloadCsv(rows: RecordResultItem[], taskId: string, indicatorId: string) {
  const header = ["record_key", "field_path", "exception_type", "rule_id", "score", "include_in_denominator", "key_downgrade", "evidence_uri", "computed_at"];
  const body = rows.map((row) => [
    row.record_key,
    row.field_path,
    row.exception_type ?? "",
    row.rule_id ?? "",
    row.score ?? "",
    String(row.include_in_denominator),
    String(row.key_downgrade),
    row.evidence_uri ?? "",
    row.computed_at ?? "",
  ]);
  const csv = [header, ...body]
    .map((cols) => cols.map((cell) => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(","))
    .join("\r\n");
  const blob = new Blob([`\ufeff${csv}`], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `mateval-records-${taskId.slice(-10)}-${indicatorId}.csv`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function EvalRecordResults() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const taskDetail = useEvalTask(id);
  const results = taskDetail.data?.results ?? [];
  const indicators = useMemo(() => {
    const seen = new Set<string>();
    return results.filter((item) => {
      if (seen.has(item.indicator_id)) return false;
      seen.add(item.indicator_id);
      return true;
    });
  }, [results]);
  const requested = params.get("indicator_id") ?? "";
  const indicatorId = requested || indicators[0]?.indicator_id || "";

  const [page, setPage] = useState(1);
  const [exceptionType, setExceptionType] = useState("");
  const [recordKeyInput, setRecordKeyInput] = useState("");
  const [ruleInput, setRuleInput] = useState("");
  const [applied, setApplied] = useState({ exceptionType: "", recordKey: "", ruleId: "" });
  const [detailKey, setDetailKey] = useState<string | null>(null);

  useEffect(() => {
    setPage(1);
  }, [indicatorId, applied]);

  const query = useRecordResults(id, indicatorId, {
    page,
    pageSize: PAGE_SIZE,
    exceptionType: applied.exceptionType || undefined,
    recordKey: applied.recordKey || undefined,
    ruleId: applied.ruleId || undefined,
  });
  const detail = useRecordResult(id, indicatorId, detailKey ?? undefined);
  const data = query.data;
  const counts = data?.counts;
  const passRate = counts?.pass_rate;

  const indicatorOptions = indicators.map((item) => ({
    value: item.indicator_id,
    label: `${item.indicator_id}${item.indicator_version ? `@${item.indicator_version}` : ""} · ${item.dim ?? ""}`,
  }));
  if (indicatorId && !indicatorOptions.some((item) => item.value === indicatorId)) {
    indicatorOptions.unshift({ value: indicatorId, label: `${indicatorId} · 记录级结果` });
  }

  const setIndicator = (value: string) => {
    const next = new URLSearchParams(params);
    next.set("indicator_id", value);
    setParams(next);
    setPage(1);
  };

  const exportCurrent = () => {
    if (!data?.items?.length) {
      toast.error("当前没有可导出的异常行");
      return;
    }
    downloadCsv(data.items, id ?? "task", indicatorId);
    toast.success("已导出当前页 CSV；完整导出需后端异步导出能力");
  };

  const columns: DataColumn<RecordResultItem>[] = [
    {
      key: "record",
      header: "记录键",
      render: (row) => <span className="mono text-[11px]">{row.record_key}</span>,
    },
    {
      key: "field",
      header: "字段路径",
      render: (row) => <span className="mono text-[11px]">{row.field_path || "—"}</span>,
    },
    {
      key: "type",
      header: "三态类型",
      render: (row) => (
        <Pill tone={exceptionTone(row.exception_type)}>
          {EXCEPTION_LABELS[row.exception_type ?? ""] ?? row.exception_type ?? "—"}
        </Pill>
      ),
    },
    {
      key: "rule",
      header: "命中规则",
      render: (row) => <span className="mono text-[11px]">{row.rule_id ?? "—"}</span>,
    },
    {
      key: "score",
      header: "得分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (row.verdict === "insufficient" ? "N/A" : fmtScore(row.score ?? undefined)),
    },
    {
      key: "denom",
      header: "计入 B",
      render: (row) => <Pill tone={row.include_in_denominator ? "ok" : "gray"}>{row.include_in_denominator ? "是" : "否"}</Pill>,
    },
    {
      key: "downgrade",
      header: "关键项降级",
      render: (row) => <Pill tone={row.key_downgrade ? "err" : "gray"}>{row.key_downgrade ? "是" : "否"}</Pill>,
    },
    {
      key: "computed",
      header: "计算时间",
      className: "px-3 py-2 tabular-nums text-muted-foreground",
      render: (row) => fmtDateTime(row.computed_at),
    },
    {
      key: "actions",
      header: "证据",
      render: (row) => (
        <button type="button" className="btn btn-ghost btn-text" onClick={() => setDetailKey(row.record_key)}>
          查看
        </button>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={TableProperties}
        backTo={id ? `/eval/tasks/${id}` : "/eval/tasks"}
        backLabel="返回任务"
        title="记录级结果与异常明细"
        subtitle={`${taskDetail.data?.task.dataset_title ?? "—"} · ${id ?? "—"} · 指标 ${indicatorId || "—"}`}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" disabled={!data} onClick={exportCurrent}>
              <Download />
              导出 CSV
            </button>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={!taskDetail.data?.task.dataset_id}
              onClick={() =>
                void navigate(
                  `/trace/proofs?target_type=dataset&target_id=${encodeURIComponent(taskDetail.data?.task.dataset_id ?? "")}`,
                )
              }
            >
              <FileJson />
              证据链
            </button>
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">指标：</span>
          <Select
            ariaLabel="记录级指标"
            value={indicatorId}
            onChange={setIndicator}
            options={indicatorOptions.length > 0 ? indicatorOptions : [{ value: "", label: "任务暂无指标结果" }]}
            width="w-[250px]"
          />
          <span className="text-[13px] text-muted-foreground">三态：</span>
          <Select ariaLabel="三态类型" value={exceptionType} onChange={setExceptionType} options={EXCEPTION_OPTIONS} width="w-[150px]" />
          <span className="text-[13px] text-muted-foreground">记录键：</span>
          <input
            className="input mono w-[150px]"
            placeholder="r-000812"
            value={recordKeyInput}
            onChange={(event) => setRecordKeyInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                setPage(1);
                setApplied({ exceptionType, recordKey: recordKeyInput.trim(), ruleId: ruleInput.trim() });
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">规则：</span>
          <input
            className="input mono w-[180px]"
            placeholder="RULE-STL-UNIT-07"
            value={ruleInput}
            onChange={(event) => setRuleInput(event.target.value)}
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ exceptionType, recordKey: recordKeyInput.trim(), ruleId: ruleInput.trim() });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setExceptionType("");
              setRecordKeyInput("");
              setRuleInput("");
              setApplied({ exceptionType: "", recordKey: "", ruleId: "" });
              setPage(1);
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          三态口径：异常计入 B；关键字段缺失计入 B 且触发等级上限；证据不足不计入 B，不按 0 分处理。
        </div>
      </div>

      <StatRow>
        <StatCard icon={CheckCircle2} tone="ok" label="完整性得分 X = A / B" value={passRate == null ? "—" : passRate.toFixed(4)} />
        <StatCard icon={CheckCircle2} tone="main" label="A · 通过记录数" value={fmtNum(counts?.numerator_records ?? 0)} />
        <StatCard icon={TableProperties} tone="info" label="B · 抽样记录数" value={fmtNum(counts?.denominator_records ?? 0)} />
        <StatCard icon={CircleX} tone="err" label="异常记录" value={fmtNum(counts?.abnormal_records ?? 0)} />
        <StatCard icon={MinusCircle} tone="gray" label="证据不足 · 不计 B" value={fmtNum(counts?.insufficient_records ?? 0)} />
      </StatRow>

      <div className="mb-4 grid gap-3 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="rounded-lg border border-border bg-card px-4 py-3">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="mono text-[14px] text-muted-foreground">X = A / B =</span>
            <span className="mono text-[15px] font-semibold">
              {fmtNum(counts?.numerator_records ?? 0)} / {fmtNum(counts?.denominator_records ?? 0)}
            </span>
            <span className="text-[14px] text-muted-foreground">=</span>
            <span className="mono text-[24px] font-bold leading-none">{passRate == null ? "—" : passRate.toFixed(4)}</span>
            <Pill tone={passRate != null && passRate >= 0.95 ? "ok" : "warn"}>
              {passRate == null ? "不可计算" : passRate >= 0.95 ? "合格" : "未达合格线"}
            </Pill>
          </div>
          <div className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
            A 为 B 中全部字段均为 pass 的记录；B 为抽样记录数剔除证据不足后的记录数。指标口径与指标卡一致。
          </div>
        </div>
        <div className={`rounded-lg border px-4 py-3 ${data?.key_downgrade ? "border-warn-200 bg-amber-50" : "border-border bg-card"}`}>
          <div className="flex items-center gap-2 text-[13px] font-semibold">
            <ShieldAlert className={`size-4 ${data?.key_downgrade ? "text-warn-700" : "text-gray-500"}`} />
            等级上限
          </div>
          <div className="mt-1 text-[12px] leading-relaxed text-muted-foreground">
            {data?.key_downgrade
              ? `命中关键字段缺失 ${fmtNum(counts?.key_missing_records ?? 0)} 条，等级上限降为「合格」，不因总分达标上调。`
              : "未命中关键字段缺失，不触发等级上限。"}
          </div>
        </div>
      </div>

      {!indicatorId ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState icon={TableProperties} title="任务暂无可选指标" hint="评价任务生成指标结果后再查看记录级明细。" />
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
            <TableProperties className="size-4 text-main-600" />
            <span className="text-sm font-semibold">异常明细</span>
            <span className="text-[11px] text-muted-foreground">记录级三态判定 · 证据不足不计 B</span>
            <span className="flex-1" />
            <Pill tone="err">异常 {fmtNum(counts?.abnormal_records ?? 0)}</Pill>
            <Pill tone="warn">关键字段缺失 {fmtNum(counts?.key_missing_records ?? 0)}</Pill>
            <Pill tone="gray">证据不足 {fmtNum(counts?.insufficient_records ?? 0)}</Pill>
          </div>
          <DataTable
            columns={columns}
            rows={data?.items ?? []}
            loading={query.isLoading}
            rowKey={(row) => row.record_result_id}
            empty={
              query.isError ? (
                <EmptyState
                  icon={TableProperties}
                  title="记录级结果加载失败"
                  hint={query.error instanceof Error ? query.error.message : "请稍后重试。"}
                />
              ) : (
                <EmptyState
                  icon={TableProperties}
                  title="本任务未登记记录级结果"
                  hint="记录级结果由评价/抽样流程写入；历史任务没有该数据时不会伪造 A/B。"
                />
              )
            }
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={data?.total ?? 0} onPageChange={setPage} />}
          />
        </div>
      )}

      {detailKey && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setDetailKey(null)} />
          <div className="dialog-content sm:max-w-3xl" role="dialog" aria-modal="true" aria-labelledby="dlg-record-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-record-title">
                记录 {detailKey}
              </div>
              <div className="dialog-description">
                记录级只读明细；证据不足显示 N/A 与缺证原因，不按 0 分展示。
              </div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              {detail.isLoading ? (
                <div className="text-[12px] text-muted-foreground">加载中…</div>
              ) : !detail.data ? (
                <div className="text-[12px] text-muted-foreground">未找到记录。</div>
              ) : (
                <>
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    <Pill tone={detail.data.record_pass ? "ok" : "err"}>{detail.data.record_pass ? "计入 A" : "未计入 A"}</Pill>
                    <Pill tone={detail.data.excluded_from_denominator ? "gray" : "info"}>
                      {detail.data.excluded_from_denominator ? "证据不足，不计 B" : "计入 B"}
                    </Pill>
                  </div>
                  <div className="space-y-2">
                    {detail.data.items.map((row) => (
                      <div key={row.record_result_id} className="rounded-lg border border-border px-3 py-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="mono text-[11px]">{row.field_path || "整记录"}</span>
                          <Pill tone={exceptionTone(row.exception_type)}>
                            {EXCEPTION_LABELS[row.exception_type ?? ""] ?? "通过"}
                          </Pill>
                          {row.rule_id && <span className="mono text-[11px] text-muted-foreground">{row.rule_id}</span>}
                          <span className="ml-auto text-[11px] tabular-nums">
                            {row.verdict === "insufficient" ? "N/A" : fmtScore(row.score ?? undefined)}
                          </span>
                        </div>
                        <dl className="desc-grid mt-1 grid-cols-[80px_minmax(0,1fr)] text-[11px]">
                          <dt>观测值</dt>
                          <dd className="mono min-w-0 break-all">{fmtJson(row.observed)}</dd>
                          <dt>期望值</dt>
                          <dd className="mono min-w-0 break-all">{fmtJson(row.expected)}</dd>
                          <dt>证据</dt>
                          <dd className="mono min-w-0 break-all">{row.evidence_uri ?? "—"}</dd>
                        </dl>
                        {row.verdict === "insufficient" && (
                          <div className="mt-1 rounded bg-gray-100 px-2 py-1.5 text-[11px] text-muted-foreground">
                            N/A 原因：缺少原始记录凭证/规则依据；不计入 B，不按 0 分处理。
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-primary" onClick={() => setDetailKey(null)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
