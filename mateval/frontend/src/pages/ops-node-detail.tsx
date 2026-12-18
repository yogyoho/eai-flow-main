/**
 * 节点质量看板（详细设计 §11.6 `/ops/nodes/:id`）。
 *
 * GET  /api/mateval/ops/nodes/{id}/dashboard  节点元数据、数据集状态、生效报告等级、近 30 天任务分布
 * POST /api/mateval/ops/nodes/{id}/token      重签令牌（旧令牌立即失效）
 * POST /api/mateval/ops/nodes/{id}/batch-eval 对该节点可评价数据集批量建任务（服务端限流 200）
 */
import { Activity, Database, FileText, Gauge, KeyRound, Play, RefreshCw, Server } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { TokenDialog } from "@/components/mev/token-dialog";
import { useCrumb } from "@/components/shell/AppShell";
import { fmtDateTime, fmtNum, gradeDistColor, gradeDistLabel, nodeKindLabel, taskStatusInfo } from "@/lib/format";
import { useDictLabelMap } from "@/queries/dict";
import { useBatchEvalNode, useNodeDashboard, useRotateNodeToken } from "@/queries/ops";

const GRADE_KEYS = ["A", "B", "C", "D", "limited"];

const DATASET_STATUS_LABELS: Record<string, string> = {
  active: "启用",
  archived: "已归档",
  disabled: "已停用",
  suspended: "已暂停",
};

function StatusBars({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  if (total === 0) return <div className="py-6 text-center text-[12px] text-muted-foreground">暂无数据</div>;
  return (
    <div className="space-y-2">
      {Object.entries(counts)
        .filter(([, n]) => n > 0)
        .sort((a, b) => b[1] - a[1])
        .map(([key, count]) => {
          const info = taskStatusInfo(key);
          return (
            <div key={key}>
              <div className="flex items-center justify-between text-[12px]">
                <span>{DATASET_STATUS_LABELS[key] ?? info.label}</span>
                <span className="tabular-nums text-muted-foreground">{fmtNum(count)}</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-gray-150">
                <i className="block h-full rounded-full bg-main-500" style={{ width: `${Math.round((count / total) * 100)}%` }} />
              </div>
            </div>
          );
        })}
    </div>
  );
}

export function OpsNodeDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const nodeId = id ? decodeURIComponent(id) : undefined;
  const query = useNodeDashboard(nodeId);
  const rotate = useRotateNodeToken();
  const batchEval = useBatchEvalNode();
  const domainMap = useDictLabelMap("domain");
  const [tokenInfo, setTokenInfo] = useState<{ title: string; token: string } | null>(null);

  const node = query.data?.node;
  useCrumb(node?.name ? `节点看板 · ${node.name}` : "节点看板");

  if (query.isLoading) {
    return (
      <div className="p-5">
        <EmptyState icon={Server} title="节点看板加载中" />
      </div>
    );
  }
  if (query.isError || !node) {
    return (
      <div className="p-5">
        <EmptyState
          icon={Server}
          title="节点看板加载失败"
          hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
        />
      </div>
    );
  }

  const grades = query.data?.grades?.distribution ?? {};
  const gradeTotal = query.data?.grades?.total ?? 0;
  const datasetTotal = query.data?.datasets?.total ?? 0;
  const taskTotal = query.data?.tasks_last_30d?.total ?? 0;
  const taskCounts = query.data?.tasks_last_30d?.by_status ?? {};
  const agent = query.data?.agent;
  const capabilities = agent?.capabilities ?? {};
  const capabilityTags = [
    ...((capabilities.executors as string[] | undefined) ?? []),
    ...((capabilities.modalities as string[] | undefined) ?? []),
  ];

  const rotateToken = () => {
    if (!window.confirm(`重签节点 ${node.node_id} 的令牌？旧令牌将立即失效。`)) return;
    rotate.mutate(node.node_id, {
      onSuccess: (data) => {
        if (data?.token) setTokenInfo({ title: `节点 ${node.node_id} 新令牌`, token: data.token });
        else toast.success("令牌已重签");
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "重签令牌失败"),
    });
  };

  const runBatchEval = () => {
    if (!window.confirm(`对节点 ${node.node_id} 下可评价数据集批量发起评价？服务端限流 200，已在途的任务会跳过。`)) return;
    batchEval.mutate(node.node_id, {
      onSuccess: (data) => {
        toast.success(`已创建 ${fmtNum(data?.created ?? 0)} 个任务，跳过 ${fmtNum(data?.skipped?.length ?? 0)} 项`);
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "批量评价失败"),
    });
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={Gauge}
        backTo="/ops/nodes"
        backLabel="返回节点接入"
        title={node.name ?? node.node_id}
        extras={
          <>
            <Pill tone={node.status === "active" ? "ok" : "gray"}>{node.status === "active" ? "已接入" : (node.status ?? "—")}</Pill>
            {agent && (
              <Pill tone={agent.online ? "ok" : "gray"}>{agent.online ? "代理在线" : "代理离线"}</Pill>
            )}
            <Pill tone="gray">{nodeKindLabel(node.kind)}</Pill>
          </>
        }
        subtitle={
          <>
            {node.node_id} · {(node.domains ?? []).length === 0 ? "领域未配置" : (node.domains ?? []).map((d) => domainMap.get(d) ?? d).join("、")}
            {node.contact_name ? ` · 联系人 ${node.contact_name}` : ""}
          </>
        }
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void query.refetch()}>
              <RefreshCw />
              刷新
            </button>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={rotate.isPending}
              onClick={rotateToken}
            >
              <KeyRound />
              {rotate.isPending ? "重签中…" : "重签令牌"}
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={batchEval.isPending}
              onClick={runBatchEval}
            >
              <Play />
              {batchEval.isPending ? "创建中…" : "批量评价"}
            </button>
          </>
        }
      />

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="grid grid-cols-2 divide-x divide-border lg:grid-cols-4">
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtNum(datasetTotal)}</div>
            <div className="text-[11px] text-muted-foreground">数据集</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtNum(gradeTotal)}</div>
            <div className="text-[11px] text-muted-foreground">生效报告</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-lg font-bold leading-tight tabular-nums">{fmtNum(taskTotal)}</div>
            <div className="text-[11px] text-muted-foreground">近 30 天任务</div>
          </div>
          <div className="px-3.5 py-2.5">
            <div className="text-[13px] font-semibold leading-tight tabular-nums">{fmtDateTime(node.last_active_at)}</div>
            <div className="text-[11px] text-muted-foreground">最近活跃</div>
          </div>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <FileText className="size-4 text-gray-500" />
              <div className="text-[13px] font-semibold">生效报告等级分布</div>
              <span className="text-[12px] text-muted-foreground">共 {fmtNum(gradeTotal)} 份</span>
            </div>
            {GRADE_KEYS.map((key) => {
              const count = grades[key] ?? 0;
              const pct = gradeTotal > 0 ? Math.round((count / gradeTotal) * 100) : 0;
              return (
                <div key={key} className="mb-2 last:mb-0">
                  <div className="flex items-center justify-between text-[12px]">
                    <span>{gradeDistLabel(key)}</span>
                    <span className="tabular-nums text-muted-foreground">{fmtNum(count)}</span>
                  </div>
                  <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-gray-150">
                    <i className={`block h-full rounded-full ${gradeDistColor(key)}`} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <Database className="size-4 text-gray-500" />
                <div className="text-[13px] font-semibold">数据集状态</div>
              </div>
              <StatusBars counts={query.data?.datasets?.by_status ?? {}} />
            </div>
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <Activity className="size-4 text-gray-500" />
                <div className="text-[13px] font-semibold">近 30 天任务</div>
              </div>
              <StatusBars counts={taskCounts} />
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 text-[13px] font-semibold">批量评价排程</div>
            <p className="text-[12px] leading-relaxed text-muted-foreground">
              “批量评价”按当前节点下可评价数据集（结论有效且未锁定、无在途任务）建任务，服务端限流 200 条；
              需要周期复评时，在
              <button
                type="button"
                className="mx-1 text-main-600 underline-offset-2 hover:underline"
                onClick={() => void navigate("/ops/schedules")}
              >
                复评与排程
              </button>
              中配置批量排程。
            </p>
          </div>
        </div>

        <div className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <Activity className="size-4 text-gray-500" />
              <div className="text-[13px] font-semibold">节点代理</div>
              <Pill tone={agent?.online ? "ok" : "gray"}>{agent?.online ? "在线" : "离线"}</Pill>
            </div>
            <dl className="space-y-2 text-[12px]">
              {[
                { label: "最近心跳", value: fmtDateTime(agent?.last_seen_at) },
                {
                  label: "在线窗口",
                  value: agent?.online_window_seconds ? `${fmtNum(agent.online_window_seconds)} 秒` : "—",
                },
                { label: "代理版本", value: agent?.version || "—" },
                { label: "在途任务", value: agent ? fmtNum(agent.inflight ?? 0) : "—" },
              ].map((item) => (
                <div key={item.label} className="grid grid-cols-[74px_minmax(0,1fr)] gap-2">
                  <dt className="text-muted-foreground">{item.label}</dt>
                  <dd className="min-w-0 text-gray-900">{item.value}</dd>
                </div>
              ))}
              <div className="grid grid-cols-[74px_minmax(0,1fr)] gap-2">
                <dt className="text-muted-foreground">能力</dt>
                <dd className="flex min-w-0 flex-wrap gap-1">
                  {capabilityTags.length === 0 ? (
                    <span className="text-muted-foreground">—</span>
                  ) : (
                    capabilityTags.map((tag) => (
                      <Pill key={tag} tone="gray">
                        {tag}
                      </Pill>
                    ))
                  )}
                </dd>
              </div>
            </dl>
            <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
              节点代理通过 <span className="mono">POST /api/v1/agent/heartbeat</span> 登记能力与心跳，
              用 <span className="mono">tasks/poll</span> 领取任务、<span className="mono">tasks/&#123;id&#125;/report</span> 回传；
              超过在线窗口未心跳即判离线，租约过期的任务会被回收重派。
            </p>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">接入信息</div>
            <dl className="space-y-2 text-[12px]">
              {[
                { label: "节点标识", value: <span className="mono break-all">{node.node_id}</span> },
                { label: "节点类型", value: nodeKindLabel(node.kind) },
                { label: "状态", value: node.status ?? "—" },
                { label: "代理地址", value: <span className="mono break-all">{node.agent_base_url || "—"}</span> },
                { label: "联系人", value: node.contact_name || "—" },
                { label: "联系邮箱", value: node.contact_email || "—" },
                { label: "注册时间", value: fmtDateTime(node.registered_at) },
                { label: "令牌指纹", value: <span className="mono break-all">{node.token_fingerprint || "—"}</span> },
                { label: "租户", value: node.tenant_id || "—" },
                { label: "数据域", value: (node.data_domain_refs ?? []).join(" / ") || "—" },
                {
                  label: "隔离规则",
                  value: node.access_reviewed_at ? (
                    <span className="mono break-all">{node.isolation_rules ? JSON.stringify(node.isolation_rules) : "—"}</span>
                  ) : (
                    <Pill tone="warn">待复核（仅展示）</Pill>
                  ),
                },
                { label: "复核时间", value: node.access_reviewed_at ? fmtDateTime(node.access_reviewed_at) : "—" },
              ].map((item) => (
                <div key={item.label} className="grid grid-cols-[74px_minmax(0,1fr)] gap-2">
                  <dt className="text-muted-foreground">{item.label}</dt>
                  <dd className="min-w-0 text-gray-900">{item.value}</dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="rounded-lg border border-border bg-card p-4 text-[12px] leading-relaxed text-muted-foreground">
            节点通过代理地址上报数据集、血缘事件与凭证；高值数据只登记指纹，明细不出域。24 小时无血缘上报视为心跳中断，
            可在
            <button
              type="button"
              className="mx-1 text-main-600 underline-offset-2 hover:underline"
              onClick={() => void navigate("/ops/nodes")}
            >
              节点接入
            </button>
            列表查看沉默节点。
          </div>
        </div>
      </div>

      {tokenInfo && <TokenDialog title={tokenInfo.title} token={tokenInfo.token} onClose={() => setTokenInfo(null)} />}
    </div>
  );
}
