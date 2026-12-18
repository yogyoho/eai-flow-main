/**
 * 节点接入（照原型 ops-nodes.html）。
 *
 * GET  /api/mateval/ops/nodes?page&page_size
 * POST /api/mateval/ops/nodes           注册节点，初始令牌明文仅返回一次
 * POST /api/mateval/ops/nodes/{id}/token 重签令牌，旧令牌立即失效
 */
import { Activity, Database, Download, FileText, Gauge, KeyRound, LoaderCircle, Network, Plus, Search, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { TokenDialog } from "@/components/mev/token-dialog";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtNum, nodeKindLabel } from "@/lib/format";
import { useDictItems } from "@/queries/dict";
import type { NodeItem } from "@/queries/ops";
import { useCreateNode, useNodes, useNodeStats, useRotateNodeToken, useUpdateNodeIsolation } from "@/queries/ops";

const PAGE_SIZE = 15;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "active", label: "已接入" },
  { value: "planned", label: "筹建中" },
  { value: "suspended", label: "已暂停" },
];

function IsolationDialog({ node, onClose }: { node: NodeItem; onClose: () => void }) {
  const update = useUpdateNodeIsolation();
  const [tenantId, setTenantId] = useState(node.tenant_id ?? "");
  const [domains, setDomains] = useState((node.data_domain_refs ?? []).join(", "));
  const [rules, setRules] = useState(
    node.isolation_rules ? JSON.stringify(node.isolation_rules, null, 2) : '{\n  "cross_tenant": "aggregate_only"\n}',
  );
  const [review, setReview] = useState(false);

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-node-isolation">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-node-isolation">
            隔离规则 · {node.node_id}
          </div>
          <div className="dialog-description">
            只展示与审计，不改变现有行级安全执行；复核后才视为已确认。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1.5">
              <span className="label text-[13px]">租户归属</span>
              <input className="input w-full" value={tenantId} onChange={(event) => setTenantId(event.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">数据域（逗号分隔）</span>
              <input className="input w-full" value={domains} onChange={(event) => setDomains(event.target.value)} />
            </label>
          </div>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">隔离规则（JSON）</span>
            <textarea
              className="input eai-thin-scrollbar min-h-[120px] w-full mono text-[11px]"
              value={rules}
              onChange={(event) => setRules(event.target.value)}
            />
          </label>
          <label className="flex items-center gap-2 text-[13px]">
            <input type="checkbox" className="checkbox size-3.5" checked={review} onChange={(event) => setReview(event.target.checked)} />
            已完成隔离规则复核
          </label>
          <div className="text-[11px] text-muted-foreground">
            当前复核：
            {node.access_reviewed_at ? `${fmtDateTime(node.access_reviewed_at)}` : "未复核"}
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={update.isPending}
            onClick={() => {
              let parsed: Record<string, unknown> = {};
              if (rules.trim()) {
                try {
                  parsed = JSON.parse(rules) as Record<string, unknown>;
                } catch {
                  toast.error("隔离规则必须是合法 JSON");
                  return;
                }
              }
              update.mutate(
                {
                  nodeId: node.node_id,
                  body: {
                    tenant_id: tenantId.trim() || null,
                    data_domain_refs: domains
                      .split(/[,，\s]+/)
                      .map((item) => item.trim())
                      .filter(Boolean),
                    isolation_rules: parsed,
                    review,
                  },
                },
                {
                  onSuccess: () => {
                    toast.success(review ? "隔离规则已保存并复核" : "隔离规则已保存（待复核）");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "保存失败"),
                },
              );
            }}
          >
            保存
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function CreateNodeDialog({ onClose, onToken }: { onClose: () => void; onToken: (token: string) => void }) {
  const domainDict = useDictItems("domain");
  const create = useCreateNode();
  const [nodeId, setNodeId] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"center" | "node">("node");
  const [domains, setDomains] = useState<string[]>([]);
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [agentBaseUrl, setAgentBaseUrl] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [dataDomains, setDataDomains] = useState("");

  const submit = () => {
    if (!nodeId.trim() || !name.trim()) {
      toast.error("节点标识与名称必填");
      return;
    }
    create.mutate(
      {
        node_id: nodeId.trim(),
        name: name.trim(),
        kind,
        domains,
        contact_name: contactName.trim() || undefined,
        contact_email: contactEmail.trim() || undefined,
        agent_base_url: agentBaseUrl.trim() || undefined,
        tenant_id: tenantId.trim() || undefined,
        data_domain_refs: dataDomains
          .split(/[,，\s]+/)
          .map((item) => item.trim())
          .filter(Boolean),
      },
      {
        onSuccess: (data) => {
          const token = data?.token ?? data?.node_token;
          if (token) {
            toast.success("节点已注册，令牌已生成");
            onToken(token);
          } else {
            toast.success("节点已注册");
          }
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "注册节点失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-node-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-node-title">
            注册节点
          </div>
          <div className="dialog-description">节点令牌用于节点代理上报数据与血缘；库内只保存哈希。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="label text-[13px]">节点标识</div>
            <input
              className="input w-full"
              placeholder="如 node01"
              value={nodeId}
              onChange={(e) => setNodeId(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">名称</div>
            <input className="input w-full" placeholder="如 东部合金节点" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">租户归属</div>
              <input className="input w-full" placeholder="如 材料中心" value={tenantId} onChange={(e) => setTenantId(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">数据域（逗号分隔）</div>
              <input className="input w-full" placeholder="steel, fiber" value={dataDomains} onChange={(e) => setDataDomains(e.target.value)} />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">类型</div>
            <div className="flex gap-4">
              {[
                { value: "node", label: "分节点" },
                { value: "center", label: "中心节点" },
              ].map((opt) => (
                <label key={opt.value} className="flex items-center gap-1.5 text-[13px]">
                  <input
                    type="radio"
                    name="node-kind"
                    className="size-3.5"
                    checked={kind === opt.value}
                    onChange={() => setKind(opt.value as "center" | "node")}
                  />
                  {opt.label}
                </label>
              ))}
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">领域</div>
            <div className="flex flex-wrap gap-x-3 gap-y-1.5">
              {(domainDict.data?.items ?? []).map((item) => (
                <label key={item.item_code} className="flex items-center gap-1.5 text-[13px]">
                  <input
                    type="checkbox"
                    className="checkbox size-3.5"
                    checked={domains.includes(item.item_code)}
                    onChange={() =>
                      setDomains((prev) =>
                        prev.includes(item.item_code) ? prev.filter((d) => d !== item.item_code) : [...prev, item.item_code],
                      )
                    }
                  />
                  {item.item_label}
                </label>
              ))}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">联系人</div>
              <input className="input w-full" value={contactName} onChange={(e) => setContactName(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">联系邮箱</div>
              <input className="input w-full" value={contactEmail} onChange={(e) => setContactEmail(e.target.value)} />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">代理地址</div>
            <input
              className="input w-full"
              placeholder="http://node-agent:8000"
              value={agentBaseUrl}
              onChange={(e) => setAgentBaseUrl(e.target.value)}
            />
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            {create.isPending ? "注册中…" : "注册并生成令牌"}
          </button>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon-sm absolute top-2 right-2"
          onClick={onClose}
          aria-label="关闭"
        >
          <X />
        </button>
      </div>
    </div>
  );
}

export function OpsNodes() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [tokenInfo, setTokenInfo] = useState<{ title: string; token: string } | null>(null);
  const [isolationTarget, setIsolationTarget] = useState<NodeItem | null>(null);
  const query = useNodes({
    page,
    pageSize: PAGE_SIZE,
    status: status || undefined,
    keyword: appliedKeyword || undefined,
  });
  const stats = useNodeStats();
  const rotate = useRotateNodeToken();
  const domainDict = useDictItems("domain");

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const domainMap = new Map((domainDict.data?.items ?? []).map((item) => [item.item_code, item.item_label]));
  const planned = (stats.data?.planned ?? 0) + (stats.data?.pending ?? 0);
  const stale = stats.data?.stale ?? 0;

  const exportNodes = () => {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (appliedKeyword) params.set("keyword", appliedKeyword);
    const queryString = params.toString();
    void apiDownload(`${API_BASE}/ops/nodes/export${queryString ? `?${queryString}` : ""}`, "mateval-nodes.csv")
      .then(() => toast.success("节点接入清单已开始下载"))
      .catch((error: unknown) => toast.error(error instanceof Error ? error.message : "导出失败"));
  };

  const columns: DataColumn<NodeItem>[] = [
    {
      key: "node",
      header: "节点",
      render: (row) => (
        <div>
          <div className="font-medium">{row.name ?? "—"}</div>
          <div className="mono text-gray-500">{row.node_id}</div>
        </div>
      ),
    },
    { key: "kind", header: "类型", render: (row) => <Pill tone="gray">{nodeKindLabel(row.kind)}</Pill> },
    {
      key: "tenant",
      header: "租户归属",
      render: (row) => (row.tenant_id ? <span className="text-[12px]">{row.tenant_id}</span> : <span className="text-muted-foreground">—</span>),
    },
    {
      key: "data_domains",
      header: "数据域",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) =>
        (row.data_domain_refs ?? []).length === 0 ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          <div className="flex max-w-[180px] flex-wrap gap-1">
            {(row.data_domain_refs ?? []).map((item) => (
              <Pill key={item} tone="gray">
                {item}
              </Pill>
            ))}
          </div>
        ),
    },
    {
      key: "isolation",
      header: "权限隔离",
      render: (row) =>
        row.access_reviewed_at ? (
          <Pill tone="info">已复核 · 只展示</Pill>
        ) : (
          <Pill tone="warn">待复核</Pill>
        ),
    },
    {
      key: "domains",
      header: "领域",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="flex max-w-[240px] flex-wrap gap-1">
          {(row.domains ?? []).length === 0 ? (
            <span className="text-muted-foreground">—</span>
          ) : (
            (row.domains ?? []).map((d) => (
              <Pill key={d} tone="main">
                {domainMap.get(d) ?? d}
              </Pill>
            ))
          )}
        </div>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => (
        <Pill tone={row.status === "active" ? "ok" : "gray"}>{row.status === "active" ? "启用" : (row.status ?? "—")}</Pill>
      ),
    },
    {
      key: "datasets",
      header: "数据集",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => (
        <div>
          <div className="font-medium">{fmtNum(row.dataset_count ?? 0)}</div>
          <div className="text-[11px] text-muted-foreground">报告 {fmtNum(row.published_report_count ?? 0)}</div>
        </div>
      ),
    },
    {
      key: "grades",
      header: "生效报告等级",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => {
        const entries = Object.entries(row.grade_distribution ?? {}).filter(([, n]) => Number(n) > 0);
        if (entries.length === 0) return <span className="text-muted-foreground">—</span>;
        return (
          <div className="flex max-w-[200px] flex-wrap gap-1">
            {entries.map(([grade, count]) => (
              <span key={grade} className="rounded bg-gray-100 px-1.5 text-[11px] tabular-nums text-gray-600">
                {grade} {count}
              </span>
            ))}
          </div>
        );
      },
    },
    {
      key: "active",
      header: "最近活跃",
      className: "px-3 py-2 tabular-nums text-[12px]",
      render: (row) => fmtDateTime(row.last_active_at),
    },
    {
      key: "contact",
      header: "联系人",
      render: (row) => (
        <div>
          <div>{row.contact_name ?? "—"}</div>
          <div className="text-[11px] text-muted-foreground">{row.contact_email ?? ""}</div>
        </div>
      ),
    },
    {
      key: "agent",
      header: "代理地址",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => <span className="mono block max-w-[220px] break-all text-[12px]">{row.agent_base_url ?? "—"}</span>,
    },
    {
      key: "registered",
      header: "注册时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.registered_at),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button
            type="button"
            className="btn btn-ghost btn-text"
            onClick={() => void navigate(`/ops/nodes/${encodeURIComponent(row.node_id)}`)}
          >
            <Gauge className="size-3.5" />
            看板
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text"
            onClick={() => setIsolationTarget(row)}
          >
            <ShieldCheck className="size-3.5" />
            隔离
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-text"
            disabled={rotate.isPending}
            onClick={() => {
              if (!window.confirm(`重签节点 ${row.node_id} 的令牌？旧令牌将立即失效。`)) return;
              rotate.mutate(row.node_id, {
                onSuccess: (data) => {
                  if (data?.token) {
                    setTokenInfo({ title: `节点 ${row.node_id} 新令牌`, token: data.token });
                  } else {
                    toast.success("令牌已重签");
                  }
                },
                onError: (error) => toast.error(error instanceof Error ? error.message : "重签令牌失败"),
              });
            }}
          >
            <KeyRound className="size-3.5" />
            重签令牌
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Network}
        title="节点接入"
        subtitle="运营管理 / 分节点注册、令牌轮换与接入地址维护"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={exportNodes}>
              <Download />
              导出清单
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
              <Plus />
              接入节点
            </button>
          </>
        }
      />

      <div className="alert-bar alert-bar-info mb-4">
        <ShieldCheck className="size-4" />
        <span>
          <b>权限隔离</b>：租户 / 数据域归属在接入登记时确定，变更需复核并重签令牌；新隔离字段当前只展示与审计，
          不改变现有行级安全执行。历史节点未填写时显示“待复核”。
        </span>
      </div>

      <StatRow>
        <StatCard icon={Network} tone="main" label="接入节点" value={fmtNum(stats.data?.all ?? total)} />
        <StatCard icon={LoaderCircle} tone="warn" label="筹建中" value={fmtNum(planned)} />
        <StatCard icon={Database} tone="info" label="已接入数据集" value={fmtNum(stats.data?.datasets ?? 0)} />
        <StatCard icon={FileText} tone="ok" label="生效报告" value={fmtNum(stats.data?.published_reports ?? 0)} />
        <StatCard
          icon={Activity}
          tone={stale > 0 ? "err" : "gray"}
          label="24 小时无上报"
          value={fmtNum(stale)}
        />
      </StatRow>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select
            ariaLabel="节点状态"
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(1);
            }}
            options={STATUS_OPTIONS}
            width="w-[130px]"
          />
          <input
            className="input w-[240px]"
            placeholder="名称 / 节点标识 / 代理地址"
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
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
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
          节点通过代理地址上报数据集、血缘事件与凭证；高值数据只登记指纹，明细不出域。24 小时无血缘上报视为心跳中断。
        </div>
      </div>

      {stale > 0 && (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-error-200 bg-error-50 px-3 py-2 text-[12px] text-error-800">
          <Network className="mt-0.5 size-3.5 shrink-0" />
          <span>{fmtNum(stale)} 个接入节点近 24 小时未上报血缘事件，请检查代理地址与令牌状态。</span>
        </div>
      )}
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">已接入节点</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 个</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.node_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={Network}
                title="节点加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={Network} title="暂无接入节点" hint="注册节点后在此管理令牌与接入地址" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>

      {createOpen && (
        <CreateNodeDialog
          onClose={() => setCreateOpen(false)}
          onToken={(token) => setTokenInfo({ title: "节点初始令牌", token })}
        />
      )}
      {tokenInfo && <TokenDialog title={tokenInfo.title} token={tokenInfo.token} onClose={() => setTokenInfo(null)} />}
      {isolationTarget && <IsolationDialog node={isolationTarget} onClose={() => setIsolationTarget(null)} />}
    </div>
  );
}
