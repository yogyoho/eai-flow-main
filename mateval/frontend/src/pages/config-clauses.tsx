/**
 * P-19 标准条款登记与映射（照原型 p-19-clause-registry.html）。
 *
 * 口径：pending 整行锁定（禁止映射、禁止进入报告）；mapped 已有 primary；
 * verified 需 source_ref 且记录核对人。修改正文回退 pending，修改映射使 verified 回退 mapped。
 */
import {
  BadgeCheck,
  BookOpen,
  Download,
  FileSpreadsheet,
  Link2,
  ListChecks,
  Lock,
  Percent,
  Plus,
  Scale,
  ShieldCheck,
  TriangleAlert,
  Upload,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtPercent, fmtPercent1 } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useClauseCoverage,
  useClauseStandards,
  useClauseStats,
  useClauses,
  useConfirmClause,
  useCreateClause,
  useDeprecateClause,
  useImportClauses,
  useMapClause,
  useUpdateClause,
  useVerifyClause,
} from "@/queries/clauses";
import type { ClauseItem } from "@/queries/clauses";

const DIMENSIONS = [
  { value: "document", label: "说明文档" },
  { value: "data_quality", label: "数据质量" },
  { value: "model_application", label: "模型应用" },
];

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "pending", label: "待核对" },
  { value: "mapped", label: "已映射" },
  { value: "verified", label: "已核对" },
  { value: "deprecated", label: "已弃用" },
];

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  pending: { label: "pending", tone: "warn" },
  mapped: { label: "mapped", tone: "info" },
  verified: { label: "verified", tone: "ok" },
  deprecated: { label: "deprecated", tone: "gray" },
};

const DIMENSION_LABEL: Record<string, string> = Object.fromEntries(DIMENSIONS.map((d) => [d.value, d.label]));

function parseCodes(text: string): string[] {
  return text
    .split(/[,，;；\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function mappingText(items: Array<{ indicator_id: string }> | undefined): string {
  return (items ?? []).map((item) => item.indicator_id).join(", ");
}

function ClauseDialog({ clause, onClose }: { clause: ClauseItem; onClose: () => void }) {
  const { can } = usePermissions();
  const confirmMut = useConfirmClause();
  const mapMut = useMapClause();
  const updateMut = useUpdateClause();
  const verifyMut = useVerifyClause();
  const deprecateMut = useDeprecateClause();
  const [dimension, setDimension] = useState(clause.dimension);
  const [subIndicator, setSubIndicator] = useState(clause.sub_indicator);
  const [intent, setIntent] = useState(clause.intent);
  const [sourceRef, setSourceRef] = useState(clause.source_ref ?? "");
  const [note, setNote] = useState(clause.note ?? "");
  const [primary, setPrimary] = useState(mappingText(clause.primary));
  const [supporting, setSupporting] = useState(mappingText(clause.supporting));

  const status = clause.status;
  const locked = status === "deprecated";
  const pending = status === "pending";
  const mappingBody = () => ({
    primary: parseCodes(primary).map((indicator_id) => ({ indicator_id })),
    supporting: parseCodes(supporting).map((indicator_id) => ({ indicator_id })),
  });
  const fail = (error: unknown, fallback: string) => toast.error(error instanceof Error ? error.message : fallback);

  const savePending = () => {
    updateMut.mutate(
      {
        clauseId: clause.clause_id,
        body: {
          dimension,
          sub_indicator: subIndicator.trim(),
          intent: intent.trim(),
          source_ref: sourceRef.trim() || null,
          note: note.trim() || null,
        },
      },
      {
        onSuccess: () => {
          toast.success("条款已保存，状态回到待核对");
          onClose();
        },
        onError: (error) => fail(error, "保存失败"),
      },
    );
  };

  const confirm = () => {
    if (!sourceRef.trim()) {
      toast.error("请先填写来源文本定位");
      return;
    }
    if (parseCodes(primary).length === 0) {
      toast.error("至少填写一个主指标");
      return;
    }
    confirmMut.mutate(
      {
        clauseId: clause.clause_id,
        body: { source_ref: sourceRef.trim(), note: note.trim() || undefined, ...mappingBody() },
      },
      {
        onSuccess: () => {
          toast.success("条款已确认并建立映射");
          onClose();
        },
        onError: (error) => fail(error, "确认失败"),
      },
    );
  };

  const saveMappings = () => {
    mapMut.mutate(
      { clauseId: clause.clause_id, body: { ...mappingBody() } },
      {
        onSuccess: () => {
          toast.success(status === "verified" ? "映射已更新，条款回退为已映射（需重新核对）" : "映射已更新");
          onClose();
        },
        onError: (error) => fail(error, "更新映射失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-clause-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-clause-title">
            条款 {clause.clause_id}
          </div>
          <div className="dialog-description">
            {clause.sub_indicator} · 主指标 {mappingText(clause.primary) || "—"} · 来源文本{" "}
            {clause.source_ref ?? "待核对"}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <dl className="desc-grid grid-cols-[92px_minmax(0,1fr)]">
            <dt>条款码</dt>
            <dd className="mono">{clause.clause_id}</dd>
            <dt>标准</dt>
            <dd className="mono">
              {clause.standard_id} / {clause.standard_version}
            </dd>
            <dt>状态</dt>
            <dd>
              <Pill tone={STATUS_INFO[status]?.tone ?? "gray"}>{STATUS_INFO[status]?.label ?? status}</Pill>
              {clause.verified_at && (
                <span className="ml-2 text-[11px] text-muted-foreground">核对于 {fmtDateTime(clause.verified_at)}</span>
              )}
            </dd>
            {clause.verified_by && (
              <>
                <dt>核对人</dt>
                <dd className="mono text-[11px]">{clause.verified_by}</dd>
              </>
            )}
          </dl>

          {pending && (
            <div className="alert-bar alert-bar-warn !mb-0">
              <Lock className="size-4" />
              <span>待核对行已锁定：确认正式文本与 primary 指标后才能进入报告条款依据。</span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">所属维度</span>
              <Select
                ariaLabel="所属维度"
                value={dimension}
                onChange={setDimension}
                options={DIMENSIONS}
                width="w-full"
                disabled={locked}
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">子指标</span>
              <input
                className="input w-full"
                value={subIndicator}
                disabled={locked}
                onChange={(event) => setSubIndicator(event.target.value)}
              />
            </label>
          </div>

          <label className="block space-y-1.5">
            <span className="label text-[13px]">检查意图</span>
            <textarea
              className="input min-h-[72px] w-full"
              value={intent}
              disabled={locked}
              onChange={(event) => setIntent(event.target.value)}
            />
          </label>

          <label className="block space-y-1.5">
            <span className="label text-[13px]">
              来源文本定位{status === "verified" ? "（已核对）" : ""}
            </span>
            <input
              className="input w-full mono"
              placeholder="如 TC609-5-2025-04 §6.3.2"
              value={sourceRef}
              disabled={locked}
              onChange={(event) => setSourceRef(event.target.value)}
            />
          </label>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">
                主指标<span className="text-error-700">*</span>
              </span>
              <input
                className="input w-full mono"
                placeholder="REL-02（多个用逗号分隔）"
                value={primary}
                disabled={locked}
                onChange={(event) => setPrimary(event.target.value)}
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">辅助指标（可多选）</span>
              <input
                className="input w-full mono"
                placeholder="AIU-03"
                value={supporting}
                disabled={locked}
                onChange={(event) => setSupporting(event.target.value)}
              />
            </label>
          </div>

          <label className="block space-y-1.5">
            <span className="label text-[13px]">核对备注</span>
            <textarea
              className="input min-h-[64px] w-full"
              value={note}
              disabled={locked}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>

          <div className="alert-bar alert-bar-info !mb-0">
            <BookOpen className="size-4" />
            <span>修改正文会回退到待核对；修改已核对条款的映射会回退为已映射，需重新核对。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          {can("mateval:approve") && status !== "deprecated" && (
            <button
              type="button"
              className="btn btn-ghost text-error-600"
              disabled={deprecateMut.isPending}
              onClick={() => {
                const reason = window.prompt("弃用理由（必填）", "");
                if (!reason?.trim()) return;
                deprecateMut.mutate(
                  { clauseId: clause.clause_id, reason: reason.trim() },
                  {
                    onSuccess: () => {
                      toast.success("条款已弃用");
                      onClose();
                    },
                    onError: (error) => fail(error, "弃用失败"),
                  },
                );
              }}
            >
              弃用
            </button>
          )}
          {pending && can("mateval:config") && (
            <button type="button" className="btn btn-outline" disabled={updateMut.isPending} onClick={savePending}>
              保存为待核对
            </button>
          )}
          {!pending && status !== "deprecated" && can("mateval:config") && (
            <button type="button" className="btn btn-outline" disabled={updateMut.isPending} onClick={savePending}>
              修改正文（回待核对）
            </button>
          )}
          {pending && can("mateval:config") && (
            <button type="button" className="btn btn-primary" disabled={confirmMut.isPending} onClick={confirm}>
              确认并映射
            </button>
          )}
          {(status === "mapped" || status === "verified") && can("mateval:config") && (
            <button type="button" className="btn btn-primary" disabled={mapMut.isPending} onClick={saveMappings}>
              保存映射
            </button>
          )}
          {status === "mapped" && can("mateval:approve") && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={verifyMut.isPending}
              onClick={() =>
                verifyMut.mutate(clause.clause_id, {
                  onSuccess: () => {
                    toast.success("条款已核对");
                    onClose();
                  },
                  onError: (error) => fail(error, "核对失败"),
                })
              }
            >
              <BadgeCheck className="size-3.5" />
              标记已核对
            </button>
          )}
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function CreateClauseDialog({
  standardId,
  standardVersion,
  dimension,
  onClose,
}: {
  standardId: string;
  standardVersion: string;
  dimension: string;
  onClose: () => void;
}) {
  const create = useCreateClause();
  const [clauseId, setClauseId] = useState("");
  const [dim, setDim] = useState(dimension);
  const [subIndicator, setSubIndicator] = useState("");
  const [intent, setIntent] = useState("");
  const [sourceRef, setSourceRef] = useState("");
  const [note, setNote] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-clause-new-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-clause-new-title">
            登记条款
          </div>
          <div className="dialog-description">
            新增条款默认 pending：待正式文本核对后才能映射并进入报告条款依据。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">
                条款码<span className="text-error-700">*</span>
              </span>
              <input className="input w-full mono" placeholder="如 TC609-Q9" value={clauseId} onChange={(e) => setClauseId(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">所属维度</span>
              <Select ariaLabel="所属维度" value={dim} onChange={setDim} options={DIMENSIONS} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">标准</span>
              <input className="input w-full mono" value={`${standardId} / ${standardVersion}`} disabled />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">
                子指标<span className="text-error-700">*</span>
              </span>
              <input className="input w-full" placeholder="如 可追溯性" value={subIndicator} onChange={(e) => setSubIndicator(e.target.value)} />
            </label>
          </div>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">
              检查意图<span className="text-error-700">*</span>
            </span>
            <textarea className="input min-h-[72px] w-full" value={intent} onChange={(e) => setIntent(e.target.value)} />
          </label>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">来源条款</span>
            <input className="input w-full mono" placeholder="如 §6.3.2" value={sourceRef} onChange={(e) => setSourceRef(e.target.value)} />
          </label>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">核对备注</span>
            <input className="input w-full" value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="flex items-start gap-2 rounded-lg border border-border bg-gray-25 p-3 text-[12px] text-muted-foreground">
            <Lock className="mt-0.5 size-4 shrink-0" />
            <span>登记后整行灰显并锁定编辑，映射区不可用；核对正式文本后才能填写 primary 指标。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={create.isPending}
            onClick={() => {
              if (!clauseId.trim() || !subIndicator.trim() || !intent.trim()) {
                toast.error("条款码、子指标与检查意图必填");
                return;
              }
              create.mutate(
                {
                  clause_id: clauseId.trim(),
                  standard_id: standardId,
                  standard_version: standardVersion,
                  dimension: dim,
                  sub_indicator: subIndicator.trim(),
                  intent: intent.trim(),
                  source_ref: sourceRef.trim() || undefined,
                  note: note.trim() || undefined,
                },
                {
                  onSuccess: () => {
                    toast.success("已登记条款，状态为 pending");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
                },
              );
            }}
          >
            <Plus className="size-3.5" />
            登记为 pending
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function ImportClauseDialog({ onClose }: { onClose: () => void }) {
  const importMut = useImportClauses();
  const [content, setContent] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-clause-import-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-clause-import-title">
            导入条款表
          </div>
          <div className="dialog-description">
            支持导出表同名列（条款码/标准号/版本/所属维度/子指标/检查意图）。导入行一律 pending，映射列忽略。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="flex items-center gap-2">
            <input
              ref={fileRef}
              type="file"
              accept=".csv,text/csv"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (!file) return;
                const reader = new FileReader();
                reader.onload = () => setContent(String(reader.result ?? ""));
                reader.readAsText(file, "utf-8");
              }}
            />
            <button type="button" className="btn btn-outline btn-sm" onClick={() => fileRef.current?.click()}>
              <FileSpreadsheet className="size-3.5" />
              选择 CSV 文件
            </button>
            <span className="text-[11px] text-muted-foreground">或直接粘贴 CSV 文本</span>
          </div>
          <textarea
            className="input min-h-[180px] w-full mono text-[11px]"
            placeholder={"条款码,标准号,版本,所属维度,子指标,检查意图\nTC609-Q9,TC609-5-2025-04,2025-04,数据质量,可追溯性,变更可追溯"}
            value={content}
            onChange={(event) => setContent(event.target.value)}
          />
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={importMut.isPending}
            onClick={() => {
              if (!content.trim()) {
                toast.error("请选择文件或粘贴 CSV 文本");
                return;
              }
              importMut.mutate(content, {
                onSuccess: (data) => {
                  toast.success(`导入完成：新增 ${data.inserted}，跳过 ${data.skipped}，错误 ${data.errors.length}`);
                  onClose();
                },
                onError: (error) => toast.error(error instanceof Error ? error.message : "导入失败"),
              });
            }}
          >
            <Upload className="size-3.5" />
            导入为 pending
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ConfigClauses() {
  const { can } = usePermissions();
  const standards = useClauseStandards();
  const [standardKey, setStandardKey] = useState("");
  const [dimension, setDimension] = useState("document");
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [detail, setDetail] = useState<ClauseItem | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  useEffect(() => {
    if (standardKey) return;
    const first = standards.data?.[0];
    if (first) setStandardKey(`${first.standard_id}@${first.standard_version}`);
  }, [standards.data, standardKey]);

  const splitIndex = standardKey.indexOf("@");
  const standardId = splitIndex >= 0 ? standardKey.slice(0, splitIndex) : "";
  const standardVersion = splitIndex >= 0 ? standardKey.slice(splitIndex + 1) : "";

  const query = useClauses({
    standardId: standardId || undefined,
    standardVersion: standardVersion || undefined,
    status: status || undefined,
    keyword: keyword || undefined,
    page: 1,
    pageSize: 200,
  });
  const stats = useClauseStats(standardId || undefined, standardVersion || undefined);
  const coverage = useClauseCoverage(standardId || undefined, standardVersion || undefined);

  const allRows = query.data?.items ?? [];
  const rows = useMemo(() => allRows.filter((row) => row.dimension === dimension), [allRows, dimension]);
  const byStatus = stats.data?.by_status ?? {};
  const pendingCount = byStatus.pending ?? 0;
  const coverageData = coverage.data;

  const tabCount = (dim: string) => allRows.filter((row) => row.dimension === dim).length;
  const tabPending = (dim: string) => allRows.filter((row) => row.dimension === dim && row.status === "pending").length;

  const exportMap = () => {
    const params = new URLSearchParams();
    if (standardId) params.set("standard_id", standardId);
    if (standardVersion) params.set("standard_version", standardVersion);
    if (status) params.set("status", status);
    const qs = params.toString();
    void apiDownload(`${API_BASE}/meta/clauses/export${qs ? `?${qs}` : ""}`, "clause-indicator-map.csv")
      .then(() => toast.success("映射表已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const runCoverage = () => {
    void coverage.refetch().then((result) => {
      const data = result.data;
      if (!data) {
        toast.error("覆盖率检查失败");
        return;
      }
      toast.success(
        `覆盖率检查完成：${data.mapped + data.verified} / ${data.total - data.deprecated} 已映射，${data.pending} 项 pending`,
      );
    });
  };

  const muted = (row: ClauseItem) => (row.status === "pending" || row.status === "deprecated" ? " text-muted-foreground" : "");

  const columns: DataColumn<ClauseItem>[] = [
    {
      key: "clause",
      header: "条款码",
      render: (row) => (
        <button
          type="button"
          className={`btn btn-ghost btn-text mono font-medium${muted(row)}`}
          onClick={() => setDetail(row)}
        >
          {row.clause_id}
        </button>
      ),
    },
    { key: "sub", header: "子指标", render: (row) => <span className={`font-medium${muted(row)}`}>{row.sub_indicator}</span> },
    {
      key: "intent",
      header: "检查意图",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => <span className={`block min-w-[200px] max-w-[360px]${muted(row)}`}>{row.intent}</span>,
    },
    {
      key: "primary",
      header: "主指标",
      render: (row) =>
        row.primary.length > 0 ? (
          <span className="mono">{row.primary.map((item) => item.indicator_id).join(", ")}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "supporting",
      header: "辅助指标",
      render: (row) =>
        row.supporting.length > 0 ? (
          <span className="mono text-muted-foreground">{row.supporting.map((item) => item.indicator_id).join(", ")}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={STATUS_INFO[row.status]?.tone ?? "gray"}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>,
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) =>
        row.status === "pending" ? (
          <div className="flex items-center justify-end">
            <span className="inline-flex items-center gap-1 text-[11px] text-warn-700">
              <Lock className="size-3" />
              锁定
            </span>
          </div>
        ) : row.status === "deprecated" ? (
          <div className="flex items-center justify-end">
            <span className="text-[11px] text-muted-foreground">已弃用</span>
          </div>
        ) : (
          <div className="flex items-center justify-end">
            <button type="button" className="btn btn-ghost btn-text" onClick={() => setDetail(row)}>
              编辑
            </button>
          </div>
        ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Scale}
        title="标准条款登记与映射"
        subtitle={`标准与配置 / ${standardId || "未选择标准"} · ${DIMENSION_LABEL[dimension]} · 三维度 ${stats.data?.all ?? 0} 项子指标`}
        extras={<Pill tone="info">P-19</Pill>}
        actions={
          <>
            {can("mateval:config") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setImportOpen(true)}>
                <Upload />
                导入条款表
              </button>
            )}
            <button type="button" className="btn btn-outline btn-sm" onClick={exportMap}>
              <Download />
              导出映射表
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={runCoverage}>
              <ShieldCheck />
              运行覆盖率检查
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={ListChecks} tone="main" label="条款总数" value={stats.data?.all ?? 0} />
        <StatCard icon={Link2} tone="ok" label="已映射 mapped" value={byStatus.mapped ?? 0} />
        <StatCard icon={BadgeCheck} tone="ok" label="已核对 verified" value={byStatus.verified ?? 0} />
        <StatCard icon={Lock} tone="warn" label="待核对 pending · 禁止进入报告" value={pendingCount} />
        <StatCard icon={Percent} tone="info" label="覆盖率" value={fmtPercent1(coverageData?.coverage_rate ?? 0)} />
      </StatRow>

      {pendingCount > 0 && (
        <div className="alert-bar alert-bar-warn mb-4">
          <Lock className="size-4" />
          <span>
            <b>{pendingCount} 项 pending 待核对（{(coverageData?.pending_clauses ?? []).join("、") || "—"}）</b>
            ：整行灰显并锁定编辑，映射区不可用；禁止进入报告条款依据。
          </span>
          <span className="ml-auto shrink-0">
            <Pill tone="warn">待核对 {pendingCount}</Pill>
          </span>
        </div>
      )}

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">条款台账</div>
          <span className="text-[12px] text-muted-foreground">
            共 {stats.data?.all ?? 0} 条 · 已核对 {byStatus.verified ?? 0} · 待核对 {pendingCount}
          </span>
          <span className="flex-1" />
          <Select
            ariaLabel="标准版本"
            value={standardKey}
            onChange={setStandardKey}
            options={(standards.data ?? []).map((item) => ({
              value: `${item.standard_id}@${item.standard_version}`,
              label: `${item.standard_id} / ${item.standard_version}`,
            }))}
            width="w-[240px]"
            placeholder="选择标准"
          />
          <Select
            ariaLabel="条款状态"
            value={status}
            onChange={setStatus}
            options={STATUS_OPTIONS}
            width="w-[120px]"
          />
          <input
            className="input w-[180px]"
            placeholder="条款码 / 子指标 / 意图"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
          {can("mateval:config") && (
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setCreateOpen(true)}>
              <Plus />
              登记条款
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center border-b border-border px-3">
          {DIMENSIONS.map((item) => {
            const active = dimension === item.value;
            return (
              <button
                key={item.value}
                type="button"
                onClick={() => setDimension(item.value)}
                className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                  active
                    ? "border-main-600 font-semibold text-main-600"
                    : "border-transparent text-muted-foreground hover:text-foreground"
                }`}
              >
                {item.label}
                <span
                  className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                    active ? "bg-main-50" : "bg-gray-100 text-gray-500"
                  }`}
                >
                  {tabCount(item.value)}
                </span>
                {tabPending(item.value) > 0 && (
                  <span className="text-[11px] tabular-nums text-warn-700">待核对 {tabPending(item.value)}</span>
                )}
              </button>
            );
          })}
        </div>

        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.clause_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={Scale}
                title="条款加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={Scale} title="该维度暂无条款" hint="点击右上角登记条款，或导入标准条款表。" />
            )
          }
        />

        <div className="flex flex-wrap items-center gap-2 border-t border-border bg-gray-25 px-4 py-2 text-xs text-muted-foreground">
          <span>pending 行整行灰显并锁定编辑，映射区不可用；禁止进入报告条款依据。</span>
          <span className="flex-1" />
          <span>报告锁定出具时的条款版本</span>
        </div>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2">
            <ShieldCheck className="size-4 text-main-600" />
            <span className="text-sm font-semibold">覆盖率检查</span>
            <span className="flex-1" />
            <Pill tone={(coverageData?.coverage_rate ?? 0) >= 1 ? "ok" : "warn"}>
              {coverageData ? `${coverageData.mapped + coverageData.verified} / ${coverageData.total - coverageData.deprecated}` : "—"}
            </Pill>
          </div>
          <div className="p-4">
            <div className="h-2 overflow-hidden rounded-full bg-muted">
              <div
                className={`h-full rounded-full ${(coverageData?.coverage_rate ?? 0) >= 1 ? "bg-success-500" : "bg-warn-700"}`}
                style={{ width: `${Math.round((coverageData?.coverage_rate ?? 0) * 100)}%` }}
              />
            </div>
            <div className="mt-2 flex items-center justify-between text-[12px] text-muted-foreground">
              <span>已映射 {fmtPercent1(coverageData?.coverage_rate ?? 0)}</span>
              <span>缺口 {coverageData?.pending ?? 0} 项</span>
            </div>
            <div className="mt-3 space-y-2.5 border-t border-border pt-3 text-[13px]">
              <div className="flex items-start gap-2">
                <BadgeCheck className="mt-0.5 size-4 shrink-0 text-success-700" />
                <span>{coverageData?.mapped ?? 0} 项已建立 primary 映射</span>
              </div>
              {(coverageData?.pending ?? 0) > 0 && (
                <div className="flex items-start gap-2">
                  <X className="mt-0.5 size-4 shrink-0 text-error-700" />
                  <span>
                    <b>{coverageData?.pending} 项 pending（{(coverageData?.pending_clauses ?? []).join("、")}）未映射</b>
                    ，报告不得引用
                  </span>
                </div>
              )}
              {(coverageData?.clauses_without_primary ?? []).length > 0 && (
                <div className="flex items-start gap-2">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn-700" />
                  <span>无 primary 的已映射条款：{(coverageData?.clauses_without_primary ?? []).join("、")}</span>
                </div>
              )}
              {(coverageData?.unregistered_indicators ?? []).length > 0 && (
                <div className="flex items-start gap-2">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn-700" />
                  <span>
                    指标卡未登记：{(coverageData?.unregistered_indicators ?? []).join("、")}
                    （不阻断条款登记，发布指标卡后自动消失）
                  </span>
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2">
            <BookOpen className="size-4 text-main-600" />
            <span className="text-sm font-semibold">映射规则</span>
            <span className="flex-1" />
            <Pill tone="gray">{standardId || "—"}</Pill>
          </div>
          <div className="p-4">
            <dl className="desc-grid">
              <dt>映射基数</dt>
              <dd>每条款 ≥ 1 条 primary，辅助指标可选</dd>
              <dt>指标卡约束</dt>
              <dd>指标编号须形如 REL-02；未登记的指标卡在覆盖率中披露</dd>
              <dt>pending 行为</dt>
              <dd>整行灰显锁定，映射区不可用</dd>
              <dt>版本绑定</dt>
              <dd>报告锁定出具时的条款版本，不随台账更新</dd>
            </dl>
            <div className="alert-bar alert-bar-info mt-3 !mb-0">
              <BookOpen className="size-4" />
              <span>正式文本核对完成后，将 pending 置为 mapped 并填写 primary，才可用于报告条款依据。</span>
            </div>
          </div>
        </div>
      </div>

      {detail && <ClauseDialog clause={detail} onClose={() => setDetail(null)} />}
      {createOpen && standardId && (
        <CreateClauseDialog
          standardId={standardId}
          standardVersion={standardVersion}
          dimension={dimension}
          onClose={() => setCreateOpen(false)}
        />
      )}
      {importOpen && <ImportClauseDialog onClose={() => setImportOpen(false)} />}
    </div>
  );
}
