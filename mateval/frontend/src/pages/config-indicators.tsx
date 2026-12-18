/**
 * 指标卡（照原型 config-indicators.html）。
 *
 * GET  /api/mateval/indicators?dim_l1&status&page&page_size
 * POST /api/mateval/indicators
 * POST /api/mateval/indicators/{id}/versions/{ver}/publish|deprecate
 * GET/POST /api/mateval/dict-releases
 *
 * 指标卡发布后冻结，只能弃用；修改口径须新建版本。评价任务锁定字典版本。
 */
import { Download, ListChecks, Plus, Search, Send, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { dimLabel, fmtDateTime, fmtNum } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useCreateDictRelease,
  useCreateIndicator,
  useDeprecateIndicator,
  useDictReleases,
  useIndicators,
  useIndicatorStats,
  usePublishIndicator,
} from "@/queries/evalconfig";
import type { IndicatorCardItem } from "@/queries/evalconfig";

const PAGE_SIZE = 20;

const DIMS = ["TRU", "GEN", "REL", "REP", "AIU", "DOC"];

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "draft", label: "草稿" },
  { value: "published", label: "已发布" },
  { value: "deprecated", label: "已弃用" },
];

const AUDIT_OPTIONS = [
  { value: "none", label: "无" },
  { value: "sampled", label: "抽样" },
  { value: "mandatory", label: "强制" },
];

const AUDIT_LABELS: Record<string, string> = { none: "无", sampled: "抽样", mandatory: "强制" };
const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" }> = {
  draft: { label: "草稿", tone: "gray" },
  published: { label: "已发布", tone: "ok" },
  deprecated: { label: "已弃用", tone: "warn" },
};

function OperatorText({ item }: { item: IndicatorCardItem }) {
  if (!item.operator_id) return <span className="text-muted-foreground">未绑定</span>;
  return (
    <span className="mono text-[12px]">
      {item.operator_id}@{item.operator_version ?? "—"}
    </span>
  );
}

function DetailDialog({ item, onClose }: { item: IndicatorCardItem; onClose: () => void }) {
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-card-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-card-title">
            {item.indicator_id} · {item.name}
          </div>
          <div className="dialog-description">
            {dimLabel(item.dim_l1)} / {item.dim_l2 ?? "—"} · v{item.version}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <dl className="desc-grid grid-cols-[110px_minmax(0,1fr)]">
            <dt>口径</dt>
            <dd>{item.definition ?? "—"}</dd>
            <dt>公式</dt>
            <dd className="mono min-w-0 break-all">{item.formula ?? "—"}</dd>
            <dt>绑定算子</dt>
            <dd>
              <OperatorText item={item} />
            </dd>
            <dt>默认权重</dt>
            <dd className="tabular-nums">{fmtNum(item.default_weight)}</dd>
            <dt>审计级别</dt>
            <dd>{AUDIT_LABELS[item.audit_level ?? "none"] ?? item.audit_level ?? "—"}</dd>
            <dt>不适用规则</dt>
            <dd>{item.na_rule ?? "—"}</dd>
            <dt>值域</dt>
            <dd className="mono min-w-0 break-all">{item.value_domain ? JSON.stringify(item.value_domain) : "—"}</dd>
            <dt>阈值</dt>
            <dd className="mono min-w-0 break-all">{item.thresholds ? JSON.stringify(item.thresholds) : "—"}</dd>
            <dt>状态</dt>
            <dd>
              <Pill tone={STATUS_INFO[item.status ?? ""]?.tone ?? "gray"}>
                {STATUS_INFO[item.status ?? ""]?.label ?? item.status ?? "—"}
              </Pill>
            </dd>
            <dt>发布时间</dt>
            <dd className="tabular-nums">{fmtDateTime(item.published_at)}</dd>
          </dl>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            关闭
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

interface CardForm {
  indicator_id: string;
  version: string;
  dim_l1: string;
  dim_l2: string;
  name: string;
  definition: string;
  formula: string;
  operator_id: string;
  operator_version: string;
  default_weight: string;
  audit_level: string;
  na_rule: string;
}

const EMPTY_FORM: CardForm = {
  indicator_id: "",
  version: "1.0.0",
  dim_l1: "TRU",
  dim_l2: "",
  name: "",
  definition: "",
  formula: "",
  operator_id: "",
  operator_version: "",
  default_weight: "0.1",
  audit_level: "none",
  na_rule: "",
};

function CreateDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateIndicator();
  const [form, setForm] = useState<CardForm>(EMPTY_FORM);
  const set = (key: keyof CardForm, value: string) => setForm((prev) => ({ ...prev, [key]: value }));

  const submit = () => {
    if (!form.indicator_id.trim() || !form.name.trim() || !form.definition.trim()) {
      toast.error("指标号、名称与口径必填");
      return;
    }
    create.mutate(
      {
        indicator_id: form.indicator_id.trim(),
        version: form.version.trim() || "1.0.0",
        dim_l1: form.dim_l1,
        dim_l2: form.dim_l2.trim() || "未分类",
        name: form.name.trim(),
        definition: form.definition.trim(),
        formula: form.formula.trim() || undefined,
        operator_id: form.operator_id.trim() || undefined,
        operator_version: form.operator_version.trim() || undefined,
        default_weight: Number(form.default_weight) || 0.1,
        audit_level: form.audit_level,
        na_rule: form.na_rule.trim() || undefined,
      },
      {
        onSuccess: () => {
          toast.success("指标卡草稿已创建");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "创建失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-new-card">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-new-card">
            新建指标卡
          </div>
          <div className="dialog-description">发布前必须绑定已启用的算子；发布后冻结，修改口径请新建版本。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">指标号 *</span>
              <input className="input w-full" placeholder="TRU-06" value={form.indicator_id} onChange={(e) => set("indicator_id", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">版本 *</span>
              <input className="input w-full" value={form.version} onChange={(e) => set("version", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">一级维度 *</span>
              <Select
                ariaLabel="一级维度"
                value={form.dim_l1}
                onChange={(v) => set("dim_l1", v)}
                options={DIMS.map((d) => ({ value: d, label: dimLabel(d) }))}
                width="w-full"
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">二级归类 *</span>
              <input className="input w-full" placeholder="如 血缘与事件" value={form.dim_l2} onChange={(e) => set("dim_l2", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">名称 *</span>
              <input className="input w-full" value={form.name} onChange={(e) => set("name", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">口径描述 *</span>
              <textarea className="input min-h-[68px] w-full" value={form.definition} onChange={(e) => set("definition", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">公式</span>
              <input className="input w-full mono" value={form.formula} onChange={(e) => set("formula", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">绑定算子</span>
              <input className="input w-full mono" placeholder="tru-lineage-completeness" value={form.operator_id} onChange={(e) => set("operator_id", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">算子版本</span>
              <input className="input w-full mono" placeholder="1.4.0" value={form.operator_version} onChange={(e) => set("operator_version", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">默认权重</span>
              <input className="input w-full tabular-nums" value={form.default_weight} onChange={(e) => set("default_weight", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">审计级别</span>
              <Select ariaLabel="审计级别" value={form.audit_level} onChange={(v) => set("audit_level", v)} options={AUDIT_OPTIONS} width="w-full" />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">不适用规则</span>
              <input className="input w-full" value={form.na_rule} onChange={(e) => set("na_rule", e.target.value)} />
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            <Plus className="size-3.5" />
            {create.isPending ? "创建中…" : "创建草稿"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ConfigIndicators() {
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [dim, setDim] = useState("");
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [detail, setDetail] = useState<IndicatorCardItem | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [releaseOpen, setReleaseOpen] = useState(false);
  const [dictVer, setDictVer] = useState("");
  const [dictNote, setDictNote] = useState("");

  const query = useIndicators({
    page,
    pageSize: PAGE_SIZE,
    dimL1: dim || undefined,
    status: status || undefined,
    keyword: keyword || undefined,
  });
  const stats = useIndicatorStats();
  const published = useIndicators({ page: 1, pageSize: 200, status: "published" });
  const releases = useDictReleases({ page: 1, pageSize: 10 });
  const publishMut = usePublishIndicator();
  const deprecateMut = useDeprecateIndicator();
  const createRelease = useCreateDictRelease();

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const latestRelease = releases.data?.items?.[0];
  const byStatus = stats.data?.by_status ?? {};
  const byDim = stats.data?.by_dim ?? {};
  const statusSummary = [
    `共 ${fmtNum(stats.data?.all ?? total)} 张`,
    `已发布 ${fmtNum(byStatus.published ?? 0)}`,
    `草稿 ${fmtNum(byStatus.draft ?? 0)}`,
    `已弃用 ${fmtNum(byStatus.deprecated ?? 0)}`,
  ].join(" · ");

  const exportDict = () => {
    const params = new URLSearchParams();
    if (dim) params.set("dim_l1", dim);
    if (status) params.set("status", status);
    if (keyword.trim()) params.set("keyword", keyword.trim());
    const queryString = params.toString();
    void apiDownload(
      `${API_BASE}/indicators/export${queryString ? `?${queryString}` : ""}`,
      "indicator-cards.csv",
    )
      .then(() => toast.success("指标字典已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const changePage = (next: number) => setPage(next);

  const columns: DataColumn<IndicatorCardItem>[] = [
    {
      key: "indicator",
      header: "指标号",
      render: (row) => <span className="mono text-[12px] font-medium">{row.indicator_id}</span>,
    },
    {
      key: "name",
      header: "名称",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[180px] max-w-[280px]">
          <button type="button" className="truncate text-left font-medium hover:text-main-600" onClick={() => setDetail(row)}>
            {row.name}
          </button>
          <div className="truncate text-[11px] text-muted-foreground">{row.dim_l2 ?? "—"}</div>
        </div>
      ),
    },
    { key: "dim", header: "维度", render: (row) => <Pill tone="info">{row.dim_l1 ?? "—"}</Pill> },
    { key: "version", header: "版本", render: (row) => <span className="tabular-nums">v{row.version}</span> },
    {
      key: "operator",
      header: "绑定算子",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => <OperatorText item={row} />,
    },
    {
      key: "weight",
      header: "默认权重",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtNum(row.default_weight),
    },
    { key: "audit", header: "审计级别", render: (row) => AUDIT_LABELS[row.audit_level ?? "none"] ?? "—" },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = STATUS_INFO[row.status ?? ""] ?? { label: row.status ?? "—", tone: "gray" as const };
        return <Pill tone={info.tone}>{info.label}</Pill>;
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
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setDetail(row)}>
            版本
          </button>
          {row.status === "draft" && can("mateval:approve") && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              disabled={publishMut.isPending}
              onClick={() =>
                publishMut.mutate(
                  { indicatorId: row.indicator_id, version: row.version },
                  {
                    onSuccess: () => toast.success("指标卡已发布"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "发布失败"),
                  },
                )
              }
            >
              发布
            </button>
          )}
          {row.status === "published" && can("mateval:approve") && (
            <button
              type="button"
              className="btn btn-ghost btn-text text-error-600"
              disabled={deprecateMut.isPending}
              onClick={() => {
                const note = window.prompt("弃用说明（可选）", "");
                deprecateMut.mutate(
                  { indicatorId: row.indicator_id, version: row.version, note: note ?? undefined },
                  {
                    onSuccess: () => toast.success("指标卡已弃用"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "弃用失败"),
                  },
                );
              }}
            >
              弃用
            </button>
          )}
        </div>
      ),
    },
  ];

  const releaseColumns: DataColumn<{ dict_ver: string; cards?: unknown[]; note?: string | null; published_at?: string | null }>[] = [
    { key: "ver", header: "字典版本", render: (row) => <span className="mono text-[12px]">{row.dict_ver}</span> },
    { key: "cards", header: "指标卡", render: (row) => `${row.cards?.length ?? 0} 张` },
    { key: "note", header: "说明", className: "px-3 py-2 align-middle whitespace-normal", render: (row) => row.note ?? "—" },
    { key: "at", header: "发布时间", className: "px-3 py-2 tabular-nums", render: (row) => fmtDateTime(row.published_at) },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ListChecks}
        title="指标卡"
        subtitle="规则治理 / 评价指标的定义、口径、阈值与版本"
        actions={
          <>
            <Pill tone="main">字典 {latestRelease?.dict_ver ?? "—"}</Pill>
            {can("mateval:approve") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setReleaseOpen(true)}>
                <Send />
                发布字典版本
              </button>
            )}
            {can("mateval:config") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
                <Plus />
                新建指标卡
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              className={`btn btn-sm ${dim === "" ? "btn-primary" : "btn-ghost"}`}
              onClick={() => {
                setDim("");
                setPage(1);
              }}
            >
              全部
            </button>
            {DIMS.map((d) => (
              <button
                key={d}
                type="button"
                className={`btn btn-sm ${dim === d ? "btn-primary" : "btn-ghost"}`}
                onClick={() => {
                  setDim(d);
                  setPage(1);
                }}
              >
                {dimLabel(d)}
              </button>
            ))}
          </div>
          <span className="ml-auto text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="指标卡状态"
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
            options={STATUS_OPTIONS}
            width="w-[120px]"
          />
          <input
            className="input w-[200px]"
            placeholder="指标号 / 名称 / 算子"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") setPage(1);
            }}
          />
          <button type="button" className="btn btn-outline btn-sm" onClick={exportDict}>
            <Download />
            导出字典
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          指标卡发布后冻结，只能弃用；修改口径请新建版本。评价任务锁定字典版本，已发布报告始终可按其锁定的版本复算。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">指标卡</div>
          <span className="text-[12px] text-muted-foreground">
            字典 {latestRelease?.dict_ver ?? "—"} · {statusSummary}
          </span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => `${row.indicator_id}@${row.version}`}
          empty={
            query.isError ? (
              <EmptyState
                icon={ListChecks}
                title="指标卡加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={ListChecks} title="暂无指标卡" hint="点击右上角新建指标卡草稿" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={changePage} />}
        />
      </div>

      <div className="mt-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">指标字典版本</div>
          <span className="text-[12px] text-muted-foreground">发布即冻结，供评价任务锁定</span>
        </div>
        <DataTable
          columns={releaseColumns}
          rows={releases.data?.items ?? []}
          loading={releases.isLoading}
          rowKey={(row) => row.dict_ver}
          empty={<EmptyState icon={ListChecks} title="暂无字典版本" hint="发布首个字典版本后在此展示" />}
        />
      </div>

      {detail && <DetailDialog item={detail} onClose={() => setDetail(null)} />}
      {createOpen && <CreateDialog onClose={() => setCreateOpen(false)} />}
      {releaseOpen && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setReleaseOpen(false)} />
          <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-dict-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-dict-title">
                发布字典版本
              </div>
              <div className="dialog-description">
                冻结当前全部已发布指标卡（{published.data?.items.length ?? 0} 张）为新字典版本。
              </div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              <div className="space-y-3">
                <label className="block space-y-1.5">
                  <span className="label text-[13px]">字典版本号 *</span>
                  <input className="input w-full mono" placeholder="2026.12.1" value={dictVer} onChange={(e) => setDictVer(e.target.value)} />
                </label>
                <label className="block space-y-1.5">
                  <span className="label text-[13px]">说明</span>
                  <textarea className="input min-h-[64px] w-full" value={dictNote} onChange={(e) => setDictNote(e.target.value)} />
                </label>
              </div>
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setReleaseOpen(false)}>
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={createRelease.isPending}
                onClick={() => {
                  const cards = (published.data?.items ?? []).map((row) => ({
                    indicator_id: row.indicator_id,
                    version: row.version,
                  }));
                  if (!dictVer.trim()) {
                    toast.error("字典版本号必填");
                    return;
                  }
                  if (cards.length === 0) {
                    toast.error("没有已发布指标卡可冻结");
                    return;
                  }
                  createRelease.mutate(
                    { dict_ver: dictVer.trim(), cards, note: dictNote.trim() || undefined },
                    {
                      onSuccess: () => {
                        toast.success("字典版本已发布");
                        setReleaseOpen(false);
                        setDictVer("");
                        setDictNote("");
                      },
                      onError: (error) => toast.error(error instanceof Error ? error.message : "发布失败"),
                    },
                  );
                }}
              >
                <Send className="size-3.5" />
                发布
              </button>
            </div>
            <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={() => setReleaseOpen(false)} aria-label="关闭">
              <X />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
