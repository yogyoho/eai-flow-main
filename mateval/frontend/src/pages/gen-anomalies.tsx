/**
 * P-10 异常区域热图（原型 p-10-anomaly-heatmap.html）。
 *
 * 区域坐标为原图像素；热图叠加与区域列表双向联动，不改变样本级融合分。
 */
import { AlertTriangle, Download, Focus, Image, ScanLine } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtNum, fmtPercent1, fmtScore } from "@/lib/format";
import { useAnomalySample, useAnomalySamples, useReviewAnomaly } from "@/queries/aiops";
import type { AnomalyRegion, AnomalySampleItem } from "@/queries/aiops";

const PAGE_SIZE = 20;
const IMAGE_W = 2048;
const IMAGE_H = 1680;

const CONFIDENCE_INFO: Record<string, { label: string; tone: "err" | "warn" | "gray" }> = {
  high: { label: "高", tone: "err" },
  medium: { label: "中", tone: "warn" },
  low: { label: "低", tone: "gray" },
};

export function GenAnomalies() {
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | undefined>(params.get("sample") ?? undefined);
  const [hovered, setHovered] = useState<string | undefined>();
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewNote, setReviewNote] = useState("");
  const [reviewDecision, setReviewDecision] = useState<"confirm" | "reject" | "uncertain">("confirm");
  const samples = useAnomalySamples({ page, pageSize: PAGE_SIZE });
  const detail = useAnomalySample(selected);
  const review = useReviewAnomaly();

  useEffect(() => {
    const fromQuery = params.get("sample");
    if (fromQuery && fromQuery !== selected) setSelected(fromQuery);
  }, [params, selected]);

  useEffect(() => {
    if (!selected && samples.data?.items?.length) {
      const first = samples.data.items?.[0]?.sample_key;
      if (!first) return;
      setSelected(first);
      setParams({ sample: first });
    }
  }, [selected, samples.data?.items, setParams]);

  const regions = detail.data?.regions ?? [];
  const summary = detail.data?.summary;
  const imageW = useMemo(() => Math.max(IMAGE_W, ...regions.map((r) => (r.x ?? 0) + (r.w ?? 0))), [regions]);
  const imageH = useMemo(() => Math.max(IMAGE_H, ...regions.map((r) => (r.y ?? 0) + (r.h ?? 0))), [regions]);

  const columns: DataColumn<AnomalySampleItem>[] = [
    {
      key: "sample",
      header: "样本",
      render: (row) => (
        <button
          type="button"
          className="text-left"
          onClick={() => {
            setSelected(row.sample_key);
            setParams({ sample: row.sample_key });
          }}
        >
          <div className="mono text-[12px] font-medium">{row.sample_key}</div>
          <div className="text-[10px] text-muted-foreground">{row.region_count} 个区域</div>
        </button>
      ),
    },
    {
      key: "score",
      header: "最高区域分",
      render: (row) => <span className="tabular-nums">{fmtScore(row.max_score)}</span>,
    },
  ];

  const regionColumns: DataColumn<AnomalyRegion>[] = [
    { key: "id", header: "区域", render: (row) => <span className="mono text-[11px]">{row.region_id}</span> },
    { key: "type", header: "类型", render: (row) => row.region_type },
    {
      key: "score",
      header: "得分",
      render: (row) => <span className={`tabular-nums ${(row.score ?? 0) >= 0.8 ? "font-semibold text-error-700" : ""}`}>{fmtScore(row.score)}</span>,
    },
    { key: "area", header: "面积占比", render: (row) => <span className="tabular-nums">{fmtPercent1(row.area_ratio)}</span> },
    {
      key: "coords",
      header: "坐标 x / y / w / h",
      render: (row) => <span className="mono text-[11px]">{row.x ?? "—"} / {row.y ?? "—"} / {row.w ?? "—"} / {row.h ?? "—"}</span>,
    },
    { key: "desc", header: "说明", render: (row) => <span className="block max-w-[260px] truncate" title={row.description ?? ""}>{row.description ?? "—"}</span> },
    {
      key: "confidence",
      header: "置信",
      render: (row) => {
        const info = CONFIDENCE_INFO[row.confidence_level ?? ""] ?? { label: row.confidence_level ?? "—", tone: "gray" as const };
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ScanLine}
        title="异常区域热图"
        extras={<Pill tone="gray">P-10</Pill>}
        subtitle={`AI 合成鉴定 / 图像样本 ${selected ?? "—"} · 区域得分与样本级融合分分离展示`}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => toast.info("证据包仅包含清单与区域坐标；原图按许可策略单独授权")}>
              <Download />
              下载证据包
            </button>
            <button type="button" className="btn btn-primary btn-sm" disabled={!selected} onClick={() => setReviewOpen(true)}>
              标注人工复核结论
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={ScanLine} tone="err" label="样本最高区域分" value={fmtScore(summary?.max_score)} />
        <StatCard icon={Focus} tone="main" label="被检区域" value={fmtNum(summary?.region_count)} />
        <StatCard icon={AlertTriangle} tone="warn" label="高置信区域" value={fmtNum(summary?.high)} />
        <StatCard icon={Image} tone="info" label="高置信面积占比" value={fmtPercent1(summary?.high_area_ratio)} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[260px_minmax(0,1fr)]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">样本列表</div>
          <DataTable
            columns={columns}
            rows={samples.data?.items ?? []}
            loading={samples.isLoading}
            rowKey={(row) => row.sample_key}
            empty={<EmptyState icon={ScanLine} title="暂无异常区域" hint="鉴定结果写入区域坐标后在此展示" />}
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={samples.data?.total ?? 0} onPageChange={setPage} />}
          />
        </div>

        <div className="space-y-4">
          <div className="rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">定位可视化</span>
              <span className="text-[11px] text-muted-foreground">{imageW} × {imageH} · 坐标为原图像素（左上原点）</span>
              <span className="flex-1" />
              <Pill tone="gray">{regions.length} 区域</Pill>
            </div>
            {!detail.data ? (
              <EmptyState icon={ScanLine} title="请选择样本" hint="从左侧样本列表选择要查看的区域" />
            ) : (
              <div className="p-4">
                <div
                  className="relative w-full overflow-hidden rounded-lg border border-border bg-gray-900"
                  style={{ aspectRatio: `${imageW} / ${imageH}` }}
                >
                  <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_45%,#334155_0%,#0f172a_70%)]" />
                  {regions.map((region) => {
                    if (region.x == null || region.y == null || region.w == null || region.h == null) return null;
                    const high = (region.score ?? 0) >= 0.8;
                    const medium = (region.score ?? 0) >= 0.5 && !high;
                    const active = hovered === region.region_id;
                    return (
                      <button
                        key={region.region_id}
                        type="button"
                        title={`${region.region_id} · ${fmtScore(region.score)} · ${region.description ?? ""}`}
                        onMouseEnter={() => setHovered(region.region_id)}
                        onMouseLeave={() => setHovered(undefined)}
                        className={`absolute border-2 transition ${high ? "border-error-400 bg-error-500/25" : medium ? "border-warn-400 bg-warn-500/20" : "border-gray-400 bg-gray-400/15"} ${active ? "z-10 ring-2 ring-white/80" : ""}`}
                        style={{
                          left: `${(region.x / imageW) * 100}%`,
                          top: `${(region.y / imageH) * 100}%`,
                          width: `${(region.w / imageW) * 100}%`,
                          height: `${(region.h / imageH) * 100}%`,
                        }}
                      >
                        <span className="absolute -top-5 left-0 whitespace-nowrap rounded bg-black/70 px-1 text-[10px] text-white">
                          {region.region_id} · {fmtScore(region.score)}
                        </span>
                      </button>
                    );
                  })}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground">
                  <span className="flex items-center gap-1"><i className="size-2 rounded bg-error-500" /> 高置信 ≥ 0.80</span>
                  <span className="flex items-center gap-1"><i className="size-2 rounded bg-warn-500" /> 中置信 0.50–0.80</span>
                  <span className="flex items-center gap-1"><i className="size-2 rounded bg-gray-400" /> 低置信 &lt; 0.50</span>
                </div>
              </div>
            )}
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">区域明细</span>
              <span className="text-[11px] text-muted-foreground">区域得分不改变样本级融合分</span>
              <span className="flex-1" />
              <button type="button" className="btn btn-ghost btn-text text-[12px]" onClick={() => toast.info("区域 JSON 已含 sample_key、坐标、类型与得分")}>
                导出区域 JSON
              </button>
            </div>
            <DataTable
              columns={regionColumns}
              rows={regions}
              loading={detail.isLoading}
              rowKey={(row) => row.region_id}
              empty={<EmptyState icon={ScanLine} title="暂无区域" hint="选择有区域记录的样本" />}
            />
          </div>
        </div>
      </div>
      {reviewOpen && selected && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">标注人工复核结论 · {selected}</div>
            <div className="space-y-3 p-4 text-[12px]">
              <p className="text-muted-foreground">复核结论追加写入复核队列，不覆盖模型输出与区域得分。</p>
              <label className="block">
                复核结论
                <select className="input mt-1 h-8 w-full" value={reviewDecision} onChange={(event) => setReviewDecision(event.target.value as "confirm" | "reject" | "uncertain")}>
                  <option value="confirm">确认疑似 AI 生成</option>
                  <option value="reject">不确认</option>
                  <option value="uncertain">不确定</option>
                </select>
              </label>
              <label className="block">
                复核意见 *
                <textarea className="input mt-1 min-h-[96px] w-full" value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="写明区域编号与判断依据" />
              </label>
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setReviewOpen(false)}>取消</button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={review.isPending}
                onClick={() => {
                  if (!reviewNote.trim()) {
                    toast.error("请填写复核意见");
                    return;
                  }
                  review.mutate(
                    { sampleKey: selected, note: reviewNote.trim(), decision: reviewDecision },
                    {
                      onSuccess: () => {
                        toast.success("复核结论已写入复核队列");
                        setReviewOpen(false);
                        setReviewNote("");
                      },
                      onError: (error) => toast.error(error instanceof Error ? error.message : "提交失败"),
                    },
                  );
                }}
              >
                {review.isPending ? "提交中…" : "提交结论"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
