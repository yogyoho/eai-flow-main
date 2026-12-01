/**
 * 数据集列表（照原型 datasets.html 区块标记）。
 *
 * GET /api/v1/trace/datasets?page&page_size&keyword&node_id&domain&data_class。
 * 「发起评价」弹窗 POST /api/v1/eval/tasks，成功跳任务详情。
 */
import { Database, Download, LayoutGrid, List, Plus, Search } from "lucide-react";
import { useState } from "react";
import type { ChangeEvent } from "react";
import { toast } from "sonner";
import { useNavigate } from "react-router-dom";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import type { PillTone } from "@/lib/format";
import { API_BASE, apiDownload } from "@/lib/api";
import { EvaluateDialog } from "@/components/mev/evaluate-dialog";
import type { DatasetItem } from "@/queries/datasets";
import { useDatasetStats, useDatasets, useRegisterDataset } from "@/queries/datasets";
import { useDictItems } from "@/queries/dict";
import { useNodes } from "@/queries/ops";
import { dataClassInfo, domainLabel, fmtConf, fmtDateTime, fmtNum } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";

const PAGE_SIZE = 15;
type ViewMode = "table" | "cards";

const EVAL_TABS = [
  { value: "", label: "全部" },
  { value: "evaluated", label: "已评价" },
  { value: "evaluating", label: "评价中" },
  { value: "pending_evidence", label: "待补证" },
  { value: "unevaluated", label: "未评价" },
];

export function Datasets() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [keywordInput, setKeywordInput] = useState("");
  const [nodeInput, setNodeInput] = useState("");
  const [domain, setDomain] = useState("");
  const [dataClass, setDataClass] = useState("");
  const [applied, setApplied] = useState({ keyword: "", nodeId: "", domain: "", dataClass: "" });
  const [evaluateOpen, setEvaluateOpen] = useState(false);
  const [evaluateTarget, setEvaluateTarget] = useState<DatasetItem | null>(null);
  const [view, setView] = useState<ViewMode>("table");
  const [evalStatus, setEvalStatus] = useState("");
  const [registerOpen, setRegisterOpen] = useState(false);

  // 领域 / 分级选项与中文名来自数据字典（单表分类字典；code 兼容既有枚举值）
  const domainDict = useDictItems("domain");
  const classDict = useDictItems("data_class");
  const domainOptions = [
    { value: "", label: "全部领域" },
    ...(domainDict.data?.items ?? []).map((i) => ({ value: i.item_code, label: i.item_label })),
  ];
  const dataClassOptions = [
    { value: "", label: "全部分级" },
    ...(classDict.data?.items ?? []).map((i) => ({ value: i.item_code, label: i.item_label })),
  ];
  const domainLabels = new Map((domainDict.data?.items ?? []).map((i) => [i.item_code, i.item_label]));
  const classLabels = new Map((classDict.data?.items ?? []).map((i) => [i.item_code, i.item_label]));
  const showDomain = (code: string | null | undefined) => {
    if (!code) return "—";
    return domainLabels.get(code) ?? domainLabel(code);
  };
  const showClass = (code: string | null | undefined) => {
    if (!code) return { label: "—", tone: "gray" as const };
    const label = classLabels.get(code) ?? dataClassInfo(code).label;
    return { label, tone: dataClassInfo(code).tone };
  };

  const query = useDatasets({
    page,
    pageSize: PAGE_SIZE,
    keyword: applied.keyword,
    nodeId: applied.nodeId,
    domain: applied.domain,
    dataClass: applied.dataClass,
    evalStatus,
  });
  const stats = useDatasetStats();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const statsCount: Record<string, number | undefined> = {
    "": stats.data?.all,
    evaluated: stats.data?.evaluated,
    evaluating: stats.data?.evaluating,
    pending_evidence: stats.data?.pending_evidence,
    unevaluated: stats.data?.unevaluated,
  };

  const exportList = () => {
    void apiDownload(`${API_BASE}/trace/datasets/export`, "datasets.csv", {
      keyword: applied.keyword,
      node_id: applied.nodeId,
      domain: applied.domain,
      data_class: applied.dataClass,
      eval_status: evalStatus,
    })
      .then(() => toast.success("数据集清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const applyFilters = () => {
    setPage(1);
    setApplied({ keyword: keywordInput.trim(), nodeId: nodeInput.trim(), domain, dataClass });
  };

  const resetFilters = () => {
    setKeywordInput("");
    setNodeInput("");
    setDomain("");
    setDataClass("");
    setPage(1);
    setApplied({ keyword: "", nodeId: "", domain: "", dataClass: "" });
  };

  const openEvaluate = (dataset: DatasetItem | null) => {
    setEvaluateTarget(dataset);
    setEvaluateOpen(true);
  };

  const columns: DataColumn<DatasetItem>[] = [
    {
      key: "title",
      header: "数据集",
      className: "px-3 py-2 align-middle whitespace-nowrap",
      render: (row) => (
        <div>
          <div className="font-medium">{row.title}</div>
          <div className="mono text-gray-500">{row.dataset_id}</div>
        </div>
      ),
    },
    { key: "node", header: "节点", render: (row) => row.node_name ?? row.node_id ?? "—" },
    { key: "domain", header: "领域", render: (row) => showDomain(row.domain) },
    {
      key: "class",
      header: "分级",
      render: (row) => {
        const info = showClass(row.data_class);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    { key: "version", header: "版本", render: (row) => row.current_version_no ?? "—" },
    {
      key: "records",
      header: "记录数",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row) => fmtNum(row.record_count),
    },
    {
      key: "grade",
      header: "等级",
      render: (row) =>
        row.grade ? (
          <GradeBadge grade={row.limited ? "limited" : row.grade} />
        ) : (
          <Pill tone="gray">未评价</Pill>
        ),
    },
    {
      key: "confidence",
      header: "置信度",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row) =>
        row.confidence === null || row.confidence === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          fmtConf(row.confidence)
        ),
    },
    {
      key: "updated",
      header: "更新时间",
      className: "px-3 py-2 tabular-nums text-muted-foreground",
      render: (row) => fmtDateTime(row.updated_at),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => openEvaluate(row)}>
            评价
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={() => void navigate("/trace/lineage")}>
            血缘
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text"
            onClick={() => void navigate(`/datasets/${row.dataset_id}`)}
          >
            详情
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      {/* 页头 */}
      <PageHeader
        icon={Database}
        title="数据集"
        subtitle="可信度评价 / 已注册的数据集、版本与评价状态"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportList}>
              <Download />
              导出清单
            </button>
            {can("mateval:trace") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setRegisterOpen(true)}>
                <Plus />
                注册数据集
              </button>
            )}
          </>
        }
      />

      {/* 统计条（全量口径：/trace/datasets/stats） */}
      <StatRow>
        <StatCard icon={Database} tone="gray" label="全部数据集" value={fmtNum(stats.data?.all)} />
        <StatCard icon={Database} tone="ok" label="已评价" value={fmtNum(stats.data?.evaluated)} />
        <StatCard icon={Database} tone="info" label="评价中" value={fmtNum(stats.data?.evaluating)} />
        <StatCard icon={Database} tone="warn" label="待补证" value={fmtNum(stats.data?.pending_evidence)} />
        <StatCard icon={Database} tone="gray" label="未评价" value={fmtNum(stats.data?.unevaluated)} />
      </StatRow>

      {/* 筛选卡 */}
      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">节点：</span>
          <input
            className="input w-[160px]"
            placeholder="节点标识（如 node01）"
            value={nodeInput}
            onChange={(e) => setNodeInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && applyFilters()}
          />
          <span className="text-[13px] text-muted-foreground">领域：</span>
          <Select
            ariaLabel="领域"
            value={domain}
            onChange={setDomain}
            options={domainOptions}
            width="w-[140px]"
            placeholder="全部领域"
          />
          <span className="text-[13px] text-muted-foreground">分级：</span>
          <Select
            ariaLabel="分级"
            value={dataClass}
            onChange={setDataClass}
            options={dataClassOptions}
            width="w-[130px]"
            placeholder="全部分级"
          />
          <input
            className="input w-[220px]"
            placeholder="名称 / 标识 / 指纹前缀"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && applyFilters()}
          />
          <button type="button" className="btn btn-primary h-8" onClick={applyFilters}>
            <Search className="size-3.5" />
            查询
          </button>
          <button type="button" className="btn btn-outline h-8" onClick={resetFilters}>
            重置
          </button>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-muted-foreground">
            指纹变化会生成新版本并触发复评；同指纹重复注册会被拒绝。
          </span>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" className="btn btn-outline btn-sm" onClick={exportList}>
              <Download />
              导出清单
            </button>
            {can("mateval:evaluate") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => openEvaluate(null)}>
                <Plus />
                批量评价
              </button>
            )}
          </div>
        </div>
      </div>

      {/* 列表卡：工具条 + 状态页签 + 表格 + 分页 */}
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">数据集</div>
          <span className="text-[12px] text-muted-foreground">共 {fmtNum(total)} 条</span>
          <span className="flex-1" />
          <div className="flex rounded-md border border-border p-0.5">
            <button
              type="button"
              className={`btn btn-xs h-6 px-2 text-[12px] ${view === "table" ? "btn-primary" : "btn-ghost"}`}
              onClick={() => setView("table")}
            >
              <List />
              表格
            </button>
            <button
              type="button"
              className={`btn btn-xs h-6 px-2 text-[12px] ${view === "cards" ? "btn-primary" : "btn-ghost"}`}
              onClick={() => setView("cards")}
            >
              <LayoutGrid />
              卡片
            </button>
          </div>
        </div>
        <div className="flex flex-wrap items-center border-b border-border px-3">
          {EVAL_TABS.map((item) => {
            const on = evalStatus === item.value;
            const count = statsCount[item.value];
            return (
              <button
                key={item.value}
                type="button"
                onClick={() => {
                  setEvalStatus(item.value);
                  setPage(1);
                }}
                className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                  on
                    ? "border-main-600 font-semibold text-main-600"
                    : "border-transparent text-muted-foreground hover:text-foreground"
                }`}
              >
                {item.label}
                {count !== undefined && (
                  <span
                    className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                      on ? "bg-main-50 text-main-600" : "bg-gray-100 text-gray-500"
                    }`}
                  >
                    {fmtNum(count)}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {view === "table" ? (
          <DataTable
            columns={columns}
            rows={rows}
            loading={query.isLoading}
            rowKey={(row) => row.dataset_id}
            empty={
              query.isError ? (
                <EmptyState
                  icon={Database}
                  title="数据集加载失败"
                  hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
                />
              ) : (
                <EmptyState icon={Database} title="暂无数据集" hint="调整筛选条件，或从数据集成平台推送注册" />
              )
            }
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
          />
        ) : (
          <>
            <DatasetCards
              rows={rows}
              loading={query.isLoading}
              hasError={query.isError}
              showDomain={showDomain}
              showClass={showClass}
              onOpenEvaluate={(row) => openEvaluate(row)}
              onOpenDetail={(row) => navigate(`/datasets/${row.dataset_id}`)}
            />
            <div className="border-t border-border px-4 py-2.5">
              <TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />
            </div>
          </>
        )}
      </div>

      {/* 发起评价弹窗 */}
      <EvaluateDialog
        open={evaluateOpen}
        onOpenChange={setEvaluateOpen}
        dataset={evaluateTarget}
        candidates={rows}
      />
      {registerOpen && <RegisterDatasetDialog onClose={() => setRegisterOpen(false)} />}
    </div>
  );
}

/** 注册数据集弹窗（POST /trace/datasets；标识由系统签发，指纹重复会被拒绝）。 */
function RegisterDatasetDialog({ onClose }: { onClose: () => void }) {
  const mutation = useRegisterDataset();
  const nodes = useNodes({ page: 1, pageSize: 100 });
  const domainDict = useDictItems("domain");
  const classDict = useDictItems("data_class");
  const [form, setForm] = useState({
    node_id: "",
    domain: "",
    title: "",
    template_ref: "",
    data_class: "internal",
    fingerprint: "",
    license: "",
    record_count: "",
    change_note: "",
  });
  const set = (key: keyof typeof form) => (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const nodeOptions = [
    { value: "", label: "选择节点" },
    ...(nodes.data?.items ?? []).map((n) => ({ value: n.node_id, label: n.name ?? n.node_id })),
  ];
  const domainOptions = [
    { value: "", label: "选择领域" },
    ...(domainDict.data?.items ?? []).map((i) => ({ value: i.item_code, label: i.item_label })),
  ];
  const classOptions = [
    ...(classDict.data?.items ?? []).map((i) => ({ value: i.item_code, label: i.item_label })),
    ...(classDict.data?.items?.length ? [] : [
      { value: "public", label: "公开" },
      { value: "internal", label: "内部" },
      { value: "high_value", label: "高值" },
    ]),
  ];

  const submit = () => {
    if (!form.node_id) return toast.error("请选择节点");
    if (!form.domain) return toast.error("请选择领域");
    if (!/^sha256:[0-9a-f]{64}$/.test(form.fingerprint.trim())) {
      return toast.error("指纹需为 sha256: 加 64 位小写十六进制");
    }
    mutation.mutate(
      {
        node_id: form.node_id,
        domain: form.domain,
        title: form.title.trim() || null,
        template_ref: form.template_ref.trim() || null,
        data_class: form.data_class as "public" | "internal" | "high_value",
        fingerprint: form.fingerprint.trim(),
        license: form.license.trim() || null,
        record_count: form.record_count.trim() ? Number(form.record_count) : null,
        change_note: form.change_note.trim() || null,
      },
      {
        onSuccess: () => {
          toast.success("数据集已注册，标识已签发");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "注册失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-register-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-register-title">
            注册数据集
          </div>
          <div className="dialog-description">
            标识由系统按 urn:mat:ds:&lt;节点&gt;:&lt;领域&gt;:&lt;序号&gt; 签发；指纹重复会被拒绝。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <div className="label text-[13px]">节点</div>
              <Select
                ariaLabel="节点"
                value={form.node_id}
                onChange={(v) => setForm((prev) => ({ ...prev, node_id: v }))}
                options={nodeOptions}
                width="w-full"
                placeholder="选择节点"
              />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">领域</div>
              <Select
                ariaLabel="领域"
                value={form.domain}
                onChange={(v) => setForm((prev) => ({ ...prev, domain: v }))}
                options={domainOptions}
                width="w-full"
                placeholder="选择领域"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">名称</div>
            <input className="input" placeholder="数据集名称" value={form.title} onChange={set("title")} />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <div className="label text-[13px]">模板标识（课题 2）</div>
              <input
                className="input mono"
                placeholder="mat.steel.tpl.mechanical@1.2.0"
                value={form.template_ref}
                onChange={set("template_ref")}
              />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">数据分级</div>
              <Select
                ariaLabel="数据分级"
                value={form.data_class}
                onChange={(v) => setForm((prev) => ({ ...prev, data_class: v }))}
                options={classOptions}
                width="w-full"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">数据指纹</div>
            <input
              className="input mono"
              placeholder="sha256:…"
              value={form.fingerprint}
              onChange={set("fingerprint")}
            />
            <div className="text-[11px] text-muted-foreground">
              高值数据只登记指纹与元数据，不接收明细文件；指纹须为 sha256: 加 64 位十六进制。
            </div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <div className="label text-[13px]">记录数</div>
              <input
                className="input tabular-nums"
                inputMode="numeric"
                placeholder="可选"
                value={form.record_count}
                onChange={set("record_count")}
              />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">许可</div>
              <input
                className="input"
                placeholder="如 CC BY 4.0 / 内部授权 / 受限"
                value={form.license}
                onChange={set("license")}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">变更说明</div>
            <textarea
              className="textarea h-16 w-full text-[13px]"
              placeholder="来源、采集批次或处理说明"
              value={form.change_note}
              onChange={set("change_note")}
            />
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={mutation.isPending} onClick={submit}>
            {mutation.isPending ? "注册中…" : "确定"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** 卡片视图：数据集概览卡（原型 datasets.html 卡片模式）。 */
function DatasetCards({
  rows,
  loading,
  hasError,
  showDomain,
  showClass,
  onOpenEvaluate,
  onOpenDetail,
}: {
  rows: DatasetItem[];
  loading: boolean;
  hasError: boolean;
  showDomain: (code: string | null | undefined) => string;
  showClass: (code: string | null | undefined) => { label: string; tone: PillTone };
  onOpenEvaluate: (row: DatasetItem) => void;
  onOpenDetail: (row: DatasetItem) => void;
}) {
  const { can } = usePermissions();
  if (loading) {
    return (
      <div className="p-4">
        <div className="text-[13px] text-muted-foreground">加载中…</div>
      </div>
    );
  }
  if (rows.length === 0) {
    return (
      <div className="p-4">
        <EmptyState
          icon={Database}
          title={hasError ? "数据集加载失败" : "暂无数据集"}
          hint={hasError ? "请稍后重试" : "调整筛选条件，或从数据集成平台推送注册"}
        />
      </div>
    );
  }
  return (
    <div className="grid grid-cols-1 gap-3 p-4 md:grid-cols-2 xl:grid-cols-3">
      {rows.map((row) => {
        const cls = showClass(row.data_class);
        return (
          <div
            key={row.dataset_id}
            className="flex flex-col rounded-lg border border-border bg-card p-4 transition-shadow hover:shadow-sm"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <button
                  type="button"
                  className="block truncate text-left text-[14px] font-semibold hover:text-main-700"
                  title={row.title}
                  onClick={() => onOpenDetail(row)}
                >
                  {row.title}
                </button>
                <div className="mono mt-0.5 truncate text-[11.5px] text-gray-500">{row.dataset_id}</div>
              </div>
              <Pill tone={cls.tone}>{cls.label}</Pill>
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[12.5px]">
              <div className="flex justify-between gap-2">
                <dt className="text-muted-foreground">节点</dt>
                <dd className="truncate">{row.node_name ?? row.node_id ?? "—"}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted-foreground">领域</dt>
                <dd className="truncate">{showDomain(row.domain)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted-foreground">版本</dt>
                <dd className="tabular-nums">{row.current_version_no ?? "—"}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted-foreground">记录数</dt>
                <dd className="tabular-nums">{fmtNum(row.record_count)}</dd>
              </div>
            </dl>
            <div className="mt-3 flex items-center justify-between gap-2 border-t border-border pt-3">
              <div className="flex items-center gap-2">
                {row.grade ? (
                  <GradeBadge grade={row.limited ? "limited" : row.grade} />
                ) : (
                  <Pill tone="gray">未评价</Pill>
                )}
                <span className="text-[12px] text-muted-foreground">
                  置信度 {row.confidence === null || row.confidence === undefined ? "—" : fmtConf(row.confidence)}
                </span>
              </div>
              {can("mateval:evaluate") && (
                <button
                  type="button"
                  className="btn btn-outline btn-xs h-6 px-2 text-[12px]"
                  onClick={() => onOpenEvaluate(row)}
                >
                  <Plus className="size-3" />
                  发起评价
                </button>
              )}
            </div>
            <div className="mt-2 text-[11.5px] tabular-nums text-muted-foreground">
              更新于 {fmtDateTime(row.updated_at)}
            </div>
          </div>
        );
      })}
    </div>
  );
}
