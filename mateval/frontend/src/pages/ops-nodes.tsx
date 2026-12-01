/**
 * 节点接入（照原型 ops-nodes.html）。
 *
 * GET  /api/mateval/ops/nodes?page&page_size
 * POST /api/mateval/ops/nodes           注册节点，初始令牌明文仅返回一次
 * POST /api/mateval/ops/nodes/{id}/token 重签令牌，旧令牌立即失效
 */
import { Copy, KeyRound, Network, Plus, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { fmtDateTime, nodeKindLabel } from "@/lib/format";
import { useDictItems } from "@/queries/dict";
import type { NodeItem } from "@/queries/ops";
import { useCreateNode, useNodes, useRotateNodeToken } from "@/queries/ops";

const PAGE_SIZE = 15;

function TokenDialog({ token, title, onClose }: { token: string; title: string; onClose: () => void }) {
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-token-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-token-title">
            {title}
          </div>
          <div className="dialog-description">令牌明文仅此一次返回，请立即复制并妥善保存。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="rounded-lg border border-border bg-gray-25 p-3">
            <div className="mono break-all text-[12px]">{token}</div>
          </div>
        </div>
        <div className="dialog-footer">
          <button
            type="button"
            className="btn btn-outline"
            onClick={() => {
              void navigator.clipboard?.writeText(token);
              toast.success("已复制到剪贴板");
            }}
          >
            <Copy className="size-3.5" />
            复制
          </button>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            完成
          </button>
        </div>
      </div>
    </div>
  );
}

function CreateNodeDialog({ onClose }: { onClose: () => void }) {
  const domainDict = useDictItems("domain");
  const create = useCreateNode();
  const [nodeId, setNodeId] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"center" | "node">("node");
  const [domains, setDomains] = useState<string[]>([]);
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [agentBaseUrl, setAgentBaseUrl] = useState("");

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
      },
      {
        onSuccess: (data) => {
          const token = data?.token ?? data?.node_token;
          if (token) {
            toast.success("节点已注册，令牌已生成");
            // 关闭注册弹窗，由父组件展示令牌（直接复用 alert 式对话框）
            window.alert(`节点令牌（仅此一次）：\n\n${token}\n\n请立即保存。`);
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
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [tokenInfo, setTokenInfo] = useState<{ title: string; token: string } | null>(null);
  const query = useNodes({ page, pageSize: PAGE_SIZE });
  const rotate = useRotateNodeToken();
  const domainDict = useDictItems("domain");

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const domainMap = new Map((domainDict.data?.items ?? []).map((item) => [item.item_code, item.item_label]));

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
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
            <Plus />
            注册节点
          </button>
        }
      />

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

      {createOpen && <CreateNodeDialog onClose={() => setCreateOpen(false)} />}
      {tokenInfo && <TokenDialog title={tokenInfo.title} token={tokenInfo.token} onClose={() => setTokenInfo(null)} />}
    </div>
  );
}
