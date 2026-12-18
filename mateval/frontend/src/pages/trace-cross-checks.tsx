/**
 * 交叉核验（P-06，照 `docs/designs/mateval-hifi-v0.2/p-06-cross-check.html`）。
 *
 * 数据源：`/api/v1/lineage/cross-checks`（P0 新增）。三类证据（实验记录 /
 * 计算日志 / 文献）对照同一字段；`deviation` 与 `matched` 由服务端计算，
 * 页面只展示与录入原始值。文献类必须带 RAG 命中；证据不足选 `insufficient`，
 * 不能当“不合格”。
 */
import { CheckCircle2, CircleDashed, FileText, GitCompare, Plus, RefreshCw, Search, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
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
import { useDatasets } from "@/queries/datasets";
import { useCreateCrossCheck, useCrossChecks, useCrossCheckSummary } from "@/queries/lineage";
import type { CrossCheckCreateBody, CrossCheckItem } from "@/queries/lineage";

const EVIDENCE_KINDS = [
  { value: "exp_record", label: "实验记录" },
  { value: "calc_log", label: "计算日志" },
  { value: "literature", label: "文献原文" },
];

const VERDICTS = [
  { value: "consistent", label: "一致" },
  { value: "partial", label: "部分一致" },
  { value: "inconsistent", label: "不一致" },
  { value: "insufficient", label: "证据不足" },
];

const KIND_LABEL: Record<string, string> = Object.fromEntries(EVIDENCE_KINDS.map((item) => [item.value, item.label]));
const VERDICT_LABEL: Record<string, string> = Object.fromEntries(VERDICTS.map((item) => [item.value, item.label]));

function verdictTone(verdict: string | undefined): "ok" | "warn" | "err" | "gray" {
  if (verdict === "consistent") return "ok";
  if (verdict === "partial") return "warn";
  if (verdict === "inconsistent") return "err";
  return "gray";
}

function fmtValue(value: Record<string, unknown> | null | undefined): string {
  if (!value) return "—";
  const v = value.value;
  const unit = value.unit;
  if (v === null || v === undefined) return "—";
  return `${String(v)}${unit ? ` ${String(unit)}` : ""}`;
}

function CrossCheckDialog({
  datasetId,
  open,
  onClose,
  onCreated,
}: {
  datasetId: string;
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const create = useCreateCrossCheck();
  const [evidenceKind, setEvidenceKind] = useState<CrossCheckCreateBody["evidence_kind"]>("exp_record");
  const [recordKey, setRecordKey] = useState("");
  const [comparedField, setComparedField] = useState("yield_strength_MPa");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [observedValue, setObservedValue] = useState("");
  const [observedUnit, setObservedUnit] = useState("MPa");
  const [expectedValue, setExpectedValue] = useState("");
  const [expectedUnit, setExpectedUnit] = useState("MPa");
  const [tolerance, setTolerance] = useState("mat.tolerance.strength@1.4");
  const [verdict, setVerdict] = useState<CrossCheckCreateBody["verdict"]>("consistent");
  const [evidenceUri, setEvidenceUri] = useState("");
  const [checkedBy, setCheckedBy] = useState("op-cross-check@2.0.1");
  const [ragText, setRagText] = useState('[{"doc":"GB-T 2039-2012","score":0.87}]');
  const [mismatchText, setMismatchText] = useState("");
  const [error, setError] = useState("");

  if (!open) return null;

  const submit = () => {
    setError("");
    if (!datasetId) {
      setError("先加载数据集");
      return;
    }
    if (!evidenceRef.trim() || !evidenceUri.trim()) {
      setError("证据引用与证据 URI 必填");
      return;
    }
    if (observedValue.trim() === "" || expectedValue.trim() === "") {
      setError("观测值与期望值必填");
      return;
    }
    const observedNumber = Number(observedValue);
    const expectedNumber = Number(expectedValue);
    if (!Number.isFinite(observedNumber) || !Number.isFinite(expectedNumber)) {
      setError("观测值与期望值必须是数值");
      return;
    }
    if (!tolerance.trim() || tolerance.trim().toLowerCase() === "latest") {
      setError("容差口径必填且禁止 latest");
      return;
    }
    let ragHits: Array<Record<string, unknown>> | undefined;
    if (evidenceKind === "literature") {
      try {
        const parsed = JSON.parse(ragText) as unknown;
        if (!Array.isArray(parsed) || parsed.length === 0) throw new Error("RAG 命中需为非空数组");
        ragHits = parsed as Array<Record<string, unknown>>;
      } catch (err) {
        setError(err instanceof Error ? err.message : "RAG 命中 JSON 非法");
        return;
      }
    }
    let mismatchDetail: Record<string, unknown> | undefined;
    if (mismatchText.trim()) {
      try {
        mismatchDetail = JSON.parse(mismatchText) as Record<string, unknown>;
      } catch {
        setError("不匹配说明必须是 JSON 对象");
        return;
      }
    }
    const body: CrossCheckCreateBody = {
      dataset_id: datasetId,
      record_key: recordKey.trim() || null,
      evidence_kind: evidenceKind,
      evidence_ref: evidenceRef.trim(),
      compared_field: comparedField.trim() || null,
      observed: { value: observedNumber, unit: observedUnit.trim() || null },
      expected: { value: expectedNumber, unit: expectedUnit.trim() || null },
      tolerance_profile_ver: tolerance.trim(),
      mismatch_detail: mismatchDetail ?? null,
      rag_hits: ragHits ?? null,
      verdict,
      evidence_uri: evidenceUri.trim(),
      checked_by: checkedBy.trim(),
      occurred_at: new Date().toISOString(),
    };
    create.mutate(body, {
      onSuccess: (row) => {
        toast.success(`交叉核验已写入：${row.check_id}`);
        onCreated();
        onClose();
      },
      onError: (err) => setError(err instanceof Error ? err.message : "写入交叉核验失败"),
    });
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-cross-check-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-cross-check-title">
            新建交叉核验
          </div>
          <div className="dialog-description mono break-all">{datasetId || "未选择数据集"}</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <div className="mb-1 text-[12px] text-muted-foreground">证据类型</div>
              <Select
                ariaLabel="证据类型"
                value={evidenceKind}
                onChange={(value) => setEvidenceKind(value as CrossCheckCreateBody["evidence_kind"])}
                options={EVIDENCE_KINDS}
                width="w-full"
              />
            </div>
            <div>
              <div className="mb-1 text-[12px] text-muted-foreground">结论</div>
              <Select
                ariaLabel="核验结论"
                value={verdict}
                onChange={(value) => setVerdict(value as CrossCheckCreateBody["verdict"])}
                options={VERDICTS}
                width="w-full"
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">记录键</label>
              <input className="input mono w-full" placeholder="r-000812" value={recordKey} onChange={(event) => setRecordKey(event.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">对比字段</label>
              <input className="input mono w-full" value={comparedField} onChange={(event) => setComparedField(event.target.value)} />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[12px] text-muted-foreground">证据引用</label>
              <input className="input mono w-full" placeholder="10.1016/j.actmat.2024.1 / lab-record-2211" value={evidenceRef} onChange={(event) => setEvidenceRef(event.target.value)} />
            </div>
            <div className="grid grid-cols-[1fr_86px] gap-2">
              <div>
                <label className="mb-1 block text-[12px] text-muted-foreground">观测值</label>
                <input type="number" className="input w-full" value={observedValue} onChange={(event) => setObservedValue(event.target.value)} />
              </div>
              <div>
                <label className="mb-1 block text-[12px] text-muted-foreground">单位</label>
                <input className="input w-full" value={observedUnit} onChange={(event) => setObservedUnit(event.target.value)} />
              </div>
            </div>
            <div className="grid grid-cols-[1fr_86px] gap-2">
              <div>
                <label className="mb-1 block text-[12px] text-muted-foreground">期望值</label>
                <input type="number" className="input w-full" value={expectedValue} onChange={(event) => setExpectedValue(event.target.value)} />
              </div>
              <div>
                <label className="mb-1 block text-[12px] text-muted-foreground">单位</label>
                <input className="input w-full" value={expectedUnit} onChange={(event) => setExpectedUnit(event.target.value)} />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">容差口径（禁 latest）</label>
              <input className="input mono w-full" value={tolerance} onChange={(event) => setTolerance(event.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">核验人/算子</label>
              <input className="input mono w-full" value={checkedBy} onChange={(event) => setCheckedBy(event.target.value)} />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[12px] text-muted-foreground">证据 URI</label>
              <input className="input mono w-full" placeholder="oss://cc/0117/87.zip" value={evidenceUri} onChange={(event) => setEvidenceUri(event.target.value)} />
            </div>
            {evidenceKind === "literature" && (
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px] text-muted-foreground">RAG 命中（JSON 数组，文献类必填）</label>
                <textarea className="input mono h-20 w-full resize-none py-1.5 text-[11px]" value={ragText} onChange={(event) => setRagText(event.target.value)} />
              </div>
            )}
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[12px] text-muted-foreground">不匹配说明（可选 JSON；服务端判 matched=false 时必填）</label>
              <textarea
                className="input mono h-16 w-full resize-none py-1.5 text-[11px]"
                placeholder='{"field":"unit","observed":"MPa","expected":"ksi"}'
                value={mismatchText}
                onChange={(event) => setMismatchText(event.target.value)}
              />
            </div>
          </div>
          <div className="mt-3 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
            偏差与 matched 由服务端按容差口径计算；单位不一致或超差时 matched=false，需填写不匹配说明。证据不足选“证据不足”，不要写成“不合格”。
          </div>
          {error && <div className="mt-2 text-[12px] text-error-700">{error}</div>}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            {create.isPending ? "写入中…" : "写入交叉核验"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function TraceCrossChecks() {
  const [params] = useSearchParams();
  const { can, isAdmin } = usePermissions();
  const [datasetInput, setDatasetInput] = useState(params.get("dataset_id") ?? "");
  const [datasetId, setDatasetId] = useState(params.get("dataset_id") ?? "");
  const [kind, setKind] = useState("");
  const [verdict, setVerdict] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [detail, setDetail] = useState<CrossCheckItem | null>(null);

  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const query = useCrossChecks({
    datasetId: datasetId || undefined,
    evidenceKind: kind || undefined,
    verdict: verdict || undefined,
    page: 1,
    pageSize: 100,
    enabled: Boolean(datasetId),
  });
  const summary = useCrossCheckSummary(datasetId || undefined, undefined, Boolean(datasetId));
  const rows = query.data?.items ?? [];
  const counts = useMemo(() => {
    const map: Record<string, number> = { consistent: 0, partial: 0, inconsistent: 0, insufficient: 0 };
    for (const row of rows) map[row.verdict] = (map[row.verdict] ?? 0) + 1;
    return map;
  }, [rows]);
  const writeAllowed = isAdmin || can("mateval:trace");

  const load = () => setDatasetId(datasetInput.trim());

  const columns: DataColumn<CrossCheckItem>[] = [
    {
      key: "check",
      header: "核验记录",
      render: (row) => (
        <button type="button" className="mono text-left text-[11px] text-main-700 hover:underline" onClick={() => setDetail(row)}>
          {row.check_id}
        </button>
      ),
    },
    { key: "record", header: "记录键", render: (row) => <span className="mono text-[11px]">{row.record_key ?? "—"}</span> },
    { key: "kind", header: "证据", render: (row) => <Pill tone="gray">{KIND_LABEL[row.evidence_kind] ?? row.evidence_kind}</Pill> },
    {
      key: "field",
      header: "字段 / 证据",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="max-w-[230px]">
          <div className="mono truncate text-[11px]">{row.compared_field ?? "—"}</div>
          <div className="truncate text-[11px] text-muted-foreground" title={row.evidence_ref}>
            {row.evidence_ref}
          </div>
        </div>
      ),
    },
    {
      key: "values",
      header: "观测 / 期望",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="max-w-[180px] text-[11px]">
          <div className="mono">{fmtValue(row.observed)}</div>
          <div className="mono text-muted-foreground">{fmtValue(row.expected)}</div>
        </div>
      ),
    },
    {
      key: "deviation",
      header: "偏差",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (row.deviation == null ? "—" : row.deviation.toFixed(4)),
    },
    {
      key: "matched",
      header: "容差",
      render: (row) =>
        row.matched === true ? (
          <Pill tone="ok">在容差内</Pill>
        ) : row.matched === false ? (
          <Pill tone="err">超差/不可比</Pill>
        ) : (
          <Pill tone="gray">不可判定</Pill>
        ),
    },
    { key: "verdict", header: "结论", render: (row) => <Pill tone={verdictTone(row.verdict)}>{VERDICT_LABEL[row.verdict] ?? row.verdict}</Pill> },
    { key: "checked", header: "核验人/算子", render: (row) => <span className="mono text-[11px]">{row.checked_by}</span> },
    { key: "at", header: "时间", className: "px-3 py-2 tabular-nums text-muted-foreground", render: (row) => fmtDateTime(row.occurred_at) },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={GitCompare}
        title="交叉核验"
        subtitle="溯源认证 / 实验记录、计算日志与文献原文的字段级对照"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void query.refetch()}>
              <RefreshCw />
              刷新
            </button>
            {writeAllowed && datasetId && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
                <Plus />
                新建交叉核验
              </button>
            )}
          </>
        }
      />

      <div className="alert-bar alert-bar-warn mb-4">
        <ShieldAlert className="size-4 shrink-0" />
        <span>
          同一记录建议实验记录、计算日志、文献三类证据齐备；证据不足时结论选“证据不足”，不得直接判不合格。
          文献证据必须带 RAG 命中，RAG 只作说明不替代判定。
        </span>
        <span className="ml-auto shrink-0">
          <Pill tone={rows.length > 0 ? "ok" : "gray"}>本页 {rows.length} 条</Pill>
        </span>
      </div>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input mono w-[360px]"
            placeholder="urn:mat:ds:..."
            list="cross-check-dataset-options"
            value={datasetInput}
            onChange={(event) => setDatasetInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") load();
            }}
          />
          <datalist id="cross-check-dataset-options">
            {(datasets.data?.items ?? []).map((item) => (
              <option key={item.dataset_id} value={item.dataset_id}>
                {item.title ?? item.dataset_id}
              </option>
            ))}
          </datalist>
          <button type="button" className="btn btn-primary h-8" onClick={load}>
            <Search className="size-3.5" />
            加载
          </button>
          <span className="text-[13px] text-muted-foreground">证据：</span>
          <Select
            ariaLabel="证据类型"
            value={kind}
            onChange={setKind}
            options={[{ value: "", label: "全部证据" }, ...EVIDENCE_KINDS]}
            width="w-[130px]"
          />
          <span className="text-[13px] text-muted-foreground">结论：</span>
          <Select
            ariaLabel="核验结论"
            value={verdict}
            onChange={setVerdict}
            options={[{ value: "", label: "全部结论" }, ...VERDICTS]}
            width="w-[130px]"
          />
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setKind("");
              setVerdict("");
              setDatasetInput("");
              setDatasetId("");
            }}
          >
            重置
          </button>
        </div>
      </div>

      <StatRow>
        <StatCard icon={CheckCircle2} tone="ok" label="一致" value={fmtNum(counts.consistent)} />
        <StatCard icon={CircleDashed} tone="warn" label="部分一致" value={fmtNum(counts.partial)} />
        <StatCard icon={ShieldAlert} tone="err" label="不一致" value={fmtNum(counts.inconsistent)} />
        <StatCard icon={FileText} tone="gray" label="证据不足" value={fmtNum(counts.insufficient)} />
        <StatCard
          icon={GitCompare}
          tone={
            summary.data && summary.data.incomplete_records > 0
              ? "warn"
              : summary.data
                ? "ok"
                : "gray"
          }
          label="证据齐备"
          value={summary.data ? `${fmtNum(summary.data.complete_records)}/${fmtNum(summary.data.total_records)}` : "—"}
        />
      </StatRow>

      {datasetId && summary.data && (
        <div className="mb-4 rounded-lg border border-border bg-card">
          <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
            <ShieldAlert className={`size-4 ${summary.data.incomplete_records > 0 ? "text-warn-700" : "text-success-700"}`} />
            <span className="text-sm font-semibold">Q4 证据齐备度</span>
            <span className="text-[11px] text-muted-foreground">同一记录字段需实验记录、计算日志、文献原文三类齐全</span>
            <span className="flex-1" />
            <Pill tone={summary.data.incomplete_records > 0 ? "warn" : "ok"}>
              缺证据 {fmtNum(summary.data.incomplete_records)} / 共 {fmtNum(summary.data.total_records)}
            </Pill>
          </div>
          {summary.data.incomplete_records === 0 ? (
            <div className="px-4 py-3 text-[12px] text-muted-foreground">
              当前数据集所有已登记记录/字段三类证据齐备。
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {summary.data.items
                .filter((item) => !item.complete)
                .slice(0, 6)
                .map((item) => (
                  <li key={`${item.record_key ?? "null"}-${item.compared_field ?? "null"}`} className="flex flex-wrap items-center gap-2 px-4 py-2 text-[12px]">
                    <span className="mono">{item.record_key ?? "—"}</span>
                    <span className="text-muted-foreground">·</span>
                    <span className="mono text-muted-foreground">{item.compared_field ?? "—"}</span>
                    <span className="flex-1" />
                    {item.missing_kinds.map((missing) => (
                      <Pill key={missing} tone="warn">
                        缺 {KIND_LABEL[missing] ?? missing}
                      </Pill>
                    ))}
                    <Pill tone="gray">{item.verdict === "insufficient" ? "证据不足" : VERDICT_LABEL[item.verdict] ?? item.verdict}</Pill>
                  </li>
                ))}
            </ul>
          )}
          <div className="border-t border-border px-4 py-2 text-[11px] leading-relaxed text-muted-foreground">
            缺证据只判“证据不足”，不按不合格或 0 分处理；补齐后可继续追加核验记录，历史结论保留。
          </div>
        </div>
      )}

      {!datasetId ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState icon={GitCompare} title="选择数据集查看交叉核验" hint="输入或选择数据集标识后加载；写入需 mateval:trace。" />
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
            <span className="text-sm font-semibold">核验台账</span>
            <span className="text-[11px] text-muted-foreground">偏差保留 4 位小数 · 单位不一致时 matched=false</span>
            <span className="flex-1" />
            <span className="mono text-[11px] text-muted-foreground">{datasetId}</span>
          </div>
          <DataTable
            columns={columns}
            rows={rows}
            loading={query.isLoading}
            rowKey={(row) => row.check_id}
            empty={<EmptyState icon={GitCompare} title="暂无交叉核验记录" hint="新建核验后在此按证据类型、结论筛选回看。" />}
          />
        </div>
      )}

      <CrossCheckDialog
        datasetId={datasetId}
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={() => {
          void query.refetch();
          void summary.refetch();
        }}
      />

      {detail && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setDetail(null)} />
          <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-cross-detail-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-cross-detail-title">
                交叉核验详情
              </div>
              <div className="dialog-description mono break-all">{detail.check_id}</div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
                <dt>数据集</dt>
                <dd className="mono min-w-0 break-all">{detail.dataset_id}</dd>
                <dt>记录键</dt>
                <dd className="mono">{detail.record_key ?? "—"}</dd>
                <dt>对比字段</dt>
                <dd className="mono">{detail.compared_field ?? "—"}</dd>
                <dt>证据类型</dt>
                <dd>{KIND_LABEL[detail.evidence_kind] ?? detail.evidence_kind}</dd>
                <dt>证据引用</dt>
                <dd className="mono min-w-0 break-all">{detail.evidence_ref}</dd>
                <dt>观测值</dt>
                <dd className="mono">{fmtValue(detail.observed)}</dd>
                <dt>期望值</dt>
                <dd className="mono">{fmtValue(detail.expected)}</dd>
                <dt>偏差</dt>
                <dd className="tabular-nums">{detail.deviation == null ? "—" : detail.deviation.toFixed(4)}</dd>
                <dt>容差判定</dt>
                <dd>
                  {detail.matched === true ? "在容差内" : detail.matched === false ? "超差/不可比" : "不可判定"}
                </dd>
                <dt>结论</dt>
                <dd>
                  <Pill tone={verdictTone(detail.verdict)}>{VERDICT_LABEL[detail.verdict] ?? detail.verdict}</Pill>
                </dd>
                <dt>容差口径</dt>
                <dd className="mono min-w-0 break-all">{detail.tolerance_profile_ver ?? "—"}</dd>
                <dt>证据 URI</dt>
                <dd className="mono min-w-0 break-all">{detail.evidence_uri}</dd>
                <dt>核验人/算子</dt>
                <dd className="mono">{detail.checked_by}</dd>
                <dt>核验时间</dt>
                <dd className="tabular-nums">{fmtDateTime(detail.occurred_at)}</dd>
              </dl>
              {detail.mismatch_detail && (
                <div className="mt-3">
                  <div className="mb-1 text-[12px] font-semibold">不匹配说明</div>
                  <pre className="eai-thin-scrollbar overflow-x-auto rounded-lg bg-gray-1000 px-3 py-2 text-[11px] text-gray-50">
                    {JSON.stringify(detail.mismatch_detail, null, 2)}
                  </pre>
                </div>
              )}
              {detail.rag_hits && detail.rag_hits.length > 0 && (
                <div className="mt-3">
                  <div className="mb-1 text-[12px] font-semibold">RAG 命中</div>
                  <ul className="space-y-1 text-[11px] text-muted-foreground">
                    {detail.rag_hits.map((hit, index) => (
                      <li key={index} className="rounded-lg border border-border px-2.5 py-1.5">
                        <span className="mono">{String(hit.doc ?? "文献")}</span>
                        {hit.page != null && <span> · p.{String(hit.page)}</span>}
                        {hit.score != null && <span> · score {String(hit.score)}</span>}
                        {hit.snippet != null && <div className="mt-0.5 leading-relaxed">{String(hit.snippet)}</div>}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-primary" onClick={() => setDetail(null)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
