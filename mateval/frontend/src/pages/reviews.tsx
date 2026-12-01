/**
 * 复核工作台（照原型 reviews.html）。
 *
 * 数据：GET /api/mateval/ops/review-tasks?status&kind&page&page_size
 * 结论：POST /api/mateval/ops/review-tasks/{id}/decision
 *       {action:"approve"|"reject"|"override", note, overrides}
 * 对象：target_type=eval_report 时跳报告详情；其余展示标识。
 */
import { ClipboardCheck, ExternalLink, RefreshCw, Search, ShieldCheck, UserCheck } from "lucide-react";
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
import { fmtConf, fmtDateTime, fmtPercent, fmtScore, gradeLabel, reviewKindInfo, reviewStatusInfo, slaRemaining, verdictInfo } from "@/lib/format";
import type { ReviewDecision, ReviewTaskItem } from "@/queries/ops";
import {
  useAssignReview,
  useBulkClaimReviews,
  useDecideReviewTask,
  useReviewContext,
  useReviewTask,
  useReviewTasks,
} from "@/queries/ops";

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
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [mine, setMine] = useState(false);
  const [overdue, setOverdue] = useState(false);
  const [decideId, setDecideId] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);

  const query = useReviewTasks({ page, pageSize: PAGE_SIZE, status: statusTab, kind, keyword, mine, overdue });
  const pendingCount = useReviewTasks({ page: 1, pageSize: 1, status: "pending" });
  const decidedCount = useReviewTasks({ page: 1, pageSize: 1, status: "decided" });
  const allCount = useReviewTasks({ page: 1, pageSize: 1 });
  const claim = useBulkClaimReviews();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const counts: Record<string, number | undefined> = {
    pending: pendingCount.data?.total,
    decided: decidedCount.data?.total,
    "": allCount.data?.total,
  };

  const claimable = rows.filter((row) => row.status === "pending" || row.status === "assigned");
  const allSelected = claimable.length > 0 && claimable.every((row) => selected.includes(row.review_id));

  const toggleAll = () => {
    setSelected(allSelected ? [] : claimable.map((row) => row.review_id));
  };

  const toggleOne = (reviewId: string) => {
    setSelected((prev) => (prev.includes(reviewId) ? prev.filter((id) => id !== reviewId) : [...prev, reviewId]));
  };

  const doClaim = () => {
    if (selected.length === 0) {
      toast.error("请先勾选待复核任务");
      return;
    }
    claim.mutate(selected, {
      onSuccess: (data) => {
        toast.success(`已认领 ${data?.claimed ?? selected.length} 条复核任务`);
        setSelected([]);
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "批量认领失败"),
    });
  };

  const columns: DataColumn<ReviewTaskItem>[] = [
    {
      key: "select",
      header: (
        <input
          type="checkbox"
          className="size-3.5"
          aria-label="全选待复核"
          checked={allSelected}
          onChange={toggleAll}
          disabled={claimable.length === 0}
        />
      ),
      className: "px-3 py-2 align-middle",
      render: (row) => {
        const claimableRow = row.status === "pending" || row.status === "assigned";
        return (
          <input
            type="checkbox"
            className="size-3.5"
            aria-label={`选择 ${row.title ?? row.review_id}`}
            checked={selected.includes(row.review_id)}
            onChange={() => toggleOne(row.review_id)}
            disabled={!claimableRow}
          />
        );
      },
    },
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
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void query.refetch()}>
              <RefreshCw />
              刷新
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={claim.isPending || selected.length === 0}
              onClick={doClaim}
            >
              <UserCheck />
              {claim.isPending ? "认领中…" : `批量认领${selected.length > 0 ? `（${selected.length}）` : ""}`}
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={ClipboardCheck} tone="warn" label="待复核" value={counts.pending ?? 0} />
        <StatCard icon={ShieldCheck} tone="ok" label="已复核" value={counts.decided ?? 0} />
        <StatCard icon={ClipboardCheck} tone="gray" label="全部任务" value={counts[""] ?? 0} />
      </StatRow>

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
              <input
                className="input h-8 w-[190px]"
                placeholder="标题 / 复核编号"
                value={keywordInput}
                onChange={(e) => setKeywordInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    setKeyword(keywordInput.trim());
                    setPage(1);
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => {
                  setKeyword(keywordInput.trim());
                  setPage(1);
                }}
              >
                <Search />
                查询
              </button>
              <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
                <input
                  type="checkbox"
                  className="checkbox size-3.5"
                  checked={mine}
                  onChange={(e) => {
                    setMine(e.target.checked);
                    setPage(1);
                  }}
                />
                只看我的
              </label>
              <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
                <input
                  type="checkbox"
                  className="checkbox size-3.5"
                  checked={overdue}
                  onChange={(e) => {
                    setOverdue(e.target.checked);
                    setPage(1);
                  }}
                />
                仅超时
              </label>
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

/** 复核详情页：评价对象摘要 + 待确认项 + 抽样明细 + 处理记录 + 裁决/转派。 */
export function ReviewDetail({ reviewId }: { reviewId?: string }) {
  const navigate = useNavigate();
  const params = useParams();
  const id = reviewId ?? params.id ?? "";
  const detail = useReviewTask(id || undefined);
  const context = useReviewContext(id || undefined);
  const assign = useAssignReview();
  const row = detail.data;
  const [open, setOpen] = useState(false);
  const [assigneeId, setAssigneeId] = useState("");
  const [assigneeRole, setAssigneeRole] = useState("");
  const pending = row?.status === "pending" || row?.status === "assigned";

  const summary = context.data?.summary;
  const pendingItems = context.data?.pending ?? [];
  const samples = context.data?.samples ?? [];
  const timeline = context.data?.timeline ?? [];

  const submitAssign = () => {
    if (!assigneeId.trim() && !assigneeRole.trim()) {
      toast.error("请填写指派人 ID 或指派角色");
      return;
    }
    assign.mutate(
      { reviewId: id, assigneeId: assigneeId.trim(), assigneeRole: assigneeRole.trim() },
      {
        onSuccess: () => toast.success("复核任务已转派"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "转派失败"),
      },
    );
  };

  const sampleColumns: DataColumn<{ indicator_id?: string; score?: number | null; verdict?: string | null; na_flag?: boolean; rule_hits?: string[]; computed_at?: string | null }>[] = [
    { key: "indicator", header: "指标", render: (r) => <span className="mono text-[12px]">{r.indicator_id ?? "—"}</span> },
    {
      key: "score",
      header: "得分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (r) => (r.na_flag ? <span className="text-muted-foreground">不可评</span> : fmtScore(r.score)),
    },
    {
      key: "verdict",
      header: "判定",
      render: (r) => {
        const info = verdictInfo(r.verdict);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "rules",
      header: "命中规则",
      className: "px-3 py-2 whitespace-normal",
      render: (r) => <span className="text-[12px]">{(r.rule_hits ?? []).join("、") || "—"}</span>,
    },
    { key: "at", header: "计算时间", className: "px-3 py-2 tabular-nums text-muted-foreground", render: (r) => fmtDateTime(r.computed_at) },
  ];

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
        <div className="flex min-w-0 flex-col gap-4">
          {/* 评价对象摘要 */}
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">评价对象</span>
              {summary?.limited && <Pill tone="warn">受限</Pill>}
              {summary?.evidence_complete === false && <Pill tone="err">证据链不完整</Pill>}
            </div>
            {context.isLoading ? (
              <div className="text-[13px] text-muted-foreground">加载中…</div>
            ) : context.isError ? (
              <EmptyState
                icon={ClipboardCheck}
                title="复核上下文加载失败"
                hint={context.error instanceof Error ? context.error.message : "请稍后重试"}
              />
            ) : (
              <>
                <div className="text-[15px] font-semibold">{summary?.dataset_title ?? "—"}</div>
                <div className="mono mt-0.5 text-[11.5px] text-gray-500">
                  {summary?.report_id ?? summary?.task_id ?? row?.target_id ?? "—"}
                </div>
                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <Metric label="等级" value={summary?.grade ? gradeLabel(summary.grade) : "—"} />
                  <Metric label="总分" value={fmtScore(summary?.total_score)} />
                  <Metric label="置信度" value={fmtConf(summary?.confidence)} />
                  <Metric label="权重覆盖率" value={fmtPercent(summary?.coverage)} />
                </div>
                <dl className="desc-grid mt-3 mb-0">
                  <dt>抽样 / 异常</dt>
                  <dd className="tabular-nums">
                    {summary?.sample_count ?? samples.length} 项 / {summary?.abnormal_count ?? pendingItems.length} 项
                  </dd>
                  <dt>门控命中</dt>
                  <dd>
                    {(summary?.gate_hits ?? []).length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {(summary?.gate_hits ?? []).map((g, i) => {
                          const code = typeof g === "string" ? g : (g.gate ?? g.code ?? `G${i + 1}`);
                          return (
                            <Pill key={`${code}-${i}`} tone="err">
                              {code}
                            </Pill>
                          );
                        })}
                      </div>
                    ) : (
                      <span className="text-muted-foreground">G1–G5 未命中</span>
                    )}
                  </dd>
                  <dt>报告状态</dt>
                  <dd>{summary?.status ?? "—"}</dd>
                  <dt>发布时间</dt>
                  <dd className="tabular-nums">{fmtDateTime(summary?.published_at)}</dd>
                </dl>
              </>
            )}
          </div>

          {/* 待确认项 */}
          <div className="rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
              <span className="text-[13px] font-semibold">待确认项</span>
              <span className="text-[12px] text-muted-foreground">{pendingItems.length} 项</span>
            </div>
            {pendingItems.length === 0 ? (
              <div className="px-4 py-4 text-[13px] text-muted-foreground">无低分、不可评或需人工确认的指标。</div>
            ) : (
              <ul className="divide-y divide-border">
                {pendingItems.map((item) => (
                  <li key={`${item.indicator_id}-${item.result_id ?? ""}`} className="flex items-start gap-3 px-4 py-2.5">
                    <span className="mono mt-0.5 text-[12px] text-main-700">{item.indicator_id}</span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-[13px] font-medium tabular-nums">
                          {item.na_flag ? "不可评" : fmtScore(item.score)}
                        </span>
                        <Pill tone={verdictInfo(item.verdict).tone}>{verdictInfo(item.verdict).label}</Pill>
                        {item.audit_required && <Pill tone="warn">需人工确认</Pill>}
                        {item.na_reason && <span className="text-[11px] text-muted-foreground">{item.na_reason}</span>}
                      </div>
                      {(item.rule_hits ?? []).length > 0 && (
                        <div className="mt-0.5 text-[11px] text-muted-foreground">命中 {(item.rule_hits ?? []).join("、")}</div>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* 抽样明细 */}
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
              <span className="text-[13px] font-semibold">抽样明细</span>
              <span className="text-[12px] text-muted-foreground">只读 · 全部 {samples.length} 项</span>
            </div>
            <DataTable
              columns={sampleColumns}
              rows={samples}
              rowKey={(r) => String(r.indicator_id)}
              empty={<EmptyState icon={ClipboardCheck} title="暂无指标结果" hint="评价任务完成后在此展示指标明细" />}
            />
          </div>

          {/* 处理记录 */}
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">处理记录</div>
            {timeline.length === 0 ? (
              <div className="text-[13px] text-muted-foreground">暂无处理记录。</div>
            ) : (
              <ul className="space-y-3">
                {timeline.map((item, i) => (
                  <li key={`${item.at ?? ""}-${i}`} className="relative ml-5 border-l border-border pl-4 last:border-transparent">
                    <span className="absolute top-1 -left-[5px] size-2.5 rounded-full bg-main-600 ring-4 ring-main-50" />
                    <div className="text-[13px]">
                      <span className="font-semibold">{item.event ?? "—"}</span>
                      <span className="ml-2 text-muted-foreground">{fmtDateTime(item.at)}</span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted-foreground">{item.actor ?? "—"}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div className="flex flex-col gap-4">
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
                <dt>指派给</dt>
                <dd className="mono break-all">{row?.assignee_id ?? "—"}</dd>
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
              {row?.target_type && row.target_id && (row.target_type === "eval_report" || row.target_type === "report") && (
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

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">转派</div>
            <div className="flex flex-col gap-2">
              <input
                className="input h-8"
                placeholder="指派人用户 ID（UUID）"
                value={assigneeId}
                onChange={(e) => setAssigneeId(e.target.value)}
              />
              <input
                className="input h-8"
                placeholder="或指派角色（如 reviewer）"
                value={assigneeRole}
                onChange={(e) => setAssigneeRole(e.target.value)}
              />
              <button type="button" className="btn btn-outline btn-sm" disabled={assign.isPending} onClick={submitAssign}>
                {assign.isPending ? "转派中…" : "确认转派"}
              </button>
            </div>
          </div>
        </div>
      </div>

      {open && <DecisionDialog reviewId={id} onClose={() => setOpen(false)} />}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-gray-25 px-3 py-2">
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-[15px] font-semibold tabular-nums">{value}</div>
    </div>
  );
}
