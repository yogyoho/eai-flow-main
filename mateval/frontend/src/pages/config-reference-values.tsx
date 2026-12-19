/**
 * 参考值库（照原型 config-reference-values.html）。
 *
 * GET/POST/PUT/DELETE /api/mateval/rel/reference-values
 *
 * REL-02 参考值偏差按数据集登记时锁定的参考值版本比对；单位按换算表归一后入库。
 */
import { BookOpen, Download, Pencil, Plus, Search, Trash2, Upload, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtNum } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDictItems } from "@/queries/dict";
import {
  useBatchImportReferenceValues,
  useCreateReferenceValue,
  useDeleteReferenceValue,
  useReferenceValues,
  useReferenceValueStats,
  useUpdateReferenceValue,
} from "@/queries/refs";
import type { ReferenceValueItem } from "@/queries/refs";

const PAGE_SIZE = 20;

const SOURCE_TYPES = [
  { value: "standard", label: "标准" },
  { value: "handbook", label: "手册" },
  { value: "cert_ref_material", label: "标准物质" },
  { value: "literature", label: "文献" },
];
const SOURCE_LABELS = new Map(SOURCE_TYPES.map((s) => [s.value, s.label]));
const SOURCE_OPTIONS = [{ value: "", label: "全部来源" }, ...SOURCE_TYPES];

function conditionsText(conditions: Record<string, unknown> | null | undefined): string {
  if (!conditions || Object.keys(conditions).length === 0) return "—";
  return Object.entries(conditions)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join(" · ");
}

interface RefForm {
  domain: string;
  material_system: string;
  property: string;
  value: string;
  uncertainty: string;
  unit: string;
  conditions: string;
  template_field: string;
  source_type: string;
  source_ref: string;
  valid_from: string;
  valid_to: string;
}

const EMPTY_FORM: RefForm = {
  domain: "frontier",
  material_system: "",
  property: "",
  value: "",
  uncertainty: "",
  unit: "",
  conditions: "{}",
  template_field: "",
  source_type: "standard",
  source_ref: "",
  valid_from: "",
  valid_to: "",
};

function parseConditions(raw: string): Record<string, unknown> | null {
  if (!raw.trim()) return {};
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

function RefDialog({
  editing,
  domains,
  onClose,
}: {
  editing: ReferenceValueItem | null;
  domains: Array<{ code: string; label: string }>;
  onClose: () => void;
}) {
  const create = useCreateReferenceValue();
  const update = useUpdateReferenceValue();
  const [form, setForm] = useState<RefForm>(
    editing
      ? {
          domain: editing.domain,
          material_system: editing.material_system,
          property: editing.property,
          value: String(editing.value ?? ""),
          uncertainty: editing.uncertainty === null || editing.uncertainty === undefined ? "" : String(editing.uncertainty),
          unit: editing.unit,
          conditions: JSON.stringify(editing.conditions ?? {}, null, 0),
          template_field: editing.template_field ?? "",
          source_type: editing.source_type,
          source_ref: editing.source_ref,
          valid_from: editing.valid_from ?? "",
          valid_to: editing.valid_to ?? "",
        }
      : EMPTY_FORM,
  );
  const set = <K extends keyof RefForm>(key: K, value: RefForm[K]) => setForm((prev) => ({ ...prev, [key]: value }));
  const pending = create.isPending || update.isPending;

  const submit = () => {
    if (!form.material_system.trim() || !form.property.trim() || !form.unit.trim() || !form.source_ref.trim()) {
      toast.error("材料体系、性能指标、单位与来源必填");
      return;
    }
    if (form.value.trim() === "" || Number.isNaN(Number(form.value))) {
      toast.error("参考值必须为数值");
      return;
    }
    const conditions = parseConditions(form.conditions);
    if (conditions === null) {
      toast.error("试验条件必须是 JSON 对象");
      return;
    }
    const uncertain = form.uncertainty.trim() === "" ? undefined : Number(form.uncertainty);
    if (uncertain !== undefined && Number.isNaN(uncertain)) {
      toast.error("不确定度必须为数值");
      return;
    }
    const success = () => {
      toast.success(editing ? "参考值已更新" : "参考值已入库");
      onClose();
    };
    const fail = (error: unknown) => toast.error(error instanceof Error ? error.message : "保存失败");

    if (editing) {
      update.mutate(
        {
          id: editing.id,
          value: Number(form.value),
          uncertainty: uncertain,
          unit: form.unit.trim(),
          conditions,
          template_field: form.template_field.trim() || undefined,
          source_type: form.source_type,
          source_ref: form.source_ref.trim(),
          valid_from: form.valid_from || undefined,
          valid_to: form.valid_to || undefined,
        },
        { onSuccess: success, onError: fail },
      );
    } else {
      create.mutate(
        {
          domain: form.domain,
          material_system: form.material_system.trim(),
          property: form.property.trim(),
          value: Number(form.value),
          uncertainty: uncertain,
          unit: form.unit.trim(),
          conditions,
          template_field: form.template_field.trim() || undefined,
          source_type: form.source_type,
          source_ref: form.source_ref.trim(),
          valid_from: form.valid_from || undefined,
          valid_to: form.valid_to || undefined,
        },
        { onSuccess: success, onError: fail },
      );
    }
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-ref-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-ref-title">
            {editing ? "编辑参考值" : "新增参考值"}
          </div>
          <div className="dialog-description">参考值变更须经审批；单位按换算表归一后入库。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">领域 *</span>
              <Select
                ariaLabel="领域"
                value={form.domain}
                onChange={(v) => set("domain", v)}
                options={domains.map((d) => ({ value: d.code, label: d.label }))}
                width="w-full"
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">材料体系 *</span>
              <input
                className="input w-full"
                placeholder="GH4169 高温合金"
                value={form.material_system}
                disabled={Boolean(editing)}
                onChange={(e) => set("material_system", e.target.value)}
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">性能指标 *</span>
              <input
                className="input w-full"
                placeholder="持久寿命"
                value={form.property}
                disabled={Boolean(editing)}
                onChange={(e) => set("property", e.target.value)}
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">参考值 *</span>
              <input className="input w-full tabular-nums" value={form.value} onChange={(e) => set("value", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">不确定度</span>
              <input className="input w-full tabular-nums" value={form.uncertainty} onChange={(e) => set("uncertainty", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">单位 *</span>
              <input className="input w-full" value={form.unit} onChange={(e) => set("unit", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">来源类型 *</span>
              <Select ariaLabel="来源类型" value={form.source_type} onChange={(v) => set("source_type", v)} options={SOURCE_TYPES} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">来源 *</span>
              <input className="input w-full" placeholder="GB/T 2039-2012" value={form.source_ref} onChange={(e) => set("source_ref", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">模板字段</span>
              <input className="input w-full mono" placeholder="stress_rupture.life_h" value={form.template_field} onChange={(e) => set("template_field", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">有效期起</span>
              <input type="date" className="input w-full" value={form.valid_from} onChange={(e) => set("valid_from", e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">有效期止</span>
              <input type="date" className="input w-full" value={form.valid_to} onChange={(e) => set("valid_to", e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">试验条件（JSON 对象）</span>
              <textarea
                className="input mono min-h-[72px] w-full"
                placeholder={'{"temperature":"980℃","stress":"120 MPa"}'}
                value={form.conditions}
                onChange={(e) => set("conditions", e.target.value)}
                spellCheck={false}
              />
            </label>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={pending} onClick={submit}>
            {pending ? "保存中…" : editing ? "保存修改" : "新增参考值"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

export function ConfigReferenceValues() {
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [domain, setDomain] = useState("");
  const [materialSystem, setMaterialSystem] = useState("");
  const [property, setProperty] = useState("");
  const [sourceType, setSourceType] = useState("");
  const [keywordInput, setKeywordInput] = useState("");
  const [applied, setApplied] = useState({ material: "", property: "", keyword: "" });
  const [editing, setEditing] = useState<ReferenceValueItem | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  const domains = useDictItems("domain");
  const query = useReferenceValues({
    page,
    pageSize: PAGE_SIZE,
    domain: domain || undefined,
    materialSystem: applied.material || undefined,
    property: applied.property || undefined,
    sourceType: sourceType || undefined,
    keyword: applied.keyword || undefined,
  });
  const stats = useReferenceValueStats();
  const remove = useDeleteReferenceValue();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const domainMap = new Map((domains.data?.items ?? []).map((d) => [d.item_code, d.item_label]));
  const propDict = useDictItems("ref_property");
  const propMap = new Map((propDict.data?.items ?? []).map((d) => [d.item_code, d.item_label]));

  const apply = () => {
    setApplied({ material: materialSystem.trim(), property: property.trim(), keyword: keywordInput.trim() });
    setPage(1);
  };

  const exportValues = () => {
    const params = new URLSearchParams();
    if (domain) params.set("domain", domain);
    if (applied.material) params.set("material_system", applied.material);
    if (applied.property) params.set("property", applied.property);
    if (sourceType) params.set("source_type", sourceType);
    if (applied.keyword) params.set("keyword", applied.keyword);
    const queryString = params.toString();
    void apiDownload(
      `${API_BASE}/rel/reference-values/export${queryString ? `?${queryString}` : ""}`,
      "reference-values.csv",
    )
      .then(() => toast.success("参考值清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const sourceSummary = SOURCE_TYPES.filter((item) => (stats.data?.by_source?.[item.value] ?? 0) > 0)
    .map((item) => `${item.label} ${fmtNum(stats.data?.by_source?.[item.value] ?? 0)}`)
    .join(" · ");

  const columns: DataColumn<ReferenceValueItem>[] = [
    { key: "domain", header: "领域", render: (row) => domainMap.get(row.domain) ?? row.domain },
    { key: "material", header: "材料体系", render: (row) => <span className="text-[12px]">{row.material_system}</span> },
    { key: "property", header: "性能指标", render: (row) => <span className="text-[12px]">{propMap.get(row.property) ?? row.property}</span> },
    {
      key: "value",
      header: "参考值",
      className: "px-3 py-2 tabular-nums",
      render: (row) => (
        <div>
          <div className="font-medium">{fmtNum(row.value)}</div>
          {row.uncertainty !== null && row.uncertainty !== undefined && (
            <div className="text-[11px] text-muted-foreground">± {fmtNum(row.uncertainty)}</div>
          )}
        </div>
      ),
    },
    { key: "unit", header: "单位", render: (row) => <span className="mono text-[12px]">{row.unit}</span> },
    {
      key: "conditions",
      header: "试验条件",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => <span className="block min-w-[140px] max-w-[220px] text-[12px]">{conditionsText(row.conditions)}</span>,
    },
    {
      key: "sourceType",
      header: "来源类型",
      render: (row) => <Pill tone="gray">{SOURCE_LABELS.get(row.source_type) ?? row.source_type}</Pill>,
    },
    { key: "source", header: "来源", render: (row) => <span className="text-[12px]">{row.source_ref}</span> },
    { key: "template", header: "模板字段", render: (row) => <span className="text-[12px] text-muted-foreground">{propMap.get(row.template_field ?? "") ?? row.template_field ?? "—"}</span> },
    {
      key: "valid",
      header: "有效期",
      render: (row) =>
        row.valid_from || row.valid_to ? (
          <span className="tabular-nums text-[11px]">
            {row.valid_from ?? "—"} ~ {row.valid_to ?? "—"}
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) =>
        can("mateval:config") ? (
          <div className="flex items-center justify-end gap-0.5">
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() => {
                setEditing(row);
                setDialogOpen(true);
              }}
            >
              <Pencil className="size-3.5" />
              编辑
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-text text-error-600"
              disabled={remove.isPending}
              onClick={() => {
                if (!window.confirm(`确认删除该参考值（${row.material_system} / ${row.property}）？`)) return;
                remove.mutate(row.id, {
                  onSuccess: () => toast.success("参考值已删除"),
                  onError: (error) => toast.error(error instanceof Error ? error.message : "删除失败"),
                });
              }}
            >
              <Trash2 className="size-3.5" />
              删除
            </button>
          </div>
        ) : (
          <span className="text-[12px] text-muted-foreground">只读</span>
        ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={BookOpen}
        title="参考值库"
        subtitle="规则治理 / 性能指标参考值、不确定度与来源"
        actions={
          can("mateval:config") ? (
            <>
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setImportOpen(true)}>
                <Upload />
                批量导入
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  setEditing(null);
                  setDialogOpen(true);
                }}
              >
                <Plus />
                新增参考值
              </button>
            </>
          ) : undefined
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">领域：</span>
          <Select
            ariaLabel="领域"
            value={domain}
            onChange={(v) => {
              setDomain(v);
              setPage(1);
            }}
            options={[{ value: "", label: "全部领域" }, ...(domains.data?.items ?? []).map((d) => ({ value: d.item_code, label: d.item_label }))]}
            width="w-[130px]"
          />
          <span className="text-[13px] text-muted-foreground">材料体系：</span>
          <input
            className="input w-[170px]"
            placeholder="全部材料体系"
            value={materialSystem}
            onChange={(e) => setMaterialSystem(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply();
            }}
          />
          <span className="text-[13px] text-muted-foreground">性能指标：</span>
          <input
            className="input w-[150px]"
            placeholder="全部性能指标"
            value={property}
            onChange={(e) => setProperty(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply();
            }}
          />
          <span className="text-[13px] text-muted-foreground">来源类型：</span>
          <Select
            ariaLabel="来源类型"
            value={sourceType}
            onChange={(v) => {
              setSourceType(v);
              setPage(1);
            }}
            options={SOURCE_OPTIONS}
            width="w-[110px]"
          />
          <input
            className="input w-[200px]"
            placeholder="标准号 / DOI / 模板字段"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply();
            }}
          />
          <button type="button" className="btn btn-primary h-8" onClick={apply}>
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setDomain("");
              setMaterialSystem("");
              setProperty("");
              setSourceType("");
              setKeywordInput("");
              setApplied({ material: "", property: "", keyword: "" });
              setPage(1);
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-muted-foreground">
            REL-02 参考值偏差按数据集登记时锁定的参考值版本比对；参考值变更须经审批，单位按换算表归一后入库。
          </span>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" className="btn btn-outline btn-sm" onClick={exportValues}>
              <Download />
              导出
            </button>
          </div>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">参考值</div>
          <span className="text-[12px] text-muted-foreground">
            共 {fmtNum(stats.data?.all ?? total)} 条{sourceSummary ? ` · ${sourceSummary}` : ""}
          </span>
          <span className="flex-1" />
          <span className="text-[11px] text-muted-foreground">
            最近入库 {fmtDateTime(stats.data?.updated_at)}
          </span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => String(row.id)}
          empty={
            query.isError ? (
              <EmptyState icon={BookOpen} title="参考值加载失败" hint={query.error instanceof Error ? query.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={BookOpen} title="暂无参考值" hint="点击右上角新增参考值，或按领域筛选" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {dialogOpen && (
        <RefDialog
          editing={editing}
          domains={(domains.data?.items ?? []).map((d) => ({ code: d.item_code, label: d.item_label }))}
          onClose={() => {
            setDialogOpen(false);
            setEditing(null);
          }}
        />
      )}
      {importOpen && <ImportDialog onClose={() => setImportOpen(false)} />}
    </div>
  );
}

const IMPORT_SAMPLE = `[
  {
    "domain": "frontier",
    "material_system": "GH4169 高温合金",
    "property": "持久寿命",
    "value": 32,
    "uncertainty": 2.1,
    "unit": "h",
    "conditions": { "temperature": "980℃", "stress": "120 MPa" },
    "template_field": "stress_rupture.life_h",
    "source_type": "standard",
    "source_ref": "GB/T 2039-2012"
  }
]`;

type ImportRow = {
  domain: string;
  material_system: string;
  property: string;
  value: number;
  uncertainty?: number;
  unit: string;
  conditions?: Record<string, unknown>;
  template_field?: string;
  source_type: string;
  source_ref: string;
  valid_from?: string;
  valid_to?: string;
};

/** 批量导入：粘贴 JSON 数组，逐行入库；重复与非法行按行回传原因，不阻塞其余行。 */
function ImportDialog({ onClose }: { onClose: () => void }) {
  const batch = useBatchImportReferenceValues();
  const [text, setText] = useState("");
  const [rejected, setRejected] = useState<Array<{ row: number; message?: string }>>([]);

  const submit = () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch {
      toast.error("内容不是合法 JSON");
      return;
    }
    if (!Array.isArray(parsed) || parsed.length === 0) {
      toast.error("需要一个非空的 JSON 数组");
      return;
    }
    if (parsed.length > 500) {
      toast.error("单次最多导入 500 条");
      return;
    }
    batch.mutate(parsed as ImportRow[], {
      onSuccess: (data) => {
        setRejected(data.rejected ?? []);
        if ((data.rejected ?? []).length === 0) {
          toast.success(`已导入 ${data.created} 条参考值`);
          onClose();
        } else {
          toast.warning(`已导入 ${data.created} 条，${data.rejected.length} 条被拒绝`);
        }
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "批量导入失败"),
    });
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-import-rv">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-import-rv">
            批量导入参考值
          </div>
          <div className="dialog-description">
            粘贴 JSON 数组，单次最多 500 条；同域/材料体系/指标/来源号/条件组合重复的行会被拒绝并列出。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <span className="label text-[13px]">JSON 数组</span>
              <button
                type="button"
                className="btn btn-ghost btn-text ml-auto"
                onClick={() => setText(IMPORT_SAMPLE)}
              >
                填入示例
              </button>
            </div>
            <textarea
              className="input mono min-h-[200px] w-full text-[12px]"
              placeholder={IMPORT_SAMPLE}
              value={text}
              onChange={(e) => setText(e.target.value)}
              spellCheck={false}
            />
          </div>
          {rejected.length > 0 && (
            <div className="rounded-lg border border-error-200 bg-error-50 p-3 text-[12px] text-error-800">
              <div className="mb-1 font-semibold">被拒绝的行</div>
              <ul className="space-y-1">
                {rejected.map((item) => (
                  <li key={item.row}>
                    第 {item.row} 行：{item.message ?? "校验失败"}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            关闭
          </button>
          <button type="button" className="btn btn-primary" disabled={batch.isPending} onClick={submit}>
            {batch.isPending ? "导入中…" : "开始导入"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}
