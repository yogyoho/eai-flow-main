/**
 * 数据字典管理（通用分类字典：单表多类目，见 backend app/modules/dictitems）。
 *
 * - 左侧分类树（DICT_TYPES 常量目录），右侧该分类的项表格；
 * - 支持 新增 / 编辑（中文显示名、排序、备注）/ 启停 / 删除；
 * - 业务表存 item_code（与既有枚举兼容），展示层取 item_label 中文。
 */
import { LayoutList, Pencil, Plus, Power, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import {
  createDictItem,
  deleteDictItem,
  updateDictItem,
  useDictItems,
  useInvalidateDictItems,
} from "@/queries/dict";
import type { DictItem, DictTypeEntry } from "@/queries/dict";
import { fmtDateTime } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";

export function DictItems() {
  const [activeType, setActiveType] = useState<string>("");
  const [includeDisabled, setIncludeDisabled] = useState(true);
  const query = useDictItems(activeType || undefined, includeDisabled);
  const invalidate = useInvalidateDictItems();

  const types: Array<DictTypeEntry & { count: number }> = useMemo(() => {
    const all = query.data?.types ?? [];
    const counts = new Map<string, number>();
    for (const item of query.data?.items ?? []) counts.set(item.dict_type, (counts.get(item.dict_type) ?? 0) + 1);
    return all.map((t) => ({ ...t, count: counts.get(t.type) ?? -1 }));
  }, [query.data, includeDisabled]);

  // 分类树计数始终展示全量（含停用项）
  const allQuery = useDictItems(undefined, true);
  const countsAll = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of allQuery.data?.items ?? []) counts.set(item.dict_type, (counts.get(item.dict_type) ?? 0) + 1);
    return counts;
  }, [allQuery.data]);

  const items = query.data?.items ?? [];

  return (
    <div className="p-5">
      <PageHeader
        icon={LayoutList}
        title="数据字典"
        subtitle="可信度评价 / 领域、分级、等级、凭证类型、触发方式等枚举的统一中文目录"
      />

      <div className="flex gap-4">
        {/* 分类树 */}
        <div className="w-56 shrink-0 rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-[13px] font-semibold">
            <LayoutList className="size-4 text-main-600" />
            字典分类
          </div>
          <div className="p-1.5">
            <button
              type="button"
              onClick={() => setActiveType("")}
              className={`mb-1 flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                activeType === "" ? "bg-main-50 font-semibold text-main-700" : "text-gray-700 hover:bg-muted"
              }`}
            >
              全部分类
              <span className="text-[11px] tabular-nums text-muted-foreground">{countsAll.size}</span>
            </button>
            {(query.data?.types ?? []).map((t) => (
              <button
                key={t.type}
                type="button"
                onClick={() => setActiveType(t.type)}
                className={`flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                  activeType === t.type ? "bg-main-50 font-semibold text-main-700" : "text-gray-700 hover:bg-muted"
                }`}
              >
                {t.label}
                <span className="text-[11px] tabular-nums text-muted-foreground">{countsAll.get(t.type) ?? 0}</span>
              </button>
            ))}
          </div>
        </div>

        {/* 项表格 */}
        <div className="min-w-0 flex-1 overflow-hidden rounded-lg border border-border bg-card">
          <DictItemsPanel
            activeType={activeType}
            items={items}
            includeDisabled={includeDisabled}
            onToggleIncludeDisabled={() => setIncludeDisabled((v) => !v)}
            onChanged={invalidate}
          />
        </div>
      </div>
    </div>
  );
}

function DictItemsPanel({
  activeType,
  items,
  includeDisabled,
  onToggleIncludeDisabled,
  onChanged,
}: {
  activeType: string;
  items: DictItem[];
  includeDisabled: boolean;
  onToggleIncludeDisabled: () => void;
  onChanged: () => void;
}) {
  const { can } = usePermissions();
  const [editing, setEditing] = useState<DictItem | null>(null);
  const [creating, setCreating] = useState(false);
  const invalidate = onChanged;

  const columns: DataColumn<DictItem>[] = [
    {
      key: "code",
      header: "项代码",
      className: "px-3 py-2 whitespace-nowrap",
      render: (row) => <div className="mono">{row.item_code}</div>,
    },
    { key: "label", header: "中文名称", render: (row) => <span className="font-medium">{row.item_label}</span> },
    { key: "type", header: "分类", render: (row) => row.type_label ?? row.dict_type },
    { key: "sort", header: "排序", className: "tabular-nums", render: (row) => row.sort_no ?? 0 },
    {
      key: "status",
      header: "状态",
      render: (row) =>
        row.enabled ? <Pill tone="ok">启用</Pill> : <Pill tone="gray">停用</Pill>,
    },
    { key: "updated", header: "更新时间", className: "whitespace-nowrap", render: (row) => fmtDateTime(row.updated_at) ?? "—" },
    {
      key: "actions",
      header: "操作",
      render: (row) =>
        can("mateval:config") ? (
          <div className="flex items-center gap-1">
            <button
              type="button"
              title="编辑"
              className="btn btn-ghost btn-xs h-6 px-1.5"
              onClick={() => setEditing(row)}
            >
              <Pencil className="size-3.5" />
            </button>
            <button
              type="button"
              title={row.enabled ? "停用" : "启用"}
              className="btn btn-ghost btn-xs h-6 px-1.5"
              onClick={async () => {
                try {
                  await updateDictItem(row.dict_type, row.item_code, { enabled: !row.enabled });
                  toast.success(row.enabled ? "已停用" : "已启用");
                  invalidate();
                } catch (err) {
                  toast.error(err instanceof Error ? err.message : "操作失败");
                }
              }}
            >
              <Power className="size-3.5" />
            </button>
            <button
              type="button"
              title="删除"
              className="btn btn-ghost btn-xs h-6 px-1.5 text-red-600"
              onClick={async () => {
                if (!window.confirm(`删除字典项「${row.item_label}」（${row.dict_type}/${row.item_code}）？`)) return;
                try {
                  await deleteDictItem(row.dict_type, row.item_code);
                  toast.success("已删除");
                  invalidate();
                } catch (err) {
                  toast.error(err instanceof Error ? err.message : "删除失败");
                }
              }}
            >
              <Trash2 className="size-3.5" />
            </button>
          </div>
        ) : (
          <span className="text-[12px] text-muted-foreground">只读</span>
        ),
    },
  ];

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <div className="text-[13px] font-semibold">字典项</div>
        <span className="text-[12px] text-muted-foreground">
          {activeType ? `分类 ${activeType}` : "全部分类"} · 共 {items.length} 条
        </span>
        <span className="flex-1" />
        <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
          <input
            type="checkbox"
            checked={includeDisabled}
            onChange={onToggleIncludeDisabled}
            className="size-3.5 accent-main-600"
          />
          显示停用项
        </label>
        {can("mateval:config") && (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => {
              if (!activeType) {
                toast.info("请先在左侧选择一个字典分类再新增");
                return;
              }
              setCreating(true);
            }}
          >
            <Plus className="size-3.5" />
            新增字典项
          </button>
        )}
      </div>

      <DataTable
        columns={columns}
        rows={items}
        loading={false}
        rowKey={(row) => `${row.dict_type}:${row.item_code}`}
        empty={
          <EmptyState
            icon={LayoutList}
            title="暂无字典项"
            hint={activeType ? "点击右上角新增该分类的字典项" : "左侧选择分类后新增"}
          />
        }
      />
      <div className="border-t border-border px-4 py-2">
        <TablePagination page={1} pageSize={Math.max(1, items.length)} total={items.length} onPageChange={() => {}} />
      </div>

      {(creating || editing) && (
        <DictItemDialog
          mode={creating ? "create" : "edit"}
          defaults={{ dict_type: activeType }}
          item={editing}
          onClose={() => {
            setCreating(false);
            setEditing(null);
          }}
          onSaved={() => {
            setCreating(false);
            setEditing(null);
            invalidate();
          }}
        />
      )}
    </>
  );
}

function DictItemDialog({
  mode,
  item,
  defaults,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  item: DictItem | null;
  defaults: { dict_type: string };
  onClose: () => void;
  onSaved: () => void;
}) {
  const [dictType, setDictType] = useState(item?.dict_type ?? defaults.dict_type);
  const [code, setCode] = useState(item?.item_code ?? "");
  const [label, setLabel] = useState(item?.item_label ?? "");
  const [sortNo, setSortNo] = useState(String(item?.sort_no ?? 0));
  const [remark, setRemark] = useState(item?.remark ?? "");
  const [busy, setBusy] = useState(false);
  const types = useDictItems(undefined, true).data?.types ?? [];

  const save = async () => {
    if (!code.trim() || !label.trim()) {
      toast.error("项代码与中文名称必填");
      return;
    }
    setBusy(true);
    try {
      if (mode === "create") {
        await createDictItem({ dict_type: dictType, item_code: code.trim(), item_label: label.trim(), sort_no: Number(sortNo) || 0, remark: remark || undefined });
        toast.success("字典项已创建");
      } else if (item) {
        await updateDictItem(item.dict_type, item.item_code, {
          item_label: label.trim(),
          sort_no: Number(sortNo) || 0,
          remark: remark || undefined,
        });
        toast.success("字典项已更新");
      }
      onSaved();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div
        role="dialog"
        className="w-full max-w-md rounded-lg border border-border bg-card shadow-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="border-b border-border px-4 py-3 text-[14px] font-semibold">
          {mode === "create" ? "新增字典项" : "编辑字典项"}
        </div>
        <div className="space-y-3 p-4">
          <label className="block">
            <span className="mb-1 block text-[12px] text-muted-foreground">字典分类</span>
            <Select
              ariaLabel="字典分类"
              value={dictType}
              disabled={mode === "edit"}
              onChange={setDictType}
              options={types.map((t) => ({ value: t.type, label: `${t.label}（${t.type}）` }))}
              width="w-full"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-[12px] text-muted-foreground">项代码（业务存储值，创建后不可改）</span>
            <input
              value={code}
              disabled={mode === "edit"}
              placeholder="如 semiconductor"
              onChange={(e) => setCode(e.target.value)}
              className="mono h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-[13px] outline-none focus-visible:border-ring disabled:opacity-60"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-[12px] text-muted-foreground">中文名称（展示用）</span>
            <input
              value={label}
              placeholder="如 半导体材料"
              onChange={(e) => setLabel(e.target.value)}
              className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-[13px] outline-none focus-visible:border-ring"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-[12px] text-muted-foreground">排序号（小者在前）</span>
            <input
              type="number"
              value={sortNo}
              onChange={(e) => setSortNo(e.target.value)}
              className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-[13px] tabular-nums outline-none focus-visible:border-ring"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-[12px] text-muted-foreground">备注</span>
            <input
              value={remark}
              onChange={(e) => setRemark(e.target.value)}
              className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-[13px] outline-none focus-visible:border-ring"
            />
          </label>
        </div>
        <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
          <button type="button" className="btn btn-outline btn-sm" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={save}>
            {busy ? "保存中…" : "保存"}
          </button>
        </div>
      </div>
    </div>
  );
}
