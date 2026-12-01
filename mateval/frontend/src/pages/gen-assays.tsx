/**
 * AI 生成鉴定（照原型 gen-assays.html）。
 *
 * GET /api/mateval/gen/assays?dataset_id&status&page&page_size
 * GET /api/mateval/gen/detectors  检测器与可用状态
 * 详情页：/gen/assays/:id
 */
import { Bot, FlaskConical, PlayCircle, Search } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtConf, fmtDateTime, fmtNum, genReviewInfo, genVerdictInfo } from "@/lib/format";
import { useGenAssay, useGenAssays, useReviewGenAssay } from "@/queries/modules";
import type { GenAssayItem } from "@/queries/modules";
import { useParams } from "react-router-dom";

const PAGE_SIZE = 15;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "succeeded", label: "已完成" },
  { value: "failed", label: "失败" },
  { value: "not_evaluable", label: "不可评" },
];

const MODALITY_LABELS: Record<string, string> = {
  text: "文本",
  image: "图像",
  numeric: "数值",
  mixed: "混合",
};

function modalityText(modalities?: string[]): string {
  if (!modalities || modalities.length === 0) return "—";
  return modalities.map((m) => MODALITY_LABELS[m] ?? m).join(" / ");
}

export function GenAssays() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [statusInput, setStatusInput] = useState("");
  const [keywordInput, setKeywordInput] = useState("");
  const [applied, setApplied] = useState<{ status: string; dataset: string }>({ status: "", dataset: "" });

  const query = useGenAssays({
    page,
    pageSize: PAGE_SIZE,
    status: applied.status || undefined,
    datasetId: applied.dataset || undefined,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const columns: DataColumn<GenAssayItem>[] = [
    {
      key: "assay",
      header: "鉴定编号",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.assay_id}</div>
          <div className="mono text-[11px] text-gray-500">{row.dataset_id ?? "—"}</div>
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
      key: "confidence",
      header: "置信度",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtConf(row.confidence),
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
        subtitle="可信度评价 / 数值与文本合成痕迹的探针鉴定与人工复核"
        actions={
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => toast.info("请在数据集详情发起鉴定；批量鉴定入口待接入")}
          >
            <PlayCircle />
            发起鉴定
          </button>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[260px]"
            placeholder="数据集标识"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(1);
                setApplied({ status: statusInput, dataset: keywordInput.trim() });
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="鉴定状态" value={statusInput} onChange={setStatusInput} options={STATUS_OPTIONS} width="w-[120px]" />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ status: statusInput, dataset: keywordInput.trim() });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setKeywordInput("");
              setStatusInput("");
              setPage(1);
              setApplied({ status: "", dataset: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          一期数值探针为纯统计，文本探针依赖 LLM 直连；样本不足 30 不给出合成占比。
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
    </div>
  );
}

/** 鉴定详情：检测器明细、标签核验与人工复核。 */
export function GenAssayDetail() {
  const params = useParams();
  const id = params.id ?? "";
  const detail = useGenAssay(id || undefined);
  const review = useReviewGenAssay();
  const row = detail.data;
  const detectors = Object.entries(row?.detector_scores?.detectors ?? {});

  const submitReview = (decision: "approve" | "reject" | "confirm_conflict") => {
    const note = window.prompt("复核意见（将写入审计）", "");
    if (note === null) return;
    review.mutate(
      { assayId: id, body: { decision, note: note.trim() || undefined } },
      {
        onSuccess: () => toast.success("鉴定复核结论已提交"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
      },
    );
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={FlaskConical}
        title="鉴定详情"
        backTo="/gen/assays"
        backLabel="返回鉴定列表"
        subtitle={row ? `${row.assay_id} · ${row.dataset_id ?? ""}` : id}
        extras={row ? <Pill tone={genVerdictInfo(row.verdict).tone}>{genVerdictInfo(row.verdict).label}</Pill> : null}
        actions={
          row && row.review_status === "pending" ? (
            <>
              <button type="button" className="btn btn-outline btn-sm" onClick={() => submitReview("reject")}>
                驳回
              </button>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => submitReview("approve")}>
                通过
              </button>
            </>
          ) : null
        }
      />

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
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">检测器明细</div>
            {detectors.length === 0 ? (
              <div className="text-[13px] text-muted-foreground">无检测器输出</div>
            ) : (
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border bg-gray-25">
                    <th className="px-2 py-2 text-left text-xs font-medium text-muted-foreground">检测器</th>
                    <th className="px-2 py-2 text-left text-xs font-medium text-muted-foreground">类别</th>
                    <th className="px-2 py-2 text-right text-xs font-medium text-muted-foreground">分数</th>
                    <th className="px-2 py-2 text-left text-xs font-medium text-muted-foreground">说明</th>
                  </tr>
                </thead>
                <tbody>
                  {detectors.map(([key, value]) => (
                    <tr key={key} className="border-b border-border last:border-0">
                      <td className="px-2 py-2 font-mono text-[12px]">{key}</td>
                      <td className="px-2 py-2">{value.category ?? "—"}</td>
                      <td className="px-2 py-2 text-right tabular-nums">
                        {value.score === undefined ? "—" : fmtConf(value.score)}
                      </td>
                      <td className="px-2 py-2 text-[11px] text-muted-foreground">{value.detail ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div className="space-y-4">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">鉴定信息</div>
              <dl className="desc-grid">
                <dt>数据集</dt>
                <dd className="mono min-w-0 break-all">{row?.dataset_id ?? "—"}</dd>
                <dt>模态</dt>
                <dd>{modalityText(row?.modalities)}</dd>
                <dt>样本量</dt>
                <dd className="tabular-nums">{fmtNum(row?.sample_size)}</dd>
                <dt>融合分</dt>
                <dd className="tabular-nums">{fmtConf(row?.fusion_score)}</dd>
                <dt>置信度</dt>
                <dd className="tabular-nums">{fmtConf(row?.confidence)}</dd>
                <dt>检测器集</dt>
                <dd>
                  {row?.detector_profile_id ?? "—"}@{row?.detector_profile_version ?? "—"}
                </dd>
                <dt>复核状态</dt>
                <dd>
                  <Pill tone={genReviewInfo(row?.review_status).tone}>{genReviewInfo(row?.review_status).label}</Pill>
                </dd>
                <dt>门控命中</dt>
                <dd>
                  {(row?.gate_hits ?? []).length === 0 ? "—" : (row?.gate_hits ?? []).map((g) => <Pill key={g} tone="err">{g}</Pill>)}
                </dd>
                <dt>完成时间</dt>
                <dd className="tabular-nums">{fmtDateTime(row?.finished_at)}</dd>
              </dl>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold">
                <Bot className="size-3.5 text-main-600" />
                标签核验
              </div>
              <pre className="mono max-h-48 overflow-auto rounded-md bg-gray-25 p-2 text-[11px] whitespace-pre-wrap break-all">
                {JSON.stringify(row?.label_check ?? {}, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
