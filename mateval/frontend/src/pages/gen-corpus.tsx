/**
 * P-07 对照样本库管理（原型 p-07-sample-corpus.html）。
 *
 * 四类样本构成互斥；许可状态与对照属性作为筛选叠加，不重复计入构成。
 */
import { Database, FileWarning, FlaskConical, Plus, Search, ShieldAlert, Upload } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtNum, fmtPercent1 } from "@/lib/format";
import { useCorpusSamples, useCorpusSummary, useCreateCorpusSamples } from "@/queries/aiops";
import type { CorpusSample, CorpusSampleIn } from "@/queries/aiops";

const CORPUS_ID = "corpus-sem-2026Q4";
const PAGE_SIZE = 15;

const MODALITY_OPTIONS = [
  { value: "", label: "全部模态" },
  { value: "image", label: "图像" },
  { value: "tabular", label: "表格" },
  { value: "text", label: "文本" },
];
const CATEGORY_OPTIONS = [
  { value: "", label: "全部类别" },
  { value: "real", label: "真实" },
  { value: "ai_generated", label: "AI 生成" },
  { value: "partially_synthetic", label: "局部合成" },
  { value: "processed", label: "常规处理 / 增强" },
];
const LICENSE_OPTIONS = [
  { value: "", label: "全部许可" },
  { value: "open", label: "open" },
  { value: "internal_only", label: "internal-only" },
  { value: "restricted", label: "restricted" },
];

const EMPTY_FORM = {
  sample_id: "",
  modality: "image" as CorpusSampleIn["modality"],
  category: "real" as CorpusSampleIn["category"],
  source: "",
  batch: "2026Q4",
  license: "open" as NonNullable<CorpusSampleIn["license"]>,
  group_key: "",
};

export function GenCorpus() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [modality, setModality] = useState("");
  const [category, setCategory] = useState("");
  const [license, setLicense] = useState("");
  const [batch, setBatch] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState(
    '[\n  {"sample_id":"img-TEM-000219","modality":"image","category":"real","source":"实验室采集","batch":"2026Q4","license":"open","group_key":"grp:sampleS14-batchB03"}\n]',
  );
  const [form, setForm] = useState(EMPTY_FORM);
  const summary = useCorpusSummary(CORPUS_ID);
  const samples = useCorpusSamples({
    corpusId: CORPUS_ID,
    page,
    pageSize: PAGE_SIZE,
    keyword: keyword.trim() || undefined,
    modality: modality || undefined,
    category: category || undefined,
    license: license || undefined,
    batch: batch || undefined,
  });
  const create = useCreateCorpusSamples();

  const batches = useMemo(
    () => Object.keys(summary.data?.batches ?? {}).sort(),
    [summary.data?.batches],
  );

  const reset = () => {
    setKeyword("");
    setModality("");
    setCategory("");
    setLicense("");
    setBatch("");
    setPage(1);
  };

  const submit = () => {
    if (!form.sample_id.trim()) {
      toast.error("请填写样本 ID");
      return;
    }
    create.mutate(
      {
        corpus_id: CORPUS_ID,
        samples: [
          {
            sample_id: form.sample_id.trim(),
            modality: form.modality,
            category: form.category,
            source: form.source.trim() || null,
            batch: form.batch.trim() || null,
            license: form.license,
            group_key: form.group_key.trim() || null,
          },
        ],
      },
      {
        onSuccess: (data) => {
          toast.success(`已导入 ${data.inserted} 条，跳过 ${data.skipped} 条`);
          setDialogOpen(false);
          setForm(EMPTY_FORM);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "导入失败"),
      },
    );
  };

  const submitImport = () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(importText);
    } catch {
      toast.error("批量导入内容必须是 JSON 数组");
      return;
    }
    if (!Array.isArray(parsed) || parsed.length === 0) {
      toast.error("请至少提供一条样本");
      return;
    }
    const samples = parsed.map((item) => {
      const row = item as Partial<CorpusSampleIn>;
      return {
        sample_id: String(row.sample_id ?? ""),
        modality: row.modality ?? "image",
        category: row.category ?? "real",
        attribute: row.attribute ?? null,
        source: row.source ?? null,
        batch: row.batch ?? null,
        license: row.license ?? "open",
        fingerprint: row.fingerprint ?? null,
        group_key: row.group_key ?? null,
        in_training: Boolean(row.in_training),
      } as CorpusSampleIn;
    });
    if (samples.some((item) => !item.sample_id)) {
      toast.error("每条样本都必须有 sample_id");
      return;
    }
    create.mutate(
      { corpus_id: CORPUS_ID, samples },
      {
        onSuccess: (data) => {
          toast.success(`批量导入 ${data.inserted} 条，跳过 ${data.skipped} 条${data.errors.length ? `，${data.errors.length} 条失败` : ""}`);
          setImportOpen(false);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "导入失败"),
      },
    );
  };

  const columns: DataColumn<CorpusSample>[] = [
    {
      key: "sample",
      header: "样本 ID",
      render: (row) => (
        <div>
          <div className="mono text-[12px] font-medium">{row.sample_id}</div>
          <div className="text-[10px] text-muted-foreground">{row.group_key ?? "—"}</div>
        </div>
      ),
    },
    { key: "modality", header: "模态", render: (row) => row.modality_label },
    {
      key: "category",
      header: "类别",
      render: (row) => <Pill tone={row.category === "real" ? "ok" : row.category === "processed" ? "gray" : "warn"}>{row.category_label}</Pill>,
    },
    { key: "attribute", header: "属性", render: (row) => row.attribute ?? "—" },
    { key: "source", header: "来源", render: (row) => <span className="text-[12px]">{row.source ?? "—"}</span> },
    { key: "batch", header: "批次", render: (row) => row.batch ?? "—" },
    {
      key: "license",
      header: "许可",
      render: (row) => <Pill tone={row.license === "open" ? "ok" : row.license === "restricted" ? "err" : "warn"}>{row.license_label}</Pill>,
    },
    {
      key: "fingerprint",
      header: "指纹",
      render: (row) => <span className="mono text-[11px]">{shortFingerprint(row.fingerprint)}</span>,
    },
    {
      key: "training",
      header: "训练集",
      render: (row) =>
        row.in_training ? (
          <Pill tone="info">已入</Pill>
        ) : row.blocked ? (
          <Pill tone="err">禁入</Pill>
        ) : (
          <span className="text-[12px] text-muted-foreground">未入</span>
        ),
    },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <div className="flex items-center gap-1.5">
          <button type="button" className="btn btn-ghost btn-text text-[12px]" onClick={() => void navigate(`/gen/anomalies?sample=${encodeURIComponent(row.sample_id)}`)}>
            热图
          </button>
          <button type="button" className="btn btn-ghost btn-text text-[12px]" onClick={() => toast.info(`${row.sample_id} · ${row.modality_label} · ${row.fingerprint ?? "无指纹"}`)}>
            详情
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Database}
        title="对照样本库管理"
        extras={<Pill tone="gray">P-07</Pill>}
        subtitle={`AI 合成鉴定 / 样本库 ${CORPUS_ID} · 四类样本构成 + 对照属性 / 许可状态筛选`}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setImportOpen(true)}>
              <Upload />
              批量导入
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogOpen(true)}>
              <Plus />
              新建样本
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={Database} tone="main" label="样本总数" value={fmtNum(summary.data?.total)} />
        <StatCard icon={ShieldAlert} tone="warn" label="受限 / 禁入" value={fmtNum(summary.data?.blocked)} />
        <StatCard icon={FileWarning} tone={summary.data?.duplicate_count ? "err" : "ok"} label="重复指纹" value={`${fmtNum(summary.data?.duplicate_groups?.length ?? 0)} 组`} />
        <StatCard icon={FlaskConical} tone="info" label="已入训练集" value={fmtNum(summary.data?.in_training)} />
      </StatRow>

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card px-3 py-2">
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            className="input h-8 w-full pl-8"
            placeholder="样本 ID / 来源 / 指纹"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") setPage(1);
            }}
          />
        </div>
        <Select ariaLabel="模态" value={modality} onChange={(value) => { setModality(value); setPage(1); }} options={MODALITY_OPTIONS} width="w-[120px]" />
        <Select ariaLabel="类别" value={category} onChange={(value) => { setCategory(value); setPage(1); }} options={CATEGORY_OPTIONS} width="w-[140px]" />
        <Select ariaLabel="许可" value={license} onChange={(value) => { setLicense(value); setPage(1); }} options={LICENSE_OPTIONS} width="w-[136px]" />
        <Select ariaLabel="批次" value={batch} onChange={(value) => { setBatch(value); setPage(1); }} options={[{ value: "", label: "全部批次" }, ...batches.map((item) => ({ value: item, label: item }))]} width="w-[120px]" />
        <button type="button" className="btn btn-outline btn-sm" onClick={reset}>重置</button>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2">
            <span className="text-sm font-semibold">样本清单</span>
            <span className="text-[11px] text-muted-foreground">共 {fmtNum(samples.data?.total)} 条 · 已入训练集不可勾选</span>
          </div>
          <DataTable
            columns={columns}
            rows={samples.data?.items ?? []}
            loading={samples.isLoading}
            rowKey={(row) => row.sample_id}
            empty={<EmptyState icon={Database} title="样本库为空" hint="新建样本或批量导入后再生成划分" />}
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={samples.data?.total ?? 0} onPageChange={setPage} />}
          />
        </div>

        <div className="space-y-4">
          <section className="rounded-lg border border-border bg-card">
            <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">样本构成</div>
            <div className="space-y-3 p-3">
              {Object.entries(summary.data?.categories ?? {}).map(([key, count]) => {
                const total = summary.data?.total ?? 0;
                return (
                  <div key={key}>
                    <div className="flex items-center justify-between text-[12px]">
                      <span>{summary.data?.category_labels?.[key] ?? key}</span>
                      <span className="tabular-nums text-muted-foreground">
                        {fmtNum(count)} · {fmtPercent1(total ? count / total : null)}
                      </span>
                    </div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-gray-150">
                      <i className="block h-full rounded-full bg-main-500" style={{ width: `${total ? Math.round((count / total) * 100) : 0}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <section className="rounded-lg border border-border bg-card">
            <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">许可管控</div>
            <div className="space-y-2 p-3 text-[11px] leading-relaxed text-muted-foreground">
              <p><b className="text-gray-800">restricted</b> 禁止进入任何训练 / 校准 / 测试集，仅可对照侧只读引用。</p>
              <p><b className="text-gray-800">internal-only</b> 选择器中灰显不可勾选；导出需审批。</p>
              <p><b className="text-gray-800">open</b> 可自由进入划分，导出保留来源与许可声明。</p>
              <div className="flex items-center justify-between border-t border-border pt-2 text-gray-800">
                <span>受限样本</span>
                <span className="tabular-nums">{fmtNum(summary.data?.restricted)}</span>
              </div>
            </div>
          </section>

          <section className="rounded-lg border border-border bg-card">
            <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">来源集中度</div>
            <div className="space-y-2 p-3">
              {(summary.data?.sources ?? []).map((item) => (
                <div key={item.source}>
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="truncate">{item.source}</span>
                    <span className="tabular-nums text-muted-foreground">{fmtPercent1(item.ratio)}</span>
                  </div>
                  <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-gray-150">
                    <i className="block h-full rounded-full bg-main-400" style={{ width: `${Math.round((item.ratio ?? 0) * 100)}%` }} />
                  </div>
                </div>
              ))}
              {summary.data?.single_source_over_40 && (
                <div className="rounded-md bg-warn-50 px-2 py-1.5 text-[11px] text-warn-700">单一来源超过 40%，鉴定结论需附加来源偏置说明。</div>
              )}
            </div>
          </section>

          <section className="rounded-lg border border-border bg-card">
            <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">重复指纹</div>
            <div className="space-y-1.5 p-3 text-[11px]">
              {(summary.data?.duplicate_groups ?? []).length === 0 ? (
                <div className="text-muted-foreground">未发现重复指纹</div>
              ) : (
                summary.data?.duplicate_groups.slice(0, 5).map((group) => (
                  <div key={group.fingerprint} className="flex items-center justify-between gap-2">
                    <span className="mono truncate">{shortFingerprint(group.fingerprint)}</span>
                    <span className="text-muted-foreground">{group.sample_ids.join(" / ")}</span>
                  </div>
                ))
              )}
            </div>
          </section>
        </div>
      </div>

      {importOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-2xl rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">批量导入样本</div>
            <div className="space-y-3 p-4 text-[12px]">
              <p className="text-muted-foreground">支持 JSON 数组；导入即校验许可与指纹，逐行回报拒绝原因。单次 ≤ 5,000 行。</p>
              <textarea
                className="input min-h-[220px] w-full font-mono text-[11px]"
                value={importText}
                onChange={(event) => setImportText(event.target.value)}
              />
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setImportOpen(false)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={create.isPending} onClick={submitImport}>
                {create.isPending ? "导入中…" : "开始导入"}
              </button>
            </div>
          </div>
        </div>
      )}

      {dialogOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true" aria-labelledby="corpus-dialog-title">
          <div className="w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3" id="corpus-dialog-title">新建样本</div>
            <div className="grid gap-3 p-4 sm:grid-cols-2">
              <label className="text-[12px]">样本 ID<input className="input mt-1 w-full" value={form.sample_id} onChange={(e) => setForm((prev) => ({ ...prev, sample_id: e.target.value }))} placeholder="img-TEM-000219" /></label>
              <label className="text-[12px]">模态<Select ariaLabel="模态" value={form.modality} onChange={(value) => setForm((prev) => ({ ...prev, modality: value as CorpusSampleIn["modality"] }))} options={MODALITY_OPTIONS.filter((item) => item.value)} width="w-full" /></label>
              <label className="text-[12px]">类别<Select ariaLabel="类别" value={form.category} onChange={(value) => setForm((prev) => ({ ...prev, category: value as CorpusSampleIn["category"] }))} options={CATEGORY_OPTIONS.filter((item) => item.value)} width="w-full" /></label>
              <label className="text-[12px]">许可<Select ariaLabel="许可" value={form.license} onChange={(value) => setForm((prev) => ({ ...prev, license: value as NonNullable<CorpusSampleIn["license"]> }))} options={LICENSE_OPTIONS.filter((item) => item.value)} width="w-full" /></label>
              <label className="text-[12px]">来源<input className="input mt-1 w-full" value={form.source} onChange={(e) => setForm((prev) => ({ ...prev, source: e.target.value }))} placeholder="实验室采集" /></label>
              <label className="text-[12px]">批次<input className="input mt-1 w-full" value={form.batch} onChange={(e) => setForm((prev) => ({ ...prev, batch: e.target.value }))} /></label>
              <label className="text-[12px] sm:col-span-2">group_key（同组样本不会跨划分）<input className="input mt-1 w-full" value={form.group_key} onChange={(e) => setForm((prev) => ({ ...prev, group_key: e.target.value }))} placeholder="grp:sampleS14-batchB03" /></label>
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setDialogOpen(false)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={create.isPending} onClick={submit}>{create.isPending ? "提交中…" : "提交"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function shortFingerprint(value?: string | null): string {
  if (!value) return "—";
  return value.length > 16 ? `${value.slice(0, 10)}…${value.slice(-4)}` : value;
}
