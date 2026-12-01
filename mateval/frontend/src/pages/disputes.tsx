/**
 * 申诉仲裁（照原型 disputes.html）。
 *
 * GET  /api/mateval/ops/disputes?status&page&page_size
 * POST /api/mateval/ops/disputes  {report_id, scope, indicator_id?, reason, requested_action, evidence_uris?}
 *
 * 受理后数据集进入仲裁锁定：报告暂停发布与复算，处理时限 120 小时。
 */
import { Download, Gavel, Plus, Search, Scale, X } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, reportDisplayId, slaRemaining } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useEvalReports } from "@/queries/eval";
import { useCreateDispute, useDisputeStats, useDisputes, useNodes } from "@/queries/ops";
import type { DisputeItem } from "@/queries/ops";

const PAGE_SIZE = 20;

export const REQUESTED_ACTION_LABELS: Record<string, string> = {
  recompute: "重新计算",
  rule_review: "规则复核",
  withdraw: "撤回报告",
};

export const DISPUTE_STATUS_INFO: Record<string, { label: string; tone: "gray" | "main" | "ok" | "warn" | "err" }> = {
  open: { label: "待受理", tone: "warn" },
  evidence_review: { label: "证据审核中", tone: "main" },
  arbitrating: { label: "仲裁中", tone: "main" },
  resolved: { label: "已解决", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  withdrawn: { label: "已撤回", tone: "gray" },
};

const STATUS_TABS: Array<{ value: string; label: string }> = [
  { value: "", label: "全部" },
  { value: "open", label: "待受理" },
  { value: "evidence_review", label: "证据审核" },
  { value: "arbitrating", label: "仲裁中" },
  { value: "resolved", label: "已解决" },
  { value: "rejected", label: "已驳回" },
  { value: "withdrawn", label: "已撤回" },
];

const ACTION_OPTIONS = [
  { value: "rule_review", label: "规则复核" },
  { value: "recompute", label: "重新计算" },
  { value: "withdraw", label: "撤回报告" },
];

interface DisputeForm {
  reportId: string;
  scope: "report" | "indicator";
  indicatorId: string;
  reason: string;
  requestedAction: string;
  evidence: string;
}

function CreateDisputeDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateDispute();
  const reports = useEvalReports({ page: 1, pageSize: 100 });
  const [form, setForm] = useState<DisputeForm>({
    reportId: "",
    scope: "report",
    indicatorId: "",
    reason: "",
    requestedAction: "rule_review",
    evidence: "",
  });
  const set = <K extends keyof DisputeForm>(key: K, value: DisputeForm[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const reportOptions = (reports.data?.items ?? []).map((row) => ({
    value: row.report_id,
    label: `${reportDisplayId(row.report_id, row.version)} · ${row.dataset_title ?? row.dataset_id ?? ""}${row.grade ? ` · ${row.grade}` : ""}`,
  }));

  const submit = () => {
    if (!form.reportId) {
      toast.error("请选择申诉报告");
      return;
    }
    if (!form.reason.trim()) {
      toast.error("申诉理由必填");
      return;
    }
    if (form.scope === "indicator" && !form.indicatorId.trim()) {
      toast.error("指标级申诉必须填写指标号");
      return;
    }
    const evidence = form.evidence
      .split(/[\n,]/)
      .map((item) => item.trim())
      .filter(Boolean);
    create.mutate(
      {
        report_id: form.reportId,
        scope: form.scope,
        indicator_id: form.scope === "indicator" ? form.indicatorId.trim() : undefined,
        reason: form.reason.trim(),
        requested_action: form.requestedAction as "recompute" | "rule_review" | "withdraw",
        evidence_uris: evidence.length > 0 ? evidence : undefined,
      },
      {
        onSuccess: () => {
          toast.success("申诉已受理");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-dispute-new">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-dispute-new">
            提交申诉
          </div>
          <div className="dialog-description">同一报告已有未结申诉时不可重复提交；受理后报告暂停发布与复算。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="space-y-3">
            <label className="block space-y-1.5">
              <span className="label text-[13px]">申诉报告 *</span>
              <Select
                ariaLabel="申诉报告"
                value={form.reportId}
                onChange={(v) => set("reportId", v)}
                options={[{ value: "", label: reports.isLoading ? "加载中…" : "请选择报告" }, ...reportOptions]}
                width="w-full"
              />
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1.5">
                <span className="label text-[13px]">申诉范围</span>
                <Select
                  ariaLabel="申诉范围"
                  value={form.scope}
                  onChange={(v) => set("scope", v as "report" | "indicator")}
                  options={[
                    { value: "report", label: "整体报告" },
                    { value: "indicator", label: "单个指标" },
                  ]}
                  width="w-full"
                />
              </label>
              <label className="space-y-1.5">
                <span className="label text-[13px]">请求动作</span>
                <Select ariaLabel="请求动作" value={form.requestedAction} onChange={(v) => set("requestedAction", v)} options={ACTION_OPTIONS} width="w-full" />
              </label>
            </div>
            {form.scope === "indicator" && (
              <label className="block space-y-1.5">
                <span className="label text-[13px]">指标号 *</span>
                <input className="input mono w-full" placeholder="REL-02" value={form.indicatorId} onChange={(e) => set("indicatorId", e.target.value)} />
              </label>
            )}
            <label className="block space-y-1.5">
              <span className="label text-[13px]">申诉理由 *</span>
              <textarea className="input min-h-[96px] w-full" value={form.reason} onChange={(e) => set("reason", e.target.value)} />
            </label>
            <label className="block space-y-1.5">
              <span className="label text-[13px]">证据 URI（每行一个，可空）</span>
              <textarea
                className="input mono min-h-[64px] w-full"
                placeholder="oss://mateval/evidence/xxx.pdf"
                value={form.evidence}
                onChange={(e) => set("evidence", e.target.value)}
              />
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            <Plus className="size-3.5" />
            {create.isPending ? "提交中…" : "提交申诉"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function Disputes() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [nodeId, setNodeId] = useState("");
  const [requestedAction, setRequestedAction] = useState("");
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [createOpen, setCreateOpen] = useState(false);

  const query = useDisputes({
    page,
    pageSize: PAGE_SIZE,
    status: status || undefined,
    nodeId: nodeId || undefined,
    requestedAction: requestedAction || undefined,
    keyword: appliedKeyword || undefined,
  });
  const stats = useDisputeStats();
  const nodes = useNodes({ page: 1, pageSize: 100 });

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const lockedCount = (stats.data?.open ?? 0) + (stats.data?.evidence_review ?? 0) + (stats.data?.arbitrating ?? 0);
  const nodeOptions = [
    { value: "", label: "全部节点" },
    ...(nodes.data?.items ?? []).map((node) => ({ value: node.node_id, label: node.name ?? node.node_id })),
  ];
  const actionOptions = [{ value: "", label: "全部动作" }, ...ACTION_OPTIONS];

  const exportDisputes = () => {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (nodeId) params.set("node_id", nodeId);
    if (requestedAction) params.set("requested_action", requestedAction);
    if (appliedKeyword) params.set("keyword", appliedKeyword);
    const queryString = params.toString();
    void apiDownload(`${API_BASE}/ops/disputes/export${queryString ? `?${queryString}` : ""}`, "mateval-disputes.csv")
      .then(() => toast.success("申诉清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const resetFilters = () => {
    setStatus("");
    setNodeId("");
    setRequestedAction("");
    setKeyword("");
    setAppliedKeyword("");
    setPage(1);
  };

  const tabCount = (value: string) => (stats.data ? (stats.data as unknown as Record<string, number>)[value || "all"] ?? 0 : 0);

  const columns: DataColumn<DisputeItem>[] = [
    {
      key: "id",
      header: "申诉号",
      render: (row) => (
        <div>
          <button type="button" className="mono text-left text-[12px] font-medium hover:text-main-600" onClick={() => void navigate(`/disputes/${encodeURIComponent(row.dispute_id)}`)}>
            {row.dispute_id}
          </button>
          <div className="text-[11px] text-muted-foreground">提交 {fmtDateTime(row.created_at)}</div>
        </div>
      ),
    },
    {
      key: "report",
      header: "报告",
      render: (row) => (
        <button
          type="button"
          className="mono text-left text-[12px] hover:text-main-600"
          title={row.report_id}
          onClick={() => row.report_id && void navigate(`/reports/${encodeURIComponent(row.report_id)}`)}
        >
          {reportDisplayId(row.report_id)}
        </button>
      ),
    },
    {
      key: "object",
      header: "申诉对象",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[130px]">
          <div className="text-[12px]">{row.scope === "indicator" ? `指标 ${row.indicator_id ?? "—"}` : "整体报告"}</div>
          <div className="max-w-[160px] truncate text-[11px] text-muted-foreground" title={row.reason}>
            {row.reason ?? "—"}
          </div>
        </div>
      ),
    },
    { key: "applicant", header: "申请人", render: (row) => <span className="mono text-[11px]">{row.applicant_id?.slice(0, 8) ?? "—"}</span> },
    { key: "node", header: "节点", render: (row) => <span className="mono text-[11px]">{row.applicant_node_id ?? "—"}</span> },
    { key: "action", header: "请求动作", render: (row) => REQUESTED_ACTION_LABELS[row.requested_action ?? ""] ?? row.requested_action ?? "—" },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = DISPUTE_STATUS_INFO[row.status ?? ""] ?? { label: row.status ?? "—", tone: "gray" as const };
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "sla",
      header: "SLA 截止",
      render: (row) => {
        if (["resolved", "rejected", "withdrawn"].includes(row.status ?? "")) return <span className="text-muted-foreground">—</span>;
        const sla = slaRemaining(row.sla_due_at);
        return (
          <div>
            <div className="tabular-nums text-[12px]">{fmtDateTime(row.sla_due_at)}</div>
            <Pill tone={sla.tone}>{sla.text}</Pill>
          </div>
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
          <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate(`/disputes/${encodeURIComponent(row.dispute_id)}`)}>
            详情
          </button>
          {["open", "evidence_review"].includes(row.status ?? "") && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() => void navigate(`/disputes/${encodeURIComponent(row.dispute_id)}`)}
            >
              证据复核
            </button>
          )}
          {row.status === "arbitrating" && (
            <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate(`/disputes/${encodeURIComponent(row.dispute_id)}`)}>
              仲裁
            </button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Scale}
        title="申诉仲裁"
        subtitle="待办与争议 / 对评价结果的申诉、证据审核与专家仲裁"
        actions={
          <>
            <Pill tone="warn">仲裁锁定中 {lockedCount}</Pill>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportDisputes}>
              <Download />
              导出
            </button>
            {can("mateval:appeal") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
                <Plus />
                提交申诉
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">节点：</span>
          <Select
            ariaLabel="申诉节点"
            value={nodeId}
            onChange={(v) => {
              setNodeId(v);
              setPage(1);
            }}
            options={nodeOptions}
            width="w-[160px]"
          />
          <span className="text-[13px] text-muted-foreground">请求动作：</span>
          <Select
            ariaLabel="请求动作"
            value={requestedAction}
            onChange={(v) => {
              setRequestedAction(v);
              setPage(1);
            }}
            options={actionOptions}
            width="w-[140px]"
          />
          <input
            className="input w-[240px]"
            placeholder="申诉号 / 报告 / 数据集"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setAppliedKeyword(keyword.trim());
                setPage(1);
              }
            }}
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setAppliedKeyword(keyword.trim());
              setPage(1);
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button type="button" className="btn btn-outline h-8" onClick={resetFilters}>
            重置
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">申诉</div>
          <span className="text-[12px] text-muted-foreground">
            共 {total} 条 · 仲裁锁定中 {lockedCount} 条
          </span>
          <span className="flex-1" />
          <span className="text-[11px] tabular-nums text-muted-foreground">SLA 剩余不足 40 小时以警示色标出</span>
        </div>
        <div className="flex flex-wrap items-center border-b border-border px-3">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.value}
              type="button"
              className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                status === tab.value
                  ? "border-main-600 font-semibold text-main-600"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              }`}
              onClick={() => {
                setStatus(tab.value);
                setPage(1);
              }}
            >
              {tab.label}
              <span
                className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                  status === tab.value ? "bg-main-50 text-main-600" : "bg-gray-100 text-gray-500"
                }`}
              >
                {tabCount(tab.value)}
              </span>
            </button>
          ))}
        </div>
        <div className="border-b border-border px-4 py-2 text-[11px] text-muted-foreground">
          受理后数据集进入仲裁锁定，报告暂停发布与复算；处理时限 120 小时，证据审核后不再补交。
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.dispute_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={Gavel}
                title="申诉加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={Gavel} title="暂无申诉" hint="对评价结果有异议时，在报告详情页发起申诉" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {createOpen && <CreateDisputeDialog onClose={() => setCreateOpen(false)} />}
    </div>
  );
}
