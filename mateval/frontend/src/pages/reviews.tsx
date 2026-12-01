/**
 * 复核工作台（照原型 reviews.html）。
 *
 * 数据：GET /api/mateval/ops/review-tasks?status&kind&page&page_size
 * 结论：POST /api/mateval/ops/review-tasks/{id}/decision
 *       {action:"approve"|"reject"|"override", note, overrides}
 * 对象：target_type=eval_report 时跳报告详情；其余展示标识。
 */
import { ClipboardCheck, ExternalLink, RefreshCw, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtDateTime, reviewKindInfo, reviewStatusInfo, slaRemaining } from "@/lib/format";
import type { ReviewDecision, ReviewTaskItem } from "@/queries/ops";
import { useDecideReviewTask, useReviewTask, useReviewTasks } from "@/queries/ops";

const PAGE_SIZE = 15;

const STATUS_TABS = [
  { value: "pending", label: "待我复核" },
  { value: "decided", label: "我已复核" },
  { value: "", label: "全部" },
];

const KIND_OPTIONS = [
  { value: "", label: "全部类型" },
  { value: "low_confidence", label: "低置信" },
  { value: "gate_hit", label: "门控命中" },
  { value: "eval_sample", label: "评价抽样" },
  { value: "gen_assay", label: "鉴定复核" },
  { value: "publish_approval", label: "发布审批" },
  { value: "recompute_check", label: "复算抽检" },
];

/** 报告目标标识 → 详情路由（target_id 形如 mev.evalreport.<uuid>@vN）。 */
function targetLink(row: ReviewTaskItem): string | null {
  if (row.target_type === "eval_report" && row.target_id) {
    return `/eval/reports/${encodeURIComponent(row.target_id)}`;
  }
  if (row.task_id) return `/eval/tasks/${row.task_id}`;
  return null;
}

function parseOverrides(text: string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const line of text.split(/[\n;,]/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const [key, value] = trimmed.split(/[=:]/);
    const score = Number(value);
    if (key && Number.isFinite(score)) out[key.trim()] = score;
  }
  return out;
}

function DecisionDialog({
  reviewId,
  onClose,
}: {
  reviewId: string;
  onClose: () => void;
}) {
  const detail = useReviewTask(reviewId);
  const decide = useDecideReviewTask();
  const [action, setAction] = useState<ReviewDecision["action"]>("approve");
  const [note, setNote] = useState("");
  const [overridesText, setOverridesText] = useState("");

  const row = detail.data;
  const pending = row?.status === "pending" || row?.status === "assigned";

  const submit = () => {
    const overrides = action === "override" ? parseOverrides(overridesText) : {};
    if (action === "override" && Object.keys(overrides).length === 0) {
      toast.error("改分需填写至少一条「指标=分数」");
      return;
    }
    if (Object.keys(overrides).length > 0 && !note.trim()) {
      toast.error("改分必须填写复核意见");
      return;
    }
    decide.mutate(
      { reviewId, decision: { action, note: note.trim(), overrides } },
      {
        onSuccess: () => {
          toast.success(action === "reject" ? "已驳回" : "复核结论已提交");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交复核结论失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-review-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-review-title">
            复核结论
          </div>
          <div className="dialog-description">
            {row?.title ?? "复核任务"} · SLA 截止 {fmtDateTime(row?.sla_due_at)}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <dl className="desc-grid mb-0">
            <dt>对象</dt>
            <dd className="mono min-w-0 break-all">{row?.target_id ?? "—"}</dd>
            <dt>类型</dt>
            <dd>
              <Pill tone={reviewKindInfo(row?.kind).tone}>{reviewKindInfo(row?.kind).label}</Pill>
            </dd>
            <dt>状态</dt>
            <dd>
              <Pill tone={reviewStatusInfo(row?.status).tone}>{reviewStatusInfo(row?.status).label}</Pill>
            </dd>
            {row?.decision?.action && (
              <>
                <dt>已登记</dt>
                <dd>
                  {row.decision.action === "approve" ? "通过" : row.decision.action === "reject" ? "驳回" : "改分"}
                  {row.decision.note ? ` · ${row.decision.note}` : ""}
                </dd>
              </>
            )}
          </dl>

          {!pending ? (
            <div className="rounded-lg border border-border bg-gray-25 px-3 py-2 text-[13px] text-muted-foreground">
              该复核任务已处理，无法再次提交结论。
            </div>
          ) : (
            <>
              <div className="space-y-1.5">
                <div className="label text-[13px]">结论</div>
                <div className="flex flex-wrap gap-4">
                  {[
                    { value: "approve", label: "通过" },
                    { value: "reject", label: "驳回" },
                    { value: "override", label: "改分并批准" },
                  ].map((opt) => (
                    <label key={opt.value} className="flex items-center gap-1.5 text-[13px]">
                      <input
                        type="radio"
                        name="review-action"
                        className="size-3.5"
                        checked={action === opt.value}
                        onChange={() => setAction(opt.value as ReviewDecision["action"])}
                      />
                      {opt.label}
                    </label>
                  ))}
                </div>
              </div>
              {action === "override" && (
                <div className="space-y-1.5">
                  <div className="label text-[13px]">改分明细</div>
                  <textarea
                    className="textarea h-20 w-full font-mono text-[12px]"
                    placeholder={"每行一条，如：TRU-04=0.86"}
                    value={overridesText}
                    onChange={(e) => setOverridesText(e.target.value)}
                  />
                  <div className="text-[11px] text-muted-foreground">指标编号=新分数；改分必须填写复核意见。</div>
                </div>
              )}
              <div className="space-y-1.5">
                <div className="label text-[13px]">复核意见</div>
                <textarea
                  className="textarea h-20 w-full text-[13px]"
                  placeholder="说明复核依据、抽检结果或改分理由"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              </div>
            </>
          )}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            关闭
          </button>
          {pending && (
            <button type="button" className="btn btn-primary" disabled={decide.isPending} onClick={submit}>
              {decide.isPending ? "提交中…" : "提交结论"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function Reviews() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [statusTab, setStatusTab] = useState("pending");
  const [kind, setKind] = useState("");
  const [decideId, setDecideId] = useState<string | null>(null);

  const query = useReviewTasks({ page, pageSize: PAGE_SIZE, status: statusTab, kind });
  const pendingCount = useReviewTasks({ page: 1, pageSize: 1, status: "pending" });
  const decidedCount = useReviewTasks({ page: 1, pageSize: 1, status: "decided" });
  const allCount = useReviewTasks({ page: 1, pageSize: 1 });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const counts: Record<string, number | undefined> = {
    pending: pendingCount.data?.total,
    decided: decidedCount.data?.total,
    "": allCount.data?.total,
  };

  const columns: DataColumn<ReviewTaskItem>[] = [
    {
      key: "kind",
      header: "类型",
      render: (row) => {
        const info = reviewKindInfo(row.kind);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "target",
      header: "对象",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[220px] max-w-[380px]">
          <div className="truncate font-medium">{row.title ?? "—"}</div>
          <div className="mono truncate text-gray-500">{row.target_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "sla",
      header: "SLA 剩余",
      render: (row) => {
        if (row.status !== "pending" && row.status !== "assigned") {
          return <span className="text-muted-foreground">—</span>;
        }
        const sla = slaRemaining(row.sla_due_at);
        return (
          <div>
            <Pill tone={sla.tone}>{sla.text}</Pill>
            <div className="mt-1 text-[11px] text-muted-foreground tabular-nums">截止 {fmtDateTime(row.sla_due_at)}</div>
          </div>
        );
      },
    },
    {
      key: "assignee",
      header: "指派",
      render: (row) => (
        <span className="text-[12px] text-muted-foreground">
          {row.assignee_id ? "指定复核人" : (row.assignee_role ?? "—")}
        </span>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = reviewStatusInfo(row.status);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "created",
      header: "创建时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.created_at),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => {
        const link = targetLink(row);
        return (
          <div className="flex items-center justify-end gap-0.5">
            {row.status === "pending" || row.status === "assigned" ? (
              <button type="button" className="btn btn-ghost btn-text" onClick={() => setDecideId(row.review_id)}>
                去复核
              </button>
            ) : (
              <button type="button" className="btn btn-ghost btn-text" onClick={() => setDecideId(row.review_id)}>
                查看
              </button>
            )}
            {link && (
              <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate(link)}>
                <ExternalLink className="size-3.5" />
                报告
              </button>
            )}
          </div>
        );
      },
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ClipboardCheck}
        title="复核工作台"
        subtitle="待办与争议 / 评价抽样、门控命中、低置信与发布审批的人工复核"
        actions={
          <button type="button" className="btn btn-outline btn-sm" onClick={() => void query.refetch()}>
            <RefreshCw />
            刷新
          </button>
        }
      />

      <div className="flex gap-4">
        {/* 左侧纵向菜单 */}
        <div className="flex w-[150px] shrink-0 flex-col gap-0.5">
          {STATUS_TABS.map((tab) => {
            const on = statusTab === tab.value;
            const count = counts[tab.value];
            return (
              <button
                key={tab.value}
                type="button"
                onClick={() => {
                  setStatusTab(tab.value);
                  setPage(1);
                }}
                className={`flex w-full items-center justify-between border-l-[3px] py-2 pr-3 pl-[13px] text-left text-[13px] ${
                  on
                    ? "border-main-600 bg-main-50 font-semibold text-main-600"
                    : "border-transparent text-muted-foreground hover:bg-gray-50 hover:text-foreground"
                }`}
              >
                {tab.label}
                <span
                  className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                    on ? "bg-main-100" : "bg-gray-100 text-gray-500"
                  }`}
                >
                  {count ?? "—"}
                </span>
              </button>
            );
          })}
          <div className="mt-4 rounded-lg border border-border bg-card p-3">
            <div className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold">
              <ShieldCheck className="size-3.5 text-main-600" />
              SLA 时限
            </div>
            <div className="space-y-1.5 text-[12px]">
              {[
                ["低置信", "8 小时"],
                ["门控命中", "48 小时"],
                ["评价抽样", "24 小时"],
                ["鉴定复核", "48 小时"],
                ["发布审批", "24 小时"],
                ["复算抽检", "72 小时"],
              ].map(([label, value]) => (
                <div key={label} className="flex items-center justify-between">
                  <span className="text-muted-foreground">{label}</span>
                  <span className="tabular-nums">{value}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* 右侧内容 */}
        <div className="min-w-0 flex-1">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
              <div className="text-[13px] font-semibold">复核队列</div>
              <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
              <span className="flex-1" />
              <span className="text-[12px] text-muted-foreground">类型</span>
              <Select
                ariaLabel="复核类型"
                value={kind}
                onChange={(v) => {
                  setKind(v);
                  setPage(1);
                }}
                options={KIND_OPTIONS}
                width="w-[130px]"
              />
            </div>

            <DataTable
              columns={columns}
              rows={rows}
              loading={query.isLoading}
              rowKey={(row) => row.review_id}
              empty={
                query.isError ? (
                  <EmptyState
                    icon={ClipboardCheck}
                    title="复核队列加载失败"
                    hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
                  />
                ) : (
                  <EmptyState icon={ClipboardCheck} title="暂无复核任务" hint="评价完成后命中复核规则的任务在此展示" />
                )
              }
              footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
            />
          </div>
        </div>
      </div>

      {decideId && <DecisionDialog reviewId={decideId} onClose={() => setDecideId(null)} />}
    </div>
  );
}

/** 复核详情页：展示任务元数据并提供结论入口（结论表单复用弹窗）。 */
export function ReviewDetail({ reviewId }: { reviewId?: string }) {
  const navigate = useNavigate();
  const params = useParams();
  const id = reviewId ?? params.id ?? "";
  const detail = useReviewTask(id || undefined);
  const row = detail.data;
  const [open, setOpen] = useState(false);
  const pending = row?.status === "pending" || row?.status === "assigned";

  return (
    <div className="p-5">
      <PageHeader
        icon={ClipboardCheck}
        title="复核详情"
        backTo="/reviews"
        backLabel="返回复核队列"
        subtitle={row?.review_id ?? id}
        extras={row ? <Pill tone={reviewStatusInfo(row.status).tone}>{reviewStatusInfo(row.status).label}</Pill> : null}
        actions={
          pending ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setOpen(true)}>
              去复核
            </button>
          ) : null
        }
      />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 text-[13px] font-semibold">任务信息</div>
          {detail.isLoading ? (
            <div className="text-[13px] text-muted-foreground">加载中…</div>
          ) : detail.isError ? (
            <EmptyState
              icon={ClipboardCheck}
              title="复核任务加载失败"
              hint={detail.error instanceof Error ? detail.error.message : "请稍后重试"}
            />
          ) : (
            <dl className="desc-grid">
              <dt>标题</dt>
              <dd className="min-w-0 break-words">{row?.title ?? "—"}</dd>
              <dt>类型</dt>
              <dd>
                <Pill tone={reviewKindInfo(row?.kind).tone}>{reviewKindInfo(row?.kind).label}</Pill>
              </dd>
              <dt>对象</dt>
              <dd className="mono min-w-0 break-all">{row?.target_id ?? "—"}</dd>
              <dt>评价任务</dt>
              <dd className="mono">{row?.task_id ?? "—"}</dd>
              <dt>指派角色</dt>
              <dd>{row?.assignee_role ?? "—"}</dd>
              <dt>SLA 截止</dt>
              <dd className="tabular-nums">{fmtDateTime(row?.sla_due_at)}</dd>
              <dt>创建时间</dt>
              <dd className="tabular-nums">{fmtDateTime(row?.created_at)}</dd>
              <dt>结论</dt>
              <dd>
                {row?.decision?.action
                  ? `${row.decision.action === "approve" ? "通过" : row.decision.action === "reject" ? "驳回" : "改分"}${row.decision.note ? ` · ${row.decision.note}` : ""}`
                  : "—"}
              </dd>
              <dt>复核时间</dt>
              <dd className="tabular-nums">{fmtDateTime(row?.decided_at)}</dd>
            </dl>
          )}
        </div>

        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 text-[13px] font-semibold">操作</div>
          <div className="flex flex-col gap-2">
            {row?.target_type === "eval_report" && row.target_id && (
              <button
                type="button"
                className="btn btn-outline btn-sm justify-start"
                onClick={() => void navigate(`/eval/reports/${encodeURIComponent(row.target_id as string)}`)}
              >
                <ExternalLink className="size-3.5" />
                查看评价报告
              </button>
            )}
            {row?.task_id && (
              <button
                type="button"
                className="btn btn-outline btn-sm justify-start"
                onClick={() => void navigate(`/eval/tasks/${row.task_id}`)}
              >
                <ExternalLink className="size-3.5" />
                查看评价任务
              </button>
            )}
            {pending && (
              <button type="button" className="btn btn-primary btn-sm justify-start" onClick={() => setOpen(true)}>
                提交复核结论
              </button>
            )}
          </div>
          <div className="mt-4 text-[11px] leading-5 text-muted-foreground">
            复核结论会写入审计；改分必须填写复核意见。发布前请确认门控与证据链状态。
          </div>
        </div>
      </div>

      {open && <DecisionDialog reviewId={id} onClose={() => setOpen(false)} />}
    </div>
  );
}
