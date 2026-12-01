/**
 * 配置集（照原型 config-profiles.html）。
 *
 * GET  /api/mateval/config-profiles?profile_type&domain&status&page&page_size
 * POST /api/mateval/config-profiles
 * POST /api/mateval/config-profiles/{profile_id}/{version}/submit|approve|reject|deprecate
 *
 * 配置集提交后冻结，报告锁定引用版本；起草人与审批人不得为同一人。
 */
import { Download, FileCog, Plus, Search, Send, X } from "lucide-react";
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
  useConfigProfileStats,
  useConfigProfiles,
  useCreateConfigProfile,
  useProfileAction,
} from "@/queries/evalconfig";
import type { ConfigProfileItem } from "@/queries/evalconfig";

const PAGE_SIZE = 20;

const PROFILE_TYPES: Array<{ value: string; label: string }> = [
  { value: "weight", label: "权重" },
  { value: "threshold", label: "阈值" },
  { value: "tolerance", label: "容差" },
  { value: "rule_set", label: "规则集" },
  { value: "detector", label: "检测器" },
  { value: "value_weight", label: "价值权重" },
  { value: "gate", label: "门控" },
];
const TYPE_LABELS = new Map(PROFILE_TYPES.map((t) => [t.value, t.label]));
const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "draft", label: "草稿" },
  { value: "pending", label: "待审批" },
  { value: "published", label: "已发布" },
  { value: "rejected", label: "已驳回" },
  { value: "deprecated", label: "已弃用" },
];
const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "main" | "warn" | "err" }> = {
  draft: { label: "草稿", tone: "gray" },
  pending: { label: "待审批", tone: "main" },
  published: { label: "已发布", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  deprecated: { label: "已弃用", tone: "warn" },
};

function ProfileDetailDialog({ item, onClose }: { item: ConfigProfileItem; onClose: () => void }) {
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-profile-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-profile-title">
            {item.profile_id}@{item.version}
          </div>
          <div className="dialog-description">
            {TYPE_LABELS.get(item.profile_type) ?? item.profile_type} · {item.domain ?? "通用"}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
            <dt>状态</dt>
            <dd>
              <Pill tone={STATUS_INFO[item.status ?? ""]?.tone ?? "gray"}>
                {STATUS_INFO[item.status ?? ""]?.label ?? item.status ?? "—"}
              </Pill>
            </dd>
            <dt>载荷哈希</dt>
            <dd className="mono min-w-0 break-all">{item.payload_hash ?? "—"}</dd>
            <dt>变更说明</dt>
            <dd>{item.change_note ?? "—"}</dd>
            <dt>驳回原因</dt>
            <dd>{item.reject_reason ?? "—"}</dd>
            <dt>加载载荷</dt>
            <dd className="mono max-h-72 min-w-0 overflow-auto break-all whitespace-pre-wrap">
              {item.payload ? JSON.stringify(item.payload, null, 2) : "—"}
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

function CreateDialog({ domains, onClose }: { domains: Array<{ code: string; label: string }>; onClose: () => void }) {
  const create = useCreateConfigProfile();
  const [profileType, setProfileType] = useState("weight");
  const [profileId, setProfileId] = useState("");
  const [version, setVersion] = useState("1.0.0");
  const [domain, setDomain] = useState("");
  const [scenario, setScenario] = useState("");
  const [payload, setPayload] = useState("{}");
  const [note, setNote] = useState("");

  const submit = () => {
    if (!profileId.trim()) {
      toast.error("配置标识必填");
      return;
    }
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(payload) as Record<string, unknown>;
    } catch {
      toast.error("载荷不是合法 JSON");
      return;
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      toast.error("载荷必须是 JSON 对象");
      return;
    }
    create.mutate(
      {
        profile_type: profileType,
        profile_id: profileId.trim(),
        version: version.trim() || "1.0.0",
        domain: domain || undefined,
        scenario: scenario.trim() || undefined,
        payload: parsed,
        change_note: note.trim() || undefined,
      },
      {
        onSuccess: () => {
          toast.success("配置集草稿已创建");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "创建失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-new-profile">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-new-profile">
            新建配置集
          </div>
          <div className="dialog-description">提交后冻结；同一类型同一标识同一版本重复提交时仅草稿可改。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">类型 *</span>
              <Select ariaLabel="配置集类型" value={profileType} onChange={setProfileType} options={PROFILE_TYPES} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">领域</span>
              <Select
                ariaLabel="适用领域"
                value={domain}
                onChange={setDomain}
                options={[{ value: "", label: "通用" }, ...domains.map((d) => ({ value: d.code, label: d.label }))]}
                width="w-full"
              />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">配置标识 *</span>
              <input className="input w-full mono" placeholder="mev.weight.general" value={profileId} onChange={(e) => setProfileId(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">版本 *</span>
              <input className="input w-full" value={version} onChange={(e) => setVersion(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">场景</span>
              <input className="input w-full" placeholder="training / trading / regulation（可空）" value={scenario} onChange={(e) => setScenario(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">载荷（JSON 对象）*</span>
              <textarea className="input mono min-h-[140px] w-full" value={payload} onChange={(e) => setPayload(e.target.value)} spellCheck={false} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">变更说明</span>
              <input className="input w-full" value={note} onChange={(e) => setNote(e.target.value)} />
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

export function ConfigProfiles() {
  const { can } = usePermissions();
  const [page, setPage] = useState(1);
  const [profileType, setProfileType] = useState("");
  const [domain, setDomain] = useState("");
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [detail, setDetail] = useState<ConfigProfileItem | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const query = useConfigProfiles({
    page,
    pageSize: PAGE_SIZE,
    profileType: profileType || undefined,
    domain: domain || undefined,
    status: status || undefined,
    keyword: keyword.trim() || undefined,
  });
  const domains = useDictItems("domain");
  const stats = useConfigProfileStats();
  const action = useProfileAction();
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const byStatus = stats.data?.by_status ?? {};
  const statusSummary = [
    `共 ${fmtNum(stats.data?.all ?? total)} 个版本`,
    `草稿 ${fmtNum(byStatus.draft ?? 0)}`,
    `待审批 ${fmtNum(byStatus.pending ?? 0)}`,
    `已发布 ${fmtNum(byStatus.published ?? 0)}`,
    `已弃用 ${fmtNum(byStatus.deprecated ?? 0)}`,
  ].join(" · ");
  const domainOptions = [{ value: "", label: "全部领域" }, ...(domains.data?.items ?? []).map((d) => ({ value: d.item_code, label: d.item_label }))];

  const exportProfiles = () => {
    const params = new URLSearchParams();
    if (profileType) params.set("profile_type", profileType);
    if (domain) params.set("domain", domain);
    if (status) params.set("status", status);
    if (keyword.trim()) params.set("keyword", keyword.trim());
    const queryString = params.toString();
    void apiDownload(
      `${API_BASE}/config-profiles/export${queryString ? `?${queryString}` : ""}`,
      "config-profiles.csv",
    )
      .then(() => toast.success("配置集清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const run = (row: ConfigProfileItem, act: "submit" | "approve" | "reject" | "deprecate") => {
    if (act === "reject") {
      const reason = window.prompt("驳回原因（必填）", "");
      if (!reason?.trim()) return;
      action.mutate(
        { action: act, profileId: row.profile_id, version: row.version, reason: reason.trim() },
        {
          onSuccess: () => toast.success("配置集已驳回"),
          onError: (error) => toast.error(error instanceof Error ? error.message : "操作失败"),
        },
      );
      return;
    }
    action.mutate(
      { action: act, profileId: row.profile_id, version: row.version },
      {
        onSuccess: () => toast.success("配置集状态已更新"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "操作失败"),
      },
    );
  };

  const columns: DataColumn<ConfigProfileItem>[] = [
    {
      key: "id",
      header: "标识",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[180px] max-w-[300px]">
          <button type="button" className="mono text-left text-[12px] font-medium hover:text-main-600" onClick={() => setDetail(row)}>
            {row.profile_id}
          </button>
          {row.change_note && <div className="truncate text-[11px] text-muted-foreground">{row.change_note}</div>}
        </div>
      ),
    },
    { key: "type", header: "类型", render: (row) => <Pill tone="info">{TYPE_LABELS.get(row.profile_type) ?? row.profile_type}</Pill> },
    { key: "version", header: "版本", render: (row) => <span className="tabular-nums">@{row.version}</span> },
    { key: "domain", header: "领域", render: (row) => row.domain ?? "通用" },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = STATUS_INFO[row.status ?? ""] ?? { label: row.status ?? "—", tone: "gray" as const };
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    { key: "creator", header: "起草人", render: (row) => <span className="mono text-[11px]">{row.created_by?.slice(0, 8) ?? "—"}</span> },
    { key: "approver", header: "审批人", render: (row) => <span className="mono text-[11px]">{row.approved_by?.slice(0, 8) ?? "—"}</span> },
    {
      key: "effective",
      header: "生效时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => (row.approved_at ? fmtDateTime(row.approved_at) : row.submitted_at ? `提交于 ${fmtDateTime(row.submitted_at)}` : "—"),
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
            查看
          </button>
          {row.status === "draft" && can("mateval:config") && (
            <button type="button" className="btn btn-ghost btn-text" disabled={action.isPending} onClick={() => run(row, "submit")}>
              提交
            </button>
          )}
          {row.status === "pending" && can("mateval:approve") && (
            <>
              <button type="button" className="btn btn-ghost btn-text text-success-700" disabled={action.isPending} onClick={() => run(row, "approve")}>
                批准
              </button>
              <button type="button" className="btn btn-ghost btn-text text-error-600" disabled={action.isPending} onClick={() => run(row, "reject")}>
                驳回
              </button>
            </>
          )}
          {row.status === "published" && can("mateval:approve") && (
            <button type="button" className="btn btn-ghost btn-text text-error-600" disabled={action.isPending} onClick={() => run(row, "deprecate")}>
              弃用
            </button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={FileCog}
        title="配置集"
        subtitle="规则治理 / 权重、阈值、容差、规则集等配置的起草与审批"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportProfiles}>
              <Download />
              导出清单
            </button>
            {can("mateval:config") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
                <Plus />
                新建配置集
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">类型：</span>
          <Select
            ariaLabel="配置集类型"
            value={profileType}
            onChange={(v) => {
              setProfileType(v);
              setPage(1);
            }}
            options={[{ value: "", label: "全部类型" }, ...PROFILE_TYPES]}
            width="w-[120px]"
          />
          <span className="text-[13px] text-muted-foreground">领域：</span>
          <Select
            ariaLabel="适用领域"
            value={domain}
            onChange={(v) => {
              setDomain(v);
              setPage(1);
            }}
            options={domainOptions}
            width="w-[130px]"
          />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="配置集状态"
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
            options={STATUS_OPTIONS}
            width="w-[120px]"
          />
          <input
            className="input w-[220px]"
            placeholder="配置集标识 / 变更说明"
            value={keyword}
            onChange={(e) => {
              setKeyword(e.target.value);
              setPage(1);
            }}
          />
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          配置集提交后冻结，报告始终锁定其引用的版本；审批通过后即时生效，进行中的任务不受影响。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">配置集</div>
          <span className="text-[12px] text-muted-foreground">{statusSummary}</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => `${row.profile_type}:${row.profile_id}@${row.version}`}
          empty={
            query.isError ? (
              <EmptyState icon={FileCog} title="配置集加载失败" hint={query.error instanceof Error ? query.error.message : "请稍后重试"} />
            ) : (
              <EmptyState icon={FileCog} title="暂无配置集" hint="点击右上角新建配置集草稿" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {detail && <ProfileDetailDialog item={detail} onClose={() => setDetail(null)} />}
      {createOpen && (
        <CreateDialog
          domains={(domains.data?.items ?? []).map((d) => ({ code: d.item_code, label: d.item_label }))}
          onClose={() => setCreateOpen(false)}
        />
      )}
    </div>
  );
}
