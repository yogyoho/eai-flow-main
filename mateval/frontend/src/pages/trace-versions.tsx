/**
 * 版本谱系（P-04，照 `docs/designs/mateval-hifi-v0.2/p-04-version-lineage.html`）。
 *
 * 数据源：`GET /api/v1/lineage/datasets/{id}/versions`（P0 新增独立路由）。
 * 约束：版本不可删除/不可跳号；页面只展示父子链、指纹与变更摘要，登记新版本
 * 调 `POST .../versions`，不在前端改写历史。
 */
import { Database, Download, GitBranch, GitCompare, History, Plus, RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDataset, useDatasets } from "@/queries/datasets";
import { useCreateDatasetVersion, useDatasetVersions } from "@/queries/lineage";
import type { DatasetVersionNode } from "@/queries/lineage";

const CHANGE_TYPES = [
  { value: "", label: "未设置" },
  { value: "append", label: "追加" },
  { value: "correct", label: "纠正" },
  { value: "reprocess", label: "重处理" },
  { value: "retract", label: "撤回" },
];

function shortHash(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 20 ? `${value.slice(0, 12)}…${value.slice(-6)}` : value;
}

function downloadVersions(datasetId: string, versions: DatasetVersionNode[]) {
  const header = ["version_no", "parent_version_no", "fingerprint", "hash_algo", "record_count", "size_bytes", "change_type", "change_summary", "proof_id", "created_at"];
  const rows = versions.map((v) => [
    v.version_no,
    v.parent_version_no ?? "",
    v.fingerprint,
    v.hash_algo ?? "",
    v.record_count ?? "",
    v.size_bytes ?? "",
    v.change_type ?? "",
    v.change_summary ?? "",
    v.proof_id ?? "",
    v.created_at ?? "",
  ]);
  const csv = [header, ...rows]
    .map((cols) => cols.map((cell) => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(","))
    .join("\r\n");
  const blob = new Blob([`\ufeff${csv}`], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `mateval-version-lineage-${datasetId.slice(-12)}.csv`;
  anchor.click();
  URL.revokeObjectURL(url);
}

function VersionRegisterDialog({
  datasetId,
  currentVersion,
  open,
  onClose,
  onCreated,
}: {
  datasetId: string;
  currentVersion?: number;
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const create = useCreateDatasetVersion(datasetId);
  const [fingerprint, setFingerprint] = useState("");
  const [summary, setSummary] = useState("");
  const [changeType, setChangeType] = useState("append");
  const [recordCount, setRecordCount] = useState("");
  const [sizeBytes, setSizeBytes] = useState("");
  const [proofId, setProofId] = useState("");
  const [error, setError] = useState("");

  if (!open) return null;

  const submit = () => {
    setError("");
    if (!/^sha256:[0-9a-f]{64}$/.test(fingerprint.trim())) {
      setError("指纹格式应为 sha256:<64 位小写十六进制>");
      return;
    }
    if (summary.trim().length < 10) {
      setError("变更摘要至少 10 个字符");
      return;
    }
    create.mutate(
      {
        parent_version_no: currentVersion ?? null,
        fingerprint: fingerprint.trim(),
        hash_algo: "sha256",
        change_summary: summary.trim(),
        change_type: changeType as "append" | "correct" | "reprocess" | "retract",
        record_count: recordCount ? Number(recordCount) : null,
        size_bytes: sizeBytes ? Number(sizeBytes) : null,
        proof_id: proofId.trim() || null,
      },
      {
        onSuccess: (version) => {
          toast.success(`版本 v${version.version_no} 已登记`);
          onCreated();
          onClose();
        },
        onError: (err) => setError(err instanceof Error ? err.message : "登记版本失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-new-version-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-new-version-title">
            登记新版本
          </div>
          <div className="dialog-description">
            当前 v{currentVersion ?? "—"} → v{(currentVersion ?? 0) + 1}；原版本保留可追溯，指纹重复会被拒绝。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="space-y-3">
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">新指纹</label>
              <input
                className="input mono w-full"
                placeholder="sha256:<64hex>"
                value={fingerprint}
                onChange={(event) => setFingerprint(event.target.value)}
              />
            </div>
            <div>
              <div className="mb-1 text-[12px] text-muted-foreground">变更类型</div>
              <Select ariaLabel="变更类型" value={changeType} onChange={setChangeType} options={CHANGE_TYPES} width="w-full" />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">变更摘要（≥10 字）</label>
              <textarea
                className="input h-24 w-full resize-none py-1.5"
                placeholder="说明本次变更的处理步骤、数据字段与影响范围"
                value={summary}
                onChange={(event) => setSummary(event.target.value)}
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[12px] text-muted-foreground">记录条数</label>
                <input
                  type="number"
                  min={0}
                  className="input w-full"
                  value={recordCount}
                  onChange={(event) => setRecordCount(event.target.value)}
                />
              </div>
              <div>
                <label className="mb-1 block text-[12px] text-muted-foreground">大小（字节）</label>
                <input
                  type="number"
                  min={0}
                  className="input w-full"
                  value={sizeBytes}
                  onChange={(event) => setSizeBytes(event.target.value)}
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">关联数据级存证 proof_id（可选）</label>
              <input
                className="input mono w-full"
                placeholder="pf-20261215-000001"
                value={proofId}
                onChange={(event) => setProofId(event.target.value)}
              />
            </div>
            <div className="text-[11px] leading-relaxed text-muted-foreground">
              版本号由服务端按 MAX+1 分配；`retract` 变更需要关联争议，P0 页面先按服务端错误提示处理。
            </div>
          </div>
          {error && <div className="mt-2 text-[12px] text-error-700">{error}</div>}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            {create.isPending ? "登记中…" : "登记版本"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function TraceVersions() {
  const [params] = useSearchParams();
  const { can, isAdmin } = usePermissions();
  const [datasetInput, setDatasetInput] = useState(params.get("dataset_id") ?? "");
  const [datasetId, setDatasetId] = useState(params.get("dataset_id") ?? "");
  const [baseNo, setBaseNo] = useState("");
  const [targetNo, setTargetNo] = useState("");
  const [registerOpen, setRegisterOpen] = useState(false);

  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const detail = useDataset(datasetId || undefined);
  const query = useDatasetVersions(datasetId || undefined);
  const versions = useMemo(() => {
    const items = [...(query.data?.items ?? [])];
    items.sort((a, b) => b.version_no - a.version_no);
    return items;
  }, [query.data?.items]);

  useEffect(() => {
    if (versions.length === 0) {
      setBaseNo("");
      setTargetNo("");
      return;
    }
    const current = query.data?.current_version_no ?? versions[0]!.version_no;
    const currentItem = versions.find((v) => v.version_no === current) ?? versions[0]!;
    if (!baseNo || !versions.some((v) => String(v.version_no) === baseNo)) {
      setBaseNo(String(current));
    }
    if (!targetNo || !versions.some((v) => String(v.version_no) === targetNo)) {
      const previous = versions.find((v) => v.version_no !== currentItem.version_no) ?? currentItem;
      setTargetNo(String(previous.version_no));
    }
  }, [baseNo, query.data?.current_version_no, targetNo, versions]);

  const currentVersionNo = query.data?.current_version_no ?? null;
  const current = versions.find((v) => v.version_no === currentVersionNo) ?? versions[0];
  const base = versions.find((v) => String(v.version_no) === baseNo);
  const target = versions.find((v) => String(v.version_no) === targetNo);
  const parentChainOk: boolean | null =
    versions.length === 0 ? null : versions.filter((v) => v.version_no !== 1).every((v) => v.parent_version_no != null);
  const firstVersion = versions[versions.length - 1];

  const versionOptions = [
    { value: "", label: "请选择版本" },
    ...versions.map((v) => ({ value: String(v.version_no), label: `v${v.version_no} · ${shortHash(v.fingerprint)}` })),
  ];

  const load = () => {
    const next = datasetInput.trim();
    setDatasetId(next);
    setBaseNo("");
    setTargetNo("");
  };

  const columns: DataColumn<DatasetVersionNode>[] = [
    {
      key: "version",
      header: "版本",
      render: (row) => (
        <div className="flex items-center gap-2">
          <Pill tone={row.version_no === currentVersionNo ? "main" : "gray"}>v{row.version_no}</Pill>
          {row.version_no === currentVersionNo && <Pill tone="ok">生效</Pill>}
          {row.version_no === 1 && <Pill tone="gray">首版</Pill>}
        </div>
      ),
    },
    {
      key: "fingerprint",
      header: "指纹",
      render: (row) => (
        <span className="mono text-[11px]" title={row.fingerprint}>
          {shortHash(row.fingerprint)}
        </span>
      ),
    },
    {
      key: "record_count",
      header: "样本条数",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtNum(row.record_count ?? 0),
    },
    {
      key: "change",
      header: "变更",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="max-w-[300px]">
          <div className="text-[12px]">{row.change_type ?? "—"}</div>
          <div className="truncate text-[11px] text-muted-foreground" title={row.change_summary ?? undefined}>
            {row.change_summary ?? "—"}
          </div>
        </div>
      ),
    },
    {
      key: "parent",
      header: "父版本",
      render: (row) => (row.parent_version_no ? `v${row.parent_version_no}` : "—（首版）"),
    },
    {
      key: "proof",
      header: "存证",
      render: (row) => (
        <span className="mono text-[11px]" title={row.proof_id ?? undefined}>
          {row.proof_id ?? "—"}
        </span>
      ),
    },
    {
      key: "created",
      header: "登记时间",
      className: "px-3 py-2 tabular-nums text-muted-foreground",
      render: (row) => fmtDateTime(row.created_at),
    },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <div className="flex items-center gap-1">
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setBaseNo(String(row.version_no))}>
            设基准
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setTargetNo(String(row.version_no))}>
            对比
          </button>
        </div>
      ),
    },
  ];

  const diffRows = base && target
    ? [
        { label: "数据集指纹", base: base.fingerprint, target: target.fingerprint, changed: base.fingerprint !== target.fingerprint },
        {
          label: "样本条数",
          base: fmtNum(base.record_count ?? 0),
          target: fmtNum(target.record_count ?? 0),
          changed: (base.record_count ?? 0) !== (target.record_count ?? 0),
        },
        {
          label: "大小（字节）",
          base: fmtNum(base.size_bytes ?? 0),
          target: fmtNum(target.size_bytes ?? 0),
          changed: (base.size_bytes ?? 0) !== (target.size_bytes ?? 0),
        },
        {
          label: "变更类型",
          base: base.change_type ?? "—",
          target: target.change_type ?? "—",
          changed: (base.change_type ?? "") !== (target.change_type ?? ""),
        },
        {
          label: "变更摘要",
          base: base.change_summary ?? "—",
          target: target.change_summary ?? "—",
          changed: (base.change_summary ?? "") !== (target.change_summary ?? ""),
        },
        {
          label: "父版本",
          base: base.parent_version_no ? `v${base.parent_version_no}` : "—",
          target: target.parent_version_no ? `v${target.parent_version_no}` : "—",
          changed: (base.parent_version_no ?? null) !== (target.parent_version_no ?? null),
        },
        {
          label: "存证 proof_id",
          base: base.proof_id ?? "—",
          target: target.proof_id ?? "—",
          changed: (base.proof_id ?? "") !== (target.proof_id ?? ""),
        },
      ]
    : [];

  return (
    <div className="p-5">
      <PageHeader
        icon={GitBranch}
        title="版本谱系"
        subtitle={`溯源认证 / ${datasetId || "未选择数据集"} · 共 ${versions.length} 个版本 · 生效版本 v${currentVersionNo ?? "—"}`}
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={versions.length === 0}
              onClick={() => downloadVersions(datasetId, versions)}
            >
              <Download />
              导出谱系
            </button>
            {(isAdmin || can("mateval:trace")) && datasetId && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setRegisterOpen(true)}>
                <Plus />
                登记新版本
              </button>
            )}
          </>
        }
      />

      <div className="alert-bar alert-bar-warn mb-4">
        <ShieldCheck className="size-4 shrink-0" />
        <span>
          <b>版本不可删除、不可跳号</b>：中间版本只能通过变更类型/争议流程标记，不允许物理删除；父子链断链时评价报告页会提示补录血缘。
        </span>
        <span className="ml-auto shrink-0">
          <Pill tone={parentChainOk === null ? "gray" : parentChainOk ? "ok" : "warn"}>
            父链完整度 {parentChainOk === null ? "待加载" : parentChainOk ? "通过" : "存在缺口"}
          </Pill>
        </span>
      </div>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input mono w-[380px]"
            placeholder="urn:mat:ds:..."
            list="version-dataset-options"
            value={datasetInput}
            onChange={(event) => setDatasetInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") load();
            }}
          />
          <datalist id="version-dataset-options">
            {(datasets.data?.items ?? []).map((item) => (
              <option key={item.dataset_id} value={item.dataset_id}>
                {item.title ?? item.dataset_id}
              </option>
            ))}
          </datalist>
          <button type="button" className="btn btn-primary h-8" onClick={load}>
            加载版本
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              void query.refetch();
              void detail.refetch();
            }}
          >
            <RefreshCw className="size-3.5" />
            刷新
          </button>
          <span className="ml-auto text-[11px] text-muted-foreground">{detail.data?.dataset.title ?? "—"}</span>
        </div>
      </div>

      <StatRow>
        <StatCard icon={GitBranch} tone="main" label="版本总数" value={fmtNum(versions.length)} />
        <StatCard icon={ShieldCheck} tone="ok" label="当前生效版本" value={currentVersionNo ? `v${currentVersionNo}` : "—"} />
        <StatCard
          icon={GitCompare}
          tone={parentChainOk === null ? "gray" : parentChainOk ? "ok" : "warn"}
          label="父链完整度"
          value={parentChainOk === null ? "—" : parentChainOk ? "通过" : "有缺口"}
        />
        <StatCard icon={Database} tone="info" label="生效版本样本条数" value={fmtNum(current?.record_count ?? 0)} />
        <StatCard icon={History} tone="gray" label="首版登记日期" value={firstVersion?.created_at ? fmtDateTime(firstVersion.created_at).slice(0, 10) : "—"} />
      </StatRow>

      {!datasetId ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState icon={GitBranch} title="选择数据集查看版本谱系" hint="输入或选择数据集标识后加载版本树；版本树只读，登记新版本需 mateval:trace。" />
        </div>
      ) : query.isLoading ? (
        <div className="rounded-lg border border-border bg-card px-4 py-12 text-center text-[13px] text-muted-foreground">
          加载中…
        </div>
      ) : query.isError ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={GitBranch}
            title="版本谱系加载失败"
            hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
          />
        </div>
      ) : versions.length === 0 ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState icon={GitBranch} title="暂无版本记录" hint="该数据集还没有登记版本；新登记版本会从 v1 开始。" />
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-w-0 space-y-4">
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                <GitBranch className="size-4 text-main-600" />
                <span className="text-sm font-semibold">版本树</span>
                <span className="text-[11px] text-muted-foreground">按登记时间倒序 · 箭头方向为父版本</span>
                <span className="flex-1" />
                <Pill tone="gray">{versions.length} 个版本</Pill>
              </div>
              <ol className="relative ml-6 border-l border-border p-4">
                {versions.map((version) => {
                  const isCurrent = version.version_no === currentVersionNo;
                  return (
                    <li key={version.version_no} className="relative ml-5 pb-5 last:pb-0">
                      <span
                        className={`absolute top-1 -left-[27px] size-2.5 rounded-full ring-4 ${
                          isCurrent ? "bg-main-600 ring-main-50" : "bg-gray-300 ring-card"
                        }`}
                      />
                      <div className="flex flex-wrap items-center gap-2">
                        <Pill tone={isCurrent ? "main" : "gray"}>v{version.version_no}</Pill>
                        <span className="text-[13px] font-semibold">
                          {isCurrent ? "生效版本" : version.version_no === 1 ? "首版" : "历史版本"}
                        </span>
                        {isCurrent && <Pill tone="ok">生效</Pill>}
                        <span className="flex-1" />
                        <span className="text-[11px] tabular-nums text-muted-foreground">{fmtDateTime(version.created_at)}</span>
                        <button type="button" className="btn btn-ghost btn-text" onClick={() => setBaseNo(String(version.version_no))}>
                          设基准
                        </button>
                        <button type="button" className="btn btn-ghost btn-text" onClick={() => setTargetNo(String(version.version_no))}>
                          对比
                        </button>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                        <span className="mono" title={version.fingerprint}>
                          {shortHash(version.fingerprint)}
                        </span>
                        <span className="tabular-nums">{fmtNum(version.record_count ?? 0)} 条</span>
                        <span className="mono">{version.change_type ?? "—"}</span>
                        <span>父版本 {version.parent_version_no ? `v${version.parent_version_no}` : "—（首版）"}</span>
                        {version.proof_id && <span className="mono">存证 {version.proof_id}</span>}
                      </div>
                      {version.change_summary && (
                        <div className="mt-1 max-w-[640px] text-[11px] leading-relaxed text-muted-foreground">
                          {version.change_summary}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ol>
            </div>

            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                <GitCompare className="size-4 text-main-600" />
                <span className="text-sm font-semibold">版本对比</span>
                <span className="text-[11px] text-muted-foreground">基准版本与目标版本只读对比</span>
                <span className="flex-1" />
                <Select ariaLabel="基准版本" value={baseNo} onChange={setBaseNo} options={versionOptions} width="w-[150px]" />
                <span className="text-[12px] text-muted-foreground">vs</span>
                <Select ariaLabel="目标版本" value={targetNo} onChange={setTargetNo} options={versionOptions} width="w-[150px]" />
              </div>
              {diffRows.length === 0 ? (
                <EmptyState icon={GitCompare} title="选择两个版本进行对比" hint="可点击版本树或全量版本表中的“设基准/对比”。" />
              ) : (
                <div className="eai-thin-scrollbar overflow-x-auto">
                  <table className="w-full text-[13px]">
                    <thead>
                      <tr className="border-b border-border bg-gray-25 text-xs text-muted-foreground">
                        <th className="px-3 py-2 text-left font-medium">对比项</th>
                        <th className="px-3 py-2 text-left font-medium">基准 v{base?.version_no}</th>
                        <th className="px-3 py-2 text-left font-medium">目标 v{target?.version_no}</th>
                        <th className="px-3 py-2 text-left font-medium">差异</th>
                      </tr>
                    </thead>
                    <tbody>
                      {diffRows.map((row) => (
                        <tr key={row.label} className="border-b border-border last:border-0">
                          <td className="whitespace-nowrap px-3 py-2 font-medium">{row.label}</td>
                          <td className="mono min-w-0 break-all px-3 py-2 text-[11px]">{row.base}</td>
                          <td className="mono min-w-0 break-all px-3 py-2 text-[11px]">{row.target}</td>
                          <td className="px-3 py-2">
                            <Pill tone={row.changed ? "warn" : "gray"}>{row.changed ? "变化" : "一致"}</Pill>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                <span className="text-sm font-semibold">全量版本</span>
                <span className="text-[11px] text-muted-foreground">按登记时间倒序 · 共 {versions.length} 个版本</span>
              </div>
              <DataTable columns={columns} rows={versions} rowKey={(row) => String(row.version_no)} />
            </div>
          </div>

          <aside className="space-y-4">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">指纹核对</div>
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>当前指纹</dt>
                <dd className="mono min-w-0 break-all text-[11px]">{current?.fingerprint ?? "—"}</dd>
                <dt>生效版本</dt>
                <dd>{currentVersionNo ? `v${currentVersionNo}` : "—"}</dd>
                <dt>父链完整度</dt>
                <dd>
                  <Pill tone={parentChainOk === null ? "gray" : parentChainOk ? "ok" : "warn"}>
                    {parentChainOk === null ? "待加载" : parentChainOk ? "通过" : "存在缺口"}
                  </Pill>
                </dd>
              </dl>
              {parentChainOk === false && (
                <div className="mt-2 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                  存在父版本为空或缺失的版本；请补录血缘或说明，不要删除历史版本。
                </div>
              )}
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-2 text-[13px] font-semibold">版本约束</div>
              <ul className="space-y-2 text-[11px] leading-relaxed text-muted-foreground">
                <li>中间版本只能“变更/替代”，不能物理删除。</li>
                <li>指纹变化才能登记新版本，不支持原指纹覆盖。</li>
                <li>报告按锁定版本与算子集合复算，版本变化会生成新报告。</li>
                <li>撤回（retract）需关联争议；页面按服务端错误提示处理。</li>
              </ul>
            </div>
          </aside>
        </div>
      )}

      <VersionRegisterDialog
        datasetId={datasetId}
        currentVersion={currentVersionNo ?? undefined}
        open={registerOpen}
        onClose={() => setRegisterOpen(false)}
        onCreated={() => {
          void query.refetch();
          void detail.refetch();
        }}
      />
    </div>
  );
}
