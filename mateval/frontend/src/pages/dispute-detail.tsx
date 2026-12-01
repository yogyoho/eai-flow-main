/**
 * 申诉详情（照原型 dispute-detail.html）。
 *
 * GET  /api/mateval/ops/disputes/{dispute_id}
 * POST /api/mateval/ops/disputes/{id}/evidence-review  {conclusion, opinion}
 * POST /api/mateval/ops/disputes/{id}/arbitrate        {upheld, recompute_indicators, note}
 * POST /api/mateval/ops/disputes/{id}/withdraw
 */
import { ArrowRight, CircleAlert, Download, FileText, Gavel, Scale, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, reportDisplayId, slaRemaining } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useArbitrateDispute, useDispute, useEvidenceReview, useWithdrawDispute } from "@/queries/ops";
import type { DisputeItem, DisputeReviewRecord } from "@/queries/ops";
import { DISPUTE_STATUS_INFO, REQUESTED_ACTION_LABELS } from "@/pages/disputes";

/** EAI Workflow 仲裁实例状态（二期 §6.1）；不认识的取值原样展示。 */
const WORKFLOW_STATUS_LABELS: Record<string, string> = {
  running: "运行中",
  pending: "待处理",
  completed: "已完成",
  resolved: "已完成",
  rejected: "已驳回",
  cancelled: "已取消",
  canceled: "已取消",
  unreachable: "工作流不可达",
};

function ReviewDialog({ disputeId, onClose }: { disputeId: string; onClose: () => void }) {
  const review = useEvidenceReview();
  const [conclusion, setConclusion] = useState<"upheld" | "rejected">("upheld");
  const [opinion, setOpinion] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-evidence-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-evidence-title">
            证据复核
          </div>
          <div className="dialog-description">复核后进入仲裁；证据审核后不再补交。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="space-y-3">
            <label className="block space-y-1.5">
              <span className="label text-[13px]">复核结论</span>
              <Select
                ariaLabel="复核结论"
                value={conclusion}
                onChange={(v) => setConclusion(v as "upheld" | "rejected")}
                options={[
                  { value: "upheld", label: "成立" },
                  { value: "rejected", label: "不成立" },
                ]}
                width="w-full"
              />
            </label>
            <label className="block space-y-1.5">
              <span className="label text-[13px]">复核意见 *</span>
              <textarea className="input min-h-[96px] w-full" value={opinion} onChange={(e) => setOpinion(e.target.value)} />
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={review.isPending}
            onClick={() => {
              if (!opinion.trim()) {
                toast.error("复核意见必填");
                return;
              }
              review.mutate(
                { disputeId, conclusion, opinion: opinion.trim() },
                {
                  onSuccess: () => {
                    toast.success("证据复核已提交");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
                },
              );
            }}
          >
            <ShieldCheck className="size-3.5" />
            {review.isPending ? "提交中…" : "提交复核"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function ArbitrateDialog({ disputeId, onClose }: { disputeId: string; onClose: () => void }) {
  const arbitrate = useArbitrateDispute();
  const [upheld, setUpheld] = useState<"yes" | "no">("yes");
  const [indicators, setIndicators] = useState("");
  const [note, setNote] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-arb-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-arb-title">
            专家仲裁
          </div>
          <div className="dialog-description">成立时必须给出定向复评指标范围；裁决提交后回写报告状态并解除仲裁锁定。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="space-y-3">
            <label className="block space-y-1.5">
              <span className="label text-[13px]">仲裁结论</span>
              <Select
                ariaLabel="仲裁结论"
                value={upheld}
                onChange={(v) => setUpheld(v as "yes" | "no")}
                options={[
                  { value: "yes", label: "申诉成立" },
                  { value: "no", label: "申诉不成立" },
                ]}
                width="w-full"
              />
            </label>
            <label className="block space-y-1.5">
              <span className="label text-[13px]">定向复评指标（逗号分隔，成立时必填）</span>
              <input
                className="input mono w-full"
                placeholder="REL-02, REL-04"
                value={indicators}
                onChange={(e) => setIndicators(e.target.value)}
              />
            </label>
            <label className="block space-y-1.5">
              <span className="label text-[13px]">仲裁说明</span>
              <textarea className="input min-h-[80px] w-full" value={note} onChange={(e) => setNote(e.target.value)} />
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={arbitrate.isPending}
            onClick={() => {
              const list = indicators
                .split(/[,，\s]+/)
                .map((item) => item.trim())
                .filter(Boolean);
              if (upheld === "yes" && list.length === 0) {
                toast.error("申诉成立时必须给出复评指标");
                return;
              }
              arbitrate.mutate(
                { disputeId, upheld: upheld === "yes", recomputeIndicators: list, note: note.trim() },
                {
                  onSuccess: () => {
                    toast.success("仲裁结论已提交");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
                },
              );
            }}
          >
            <Gavel className="size-3.5" />
            {arbitrate.isPending ? "提交中…" : "提交裁决"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function ReviewRecords({ records }: { records: DisputeReviewRecord[] }) {
  if (records.length === 0) {
    return <div className="px-4 py-6 text-center text-[12px] text-muted-foreground">暂无证据复核记录</div>;
  }
  return (
    <div className="divide-y divide-border">
      {records.map((record, index) => (
        <div key={record.log_id ?? index} className="flex gap-3 px-4 py-3">
          <div className="mt-1 size-1.5 shrink-0 rounded-full bg-main-500" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[12px] font-medium">{record.action ?? "复核动作"}</span>
              <span className="text-[11px] text-muted-foreground">{record.actor_name ?? record.actor_id?.slice(0, 8) ?? "—"}</span>
              <span className="tabular-nums text-[11px] text-muted-foreground">{fmtDateTime(record.occurred_at)}</span>
            </div>
            <div className="mt-0.5 text-[12px] break-words text-muted-foreground">
              {record.detail === null || record.detail === undefined
                ? "—"
                : typeof record.detail === "string"
                  ? record.detail
                  : JSON.stringify(record.detail)}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function DetailBody({ dispute }: { dispute: DisputeItem }) {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [reviewOpen, setReviewOpen] = useState(false);
  const [arbitrateOpen, setArbitrateOpen] = useState(false);
  const withdraw = useWithdrawDispute();
  const statusInfo = DISPUTE_STATUS_INFO[dispute.status ?? ""] ?? { label: dispute.status ?? "—", tone: "gray" as const };
  const sla = slaRemaining(dispute.sla_due_at);
  const canReview = ["open", "evidence_review"].includes(dispute.status ?? "");
  const canArbitrate = dispute.status === "arbitrating";
  const canWithdraw = ["open", "evidence_review", "arbitrating"].includes(dispute.status ?? "");
  // 按钮级权限门（详细设计 §11.8）：状态可操作且账号有对应权限点才显示。
  const canReviewAction = canReview && can("mateval:review");
  const canArbitrateAction = canArbitrate && can("mateval:arbitrate");
  const arbitration = dispute.arbitration_result;

  const created = dispute.created_at ? new Date(dispute.created_at).getTime() : null;
  const elapsed = created === null ? null : Math.max(0, Math.round((Date.now() - created) / 3_600_000));
  const stage = canArbitrate
    ? "专家仲裁"
    : canReview
      ? "证据审核"
      : ["resolved", "rejected", "withdrawn"].includes(dispute.status ?? "")
        ? "已结束"
        : "—";

  const exportBundle = () => {
    void apiDownload(
      `${API_BASE}/ops/disputes/${encodeURIComponent(dispute.dispute_id)}/bundle`,
      `mateval-dispute-${dispute.dispute_id}.json`,
    )
      .then(() => toast.success("证据包已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  return (
    <>
      <PageHeader
        icon={Scale}
        title={`申诉 ${dispute.dispute_id}`}
        backTo="/disputes"
        backLabel="返回申诉列表"
        extras={<Pill tone={statusInfo.tone}>{statusInfo.label}</Pill>}
        subtitle={`${dispute.dataset_title ?? reportDisplayId(dispute.report_id)} · ${dispute.scope === "indicator" ? `指标 ${dispute.indicator_id ?? "—"}` : "整体报告"} · 受理于 ${fmtDateTime(dispute.created_at)}`}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportBundle}>
              <Download />
              证据包
            </button>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => dispute.report_id && void navigate(`/eval/reports/${encodeURIComponent(dispute.report_id)}`)}
            >
              <FileText />
              查看关联报告
            </button>
            {canReviewAction && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setReviewOpen(true)}>
                <ShieldCheck />
                证据复核
              </button>
            )}
            {canArbitrateAction && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setArbitrateOpen(true)}>
                <Gavel />
                仲裁裁决
              </button>
            )}
            {canWithdraw && (
              <button
                type="button"
                className="btn btn-outline btn-sm text-error-600"
                disabled={withdraw.isPending}
                onClick={() => {
                  if (!window.confirm("确认撤回该申诉？撤回后不可恢复。")) return;
                  withdraw.mutate(dispute.dispute_id, {
                    onSuccess: () => toast.success("申诉已撤回"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "撤回失败"),
                  });
                }}
              >
                撤回申诉
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="grid grid-cols-2 divide-x divide-border lg:grid-cols-5">
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight">
              <Pill tone={statusInfo.tone}>{statusInfo.label}</Pill>
            </div>
            <div className="mt-0.5 text-[11px] text-muted-foreground">当前状态</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">
              <Pill tone={sla.tone}>{sla.text}</Pill>
            </div>
            <div className="truncate text-[11px] text-muted-foreground">SLA 剩余 · 截止 {fmtDateTime(dispute.sla_due_at)}</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight">{stage}</div>
            <div className="text-[11px] text-muted-foreground">当前环节</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight">内置状态机</div>
            <div className="text-[11px] text-muted-foreground">流程模式 · 同系统</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">
              {elapsed === null ? "—" : `${elapsed} 小时`}
            </div>
            <div className="text-[11px] text-muted-foreground">已用时 · 时限 {dispute.sla_hours ?? 120} 小时</div>
          </div>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">流程时间线</span>
              <span className="flex-1" />
              <span className="text-[12px] tabular-nums text-muted-foreground">
                处理时限 {dispute.sla_hours ?? 120} 小时 · 截止 {fmtDateTime(dispute.sla_due_at)}
              </span>
            </div>
            <ol className="relative ml-3 border-l border-border p-4 pl-0">
              <li className="relative ml-5 pb-4">
                <span className="absolute top-1 -left-[27px] size-2.5 rounded-full bg-success-600" />
                <div className="text-[13px]">
                  <span className="font-semibold">受理</span>
                  <span className="ml-2 text-muted-foreground">{fmtDateTime(dispute.created_at)} · 系统</span>
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  申诉提交并受理，报告暂停发布与复算；申请人 {dispute.applicant_id?.slice(0, 8) ?? "—"}
                  {dispute.applicant_node_id ? ` · 节点 ${dispute.applicant_node_id}` : ""}。
                </div>
              </li>
              <li className="relative ml-5 pb-4">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    canReview ? "bg-warn-600 ring-4 ring-warn-50" : "bg-gray-300"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">证据审核</span>
                  <span className="ml-2">
                    <Pill tone={canReview ? "warn" : "ok"}>{canReview ? "待处理" : "已完成"}</Pill>
                  </span>
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  已登记证据 {(dispute.evidence_uris ?? []).length} 份；证据审核后不再补交。
                </div>
              </li>
              <li className="relative ml-5 pb-4">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    canArbitrate
                      ? "bg-warn-600 ring-4 ring-warn-50"
                      : arbitration
                        ? "bg-success-600"
                        : "bg-gray-300"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">专家仲裁</span>
                  <span className="ml-2">
                    <Pill tone={canArbitrate ? "warn" : arbitration ? "ok" : "gray"}>
                      {canArbitrate ? "进行中" : arbitration ? "已裁决" : "未开始"}
                    </Pill>
                  </span>
                  {arbitration && (
                    <span className="ml-2 text-muted-foreground">
                      {fmtDateTime(dispute.arbitrated_at)} · {arbitration.upheld ? "成立" : "不成立"}
                    </span>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  {arbitration?.note || "仲裁专家复核证据与参考值后给出结论。"}
                </div>
              </li>
              <li className="relative ml-5 pb-4">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    ["resolved", "rejected"].includes(dispute.status ?? "") ? "bg-success-600" : "bg-gray-300"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">结论回写</span>
                  <span className="ml-2">
                    <Pill tone={arbitration ? "ok" : "gray"}>{arbitration ? "已完成" : "未开始"}</Pill>
                  </span>
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  裁决结论回写申诉与解锁数据集；成立时按定向指标创建复评任务。
                </div>
              </li>
              <li className="relative ml-5">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    dispute.recompute_task_id ? "bg-success-600" : "bg-gray-300"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">定向复评</span>
                  <span className="ml-2">
                    <Pill tone={dispute.recompute_task_id ? "main" : "gray"}>
                      {dispute.recompute_task_id ? "已创建" : arbitration?.upheld ? "待创建" : "不适用"}
                    </Pill>
                  </span>
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  {dispute.recompute_task_id
                    ? `复算任务 ${dispute.recompute_task_id} 已创建，原报告按新版本发布。`
                    : "仅申诉成立时需要定向复评。"}
                </div>
              </li>
            </ol>
          </div>

          <div className="rounded-lg border border-border bg-card">
            <div className="border-b border-border px-4 py-2.5 text-[13px] font-semibold">申诉内容</div>
            <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)] px-4 py-3">
              <dt>申诉号</dt>
              <dd className="mono">{dispute.dispute_id}</dd>
              <dt>申诉对象</dt>
              <dd>{dispute.scope === "indicator" ? `指标 ${dispute.indicator_id ?? "—"}` : "整体报告"}</dd>
              <dt>报告</dt>
              <dd className="mono min-w-0 break-all">{dispute.report_id ?? "—"}</dd>
              <dt>请求动作</dt>
              <dd>{REQUESTED_ACTION_LABELS[dispute.requested_action ?? ""] ?? dispute.requested_action ?? "—"}</dd>
              <dt>申请人</dt>
              <dd className="mono">{dispute.applicant_id ?? "—"}</dd>
              <dt>所在节点</dt>
              <dd className="mono">{dispute.applicant_node_id ?? "—"}</dd>
              <dt>提交时间</dt>
              <dd className="tabular-nums">{fmtDateTime(dispute.created_at)}</dd>
              <dt>受理时间</dt>
              <dd className="tabular-nums">{fmtDateTime(dispute.created_at)}</dd>
              <dt>复算任务</dt>
              <dd className="mono min-w-0 break-all">{dispute.recompute_task_id ?? "—"}</dd>
              {(dispute.workflow_instance_id || dispute.workflow_status) && (
                <>
                  <dt>工作流实例</dt>
                  <dd className="mono min-w-0 break-all">{dispute.workflow_instance_id ?? "—"}</dd>
                  <dt>工作流状态</dt>
                  <dd>
                    <Pill tone={dispute.workflow_status === "unreachable" ? "warn" : "gray"}>
                      {WORKFLOW_STATUS_LABELS[dispute.workflow_status ?? ""] ?? dispute.workflow_status ?? "—"}
                    </Pill>
                    {dispute.workflow_status === "unreachable" && (
                      <span className="ml-2 text-[11px] text-muted-foreground">
                        申诉已在本地受理，工作流恢复后继续
                      </span>
                    )}
                  </dd>
                </>
              )}
            </dl>
            <div className="border-t border-border px-4 py-3">
              <div className="mb-1 text-[11px] text-muted-foreground">申诉理由</div>
              <div className="text-[13px] leading-relaxed whitespace-pre-wrap">{dispute.reason ?? "—"}</div>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
              <div className="text-[13px] font-semibold">证据</div>
              <span className="text-[12px] text-muted-foreground">{(dispute.evidence_uris ?? []).length} 个文件 · 证据审核后不可补交</span>
            </div>
            {(dispute.evidence_uris ?? []).length === 0 ? (
              <div className="px-4 py-6 text-center text-[12px] text-muted-foreground">未提交证据文件</div>
            ) : (
              <div className="divide-y divide-border">
                {(dispute.evidence_uris ?? []).map((uri, index) => (
                  <div key={`${uri}-${index}`} className="flex items-center gap-2 px-4 py-2.5">
                    <FileText className="size-4 shrink-0 text-muted-foreground" />
                    <span className="mono min-w-0 flex-1 truncate text-[12px]" title={uri}>
                      {uri}
                    </span>
                    <Pill tone="gray">已登记</Pill>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
              <div className="text-[13px] font-semibold">证据复核记录</div>
              <span className="text-[12px] text-muted-foreground">来自审计流水</span>
            </div>
            <ReviewRecords records={dispute.review_records ?? []} />
          </div>
        </div>

        <aside className="space-y-4">
          {arbitration && (
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <span className="text-[13px] font-semibold">仲裁结论</span>
                <Pill tone={arbitration.upheld ? "ok" : "gray"}>{arbitration.upheld ? "成立" : "不成立"}</Pill>
              </div>
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>复评指标</dt>
                <dd className="mono min-w-0 break-all">{(arbitration.recompute_indicators ?? []).join(", ") || "—"}</dd>
                <dt>裁决时间</dt>
                <dd className="tabular-nums">{fmtDateTime(dispute.arbitrated_at)}</dd>
                <dt>裁决说明</dt>
                <dd>{arbitration.note || "—"}</dd>
              </dl>
            </div>
          )}

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2 text-[13px] font-semibold">
              <CircleAlert className="size-4 text-warn-600" />
              锁定影响
            </div>
            <div className="space-y-1.5 text-[12px] text-muted-foreground">
              <div className="flex items-center justify-between">
                <span>报告</span>
                <Pill tone={["resolved", "rejected", "withdrawn"].includes(dispute.status ?? "") ? "gray" : "warn"}>
                  {["resolved", "rejected", "withdrawn"].includes(dispute.status ?? "") ? "已解除" : "暂停发布"}
                </Pill>
              </div>
              <div className="flex items-center justify-between">
                <span>复算任务</span>
                <Pill tone={dispute.recompute_task_id ? "main" : "gray"}>{dispute.recompute_task_id ? "已创建" : "未创建"}</Pill>
              </div>
              <div className="flex items-center justify-between">
                <span>价值评估</span>
                <Pill tone={["resolved", "rejected", "withdrawn"].includes(dispute.status ?? "") ? "gray" : "warn"}>
                  {["resolved", "rejected", "withdrawn"].includes(dispute.status ?? "") ? "已解除" : "锁定"}
                </Pill>
              </div>
            </div>
            <div className="mt-3 border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
              仲裁结论回写前，报告不可变更、复算与交易。
            </div>
          </div>

          <button type="button" className="btn btn-outline w-full" onClick={() => void navigate("/disputes")}>
            返回申诉列表
            <ArrowRight className="size-3.5" />
          </button>
        </aside>
      </div>

      {reviewOpen && <ReviewDialog disputeId={dispute.dispute_id} onClose={() => setReviewOpen(false)} />}
      {arbitrateOpen && <ArbitrateDialog disputeId={dispute.dispute_id} onClose={() => setArbitrateOpen(false)} />}
    </>
  );
}

export function DisputeDetail() {
  const { id } = useParams<{ id: string }>();
  const query = useDispute(id);

  if (query.isLoading) {
    return <div className="p-5 text-[13px] text-muted-foreground">加载中…</div>;
  }
  if (query.isError || !query.data) {
    return (
      <div className="p-5">
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={Scale}
            title="申诉加载失败"
            hint={query.error instanceof Error ? query.error.message : "请检查申诉号后重试"}
          />
        </div>
      </div>
    );
  }
  return (
    <div className="p-5">
      <DetailBody dispute={query.data} />
    </div>
  );
}
