/**
 * P-28 报告生成留痕（照原型 p-28-report-provenance.html）。
 *
 * 特征贡献 + LLM 段落锚点；无锚点段落高亮，人工修改写新版本并保留原文。
 */
import { AlertTriangle, Bot, Download, Pencil, Sparkles, TableProperties } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtNum, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useEditLlmSection, useProvenance } from "@/queries/models";
import type { ProvenanceFeature, ProvenanceSection } from "@/queries/models";

function EditSectionDialog({
  reportId,
  section,
  onClose,
}: {
  reportId: string;
  section: ProvenanceSection;
  onClose: () => void;
}) {
  const edit = useEditLlmSection();
  const [title, setTitle] = useState(section.title ?? "");
  const [text, setText] = useState(section.text);
  const [anchors, setAnchors] = useState(section.anchors.map((item) => `${item.type}:${item.ref}`).join(", "));
  const [note, setNote] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-section-edit">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-section-edit">
            人工修改 §{section.section_no}
          </div>
          <div className="dialog-description">保存后生成新版本，原版本保留；修改说明必填。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <label className="block space-y-1.5">
            <span className="label text-[13px]">段落标题</span>
            <input className="input w-full" value={title} onChange={(event) => setTitle(event.target.value)} />
          </label>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">正文</span>
            <textarea className="input min-h-[120px] w-full" value={text} onChange={(event) => setText(event.target.value)} />
          </label>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">锚点（indicator:REL-02, clause:TC609-Q3）</span>
            <input className="input mono w-full" value={anchors} onChange={(event) => setAnchors(event.target.value)} />
          </label>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">
              修改说明<span className="text-error-700">*</span>
            </span>
            <input className="input w-full" value={note} onChange={(event) => setNote(event.target.value)} />
          </label>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={edit.isPending}
            onClick={() => {
              if (!note.trim()) {
                toast.error("修改说明必填");
                return;
              }
              if (!text.trim()) {
                toast.error("正文不能为空");
                return;
              }
              const parsed = anchors
                .split(/[,，;；\s]+/)
                .map((item) => item.trim())
                .filter(Boolean)
                .map((item) => {
                  const [type, ...rest] = item.split(":");
                  const ref = rest.join(":").trim();
                  return { type: (type === "clause" ? "clause" : "indicator") as "clause" | "indicator", ref };
                })
                .filter((item) => item.ref);
              edit.mutate(
                {
                  reportId,
                  sectionNo: section.section_no,
                  body: { title: title.trim() || null, text: text.trim(), anchors: parsed, edit_note: note.trim() },
                },
                {
                  onSuccess: () => {
                    toast.success("已保存新版本，原版本保留");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "保存失败"),
                },
              );
            }}
          >
            保存新版本
          </button>
        </div>
      </div>
    </div>
  );
}

export function ReportProvenance() {
  const { id } = useParams();
  const { can } = usePermissions();
  const query = useProvenance(id);
  const [editTarget, setEditTarget] = useState<ProvenanceSection | null>(null);

  const data = query.data;
  const features = data?.features ?? [];
  const sections = data?.sections ?? [];
  const positives = features.filter((item) => (item.contribution ?? 0) > 0);
  const negatives = features.filter((item) => (item.contribution ?? 0) < 0);
  const maxPositive = positives.length > 0 ? Math.max(...positives.map((item) => item.contribution ?? 0)) : null;
  const maxNegative = negatives.length > 0 ? Math.min(...negatives.map((item) => item.contribution ?? 0)) : null;
  const maxAbs = Math.max(0.0001, ...features.map((item) => Math.abs(item.contribution ?? 0)));

  const exportPack = () => {
    if (!id) return;
    void apiDownload(`${API_BASE}/eval/reports/${encodeURIComponent(id)}/provenance/export`, "report-provenance.csv")
      .then(() => toast.success("留痕包已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const featureColumns: DataColumn<ProvenanceFeature>[] = [
    { key: "feature", header: "特征", render: (row) => <span className="font-medium">{row.feature}</span> },
    { key: "importance", header: "重要性", headerClassName: "text-right", className: "px-3 py-2 text-right tabular-nums", render: (row) => fmtNum(row.contribution) },
    {
      key: "direction",
      header: "方向",
      render: (row) => (
        <Pill tone={row.direction === "positive" ? "ok" : row.direction === "negative" ? "warn" : "gray"}>
          {row.direction === "positive" ? "正向" : row.direction === "negative" ? "负向" : "不可评"}
        </Pill>
      ),
    },
    { key: "indicator", header: "对应指标", render: (row) => <span className="mono">{row.indicator_id ?? "—"}</span> },
    { key: "note", header: "说明", className: "px-3 py-2 align-middle whitespace-normal", render: (row) => <span className="text-[11px] text-muted-foreground">{row.note ?? "—"}</span> },
  ];

  if (query.isError) {
    return (
      <div className="p-5">
        <PageHeader icon={Sparkles} title="报告生成留痕" backTo="/eval/reports" backLabel="返回报告列表" />
        <div className="rounded-lg border border-border bg-card p-10">
          <EmptyState
            icon={Sparkles}
            title="报告不存在或无权访问"
            hint={query.error instanceof Error ? query.error.message : "请返回报告列表重新选择。"}
          />
        </div>
      </div>
    );
  }

  return (
    <div className="p-5">
      <PageHeader
        icon={Sparkles}
        title="报告生成留痕"
        backTo={id ? `/eval/reports/${encodeURIComponent(id)}` : "/eval/reports"}
        backLabel="返回报告详情"
        extras={
          data ? (
            <Pill tone={(data.no_anchor_sections ?? []).length > 0 ? "warn" : "ok"}>
              {(data.no_anchor_sections ?? []).length > 0 ? `${data.no_anchor_sections.length} 段无锚点` : "锚点齐备"}
            </Pill>
          ) : null
        }
        subtitle={`报告 ${id ?? "—"} · 特征贡献（SHAP / 置换重要性）+ LLM 报告原文与引用锚点`}
        actions={
          <button type="button" className="btn btn-outline btn-sm" onClick={exportPack}>
            <Download />
            导出留痕包
          </button>
        }
      />

      <StatRow>
        <StatCard icon={Sparkles} tone="main" label="最大正向贡献" value={maxPositive != null ? `+${fmtNum(maxPositive)}` : "—"} />
        <StatCard icon={AlertTriangle} tone="err" label="最大负向拖累" value={maxNegative != null ? fmtNum(maxNegative) : "—"} />
        <StatCard icon={TableProperties} tone="warn" label="段落锚点覆盖" value={data?.anchor_coverage != null ? fmtPercent(data.anchor_coverage) : "—"} />
        <StatCard icon={AlertTriangle} tone={(data?.no_anchor_sections ?? []).length > 0 ? "err" : "ok"} label="无锚点段落" value={(data?.no_anchor_sections ?? []).length} />
        <StatCard icon={Pencil} tone="gray" label="人工修改段落" value={data?.edited_sections ?? 0} />
      </StatRow>

      {(data?.no_anchor_sections ?? []).length > 0 && (
        <div className="alert-bar alert-bar-warn mb-4">
          <AlertTriangle className="size-4" />
          <span>
            <b>锚点强制</b>：LLM 报告每条结论必须挂条款或指标锚点；无锚点段落（§
            {(data?.no_anchor_sections ?? []).join("、§")}）高亮提醒复核，未标注不得对外发布。
          </span>
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <Sparkles className="size-4 text-main-600" />
              <span className="text-sm font-semibold">特征贡献</span>
              <span className="text-[11px] text-muted-foreground">对总分的影响（SHAP 均值 | 置换重要性排序）</span>
              <span className="flex-1" />
              <Pill tone="gray">{features.length > 0 ? `top ${Math.min(features.length, 10)} / ${features.length}` : "0 项"}</Pill>
            </div>
            <div className="space-y-3 p-4">
              {features.length === 0 ? (
                <EmptyState icon={Sparkles} title="暂无特征贡献" hint="报告生成流水线回传 SHAP / 置换重要性后在此展示。" />
              ) : (
                features.slice(0, 10).map((item) => {
                  const value = item.contribution ?? 0;
                  const width = Math.max(2, Math.round((Math.abs(value) / maxAbs) * 100));
                  const color =
                    item.direction === "na" ? "bg-gray-300" : value >= 0 ? "bg-main-500" : "bg-warn-700";
                  return (
                    <div key={`${item.id}`} className="grid grid-cols-[180px_1fr_64px] items-center gap-3 text-[13px]">
                      <span className="mono truncate" title={item.feature}>
                        {item.indicator_id ? `${item.indicator_id} ${item.feature}` : item.feature}
                      </span>
                      <div className="h-2 overflow-hidden rounded-full bg-muted">
                        <div className={`h-full rounded-full ${color}`} style={{ width: `${width}%` }} />
                      </div>
                      <span className={`text-right tabular-nums ${value < 0 ? "text-warn-700" : ""}`}>
                        {item.direction === "na" ? "N/A" : value > 0 ? `+${fmtNum(value)}` : fmtNum(value)}
                      </span>
                    </div>
                  );
                })
              )}
            </div>
            <div className="flex flex-wrap items-center gap-3 border-t border-border px-4 py-2 text-[11px] text-muted-foreground">
              <span className="inline-flex items-center gap-1.5">
                <span className="legend-dot" style={{ backgroundColor: "#4f46e5" }} />
                正向贡献
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="legend-dot" style={{ backgroundColor: "#d97706" }} />
                负向拖累
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="legend-dot" style={{ backgroundColor: "#d1d5db" }} />
                不可评（不参与归一化）
              </span>
              <span className="flex-1" />
              <span>重要性按 5 次重算均值排序</span>
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <TableProperties className="size-4 text-main-600" />
              <span className="text-sm font-semibold">特征明细</span>
              <span className="text-[11px] text-muted-foreground">可下钻到指标卡与证据</span>
              <span className="flex-1" />
              <Pill tone="gray">{features.length} 项</Pill>
            </div>
            <DataTable
              columns={featureColumns}
              rows={features}
              rowKey={(row) => String(row.id)}
              empty={<EmptyState icon={TableProperties} title="暂无特征明细" />}
            />
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <Bot className="size-4 text-main-600" />
              <span className="text-sm font-semibold">LLM 报告原文与锚点</span>
              <span className="text-[11px] text-muted-foreground">每条结论必须挂条款或指标锚点</span>
              <span className="flex-1" />
              {(data?.no_anchor_sections ?? []).length > 0 && (
                <Pill tone="warn">{data?.no_anchor_sections.length} 段无锚点</Pill>
              )}
            </div>
            <div className="space-y-4 p-4">
              {sections.length === 0 ? (
                <EmptyState icon={Bot} title="暂无 LLM 段落" hint="报告生成流水线回传段落与锚点后在此展示。" />
              ) : (
                sections.map((section) => (
                  <div
                    key={section.id}
                    className={`border-b border-border pb-4 last:border-0 last:pb-0 ${
                      section.has_anchor ? "" : "rounded-lg bg-warn-50/50 p-3"
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[13px] font-semibold">
                        §{section.section_no} {section.title ?? ""}
                      </span>
                      {section.version_no > 1 && <Pill tone="gray">v{section.version_no}</Pill>}
                      {!section.has_anchor && (
                        <Pill tone="warn">
                          <AlertTriangle className="size-3" />
                          无锚点
                        </Pill>
                      )}
                      <span className="flex-1" />
                      <span className="text-[11px] text-muted-foreground">锚点</span>
                      {section.anchors.length > 0 ? (
                        section.anchors.map((anchor) => (
                          <span key={`${anchor.type}-${anchor.ref}`} className="badge badge-outline mono">
                            {anchor.type === "clause" ? `条款 ${anchor.ref}` : anchor.ref}
                          </span>
                        ))
                      ) : (
                        <span className="text-[11px] text-warn-700">—</span>
                      )}
                      {can("mateval:config") && (
                        <button type="button" className="btn btn-ghost btn-text" onClick={() => setEditTarget(section)}>
                          <Pencil className="size-3" />
                          修改
                        </button>
                      )}
                    </div>
                    <p className="mt-1.5 text-[13px] leading-relaxed text-gray-800">{section.text}</p>
                    {section.edit_note && (
                      <div className="mt-1 text-[11px] text-muted-foreground">
                        人工修改：{section.edit_note} · {fmtDateTime(section.created_at)}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">留痕摘要</span>
              <Pill tone="gray" className="ml-auto">
                {data?.section_versions ?? 0} 个段落版本
              </Pill>
            </div>
            <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
              <dt>报告状态</dt>
              <dd>{data?.report_status ?? "—"}</dd>
              <dt>LLM 报告</dt>
              <dd className="mono break-all">{data?.llm_report_uri ?? "未接入"}</dd>
              <dt>解释确认</dt>
              <dd>{data?.explanation_confirmed_by ? "已确认" : "未确认"}</dd>
              <dt>条款引用</dt>
              <dd className="mono break-all">{data?.clause_refs?.join("、") || "—"}</dd>
              <dt>段落版本</dt>
              <dd className="tabular-nums">{data?.section_versions ?? 0}</dd>
            </dl>
          </div>

          <div className="alert-bar alert-bar-warn !mb-0">
            <AlertTriangle className="size-4" />
            <span>无锚点段落不得对外发布；发布接口会返回 42271 阻断。</span>
          </div>
          <div className="alert-bar alert-bar-info !mb-0">
            <Bot className="size-4" />
            <span>人工修改生成新版本并保留原文；留痕表只追加，不物理删除。</span>
          </div>
        </aside>
      </div>

      {editTarget && id && (
        <EditSectionDialog reportId={id} section={editTarget} onClose={() => setEditTarget(null)} />
      )}
    </div>
  );
}
