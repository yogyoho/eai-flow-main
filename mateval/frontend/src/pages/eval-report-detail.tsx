/**
 * 评价报告详情（照原型 eval-report-detail.html 区块标记）。
 *
 * 数据：GET /api/mateval/eval/reports/{id}（报告头+dim_scores+指标结果+解释与整改+版本链）。
 * 动作：发布（window.confirm 二次确认 → POST /publish）、
 * 发起复算（POST /recompute 体 {indicators:[],reason}）、
 * 申诉（POST /api/mateval/ops/disputes 体 {report_id,scope:"report",applicant_id,reason,requested_action}）。
 */
import {
  Award,
  Ban,
  Download,
  FileText,
  Gavel,
  Gauge,
  Layers,
  Link2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Target,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { useCrumb } from "@/components/shell/AppShell";
import { dataClassInfo, dimLabel, fmtConf, fmtDateTime, fmtPercent, fmtScore, gradeLabel, reportDisplayId, reportStatusInfo, triggerLabel, verdictInfo } from "@/lib/format";
import { API_BASE, apiDownload } from "@/lib/api";
import { usePermissions } from "@/lib/permissions";
import { useConfirmExplanation, useCreateDispute, useEvalReport, useExplainReport, usePublishReport, useRecomputeReport, useUpdateReportVerdicts } from "@/queries/eval";
import type { DimScore, EvalResult, ImprovementItem, ReportDetail, ReportExplanation, ReportVerdictsBody, VersionChainItem } from "@/queries/eval";

const TABS = [
  { key: "indicators", label: "指标明细" },
  { key: "basis", label: "判定依据" },
  { key: "remediation", label: "整改计划" },
  { key: "chain", label: "证据链" },
  { key: "explain", label: "解释与整改" },
  { key: "versions", label: "版本链" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

const DIM_ORDER = ["TRU", "REL", "AIU", "REP", "GEN"];

const VERDICT_OPTIONS = [
  { value: "", label: "未设置" },
  { value: "pass", label: "通过" },
  { value: "fail", label: "不通过" },
  { value: "na", label: "不适用" },
];

const SUFFICIENCY_OPTIONS = [
  { value: "", label: "未设置" },
  { value: "full", label: "充分" },
  { value: "partial", label: "部分" },
  { value: "lacking", label: "不足" },
  { value: "na", label: "不适用" },
];

const CONSISTENCY_OPTIONS = [
  { value: "", label: "未设置" },
  { value: "consistent", label: "一致" },
  { value: "partial", label: "部分一致" },
  { value: "inconsistent", label: "不一致" },
  { value: "na", label: "不适用" },
];

const P0_VERDICT_LABEL: Record<string, string> = {
  pass: "通过",
  fail: "不通过",
  na: "不适用",
  full: "充分",
  partial: "部分",
  lacking: "不足",
  consistent: "一致",
  inconsistent: "不一致",
};

function p0Verdict(value: string | null | undefined) {
  if (!value) return "—";
  const tone: "ok" | "warn" | "err" | "gray" =
    value === "pass" || value === "full" || value === "consistent"
      ? "ok"
      : value === "fail" || value === "inconsistent"
        ? "err"
        : value === "partial" || value === "lacking"
          ? "warn"
          : "gray";
  return <Pill tone={tone}>{P0_VERDICT_LABEL[value] ?? value}</Pill>;
}

/** 雷达图几何：中心 (160,140)，半径 100，五轴从正上方起。 */
function radarPoints(scores: Array<[string, number]>): string {
  const cx = 160;
  const cy = 140;
  const r = 100;
  return scores
    .map(([, v], i) => {
      const angle = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(1, scores.length);
      const ratio = Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0;
      const x = cx + Math.cos(angle) * r * ratio;
      const y = cy + Math.sin(angle) * r * ratio;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export function EvalReportDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { me, isAdmin, can } = usePermissions();
  const query = useEvalReport(id);
  useCrumb("报告详情");

  const publish = usePublishReport();
  const recompute = useRecomputeReport();
  const dispute = useCreateDispute();
  const confirmExplanation = useConfirmExplanation();
  const explain = useExplainReport();
  const updateVerdicts = useUpdateReportVerdicts();

  const [tab, setTab] = useState<TabKey>("indicators");
  const [recomputeOpen, setRecomputeOpen] = useState(false);
  const [recomputeReason, setRecomputeReason] = useState("");
  const [disputeOpen, setDisputeOpen] = useState(false);
  const [disputeReason, setDisputeReason] = useState("");
  const [verdictOpen, setVerdictOpen] = useState(false);
  const [verdictForm, setVerdictForm] = useState({
    file_integrity: "",
    integrity_verdict: "",
    authenticity_verdict: "",
    evidence_sufficiency: "",
    content_consistency: "",
    clause_refs: "",
  });

  const report = query.data?.report;
  const results = query.data?.results ?? [];
  const status = reportStatusInfo(report?.status);

  const dimScores = useMemo(() => {
    // 后端聚合产物为 {dim: {score, weight, coverage}} 字典；兼容历史数组形状
    const raw = report?.dim_scores;
    const list: DimScore[] = Array.isArray(raw)
      ? (raw as DimScore[])
      : Object.entries(raw ?? {}).map(([dim, v]) => {
          const rec = (v ?? {}) as { score?: number | null; weight?: number | null; coverage?: number | null };
          return {
            dim,
            score: rec.score ?? undefined,
            weight: rec.weight ?? undefined,
            coverage: rec.coverage ?? undefined,
          };
        });
    const pairs = DIM_ORDER.map((dim) => {
      const found = list.find((d) => (d.dim ?? "").toUpperCase() === dim);
      return [dim, found?.score ?? 0] as [string, number];
    });
    const coverage: Record<string, number> = {};
    for (const d of list) {
      if (d.dim && d.coverage !== undefined) coverage[d.dim.toUpperCase()] = d.coverage;
    }
    return { pairs, coverage };
  }, [report?.dim_scores]);

  if (query.isLoading) {
    return (
      <div className="p-5">
        <div className="rounded-lg border border-border bg-card px-4 py-12 text-center text-[13px] text-muted-foreground">
          加载中…
        </div>
      </div>
    );
  }
  if (query.isError || !report) {
    return (
      <div className="p-5">
        <EmptyState
          icon={FileText}
          title="报告加载失败"
          hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
        />
      </div>
    );
  }

  const publishable = can("mateval:publish") || isAdmin;
  const canReview = can("mateval:review") || isAdmin;
  const reportNo = report.report_no ?? report.report_id;
  const statusKey = (report.status ?? "").toLowerCase();
  const canPublish = statusKey === "publishable" && !report.limited;
  const canEditVerdicts = canReview && statusKey !== "published" && statusKey !== "superseded";

  const openVerdicts = () => {
    setVerdictForm({
      file_integrity: report.file_integrity ?? "",
      integrity_verdict: report.integrity_verdict ?? "",
      authenticity_verdict: report.authenticity_verdict ?? "",
      evidence_sufficiency: report.evidence_sufficiency ?? "",
      content_consistency: report.content_consistency ?? "",
      clause_refs: (report.clause_refs ?? []).join("、"),
    });
    setVerdictOpen(true);
  };

  const submitVerdicts = () => {
    const body: ReportVerdictsBody = {};
    if (verdictForm.file_integrity) body.file_integrity = verdictForm.file_integrity as "pass" | "fail" | "na";
    if (verdictForm.integrity_verdict) body.integrity_verdict = verdictForm.integrity_verdict as "pass" | "fail" | "na";
    if (verdictForm.authenticity_verdict)
      body.authenticity_verdict = verdictForm.authenticity_verdict as "pass" | "fail" | "na";
    if (verdictForm.evidence_sufficiency)
      body.evidence_sufficiency = verdictForm.evidence_sufficiency as "full" | "partial" | "lacking" | "na";
    if (verdictForm.content_consistency)
      body.content_consistency = verdictForm.content_consistency as "consistent" | "partial" | "inconsistent" | "na";
    const clauses = verdictForm.clause_refs
      .split(/[、,，\n]/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (clauses.length > 0) body.clause_refs = clauses;
    if (Object.keys(body).length === 0) {
      toast.error("至少填写一个判定字段");
      return;
    }
    updateVerdicts.mutate(
      { reportId: report.report_id, body },
      {
        onSuccess: () => {
          toast.success("双层判定已保存");
          setVerdictOpen(false);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "保存失败"),
      },
    );
  };

  const doPublish = () => {
    if (!window.confirm(`确认发布报告 ${reportDisplayId(reportNo, report.version)}？发布后将替代当前生效版本。`)) {
      return;
    }
    publish.mutate(report.report_id, {
      onSuccess: () => toast.success("报告已发布"),
      onError: (error) => toast.error(error instanceof Error ? error.message : "发布失败"),
    });
  };

  const doRecompute = () => {
    recompute.mutate(
      { reportId: report.report_id, indicators: [], reason: recomputeReason.trim() },
      {
        onSuccess: () => {
          toast.success("复算任务已创建");
          setRecomputeOpen(false);
          setRecomputeReason("");
          void navigate("/eval/tasks");
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "创建复算任务失败"),
      },
    );
  };

  const doDispute = () => {
    if (!disputeReason.trim()) {
      toast.error("请填写申诉理由");
      return;
    }
    dispute.mutate(
      {
        report_id: report.report_id,
        scope: "report",
        applicant_id: me.userId,
        reason: disputeReason.trim(),
        requested_action: "recompute",
      },
      {
        onSuccess: () => {
          toast.success("申诉已受理，进入仲裁流程");
          setDisputeOpen(false);
          setDisputeReason("");
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交申诉失败"),
      },
    );
  };

  return (
    <div className="p-5">
      {/* 详情页头 */}
      <PageHeader
        icon={FileText}
        backTo="/eval/reports"
        backLabel="返回报告列表"
        title="评价报告"
        extras={
          <>
            <Pill tone={status.tone}>{status.label}</Pill>
            <GradeBadge grade={report.limited ? "limited" : report.grade} />
            {report.key_downgrade && <Pill tone="warn">关键项缺失 · 等级上限 C</Pill>}
          </>
        }
        subtitle={
          <>
            {report.dataset_title ?? "—"} · {reportDisplayId(reportNo, report.version)} · 发布于 {fmtDateTime(report.published_at)} · 签署人{" "}
            {report.signed_by_name ?? "—"}
          </>
        }
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => void navigate(`/eval/reports/${encodeURIComponent(report.report_id)}/provenance`)}
            >
              <Sparkles />
              生成留痕
            </button>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => window.open(`${API_BASE}/eval/reports/${encodeURIComponent(report.report_id)}/print`, "_blank")}
            >
              <Download />
              导出 PDF
            </button>
            {canPublish && publishable && (
              <button type="button" className="btn btn-primary btn-sm" disabled={publish.isPending} onClick={doPublish}>
                <FileText />
                发布
              </button>
            )}
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() =>
                void apiDownload(
                  `${API_BASE}/eval/reports/${encodeURIComponent(report.report_id)}/file`,
                  `${report.report_id}.json`,
                )
                  .then(() => toast.success("证据包已开始下载"))
                  .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "下载失败"))
              }
            >
              <Link2 />
              证据包
            </button>
            {can("mateval:evaluate") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setRecomputeOpen(true)}>
                <RefreshCw />
                发起复算
              </button>
            )}
            {can("mateval:appeal") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setDisputeOpen(true)}>
                <Gavel />
                提出申诉
              </button>
            )}
            {canReview && report.explanation && !report.explanation_confirmed_by && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={confirmExplanation.isPending}
                onClick={() =>
                  confirmExplanation.mutate(report.report_id, {
                    onSuccess: () => toast.success("解释已确认"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "确认失败"),
                  })
                }
              >
                <Sparkles />
                确认解释
              </button>
            )}
          </>
        }
      />

      {/* 关键指标条 */}
      <StatRow>
        <StatCard icon={Target} tone="main" label="总分" value={fmtScore(report.total_score)} />
        <StatCard
          icon={Award}
          tone={report.limited ? "gray" : report.grade === "A" ? "ok" : report.grade === "B" ? "main" : report.grade === "C" ? "warn" : "err"}
          label="等级"
          value={report.limited ? "受限" : gradeLabel(report.grade)}
        />
        <StatCard icon={Gauge} tone="info" label="置信度" value={fmtConf(report.confidence)} />
        <StatCard
          icon={Layers}
          tone="main"
          label="权重覆盖率"
          value={
            report.coverage !== undefined || report.weight_coverage !== undefined
              ? fmtPercent(report.coverage ?? report.weight_coverage)
              : "—"
          }
        />
        <StatCard
          icon={FileText}
          tone={
            report.doc_score == null
              ? "gray"
              : report.doc_score >= (report.doc_threshold ?? 0.6)
                ? "ok"
                : "err"
          }
          label={`DOC 门槛（≥ ${fmtPercent(report.doc_threshold ?? 0.6)}）`}
          value={report.doc_score == null ? "不可判定" : fmtScore(report.doc_score)}
        />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0">
          {/* 维度得分：雷达 + 条形 */}
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <Layers className="size-4 text-main-600" />
              <span className="text-sm font-semibold">维度得分</span>
              <span className="flex-1" />
              <span className="text-[12px] text-muted-foreground">N/A 指标不计权，按维度重归一化</span>
            </div>
            <div className="flex flex-wrap items-center gap-6 p-4">
              <svg viewBox="0 0 320 270" className="h-[270px] w-[320px] shrink-0" role="img" aria-label="维度得分雷达图">
                {[1, 0.75, 0.5, 0.25].map((ratio) => (
                  <polygon key={ratio} className="mev-radar-grid" points={radarPoints(DIM_ORDER.map((dim) => [dim, ratio]))} />
                ))}
                {DIM_ORDER.map((dim, i) => {
                  const angle = -Math.PI / 2 + (i * 2 * Math.PI) / DIM_ORDER.length;
                  const x = 160 + Math.cos(angle) * 100;
                  const y = 140 + Math.sin(angle) * 100;
                  return <line key={dim} x1={160} y1={140} x2={x.toFixed(1)} y2={y.toFixed(1)} className="mev-radar-grid" />;
                })}
                <polygon className="mev-radar" points={radarPoints(dimScores.pairs)} />
                {dimScores.pairs.map(([dim, score], i) => {
                  const angle = -Math.PI / 2 + (i * 2 * Math.PI) / DIM_ORDER.length;
                  const x = 160 + Math.cos(angle) * 100 * Math.max(0, Math.min(1, score));
                  const y = 140 + Math.sin(angle) * 100 * Math.max(0, Math.min(1, score));
                  return <circle key={dim} className="mev-radar-dot" cx={x.toFixed(1)} cy={y.toFixed(1)} r={3.5} />;
                })}
                {DIM_ORDER.map((dim, i) => {
                  const angle = -Math.PI / 2 + (i * 2 * Math.PI) / DIM_ORDER.length;
                  const lx = 160 + Math.cos(angle) * 122;
                  const ly = 140 + Math.sin(angle) * 122 + 4;
                  return (
                    <text
                      key={dim}
                      x={lx.toFixed(1)}
                      y={ly.toFixed(1)}
                      textAnchor={Math.abs(Math.cos(angle)) < 0.3 ? "middle" : Math.cos(angle) > 0 ? "start" : "end"}
                      className="mev-radar-label"
                    >
                      {dim}
                    </text>
                  );
                })}
              </svg>
              <div className="min-w-[320px] flex-1 space-y-3.5">
                {dimScores.pairs.map(([dim, score]) => {
                  const coverage = dimScores.coverage[dim];
                  return (
                    <div key={dim} className="grid grid-cols-[112px_1fr_44px_64px] items-center gap-3 text-[13px]">
                      <span className="truncate">{dimLabel(dim)}</span>
                      <div className="h-2 overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full rounded-full bg-main-500"
                          style={{ width: `${Math.round(Math.max(0, Math.min(1, score)) * 100)}%` }}
                        />
                      </div>
                      <span className="text-right font-medium tabular-nums">{score > 0 ? score.toFixed(2) : "—"}</span>
                      <span
                        className={`text-right text-[11px] ${coverage !== undefined && coverage < 1 ? "text-warn-700" : "text-muted-foreground"}`}
                      >
                        {coverage !== undefined ? `覆盖 ${Math.round(coverage * 100)}%` : ""}
                      </span>
                    </div>
                  );
                })}
                <div className="border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
                  总分 = 各维度分按维度权重重归一化；置信度 = 权重覆盖率 × 证据链完整度。
                </div>
              </div>
            </div>
          </div>

          {/* 明细页签 */}
          <div className="mt-4 overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center border-b border-border px-3">
              {TABS.map((item) => {
                const on = tab === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setTab(item.key)}
                    className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                      on
                        ? "border-main-600 font-semibold text-main-600"
                        : "border-transparent text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {item.label}
                    {item.key === "indicators" && results.length > 0 && (
                      <span
                        className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                          on ? "bg-main-50 text-main-600" : "bg-gray-100 text-gray-500"
                        }`}
                      >
                        {results.length}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {tab === "indicators" && <ResultsPanel results={results} />}
            {tab === "basis" && <BasisPanel report={report} />}
            {tab === "remediation" && <RemediationPanel report={report} results={results} />}
            {tab === "chain" && <ChainPanel results={results} />}
            {tab === "explain" && (
              <div className="space-y-4 p-4">
                <div className="flex flex-wrap items-center gap-2 text-[13px]">
                  <Sparkles className="size-4 text-main-600" />
                  <span className="font-semibold">解释与整改建议</span>
                  <Pill tone="info">由模型生成，仅作解释，不改变分数</Pill>
                  <span className="flex-1" />
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    disabled={explain.isPending}
                    onClick={() => explain.mutate({ reportId: report.report_id, withCitations: false })}
                  >
                    {explain.isPending ? "生成中…" : "刷新解释"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={explain.isPending}
                    onClick={() => explain.mutate({ reportId: report.report_id, withCitations: true })}
                  >
                    附来源引用刷新
                  </button>
                  {report.explanation_confirmed_by && (
                    <span className="text-[11px] text-muted-foreground">
                      已由 {report.explanation_confirmed_by.slice(0, 8)}… 确认
                    </span>
                  )}
                </div>
                {report.explanation ? (
                  <ExplanationBody explanation={report.explanation} />
                ) : (
                  <div className="text-[13px] text-muted-foreground">暂无解释文本。</div>
                )}
                {(report.improvement_plan ?? []).length > 0 && (
                  <div className="divide-y divide-border rounded-lg border border-border">
                    {(report.improvement_plan ?? []).map((item, index) => (
                      <div key={index} className="flex items-start gap-3 px-3 py-2.5">
                        {item.dim && (
                          <Pill tone="warn" className="mt-0.5">
                            {item.dim}
                          </Pill>
                        )}
                        <div className="min-w-0 flex-1 text-[13px]">
                          <div className="font-medium">{item.title ?? item.description ?? "—"}</div>
                          <div className="text-[11px] text-muted-foreground">
                            {[item.owner ? `责任方：${item.owner}` : "", item.deadline ? `期限 ${fmtDateTime(item.deadline)}` : ""]
                              .filter(Boolean)
                              .join(" · ")}
                          </div>
                        </div>
                        {item.gain && <span className="shrink-0 text-[12px] tabular-nums text-success-700">{item.gain}</span>}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
            {tab === "versions" && <VersionChain chain={report.version_chain ?? []} current={report.version} />}
          </div>
        </div>

        {/* 右侧栏 */}
        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <ShieldCheck className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">双层判定</span>
              {canEditVerdicts && (
                <button type="button" className="btn btn-ghost btn-text ml-auto" onClick={openVerdicts}>
                  维护判定
                </button>
              )}
            </div>
            {![
              report.file_integrity,
              report.integrity_verdict,
              report.authenticity_verdict,
              report.evidence_sufficiency,
              report.content_consistency,
            ].some(Boolean) ? (
              <div className="text-[12px] leading-relaxed text-muted-foreground">
                该报告未登记 P0 双层判定（历史报告或尚未复核）；不改变原评分与等级。
              </div>
            ) : (
              <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
                <dt>文件完整性</dt>
                <dd>{p0Verdict(report.file_integrity)}</dd>
                <dt>完整性判定</dt>
                <dd>{p0Verdict(report.integrity_verdict)}</dd>
                <dt>真实性判定</dt>
                <dd>{p0Verdict(report.authenticity_verdict)}</dd>
                <dt>证据充分性</dt>
                <dd>{p0Verdict(report.evidence_sufficiency)}</dd>
                <dt>内容一致性</dt>
                <dd>{p0Verdict(report.content_consistency)}</dd>
                <dt>条款引用</dt>
                <dd className="min-w-0 break-all">
                  {(report.clause_refs ?? []).length > 0 ? (report.clause_refs ?? []).join("、") : "—"}
                </dd>
                <dt>特征贡献</dt>
                <dd className="mono min-w-0 break-all text-[11px]">
                  {report.feature_contribution ? JSON.stringify(report.feature_contribution) : "—"}
                </dd>
              </dl>
            )}
            {report.integrity_verdict && report.integrity_verdict !== "pass" && (
              <div className="mt-2 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                完整性未通过时真实性强制为 na；报告发布前会再次校验该硬约束。
              </div>
            )}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <Ban className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">门控判定</span>
            </div>
            {(report.gate_hits ?? []).length === 0 ? (
              <div className="text-[13px] text-muted-foreground">G1–G5 未命中</div>
            ) : (
              <ul className="space-y-1.5">
                {(report.gate_hits ?? []).map((hit, index) => (
                  <li key={index} className="flex items-center gap-2 text-[13px]">
                    <Pill tone="err">{hit.gate ?? "G?"}</Pill>
                    <span className="min-w-0 flex-1 truncate">{hit.name ?? "门控命中"}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {report.sampling_plan_id && (
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <Layers className="size-4 text-main-600" />
                <span className="text-[13px] font-semibold">抽样覆盖</span>
              </div>
              <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
                <dt>抽样方案</dt>
                <dd className="mono break-all">
                  {report.sampling_plan_id}@{report.sampling_plan_version ?? "—"}
                </dd>
                <dt>样本量</dt>
                <dd>{report.sample_size ?? "—"}</dd>
                <dt>覆盖层</dt>
                <dd className="min-w-0 break-all">
                  {(report.sampling_coverage?.strata_summary ?? []).length === 0
                    ? "—"
                    : (report.sampling_coverage?.strata_summary ?? [])
                        .map((row) => `${row.key ?? "—"} ${row.selected ?? 0}/${row.population ?? 0}`)
                        .join("；")}
                </dd>
                <dt>关键项核查</dt>
                <dd className="min-w-0 break-all">
                  {(report.sampling_coverage?.key_item_results ?? []).length === 0
                    ? "—"
                    : (report.sampling_coverage?.key_item_results ?? [])
                        .map(
                          (row) =>
                            `${row.item ?? row.field ?? "关键项"} ${row.passed ?? 0}/${row.checked ?? 0}${
                              row.passed_rate == null ? "" : `（${fmtPercent(row.passed_rate)}）`
                            }`,
                        )
                        .join("；")}
                </dd>
              </dl>
            </div>
          )}

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">锁定信息</div>
            <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
              <dt>数据集</dt>
              <dd>{report.dataset_title ?? "—"}</dd>
              <dt>标识</dt>
              <dd className="mono break-all">{report.dataset_id ?? "—"}</dd>
              <dt>节点</dt>
              <dd>{report.node_name ?? "—"}</dd>
              <dt>数据分级</dt>
              <dd>{dataClassInfo(report.data_class).label}</dd>
              <dt>数据指纹</dt>
              <dd className="mono break-all">{report.dataset_fingerprint ?? "—"}</dd>
              <dt>字典版本</dt>
              <dd>{report.dict_ver ?? "—"}</dd>
              <dt>权重配置</dt>
              <dd className="mono break-all">
                {report.weight_profile_id
                  ? `${report.weight_profile_id}@${report.weight_profile_version ?? "—"}`
                  : "—"}
              </dd>
              <dt>触发方式</dt>
              <dd>{triggerLabel(report.trigger_type)}</dd>
              <dt>评价任务</dt>
              <dd>
                {report.task_id ? (
                  <button
                    type="button"
                    className="text-left text-main-600 hover:underline"
                    onClick={() => void navigate(`/eval/tasks/${report.task_id}`)}
                  >
                    {report.task_id}
                  </button>
                ) : (
                  "—"
                )}
              </dd>
            </dl>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">说明</div>
            <div className="text-[11px] leading-relaxed text-muted-foreground">
              已发布的报告只能被新版本替代，不能直接作废；任一历史版本都可按其锁定的字典、权重与算子版本复算。
            </div>
          </div>
        </aside>
      </div>

      {/* 弹窗：发起复算 */}
      {recomputeOpen && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setRecomputeOpen(false)} />
          <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-recompute-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-recompute-title">
                发起复算
              </div>
              <div className="dialog-description">
                沿用本报告锁定的字典、权重配置与算子版本；新报告发布后替代当前版本。
              </div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <div className="space-y-1.5">
                <div className="label text-[13px]">复算范围</div>
                <div className="flex flex-col gap-2 text-[13px]">
                  <label className="flex items-center gap-2">
                    <input type="radio" name="recompute-scope" className="checkbox accent-main-600" defaultChecked />
                    全量复算（用于审计抽检）
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="radio" name="recompute-scope" className="checkbox accent-main-600" />
                    定向复算（仅重算受影响指标，其余结果携带自本次任务）
                  </label>
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="label text-[13px]">原因</div>
                <textarea
                  className="input h-20 w-full resize-none py-1.5"
                  placeholder="如：参考值库更新后重新比对"
                  value={recomputeReason}
                  onChange={(e) => setRecomputeReason(e.target.value)}
                />
              </div>
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setRecomputeOpen(false)}>
                取消
              </button>
              <button type="button" className="btn btn-primary" disabled={recompute.isPending} onClick={doRecompute}>
                {recompute.isPending ? "创建中…" : "创建复算任务"}
              </button>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon-sm absolute top-2 right-2"
              onClick={() => setRecomputeOpen(false)}
              aria-label="关闭"
            >
              <X />
            </button>
          </div>
        </div>
      )}

      {/* 弹窗：提出申诉 */}
      {disputeOpen && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setDisputeOpen(false)} />
          <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-appeal-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-appeal-title">
                提出申诉
              </div>
              <div className="dialog-description">
                受理后数据集进入仲裁锁定，报告暂停发布与复算；处理时限 120 小时。
              </div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <div className="space-y-1.5">
                <div className="label text-[13px]">申诉对象</div>
                <div className="text-[13px]">本报告整体（scope: report）</div>
              </div>
              <div className="space-y-1.5">
                <div className="label text-[13px]">请求动作</div>
                <div className="text-[13px]">重新计算（requested_action: recompute）</div>
              </div>
              <div className="space-y-1.5">
                <div className="label text-[13px]">理由</div>
                <textarea
                  className="input h-24 w-full resize-none py-1.5"
                  placeholder="说明原始数据、试验条件或参考值适用性问题"
                  value={disputeReason}
                  onChange={(e) => setDisputeReason(e.target.value)}
                />
              </div>
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setDisputeOpen(false)}>
                取消
              </button>
              <button type="button" className="btn btn-primary" disabled={dispute.isPending} onClick={doDispute}>
                {dispute.isPending ? "提交中…" : "提交申诉"}
              </button>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon-sm absolute top-2 right-2"
              onClick={() => setDisputeOpen(false)}
              aria-label="关闭"
            >
              <X />
            </button>
          </div>
        </div>
      )}

      {/* 弹窗：维护双层判定（PATCH P0） */}
      {verdictOpen && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setVerdictOpen(false)} />
          <div className="dialog-content sm:max-w-xl" role="dialog" aria-modal="true" aria-labelledby="dlg-verdicts-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-verdicts-title">
                维护双层判定
              </div>
              <div className="dialog-description">
                完整性判定不为 pass 时，真实性强制为 na；已发布报告不可修改，纠错走新版本。
              </div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <div className="label mb-1 text-[12px]">文件完整性</div>
                  <Select
                    ariaLabel="文件完整性"
                    value={verdictForm.file_integrity}
                    onChange={(value) => setVerdictForm((prev) => ({ ...prev, file_integrity: value }))}
                    options={VERDICT_OPTIONS}
                    width="w-full"
                  />
                </div>
                <div>
                  <div className="label mb-1 text-[12px]">完整性判定</div>
                  <Select
                    ariaLabel="完整性判定"
                    value={verdictForm.integrity_verdict}
                    onChange={(value) => setVerdictForm((prev) => ({ ...prev, integrity_verdict: value }))}
                    options={VERDICT_OPTIONS}
                    width="w-full"
                  />
                </div>
                <div>
                  <div className="label mb-1 text-[12px]">真实性判定</div>
                  <Select
                    ariaLabel="真实性判定"
                    value={verdictForm.authenticity_verdict}
                    onChange={(value) => setVerdictForm((prev) => ({ ...prev, authenticity_verdict: value }))}
                    options={VERDICT_OPTIONS}
                    width="w-full"
                  />
                </div>
                <div>
                  <div className="label mb-1 text-[12px]">证据充分性</div>
                  <Select
                    ariaLabel="证据充分性"
                    value={verdictForm.evidence_sufficiency}
                    onChange={(value) => setVerdictForm((prev) => ({ ...prev, evidence_sufficiency: value }))}
                    options={SUFFICIENCY_OPTIONS}
                    width="w-full"
                  />
                </div>
                <div className="sm:col-span-2">
                  <div className="label mb-1 text-[12px]">内容一致性</div>
                  <Select
                    ariaLabel="内容一致性"
                    value={verdictForm.content_consistency}
                    onChange={(value) => setVerdictForm((prev) => ({ ...prev, content_consistency: value }))}
                    options={CONSISTENCY_OPTIONS}
                    width="w-full"
                  />
                </div>
                <div className="sm:col-span-2">
                  <div className="label mb-1 text-[12px]">条款引用（顿号/逗号/换行分隔）</div>
                  <input
                    className="input w-full"
                    placeholder="GB-T 2039-2012、HB 5150-1996"
                    value={verdictForm.clause_refs}
                    onChange={(event) => setVerdictForm((prev) => ({ ...prev, clause_refs: event.target.value }))}
                  />
                </div>
              </div>
              {verdictForm.integrity_verdict && verdictForm.integrity_verdict !== "pass" && (
                <div className="mt-3 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                  当前完整性判定不为 pass；保存时真实性会被强制为 na，显式选择其他值将被服务端拒绝。
                </div>
              )}
              <div className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                条款是否存在已核实记录、异常清单一致性属于第 2 批能力；P0 先保存字段与硬约束，不伪造校验结果。
              </div>
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setVerdictOpen(false)}>
                取消
              </button>
              <button type="button" className="btn btn-primary" disabled={updateVerdicts.isPending} onClick={submitVerdicts}>
                {updateVerdicts.isPending ? "保存中…" : "保存判定"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ── 指标明细 ────────────────────────────────────────────────────────────────

function ExplanationBody({ explanation }: { explanation: string | ReportExplanation }) {
  if (typeof explanation === "string") {
    return <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-gray-800">{explanation}</div>;
  }
  const summary = explanation.summary ?? "";
  const attribution = explanation.attribution ?? [];
  const suggestions = explanation.suggestions ?? [];
  return (
    <div className="space-y-3 text-[13px] leading-relaxed">
      {summary && <div className="whitespace-pre-wrap text-gray-800">{summary}</div>}
      {attribution.length > 0 && (
        <div>
          <div className="mb-1 font-semibold text-gray-700">扣分归因</div>
          <ul className="ml-4 list-disc space-y-0.5 text-gray-700">
            {attribution.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {suggestions.length > 0 && (
        <div>
          <div className="mb-1 font-semibold text-gray-700">整改建议</div>
          <ul className="ml-4 list-decimal space-y-0.5 text-gray-700">
            {suggestions.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {explanation.source && (
        <div className="text-[12px] text-muted-foreground">解释来源：{explanation.source}（仅作解释，不改变分数）</div>
      )}
      {(explanation.citations_status || (explanation.citations ?? []).length > 0) && (
        <div className="rounded-lg border border-border">
          <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-[12px] font-semibold">
            来源引用
            <Pill tone={explanation.citations_status === "ok" ? "ok" : "gray"}>
              {explanation.citations_status === "ok"
                ? "RAGFlow 已检索"
                : explanation.citations_status === "unavailable"
                  ? "检索不可用"
                  : "未配置"}
            </Pill>
          </div>
          {(explanation.citations ?? []).length === 0 ? (
            <div className="px-3 py-2 text-[12px] text-muted-foreground">无来源引用；解释正文照常生成。</div>
          ) : (
            <ol className="divide-y divide-border">
              {(explanation.citations ?? []).map((citation, index) => (
                <li key={index} className="px-3 py-2 text-[12px]">
                  <div className="font-medium">
                    {citation.doc || "—"}
                    {citation.page != null ? ` · 第 ${citation.page} 页` : ""}
                  </div>
                  <div className="text-muted-foreground">{citation.snippet || "—"}</div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}

function ResultsPanel({ results }: { results: EvalResult[] }) {
  const columns: DataColumn<EvalResult>[] = [
    { key: "dim", header: "维度", render: (row) => <Pill tone="gray">{row.dim ?? "—"}</Pill> },
    {
      key: "indicator",
      header: "指标",
      render: (row) => (
        <div className="font-medium">
          {row.indicator_id}
          {row.indicator_version && (
            <span className="ml-1.5 text-[11px] font-normal text-muted-foreground">@{row.indicator_version}</span>
          )}
        </div>
      ),
    },
    {
      key: "score",
      header: "得分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) =>
        row.na_flag || row.score === null || row.score === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          fmtScore(row.score)
        ),
    },
    {
      key: "verdict",
      header: "判定",
      render: (row) => {
        const info = verdictInfo(row.verdict);
        return <Pill tone={info.tone}>{row.na_flag ? "不可评" : info.label}</Pill>;
      },
    },
    {
      key: "rules",
      header: "命中规则",
      render: (row) =>
        row.rule_hits && row.rule_hits.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {row.rule_hits.map((rule) => (
              <Pill key={rule} tone="warn">
                {rule}
              </Pill>
            ))}
          </div>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "chain",
      header: "证据链",
      render: (row) =>
        row.chain_complete === undefined ? (
          "—"
        ) : row.chain_complete ? (
          <Pill tone="ok">完整</Pill>
        ) : (
          <Pill tone="err">缺失</Pill>
        ),
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={results}
      rowKey={(row, i) => `${row.indicator_id}-${i}`}
      empty={<EmptyState icon={Target} title="暂无指标结果" hint="报告生成后在此展示指标明细" />}
    />
  );
}

function BasisPanel({ report }: { report: ReportDetail["report"] }) {
  const clauses = report.clause_refs ?? [];
  const contributions = Object.entries(report.feature_contribution ?? {});
  const hasP0 = [
    report.file_integrity,
    report.integrity_verdict,
    report.authenticity_verdict,
    report.evidence_sufficiency,
    report.content_consistency,
  ].some(Boolean);
  return (
    <div className="space-y-4 p-4">
      <div className="rounded-lg border border-border bg-gray-25 px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
        判定依据只读：指标分数、P0 双层判定、条款引用与特征贡献都可回溯；条款台账/异常清单属第 2 批能力，未接入时不伪造校验结果。
      </div>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {[
          { label: "文件完整性", value: report.file_integrity },
          { label: "完整性判定", value: report.integrity_verdict },
          { label: "真实性判定", value: report.authenticity_verdict },
          { label: "证据充分性", value: report.evidence_sufficiency },
          { label: "内容一致性", value: report.content_consistency },
        ].map((item) => (
          <div key={item.label} className="flex items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 text-[12px]">
            <span className="text-muted-foreground">{item.label}</span>
            {p0Verdict(item.value)}
          </div>
        ))}
      </div>
      {!hasP0 && (
        <div className="rounded-lg border border-border px-3 py-2 text-[12px] text-muted-foreground">
          该报告尚未登记 P0 双层判定；历史报告保持 NULL，不影响原评分与等级。
        </div>
      )}
      <div>
        <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold">
          <FileText className="size-4 text-main-600" />
          条款引用
          <Pill tone="gray">{clauses.length} 项</Pill>
        </div>
        {clauses.length === 0 ? (
          <div className="rounded-lg border border-border px-3 py-2 text-[12px] text-muted-foreground">
            未登记条款引用；条款台账 P-19 接入前不回填。
          </div>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {clauses.map((clause) => (
              <span key={clause} className="badge badge-outline mono text-[11px]">
                {clause}
              </span>
            ))}
          </div>
        )}
      </div>
      <div>
        <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold">
          <Gauge className="size-4 text-main-600" />
          特征贡献
          <Pill tone="gray">{contributions.length} 项</Pill>
        </div>
        {contributions.length === 0 ? (
          <div className="rounded-lg border border-border px-3 py-2 text-[12px] text-muted-foreground">
            未登记特征贡献；模型解释只在 P-28 报告留痕中展示，不改变指标分。
          </div>
        ) : (
          <div className="space-y-2">
            {contributions.map(([key, value]) => (
              <div key={key} className="grid grid-cols-[120px_1fr_64px] items-center gap-2 text-[12px]">
                <span className="mono truncate">{key}</span>
                <div className="h-2 overflow-hidden rounded-full bg-muted">
                  <div className="h-full rounded-full bg-main-500" style={{ width: `${Math.min(100, Math.abs(Number(value) || 0) * 100)}%` }} />
                </div>
                <span className="text-right tabular-nums">{Number(value).toFixed(3)}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function RemediationPanel({ report, results }: { report: ReportDetail["report"]; results: EvalResult[] }) {
  const plan: ImprovementItem[] = report.improvement_plan ?? [];
  const naResults = results.filter((row) => row.na_flag);
  return (
    <div className="space-y-4 p-4">
      <div>
        <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold">
          <Target className="size-4 text-main-600" />
          整改计划
          <Pill tone={plan.length > 0 ? "warn" : "gray"}>{plan.length} 项</Pill>
        </div>
        {plan.length === 0 ? (
          <div className="rounded-lg border border-border px-3 py-2 text-[12px] text-muted-foreground">
            本报告没有整改项；如存在低置信或证据不足，发布前仍会走人工复核。
          </div>
        ) : (
          <div className="space-y-2">
            {plan.map((item, index) => (
              <div key={`${item.title ?? "plan"}-${index}`} className="rounded-lg border border-border px-3 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Pill tone="warn">P{index + 1}</Pill>
                  {item.dim && <Pill tone="gray">{item.dim}</Pill>}
                  <span className="text-[12.5px] font-medium">{item.title ?? "整改项"}</span>
                  {item.owner && <span className="ml-auto text-[11px] text-muted-foreground">责任：{item.owner}</span>}
                </div>
                <div className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{item.description ?? "—"}</div>
                <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-muted-foreground">
                  {item.deadline && <span>期限 {item.deadline}</span>}
                  {item.gain && <span>预计增益 {item.gain}</span>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      <div>
        <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold">
          <Layers className="size-4 text-main-600" />
          N/A 替代说明
          <Pill tone={naResults.length > 0 ? "warn" : "ok"}>{naResults.length} 项</Pill>
        </div>
        {naResults.length === 0 ? (
          <div className="rounded-lg border border-border px-3 py-2 text-[12px] text-muted-foreground">
            本报告没有不可评指标。
          </div>
        ) : (
          <ul className="space-y-1.5">
            {naResults.map((row, index) => (
              <li key={`${row.indicator_id}-na-${index}`} className="rounded-lg border border-border px-3 py-2 text-[12px]">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="mono font-medium">{row.indicator_id}</span>
                  <Pill tone="warn">不可评</Pill>
                  {row.dim && <Pill tone="gray">{row.dim}</Pill>}
                </div>
                <div className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                  {row.na_reason ?? "未提供不可评原因；不得按 0 分计入加权。"}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function ChainPanel({ results }: { results: EvalResult[] }) {
  const columns: DataColumn<EvalResult>[] = [
    {
      key: "indicator",
      header: "指标",
      render: (row) => <span className="font-medium">{row.indicator_id}</span>,
    },
    {
      key: "operator",
      header: "算子@版本",
      render: (row) =>
        row.operator_id ? (
          <span className="mono text-[12px]">
            {row.operator_id}
            {row.operator_version ? `@${row.operator_version}` : ""}
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "input",
      header: "输入指纹",
      render: (row) =>
        row.input_fingerprint ? (
          <span className="mono break-all text-[11px]">{shortHash(row.input_fingerprint)}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "evidence",
      header: "证据对象",
      render: (row) =>
        row.evidence_uri ? (
          <span className="mono break-all text-[11px]" title={row.evidence_uri}>
            {row.evidence_uri}
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "chain",
      header: "证据链",
      render: (row) =>
        row.chain_complete === undefined ? (
          "—"
        ) : row.chain_complete ? (
          <Pill tone="ok">完整</Pill>
        ) : (
          <Pill tone="err">缺失</Pill>
        ),
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={results}
      rowKey={(row, i) => `${row.indicator_id}-chain-${i}`}
      empty={
        <EmptyState
          icon={Link2}
          title="暂无证据链"
          hint="指标结果生成后，每条指标可回溯为：指标 → 算子 → 输入指纹 → 证据对象"
        />
      }
    />
  );
}

/** 指纹压缩：sha256:abcd…wxyz（保留前后各 8 位）。 */
function shortHash(value: string): string {
  const idx = value.indexOf(":");
  const prefix = idx >= 0 ? value.slice(0, idx + 1) : "";
  const hex = idx >= 0 ? value.slice(idx + 1) : value;
  if (hex.length <= 20) return value;
  return `${prefix}${hex.slice(0, 8)}…${hex.slice(-8)}`;
}

// ── 版本链 ──────────────────────────────────────────────────────────────────

function VersionChain({ chain, current }: { chain: VersionChainItem[]; current?: string }) {
  if (chain.length === 0) {
    return (
      <div className="p-4">
        <EmptyState icon={Layers} title="暂无版本链" hint="报告发布新版本后在此展示替代关系" />
      </div>
    );
  }
  return (
    <div className="p-4">
      <ol className="relative ml-3 border-l border-border">
        {chain.map((item, index) => {
          const status = reportStatusInfo(item.status);
          const first = index === 0 || item.current || item.version === current;
          return (
            <li key={index} className={`relative ml-5${index === chain.length - 1 ? "" : " pb-5"}`}>
              <span
                className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                  first ? "bg-main-600 ring-4 ring-main-50" : "bg-gray-300"
                }`}
              />
              <div className="text-[13px]">
                <span className="font-semibold">{item.version ?? "—"}</span>
                <GradeBadge grade={item.grade} className="ml-2" />
                <Pill tone={status.tone} className="ml-1">
                  {status.label}
                </Pill>
                <span className="ml-2 text-muted-foreground">
                  {fmtDateTime(item.published_at ?? item.created_at)}
                  {item.trigger_type ? ` · ${item.trigger_type}` : ""} · 总分 {fmtScore(item.total_score)}
                </span>
              </div>
              {item.note && <div className="mt-0.5 text-[11px] text-muted-foreground">{item.note}</div>}
            </li>
          );
        })}
      </ol>
      <div className="mt-3 text-[11px] text-muted-foreground">
        已发布的报告只能被新版本替代；任一历史版本都可按其锁定的字典、权重与算子版本复算。
      </div>
    </div>
  );
}
