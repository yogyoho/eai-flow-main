/**
 * AI 生成鉴定（照原型 gen-assays.html / gen-assay-detail.html）。
 *
 * GET  /api/mateval/gen/assays?dataset_id&status&modality&verdict&review_status&keyword&page&page_size
 * GET  /api/mateval/gen/assays/summary
 * GET  /api/mateval/gen/assays/{id}/samples   复核集样本（分页）
 * GET  /api/mateval/gen/assays/{id}/analysis  混淆矩阵与基准集指标
 * POST /api/mateval/gen/assays                发起鉴定
 * POST /api/mateval/gen/assays/{id}/review    人工复核结论
 * GET  /api/mateval/gen/detectors             检测器与可用状态
 */
import { Bot, Download, FlaskConical, PlayCircle, RefreshCw, Search } from "lucide-react";
import { useState } from "react";
import type { ChangeEvent } from "react";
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
import { fmtConf, fmtDateTime, fmtNum, fmtPercent, genReviewInfo, genVerdictInfo } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useSnapshots } from "@/queries/data";
import { useSplits } from "@/queries/aiops";
import { useDatasets } from "@/queries/datasets";
import {
  useCreateGenAssay,
  useGenAssay,
  useGenAssayAnalysis,
  useGenAssaySamples,
  useGenAssays,
  useGenAssaySummary,
  useReviewGenAssay,
} from "@/queries/modules";
import type { GenAssayAnalysis, GenAssayItem, GenAssaySampleItem } from "@/queries/modules";

const PAGE_SIZE = 15;
const SAMPLE_PAGE_SIZE = 10;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "succeeded", label: "已完成" },
  { value: "failed", label: "失败" },
  { value: "running", label: "进行中" },
];

const REVIEW_OPTIONS = [
  { value: "", label: "全部复核" },
  { value: "pending", label: "待复核" },
  { value: "done", label: "已完成" },
  { value: "conflict", label: "冲突待裁定" },
  { value: "not_required", label: "无需复核" },
];

const VERDICT_OPTIONS = [
  { value: "", label: "全部结论" },
  { value: "no_sign", label: "无合成迹象" },
  { value: "suspected", label: "疑似合成" },
  { value: "likely", label: "较可能合成" },
  { value: "generated", label: "判定合成" },
  { value: "conflict", label: "结论冲突" },
  { value: "uncertain", label: "不确定" },
];

const MODALITY_OPTIONS = [
  { value: "", label: "全部模态" },
  { value: "numeric", label: "数值" },
  { value: "text", label: "文本" },
  { value: "image", label: "图像" },
  { value: "mixed", label: "混合" },
];

const MODALITY_LABELS: Record<string, string> = {
  text: "文本",
  image: "图像",
  numeric: "数值",
  mixed: "混合",
};

/** 硬门控编号与名称（G2 阈值 1%，一期仅元数据级核验）。 */
const GATES: Array<{ code: string; label: string }> = [
  { code: "G1", label: "凭证伪造" },
  { code: "G2", label: "标识篡改" },
  { code: "G3", label: "数据造假" },
  { code: "G4", label: "成规模泄漏/污染" },
  { code: "G5", label: "权属违规" },
];

function modalityText(modalities?: string[]): string {
  if (!modalities || modalities.length === 0) return "—";
  return modalities.map((m) => MODALITY_LABELS[m] ?? m).join(" / ");
}

function fmtDurationMs(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms} 毫秒`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)} 秒`;
  return `${Math.floor(seconds / 60)} 分 ${Math.round(seconds % 60)} 秒`;
}

export function GenAssays() {
  const { can } = usePermissions();
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [statusInput, setStatusInput] = useState("");
  const [modalityInput, setModalityInput] = useState("");
  const [verdictInput, setVerdictInput] = useState("");
  const [reviewInput, setReviewInput] = useState("");
  const [keywordInput, setKeywordInput] = useState("");
  const [applied, setApplied] = useState<{
    status: string;
    modality: string;
    verdict: string;
    review: string;
    keyword: string;
  }>({ status: "", modality: "", verdict: "", review: "", keyword: "" });
  const [createOpen, setCreateOpen] = useState(false);

  const query = useGenAssays({
    page,
    pageSize: PAGE_SIZE,
    status: applied.status || undefined,
    modality: applied.modality || undefined,
    verdict: applied.verdict || undefined,
    reviewStatus: applied.review || undefined,
    keyword: applied.keyword || undefined,
  });
  const summary = useGenAssaySummary();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const apply = () => {
    setPage(1);
    setApplied({
      status: statusInput,
      modality: modalityInput,
      verdict: verdictInput,
      review: reviewInput,
      keyword: keywordInput.trim(),
    });
  };

  const columns: DataColumn<GenAssayItem>[] = [
    {
      key: "assay",
      header: "鉴定编号",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.assay_id}</div>
          <div className="text-[11px] text-gray-500">{row.dataset_title ?? row.dataset_id ?? "—"}</div>
        </div>
      ),
    },
    { key: "modalities", header: "模态", render: (row) => <Pill tone="gray">{modalityText(row.modalities)}</Pill> },
    {
      key: "sample",
      header: "样本量",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtNum(row.sample_size),
    },
    {
      key: "fusion",
      header: "融合分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (row.fusion_score === null || row.fusion_score === undefined ? "—" : fmtConf(row.fusion_score)),
    },
    {
      key: "ratio",
      header: "合成占比",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (row.synthetic_ratio == null ? "—" : fmtPercent(row.synthetic_ratio)),
    },
    {
      key: "verdict",
      header: "结论",
      render: (row) => {
        const info = genVerdictInfo(row.verdict);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "review",
      header: "复核",
      render: (row) => {
        const info = genReviewInfo(row.review_status);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "created",
      header: "鉴定时间",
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
          <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate(`/gen/assays/${row.assay_id}`)}>
            详情
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={FlaskConical}
        title="AI 生成鉴定"
        subtitle="可信度评价 / 数值、文本与图像的合成痕迹探针鉴定与人工复核"
        actions={
          can("mateval:assay") ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
              <PlayCircle />
              发起鉴定
            </button>
          ) : undefined
        }
      />

      <StatRow>
        <StatCard icon={FlaskConical} tone="gray" label="全部鉴定" value={fmtNum(summary.data?.all)} />
        <StatCard icon={FlaskConical} tone="warn" label="待复核" value={fmtNum(summary.data?.pending_review)} />
        <StatCard icon={FlaskConical} tone="err" label="冲突待裁定" value={fmtNum(summary.data?.conflict)} />
        <StatCard icon={FlaskConical} tone="ok" label="已完成" value={fmtNum(summary.data?.done)} />
      </StatRow>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[220px]"
            placeholder="数据集标识 / 名称"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply();
            }}
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="鉴定状态" value={statusInput} onChange={setStatusInput} options={STATUS_OPTIONS} width="w-[110px]" />
          <span className="text-[13px] text-muted-foreground">模态：</span>
          <Select ariaLabel="鉴定模态" value={modalityInput} onChange={setModalityInput} options={MODALITY_OPTIONS} width="w-[110px]" />
          <span className="text-[13px] text-muted-foreground">结论：</span>
          <Select ariaLabel="鉴定结论" value={verdictInput} onChange={setVerdictInput} options={VERDICT_OPTIONS} width="w-[130px]" />
          <span className="text-[13px] text-muted-foreground">复核：</span>
          <Select ariaLabel="复核状态" value={reviewInput} onChange={setReviewInput} options={REVIEW_OPTIONS} width="w-[130px]" />
          <button type="button" className="btn btn-primary h-8" onClick={apply}>
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setKeywordInput("");
              setStatusInput("");
              setModalityInput("");
              setVerdictInput("");
              setReviewInput("");
              setPage(1);
              setApplied({ status: "", modality: "", verdict: "", review: "", keyword: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          数值探针为纯统计（读复现回传偏差），文本与图像探针读取最近数据快照；全部不可评时不落结论。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">鉴定记录</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.assay_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={FlaskConical}
                title="鉴定记录加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={FlaskConical} title="暂无鉴定记录" hint="评价任务命中生成风险或手动发起鉴定后在此展示" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {createOpen && <CreateAssayDialog onClose={() => setCreateOpen(false)} />}
    </div>
  );
}

const CREATE_MODALITIES: Array<{ value: "numeric" | "text" | "image" | "mixed"; label: string }> = [
  { value: "numeric", label: "数值" },
  { value: "text", label: "文本" },
  { value: "image", label: "图像" },
  { value: "mixed", label: "混合" },
];

/** 发起鉴定：按数据集抽样，检测器配置缺省取 mat.detector.general。 */
function CreateAssayDialog({ onClose }: { onClose: () => void }) {
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const splits = useSplits({ corpusId: "corpus-sem-2026Q4", page: 1, pageSize: 100 });
  const create = useCreateGenAssay();
  const [datasetId, setDatasetId] = useState("");
  const [splitId, setSplitId] = useState("");
  const [modalities, setModalities] = useState<Array<"numeric" | "text" | "image" | "mixed">>(["numeric"]);
  const [sampleSize, setSampleSize] = useState("60");
  const [sampling, setSampling] = useState<"stratified" | "random" | "full">("stratified");
  const [profileId, setProfileId] = useState("");

  const toggleModality = (value: "numeric" | "text" | "image" | "mixed") =>
    setModalities((prev) => (prev.includes(value) ? prev.filter((m) => m !== value) : [...prev, value]));

  const submit = () => {
    if (!datasetId) return toast.error("请选择数据集");
    if (modalities.length === 0) return toast.error("至少选择一个模态");
    const size = Number(sampleSize);
    if (!Number.isFinite(size) || size <= 0) return toast.error("抽样量需为正整数");
    create.mutate(
      {
        dataset_id: datasetId,
        modalities,
        sample_size: Math.round(size),
        sampling,
        detector_profile_id: profileId.trim() || null,
        split_id: splitId || null,
      },
      {
        onSuccess: (data) => {
          if (data?.status === "failed") {
            toast.error("鉴定未能执行：无可用检测器产出，请先补齐复现偏差或 LLM 直连");
          } else {
            toast.success("鉴定已完成");
          }
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "发起鉴定失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-xl" role="dialog" aria-modal="true" aria-labelledby="dlg-assay-create">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-assay-create">
            发起 AI 生成鉴定
          </div>
          <div className="dialog-description">
            按数据集指纹抽样；数值探针读取复现回传偏差，文本探针依赖 LLM 直连。全部检测器不可评时不落结论。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="label text-[13px]">数据集</div>
            <Select
              ariaLabel="选择数据集"
              value={datasetId}
              onChange={setDatasetId}
              options={[
                { value: "", label: "选择数据集" },
                ...(datasets.data?.items ?? []).map((item) => ({
                  value: item.dataset_id,
                  label: `${item.title ?? item.dataset_id}（${item.dataset_id}）`,
                })),
              ]}
              width="w-full"
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">检测模态</div>
            <div className="flex flex-wrap gap-2">
              {CREATE_MODALITIES.map((item) => {
                const on = modalities.includes(item.value);
                return (
                  <button
                    key={item.value}
                    type="button"
                    onClick={() => toggleModality(item.value)}
                    className={`btn btn-sm ${on ? "btn-primary" : "btn-outline"}`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">抽样量</div>
              <input
                className="input tabular-nums"
                inputMode="numeric"
                value={sampleSize}
                onChange={(e) => setSampleSize(e.target.value)}
              />
              <div className="text-[11px] text-muted-foreground">有效样本不足 30 不给出合成占比。</div>
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">抽样方式</div>
              <Select
                ariaLabel="抽样方式"
                value={sampling}
                onChange={(value) => setSampling(value as "stratified" | "random" | "full")}
                options={[
                  { value: "stratified", label: "分层随机" },
                  { value: "random", label: "简单随机" },
                  { value: "full", label: "全量" },
                ]}
                width="w-full"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">检测器配置（可选）</div>
            <input
              className="input mono"
              placeholder="mat.detector.general（缺省按已发布版本）"
              value={profileId}
              onChange={(e) => setProfileId(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">已冻结划分（推荐）</div>
            <Select
              ariaLabel="已冻结划分"
              value={splitId}
              onChange={setSplitId}
              options={[
                { value: "", label: "不绑定划分（历史兼容）" },
                ...((splits.data?.items ?? [])
                  .filter((item) => item.status === "frozen")
                  .map((item) => ({ value: item.split_id, label: `${item.split_id} · v${item.version}` }))),
              ]}
              width="w-full"
            />
            <div className="text-[11px] text-muted-foreground">绑定后服务端校验划分已冻结且无跨集违规；未冻结/有违规会被拒绝。</div>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            {create.isPending ? "鉴定中…" : "开始鉴定"}
          </button>
        </div>
      </div>
    </div>
  );
}

type AssayTab = "markers" | "scores" | "samples" | "errors";

/** 鉴定详情：标识核验 / 检测器得分 / 复核集样本 / 误判率。 */
export function GenAssayDetail() {
  const params = useParams();
  const navigate = useNavigate();
  const { can } = usePermissions();
  const id = params.id ?? "";
  const detail = useGenAssay(id || undefined);
  const analysis = useGenAssayAnalysis(id || undefined);
  const review = useReviewGenAssay();
  const [tab, setTab] = useState<AssayTab>("markers");
  const [samplePage, setSamplePage] = useState(1);
  const [reviewOpen, setReviewOpen] = useState(false);
  const samples = useGenAssaySamples(id || undefined, { page: samplePage, pageSize: SAMPLE_PAGE_SIZE });
  const snapshots = useSnapshots({ datasetId: detail.data?.dataset_id, pageSize: 5 });
  const row = detail.data;
  const detectors = Object.entries(row?.detector_scores?.detectors ?? {});
  const labelCheck = (row?.label_check ?? {}) as {
    explicit?: { present?: boolean; fields?: string[] };
    implicit?: { present?: boolean; fields?: string[] };
    compliance?: string;
    note?: string;
    checked_at?: string;
  };
  const confusion = analysis.data?.confusion;
  const rates = analysis.data?.rates;

  const submitReview = (body: {
    decision: "approve" | "reject" | "confirm_conflict";
    note?: string;
    human_verdict?: string;
  }) => {
    review.mutate(
      { assayId: id, body },
      {
        onSuccess: () => {
          toast.success("鉴定复核结论已提交");
          setReviewOpen(false);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
      },
    );
  };

  const sampleColumns: DataColumn<GenAssaySampleItem>[] = [
    {
      key: "key",
      header: "样本",
      render: (s) => <span className="mono text-[11px]">{s.record_fingerprint ?? s.sample_key ?? s.sample_id}</span>,
    },
    {
      key: "modality",
      header: "模态",
      render: (s) => <Pill tone="gray">{MODALITY_LABELS[s.modality ?? ""] ?? s.modality ?? "—"}</Pill>,
    },
    {
      key: "score",
      header: "融合分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (s) => (s.scores?.score == null ? "—" : fmtConf(s.scores.score)),
    },
    {
      key: "machine",
      header: "机器结论",
      render: (s) => {
        const info = genVerdictInfo(s.machine_verdict);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "human",
      header: "人工结论",
      render: (s) =>
        s.human_verdict ? (
          <Pill tone={genVerdictInfo(s.human_verdict).tone}>{genVerdictInfo(s.human_verdict).label}</Pill>
        ) : (
          <span className="text-muted-foreground">待标注</span>
        ),
    },
    {
      key: "consistent",
      header: "是否一致",
      render: (s) => {
        if (!s.human_verdict) return <span className="text-muted-foreground">—</span>;
        const machineSyn = ["likely", "generated", "conflict"].includes(s.machine_verdict ?? "");
        const humanSyn = ["likely", "generated"].includes(s.human_verdict ?? "");
        const same = machineSyn === humanSyn;
        return <Pill tone={same ? "ok" : "warn"}>{same ? "一致" : "不一致"}</Pill>;
      },
    },
  ];

  const sampleTotal = samples.data?.total ?? 0;

  return (
    <div className="p-5">
      <PageHeader
        icon={FlaskConical}
        title="AI 生成鉴定"
        backTo="/gen/assays"
        backLabel="返回鉴定列表"
        subtitle={
          row
            ? `${row.dataset_title ?? row.dataset_id ?? ""} · ${row.assay_id} · 检测完成于 ${fmtDateTime(row.finished_at)}`
            : id
        }
        extras={
          row ? (
            <>
              <Pill tone={genVerdictInfo(row.verdict).tone}>{genVerdictInfo(row.verdict).label}</Pill>
              <Pill tone={genReviewInfo(row.review_status).tone}>{genReviewInfo(row.review_status).label}</Pill>
            </>
          ) : null
        }
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() =>
                toast.info("鉴定书导出按报告口径交付：请在报告详情打印/下载，鉴定证据包见 evidence 字段")
              }
            >
              <Download />
              导出鉴定书
            </button>
            {can("mateval:assay") && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => void navigate(`/datasets/${encodeURIComponent(row?.dataset_id ?? "")}`)}
              >
                <RefreshCw />
                重新鉴定
              </button>
            )}
            {can("mateval:review") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setReviewOpen(true)}>
                <Bot />
                提交复核结论
              </button>
            )}
          </>
        }
      />

      <StatRow>
        <StatCard
          icon={FlaskConical}
          tone={genVerdictInfo(row?.verdict).tone === "ok" ? "ok" : "warn"}
          label="结论 · 阈值 0.50"
          value={genVerdictInfo(row?.verdict).label}
        />
        <StatCard icon={FlaskConical} tone="main" label={`融合分 · ${detectors.length} 个检测器`} value={fmtConf(row?.fusion_score)} />
        <StatCard
          icon={FlaskConical}
          tone="gray"
          label="合成占比"
          value={row?.synthetic_ratio == null ? "—" : fmtPercent(row.synthetic_ratio)}
        />
        <StatCard icon={FlaskConical} tone="info" label="样本量" value={fmtNum(row?.sample_size)} />
        <StatCard
          icon={FlaskConical}
          tone={row?.review_status === "pending" ? "warn" : "ok"}
          label="复核"
          value={genReviewInfo(row?.review_status).label}
        />
      </StatRow>

      {detail.isLoading ? (
        <div className="rounded-lg border border-border bg-card p-6 text-[13px] text-muted-foreground">加载中…</div>
      ) : detail.isError ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={FlaskConical}
            title="鉴定加载失败"
            hint={detail.error instanceof Error ? detail.error.message : "请稍后重试"}
          />
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-w-0">
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center border-b border-border px-3">
                {(
                  [
                    { key: "markers", label: "标识核验", count: 3 },
                    { key: "scores", label: "检测器得分", count: detectors.length },
                    { key: "samples", label: "复核集样本", count: sampleTotal },
                    { key: "errors", label: "误判率", count: undefined },
                  ] as Array<{ key: AssayTab; label: string; count?: number }>
                ).map((item) => {
                  const on = tab === item.key;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => setTab(item.key)}
                      className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                        on ? "border-main-600 font-semibold text-main-600" : "border-transparent text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {item.label}
                      {item.count !== undefined && (
                        <span
                          className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                            on ? "bg-main-50 text-main-600" : "bg-gray-100 text-gray-500"
                          }`}
                        >
                          {fmtNum(item.count)}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              {tab === "markers" && (
                <div>
                  <div className="grid gap-3 p-4 md:grid-cols-3">
                    <div className="rounded-lg border border-border bg-gray-25 p-3">
                      <div className="flex items-center gap-2">
                        <span className="text-[13px] font-semibold">显式标识</span>
                        <Pill tone={labelCheck.explicit?.present ? "ok" : "err"} className="ml-auto">
                          {labelCheck.explicit?.present ? "存在" : "缺失"}
                        </Pill>
                      </div>
                      <div className="mt-2 text-[12px] leading-relaxed">
                        {labelCheck.explicit?.present
                          ? `已登记字段：${(labelCheck.explicit.fields ?? []).join("、") || "—"}`
                          : "未登记模板/映射等生成声明字段"}
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-gray-25 p-3">
                      <div className="flex items-center gap-2">
                        <span className="text-[13px] font-semibold">隐式标识</span>
                        <Pill tone={labelCheck.implicit?.present ? "ok" : "warn"} className="ml-auto">
                          {labelCheck.implicit?.present ? "存在" : "缺失"}
                        </Pill>
                      </div>
                      <div className="mt-2 text-[12px] leading-relaxed">
                        {labelCheck.implicit?.present
                          ? `来源字段：${(labelCheck.implicit.fields ?? []).join("、") || "—"}`
                          : "未登记来源系统/外部引用"}
                      </div>
                    </div>
                    <div className="rounded-lg border border-border bg-gray-25 p-3">
                      <div className="flex items-center gap-2">
                        <span className="text-[13px] font-semibold">合规性</span>
                        <Pill
                          tone={
                            labelCheck.compliance === "labeled" ? "ok" : labelCheck.compliance === "partial" ? "warn" : "err"
                          }
                          className="ml-auto"
                        >
                          {labelCheck.compliance === "labeled"
                            ? "合规"
                            : labelCheck.compliance === "partial"
                              ? "部分合规"
                              : "不合规"}
                        </Pill>
                      </div>
                      <div className="mt-2 text-[12px] leading-relaxed">
                        按 GB 45438-2025 显式与隐式标识要求判定；合成占比低于 1% 的披露线无需补充标识。
                      </div>
                    </div>
                  </div>
                  <div className="border-t border-border px-4 py-3 text-[11px] leading-relaxed text-muted-foreground">
                    {labelCheck.note ?? "显式标识核对生成声明字段，隐式标识核对来源系统与外部引用。"}
                    {labelCheck.checked_at ? ` · 核验于 ${fmtDateTime(labelCheck.checked_at)}` : ""}
                  </div>
                  {(row?.gate_hits ?? []).length > 0 && (
                    <div className="border-t border-error-200 bg-error-50 px-4 py-3 text-[12px] text-error-800">
                      命中门控：{(row?.gate_hits ?? []).join("、")}，评价受限并等待节点申诉。
                    </div>
                  )}
                </div>
              )}

              {tab === "scores" && (
                <div>
                  {detectors.length === 0 ? (
                    <div className="px-4 py-6 text-center text-[13px] text-muted-foreground">无检测器输出</div>
                  ) : (
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border bg-gray-25">
                          <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">检测器</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">类别</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">平均分</th>
                          <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">阈值</th>
                          <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">是否命中</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detectors.map(([key, value]) => {
                          const score = value.score ?? 0;
                          return (
                            <tr key={key} className="border-b border-border last:border-0">
                              <td className="mono px-3 py-2 text-[12px]">{key}</td>
                              <td className="px-3 py-2">{value.category ?? "—"}</td>
                              <td className="px-3 py-2">
                                <div className="flex items-center gap-2">
                                  <div className="h-2 w-[110px] overflow-hidden rounded-full bg-muted">
                                    <div className="h-full rounded-full bg-main-500" style={{ width: `${Math.min(100, score * 100)}%` }} />
                                  </div>
                                  <span className="w-10 text-right tabular-nums">{fmtConf(value.score)}</span>
                                </div>
                              </td>
                              <td className="px-3 py-2 text-right tabular-nums">0.50</td>
                              <td className="px-3 py-2">
                                <Pill tone={score >= 0.5 ? "err" : "gray"}>{score >= 0.5 ? "命中" : "未命中"}</Pill>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                  {(row?.detector_scores?.degraded ?? []).length > 0 && (
                    <div className="border-t border-border bg-warn-50 px-4 py-3">
                      <div className="mb-1 text-[12px] font-semibold text-warn-700">不可评检测器（如实披露，不补分数）</div>
                      <ul className="space-y-1 text-[11.5px] text-warn-700">
                        {(row?.detector_scores?.degraded ?? []).map((item, index) => (
                          <li key={`${item.detector_id ?? "det"}-${index}`}>
                            <span className="mono">{item.detector_id ?? "—"}</span>：{item.reason ?? "输入不足"}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <div className="border-t border-border px-4 py-3 text-[11px] leading-relaxed text-muted-foreground">
                    平均分为该检测器在抽样上的合成概率；命中按“平均分 ≥ 阈值 0.50”判定。融合分按各模态样本占比加权，
                    复核前的机器结论只作参考。
                  </div>
                </div>
              )}

              {tab === "samples" && (
                <div>
                  {samples.isLoading ? (
                    <div className="px-4 py-6 text-center text-[13px] text-muted-foreground">复核集加载中…</div>
                  ) : (
                    <DataTable
                      columns={sampleColumns}
                      rows={samples.data?.items ?? []}
                      rowKey={(s) => String(s.sample_id)}
                      empty={<EmptyState icon={FlaskConical} title="暂无复核集样本" hint="上传对应模态数据快照后，逐记录样本面在此展示" />}
                      footer={
                        <TablePagination page={samplePage} pageSize={SAMPLE_PAGE_SIZE} total={sampleTotal} onPageChange={setSamplePage} />
                      }
                    />
                  )}
                  <div className="border-t border-border px-4 py-3 text-[11px] leading-relaxed text-muted-foreground">
                    复核集由人工双人标注，用于计算误判率与漏判率；一期样本粒度为检测器级。
                  </div>
                </div>
              )}

              {tab === "errors" && (
                <div className="grid gap-4 p-4 lg:grid-cols-2">
                  <div className="min-w-0">
                    <div className="mb-2 text-[13px] font-semibold">
                      混淆矩阵（复核集 {fmtNum(analysis.data?.labeled_count ?? 0)} 条）
                    </div>
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border bg-gray-25">
                          <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground" />
                          <th className="px-3 py-2 text-xs font-medium text-muted-foreground">人工：合成</th>
                          <th className="px-3 py-2 text-xs font-medium text-muted-foreground">人工：非合成</th>
                          <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">合计</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr className="border-b border-border">
                          <td className="px-3 py-2 font-medium whitespace-nowrap">机器：合成</td>
                          <td className="px-3 py-2"><Pill tone="ok">TP {confusion?.tp ?? 0}</Pill></td>
                          <td className="px-3 py-2"><Pill tone="warn">FP {confusion?.fp ?? 0}</Pill></td>
                          <td className="px-3 py-2 text-right tabular-nums">{(confusion?.tp ?? 0) + (confusion?.fp ?? 0)}</td>
                        </tr>
                        <tr className="border-b border-border">
                          <td className="px-3 py-2 font-medium whitespace-nowrap">机器：非合成</td>
                          <td className="px-3 py-2"><Pill tone="err">FN {confusion?.fn ?? 0}</Pill></td>
                          <td className="px-3 py-2"><Pill tone="ok">TN {confusion?.tn ?? 0}</Pill></td>
                          <td className="px-3 py-2 text-right tabular-nums">{(confusion?.fn ?? 0) + (confusion?.tn ?? 0)}</td>
                        </tr>
                        <tr>
                          <td className="px-3 py-2 font-medium whitespace-nowrap">合计</td>
                          <td className="px-3 py-2 text-right tabular-nums">{(confusion?.tp ?? 0) + (confusion?.fn ?? 0)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{(confusion?.fp ?? 0) + (confusion?.tn ?? 0)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">{fmtNum(confusion?.total ?? 0)}</td>
                        </tr>
                      </tbody>
                    </table>
                    <div className="mt-3 grid grid-cols-2 gap-3">
                      <RateCard label="误判率（FP / 人工非合成）" value={rates?.false_positive_rate} />
                      <RateCard label="漏判率（FN / 人工合成）" value={rates?.false_negative_rate} />
                      <RateCard label="精确率（TP / 机器合成）" value={rates?.precision} />
                      <RateCard label="召回率（TP / 人工合成）" value={rates?.recall} />
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="mb-2 text-[13px] font-semibold">按检测器配置与模态公开说明</div>
                    {(analysis.data?.metrics ?? []).length === 0 ? (
                      <div className="rounded-lg border border-border bg-gray-25 p-3 text-[12px] text-muted-foreground">
                        该检测器配置尚未在基准集公开误判率与漏判率。
                      </div>
                    ) : (
                      <table className="w-full text-[13px]">
                        <thead>
                          <tr className="border-b border-border bg-gray-25">
                            <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">配置</th>
                            <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">模态</th>
                            <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">基准样本</th>
                            <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">误判率</th>
                            <th className="px-3 py-2 text-right text-xs font-medium text-muted-foreground">漏判率</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(analysis.data?.metrics ?? []).map((m) => (
                            <tr key={`${m.profile_id}-${m.profile_version}-${m.modality}`} className="border-b border-border last:border-0">
                              <td className="mono px-3 py-2 text-[11px]">
                                {m.profile_id}@{m.profile_version}
                              </td>
                              <td className="px-3 py-2">{MODALITY_LABELS[m.modality ?? ""] ?? m.modality ?? "—"}</td>
                              <td className="px-3 py-2 text-right tabular-nums">{fmtNum(m.review_set_size)}</td>
                              <td className="px-3 py-2 text-right tabular-nums">{fmtPercent(m.false_positive_rate)}</td>
                              <td className="px-3 py-2 text-right tabular-nums">{fmtPercent(m.false_negative_rate)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                    <div className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
                      复核集人工确认合成样本较少时漏判率波动大，判定以基准集公开指标为准；检测器版本升级后需重新公开指标。
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>

          <aside className="space-y-4">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">配置</div>
              <dl className="desc-grid">
                <dt>检测器配置</dt>
                <dd className="mono break-all">
                  {row?.detector_profile_id ?? "—"}@{row?.detector_profile_version ?? "—"}
                </dd>
                <dt>抽样方式</dt>
                <dd>{row?.sampling === "full" ? "全量" : row?.sampling === "random" ? "简单随机" : "分层随机"}</dd>
                <dt>随机种子</dt>
                <dd className="mono">{row?.random_seed ?? "—"}</dd>
                <dt>数据指纹</dt>
                <dd className="mono break-all">{row?.dataset_fingerprint ?? "—"}</dd>
                <dt>检测完成</dt>
                <dd className="tabular-nums">
                  {fmtDateTime(row?.finished_at)} · 耗时 {fmtDurationMs(row?.duration_ms)}
                </dd>
                <dt>复核完成</dt>
                <dd className="tabular-nums">{fmtDateTime(row?.reviewed_at)}</dd>
                <dt>置信度</dt>
                <dd className="tabular-nums">{fmtConf(row?.confidence)}</dd>
              </dl>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-2 flex items-center gap-2">
                <span className="text-[13px] font-semibold">标识建议</span>
                <Pill tone="info" className="ml-auto">
                  由规则生成
                </Pill>
              </div>
              <div className="text-[13px] leading-relaxed">
                {labelCheck.compliance === "labeled"
                  ? "数据集已登记生成声明字段，维持现有显式标识即可。"
                  : labelCheck.compliance === "partial"
                    ? "仅登记了来源信息，建议补充模板/映射等显式标识字段。"
                    : "未登记任何生成声明，建议在数据集元数据中补充 AIGC 辅助生成说明。"}
              </div>
              <div className="mt-2 flex items-center gap-2">
                <Pill tone={labelCheck.compliance === "labeled" ? "ok" : "warn"}>
                  {labelCheck.compliance === "labeled" ? "已合规" : "待节点采纳"}
                </Pill>
                <span className="text-[11px] text-muted-foreground">不改变检测分数</span>
              </div>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">门控</div>
              <div className="space-y-2 text-[13px]">
                {GATES.map((gate) => {
                  const hit = (row?.gate_hits ?? []).some((g) => g.includes(gate.code));
                  return (
                    <div key={gate.code} className="flex items-center justify-between">
                      <span>
                        {gate.code} {gate.label}
                      </span>
                      <Pill tone={hit ? "err" : "gray"}>{hit ? "已命中" : "未命中"}</Pill>
                    </div>
                  );
                })}
              </div>
              <div className="mt-3 border-t border-border pt-3 text-[11px] text-muted-foreground">
                G2 阈值 1%：显式标识缺失或篡改超过阈值直接判受限；一期仅元数据级核验。
              </div>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-2 flex items-center gap-2">
                <span className="text-[13px] font-semibold">样本面</span>
                <span className="ml-auto text-[11px] text-muted-foreground">
                  最近 {(snapshots.data?.items ?? []).length} 个快照
                </span>
              </div>
              {(snapshots.data?.items ?? []).length === 0 ? (
                <div className="text-[11px] leading-relaxed text-muted-foreground">
                  该数据集暂无数据快照；文本/图像探针读取最近快照，缺失时如实判不可评。
                </div>
              ) : (
                <ul className="space-y-1.5 text-[12px]">
                  {(snapshots.data?.items ?? []).map((item) => (
                    <li key={item.snapshot_id} className="flex items-center gap-2">
                      <Pill tone="gray">{MODALITY_LABELS[item.modality ?? ""] ?? item.modality ?? "—"}</Pill>
                      <span className="tabular-nums">{fmtNum(item.sample_count)} 条</span>
                      <span className="ml-auto text-[11px] text-muted-foreground">{fmtDateTime(item.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
              <div className="mt-2 text-[11px] text-muted-foreground">在数据集详情「样本面」标签页上传。</div>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">相关评估</div>
              <div className="space-y-1">
                <button
                  type="button"
                  className="flex w-full items-center gap-2 py-2 text-left text-[13px] hover:text-main-600"
                  onClick={() =>
                    row?.eval_task_id
                      ? void navigate(`/eval/tasks/${encodeURIComponent(row.eval_task_id)}`)
                      : toast.info("该鉴定未关联评价任务")
                  }
                >
                  <span className="flex-1">评价任务</span>
                  <span className="mono text-[11px] text-muted-foreground">{row?.eval_task_id ?? "—"}</span>
                </button>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 py-2 text-left text-[13px] hover:text-main-600"
                  onClick={() => void navigate(`/datasets/${encodeURIComponent(row?.dataset_id ?? "")}`)}
                >
                  <span className="flex-1">数据集详情</span>
                  <span className="text-[11px] text-muted-foreground">{row?.dataset_title ?? "查看"}</span>
                </button>
              </div>
            </div>
          </aside>
        </div>
      )}

      {reviewOpen && (
        <ReviewDialog submitting={review.isPending} onClose={() => setReviewOpen(false)} onSubmit={submitReview} />
      )}
    </div>
  );
}

function RateCard({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="rounded-lg border border-border bg-gray-25 p-3">
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className="text-lg font-bold leading-[1.15] tabular-nums">{fmtPercent(value)}</div>
    </div>
  );
}

const HUMAN_VERDICT_OPTIONS = [
  { value: "no_sign", label: "未见迹象" },
  { value: "suspected", label: "疑似合成" },
  { value: "likely", label: "较可能合成" },
  { value: "generated", label: "判定合成" },
  { value: "uncertain", label: "不确定" },
];

/** 复核结论：覆盖机器结论并写入审计；与机器结论不一致时由后端触发指标重算。 */
function ReviewDialog({
  submitting,
  onClose,
  onSubmit,
}: {
  submitting: boolean;
  onClose: () => void;
  onSubmit: (body: {
    decision: "approve" | "reject" | "confirm_conflict";
    note?: string;
    human_verdict?: string;
  }) => void;
}) {
  const [decision, setDecision] = useState<"approve" | "reject" | "confirm_conflict">("approve");
  const [humanVerdict, setHumanVerdict] = useState("no_sign");
  const [note, setNote] = useState("");
  const onNote = (e: ChangeEvent<HTMLTextAreaElement>) => setNote(e.target.value);

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-assay-review">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-assay-review">
            提交复核结论
          </div>
          <div className="dialog-description">
            复核结论会覆盖机器结论并写入审计；与机器结论不一致时触发 GEN 指标重算。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="label text-[13px]">汇总结论</div>
            <Select
              ariaLabel="汇总结论"
              value={humanVerdict}
              onChange={setHumanVerdict}
              options={HUMAN_VERDICT_OPTIONS}
              width="w-full"
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">复核判定</div>
            <Select
              ariaLabel="复核判定"
              value={decision}
              onChange={(value) => setDecision(value as "approve" | "reject" | "confirm_conflict")}
              options={[
                { value: "approve", label: "通过（采纳人工结论）" },
                { value: "reject", label: "驳回（维持机器结论）" },
                { value: "confirm_conflict", label: "确认冲突（转申诉裁定）" },
              ]}
              width="w-full"
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">逐条意见</div>
            <textarea
              className="textarea h-28 w-full text-[13px]"
              placeholder="按检测器或样本逐条写明意见"
              value={note}
              onChange={onNote}
            />
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={submitting}
            onClick={() =>
              onSubmit({
                decision,
                note: note.trim() || undefined,
                human_verdict: humanVerdict,
              })
            }
          >
            {submitting ? "提交中…" : "提交结论"}
          </button>
        </div>
      </div>
    </div>
  );
}

export type { GenAssayAnalysis };
