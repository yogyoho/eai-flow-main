/**
 * 算子（照原型 config-operators.html）。
 *
 * GET  /api/mateval/operators?operator_id&status&dim&page&page_size
 * POST /api/mateval/operators
 * POST /api/mateval/operators/{id}/versions/{ver}/activate|gray|retire
 *
 * 算子以镜像 digest 锁定；同一标识可多版本并存，灰度按任务 ID 哈希分流。
 */
import { Blocks, Copy, Download, Plus, X } from "lucide-react";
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
import { useCreateOperator, useOperatorAction, useOperators, useOperatorStats } from "@/queries/evalconfig";
import type { OperatorItem } from "@/queries/evalconfig";

const PAGE_SIZE = 20;
const DIMS = ["TRU", "GEN", "REL", "REP", "AIU"];
const RESOURCE_OPTIONS = [
  { value: "", label: "全部资源" },
  { value: "cpu", label: "cpu" },
  { value: "gpu", label: "gpu" },
  { value: "memory", label: "memory" },
  { value: "io", label: "io" },
];
const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "draft", label: "草稿" },
  { value: "active", label: "启用" },
  { value: "gray", label: "灰度" },
  { value: "retired", label: "已退役" },
];
const DIM_OPTIONS = [{ value: "", label: "全部维度" }, ...DIMS.map((d) => ({ value: d, label: dimLabel(d) }))];
const RESOURCE_OPTIONS_FORM = RESOURCE_OPTIONS.slice(1);

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "main" | "warn" }> = {
  draft: { label: "草稿", tone: "gray" },
  active: { label: "启用", tone: "ok" },
  gray: { label: "灰度", tone: "main" },
  retired: { label: "已退役", tone: "warn" },
};

function shortDigest(ref: string | null | undefined): string {
  if (!ref) return "—";
  return ref.length > 22 ? `${ref.slice(0, 18)}…${ref.slice(-4)}` : ref;
}

function ContractDialog({ item, onClose }: { item: OperatorItem; onClose: () => void }) {
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-op-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-op-title">
            {item.operator_id}@{item.version}
          </div>
          <div className="dialog-description">{item.name}</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <dl className="desc-grid grid-cols-[110px_minmax(0,1fr)]">
            <dt>适用维度</dt>
            <dd>{(item.dim_scope ?? []).map((d) => dimLabel(d)).join("、") || "—"}</dd>
            <dt>入口</dt>
            <dd className="mono min-w-0 break-all">{item.entrypoint ?? "—"}</dd>
            <dt>镜像</dt>
            <dd className="mono min-w-0 break-all">{item.image_ref ?? "—"}</dd>
            <dt>资源</dt>
            <dd>
              {item.resource_class ?? "cpu"}
              {item.needs_gpu ? " · GPU" : ""} · 超时 {item.timeout_seconds ?? "—"}s
            </dd>
            <dt>状态</dt>
            <dd>
              <Pill tone={STATUS_INFO[item.status ?? ""]?.tone ?? "gray"}>
                {STATUS_INFO[item.status ?? ""]?.label ?? item.status ?? "—"}
              </Pill>
              {item.gray_percent !== null && item.gray_percent !== undefined && (
                <span className="ml-2 tabular-nums text-[12px] text-muted-foreground">灰度 {item.gray_percent}%</span>
              )}
            </dd>
            <dt>注册时间</dt>
            <dd className="tabular-nums">{fmtDateTime(item.registered_at)}</dd>
            <dt>输入契约</dt>
            <dd className="mono max-h-40 min-w-0 overflow-auto break-all whitespace-pre-wrap">
              {item.input_schema ? JSON.stringify(item.input_schema, null, 2) : "—"}
            </dd>
            <dt>输出契约</dt>
            <dd className="mono max-h-40 min-w-0 overflow-auto break-all whitespace-pre-wrap">
              {item.output_schema ? JSON.stringify(item.output_schema, null, 2) : "—"}
            </dd>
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

interface OperatorForm {
  operator_id: string;
  version: string;
  name: string;
  dims: string[];
  entrypoint: string;
  image_ref: string;
  resource_class: string;
  needs_gpu: boolean;
  timeout_seconds: string;
}

const EMPTY_FORM: OperatorForm = {
  operator_id: "",
  version: "1.0.0",
  name: "",
  dims: ["TRU"],
  entrypoint: "",
  image_ref: "",
  resource_class: "cpu",
  needs_gpu: false,
  timeout_seconds: "900",
};

function CreateDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateOperator();
  const [form, setForm] = useState<OperatorForm>(EMPTY_FORM);
  const set = <K extends keyof OperatorForm>(key: K, value: OperatorForm[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const submit = () => {
    if (!form.operator_id.trim() || !form.name.trim() || !form.entrypoint.trim()) {
      toast.error("算子标识、名称与入口必填");
      return;
    }
    if (form.dims.length === 0) {
      toast.error("至少选择一个适用维度");
      return;
    }
    create.mutate(
      {
        operator_id: form.operator_id.trim(),
        version: form.version.trim() || "1.0.0",
        name: form.name.trim(),
        dim_scope: form.dims,
        entrypoint: form.entrypoint.trim(),
        image_ref: form.image_ref.trim() || undefined,
        resource_class: form.resource_class,
        needs_gpu: form.needs_gpu,
        timeout_seconds: Number(form.timeout_seconds) || 900,
      },
      {
        onSuccess: () => {
          toast.success("算子草稿已登记");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-new-op">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-new-op">
            注册算子
          </div>
          <div className="dialog-description">登记后为草稿；启用/灰度需 mateval:approve 权限。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">算子标识 *</span>
              <input className="input w-full mono" placeholder="tru-lineage-completeness" value={form.operator_id} onChange={(e) => set("operator_id", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">版本 *</span>
              <input className="input w-full" value={form.version} onChange={(e) => set("version", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">名称 *</span>
              <input className="input w-full" value={form.name} onChange={(e) => set("name", e.target.value)} />
            </label>
            <div className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">适用维度 *</span>
              <div className="flex flex-wrap gap-2">
                {DIMS.map((d) => {
                  const checked = form.dims.includes(d);
                  return (
                    <label key={d} className="flex items-center gap-1.5 text-[13px]">
                      <input
                        type="checkbox"
                        className="checkbox size-3.5"
                        checked={checked}
                        onChange={(e) =>
                          set("dims", e.target.checked ? [...form.dims, d] : form.dims.filter((x) => x !== d))
                        }
                      />
                      {dimLabel(d)}
                    </label>
                  );
                })}
              </div>
            </div>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">入口 *</span>
              <input className="input w-full mono" placeholder="mevops.tru.lineage:run" value={form.entrypoint} onChange={(e) => set("entrypoint", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">镜像引用</span>
              <input className="input w-full mono" placeholder="sha256:…" value={form.image_ref} onChange={(e) => set("image_ref", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">资源类型</span>
              <Select ariaLabel="资源类型" value={form.resource_class} onChange={(v) => set("resource_class", v)} options={RESOURCE_OPTIONS_FORM} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">超时（秒）</span>
              <input className="input w-full tabular-nums" value={form.timeout_seconds} onChange={(e) => set("timeout_seconds", e.target.value)} />
            </label>
            <label className="flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" className="checkbox size-3.5" checked={form.needs_gpu} onChange={(e) => set("needs_gpu", e.target.checked)} />
              需要 GPU
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            <Plus className="size-3.5" />
            {create.isPending ? "登记中…" : "登记算子"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ConfigOperators() {
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [dim, setDim] = useState("");
  const [resource, setResource] = useState("");
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [detail, setDetail] = useState<OperatorItem | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const query = useOperators({
    page,
    pageSize: PAGE_SIZE,
    dim: dim || undefined,
    status: status || undefined,
    operatorId: appliedKeyword || undefined,
  });
  const action = useOperatorAction();
  const stats = useOperatorStats();
  const rows = (query.data?.items ?? []).filter((row) => !resource || row.resource_class === resource);
  const total = query.data?.total ?? 0;
  const byStatus = stats.data?.by_status ?? {};
  const operatorSummary = [
    `共 ${fmtNum(stats.data?.all ?? total)} 个版本`,
    `启用 ${fmtNum(byStatus.active ?? 0)}`,
    `灰度 ${fmtNum(byStatus.gray ?? 0)}`,
    `草稿 ${fmtNum(byStatus.draft ?? 0)}`,
    `已退役 ${fmtNum(byStatus.retired ?? 0)}`,
  ].join(" · ");

  const exportOperators = () => {
    const params = new URLSearchParams();
    if (dim) params.set("dim", dim);
    if (status) params.set("status", status);
    if (appliedKeyword) params.set("operator_id", appliedKeyword);
    const queryString = params.toString();
    void apiDownload(`${API_BASE}/operators/export${queryString ? `?${queryString}` : ""}`, "operators.csv")
      .then(() => toast.success("算子清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const runAction = (row: OperatorItem, act: "activate" | "gray" | "retire") => {
    let grayPercent: number | undefined;
    if (act === "gray") {
      const raw = window.prompt("灰度比例（0–100）", "10");
      if (raw === null) return;
      grayPercent = Number(raw);
      if (Number.isNaN(grayPercent) || grayPercent < 0 || grayPercent > 100) {
        toast.error("灰度比例须为 0–100");
        return;
      }
    }
    action.mutate(
      { action: act, operatorId: row.operator_id, version: row.version, grayPercent },
      {
        onSuccess: () => toast.success("算子状态已更新"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "操作失败"),
      },
    );
  };

  const columns: DataColumn<OperatorItem>[] = [
    {
      key: "operator",
      header: "算子",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[180px]">
          <button type="button" className="mono text-left text-[12px] font-medium hover:text-main-600" onClick={() => setDetail(row)}>
            {row.operator_id}
          </button>
          <div className="text-[11px] text-muted-foreground">{row.name}</div>
        </div>
      ),
    },
    { key: "version", header: "版本", render: (row) => <span className="tabular-nums">v{row.version}</span> },
    { key: "dims", header: "适用维度", render: (row) => (row.dim_scope ?? []).map((d) => <Pill key={d} tone="info">{d}</Pill>) },
    { key: "resource", header: "资源", render: (row) => `${row.resource_class ?? "cpu"}${row.needs_gpu ? " · GPU" : ""}` },
    { key: "entrypoint", header: "入口", render: (row) => <span className="mono text-[12px]">{row.entrypoint ?? "—"}</span> },
    {
      key: "image",
      header: "镜像 digest",
      render: (row) => (
        <span className="inline-flex items-center gap-1">
          <span className="mono text-[12px]" title={row.image_ref ?? ""}>
            {shortDigest(row.image_ref)}
          </span>
          {row.image_ref && (
            <button
              type="button"
              className="btn btn-ghost btn-icon-sm"
              aria-label="复制镜像 digest"
              onClick={() => {
                void navigator.clipboard?.writeText(row.image_ref ?? "");
                toast.success("已复制");
              }}
            >
              <Copy className="size-3.5" />
            </button>
          )}
        </span>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = STATUS_INFO[row.status ?? ""] ?? { label: row.status ?? "—", tone: "gray" as const };
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "gray",
      header: "灰度比例",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) =>
        row.gray_percent === null || row.gray_percent === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          `${row.gray_percent}%`
        ),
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
            查看契约
          </button>
          {row.status !== "retired" && row.status !== "active" && can("mateval:approve") && (
            <button type="button" className="btn btn-ghost btn-text" disabled={action.isPending} onClick={() => runAction(row, "activate")}>
              启用
            </button>
          )}
          {row.status !== "retired" && row.status !== "gray" && can("mateval:approve") && (
            <button type="button" className="btn btn-ghost btn-text" disabled={action.isPending} onClick={() => runAction(row, "gray")}>
              灰度
            </button>
          )}
          {row.status !== "retired" && can("mateval:approve") && (
            <button
              type="button"
              className="btn btn-ghost btn-text text-error-600"
              disabled={action.isPending}
              onClick={() => runAction(row, "retire")}
            >
              退役
            </button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Blocks}
        title="算子"
        subtitle="规则治理 / 评价算子的注册、灰度发布与契约"
        actions={
          <>
            <Pill tone="main">共 {total} 个版本</Pill>
            {can("mateval:config") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
                <Plus />
                注册算子
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">维度：</span>
          <Select ariaLabel="适用维度" value={dim} onChange={(v) => { setDim(v); setPage(1); }} options={DIM_OPTIONS} width="w-[130px]" />
          <span className="text-[13px] text-muted-foreground">资源：</span>
          <Select ariaLabel="资源类型" value={resource} onChange={setResource} options={RESOURCE_OPTIONS} width="w-[110px]" />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="算子状态" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={STATUS_OPTIONS} width="w-[110px]" />
          <input
            className="input w-[220px]"
            placeholder="算子标识"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setAppliedKeyword(keyword.trim());
                setPage(1);
              }
            }}
          />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setAppliedKeyword(keyword.trim());
              setPage(1);
            }}
          >
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setDim("");
              setResource("");
              setStatus("");
              setKeyword("");
              setAppliedKeyword("");
              setPage(1);
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          算子以镜像 digest 锁定；同一标识可多版本并存，灰度按评价任务 ID 哈希分流，命中灰度的任务使用新版本并留存证。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">算子</div>
          <span className="text-[12px] text-muted-foreground">
            {operatorSummary} · 本页 {rows.length} 条
          </span>
          <span className="flex-1" />
          <button type="button" className="btn btn-outline btn-sm" onClick={exportOperators}>
            <Download />
            导出清单
          </button>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => `${row.operator_id}@${row.version}`}
          empty={
            query.isError ? (
              <EmptyState icon={Blocks} title="算子加载失败" hint={query.error instanceof Error ? query.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={Blocks} title="暂无算子" hint="点击右上角注册算子" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {detail && <ContractDialog item={detail} onClose={() => setDetail(null)} />}
      {createOpen && <CreateDialog onClose={() => setCreateOpen(false)} />}
    </div>
  );
}
