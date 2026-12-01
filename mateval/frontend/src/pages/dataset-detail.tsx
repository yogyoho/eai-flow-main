/**
 * 数据集详情（照原型 dataset-detail.html 区块标记）。
 *
 * 数据：GET /api/mateval/trace/datasets/{id}（数据集+版本+凭证+评价历史聚合）
 * + GET /api/mateval/trace/lineage/graph?root_id={id}&direction=both&depth=2
 * （nginx 改写为后端 /api/v1/*）。血缘先渲染节点/边列表卡（不要求画布）。
 */
import {
  Award,
  BadgeCheck,
  Database,
  GitBranch,
  Layers,
  Play,
  Plus,
  TableProperties,
  Target,
} from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { EvaluateDialog } from "@/components/mev/evaluate-dialog";
import { useCrumb } from "@/components/shell/AppShell";
import { useDictItems } from "@/queries/dict";
import { dataClassInfo, domainLabel, fmtConf, fmtDateTime, fmtNum, fmtScore, gradeLabel, reportStatusInfo, triggerLabel } from "@/lib/format";
import { useDataset, useLineageGraph } from "@/queries/datasets";
import type { DatasetCredential, DatasetEvalHistory, DatasetItem, DatasetVersion, LineageEdge, LineageNode } from "@/queries/datasets";

const TABS = [
  { key: "overview", label: "概览" },
  { key: "lineage", label: "血缘图" },
  { key: "creds", label: "凭证" },
  { key: "history", label: "评价历史" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

export function DatasetDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [tab, setTab] = useState<TabKey>("overview");
  const [evaluateOpen, setEvaluateOpen] = useState(false);
  const query = useDataset(id);
  const lineageQuery = useLineageGraph(id, "both", 2);
  useCrumb("数据集详情");

  const detail = query.data;
  const dataset = detail?.dataset;
  const versions = detail?.versions ?? [];
  const rawCredentials = detail?.credentials ?? [];
  // 后端返回 {cred_id, type, issued_by, subject_id, expires_at, revoked, proof_seq}；归一到前端形状
  const credentials = rawCredentials.map((cred) => ({
    credential_id: cred.credential_id ?? cred.cred_id,
    cred_type: cred.cred_type ?? cred.type,
    issuer: cred.issuer ?? cred.issued_by,
    subject: cred.subject ?? cred.subject_id,
    valid_until: cred.valid_until ?? cred.expires_at,
    status: cred.status ?? (cred.revoked ? "revoked" : "valid"),
    anchored: cred.anchored ?? (typeof cred.proof_seq === "number" && cred.proof_seq > 0),
  }));
  const evalHistory = detail?.eval_history ?? [];
  // 领域 / 分级显示名优先取数据字典（中文），字典缺失时回退内置映射
  const domainDict = useDictItems("domain");
  const classDict = useDictItems("data_class");
  const domainName = (code: string | null | undefined) =>
    (domainDict.data?.items ?? []).find((i) => i.item_code === code)?.item_label ?? domainLabel(code ?? undefined);
  const className2 = (code: string | null | undefined) =>
    (classDict.data?.items ?? []).find((i) => i.item_code === code)?.item_label;
  const classInfo = (() => {
    const base = dataClassInfo(dataset?.data_class);
    const label = className2(dataset?.data_class);
    return label ? { ...base, label } : base;
  })();
  const validCreds = credentials.filter((cred) => (cred.status ?? "").toLowerCase() === "valid").length;

  if (query.isLoading) {
    return (
      <div className="p-5">
        <div className="rounded-lg border border-border bg-card px-4 py-12 text-center text-[13px] text-muted-foreground">
          加载中…
        </div>
      </div>
    );
  }
  if (query.isError || !dataset) {
    return (
      <div className="p-5">
        <EmptyState
          icon={Database}
          title="数据集加载失败"
          hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
        />
      </div>
    );
  }

  return (
    <div className="p-5">
      {/* 详情页头 */}
      <PageHeader
        icon={Database}
        backTo="/datasets"
        backLabel="返回数据集列表"
        title={dataset.title}
        extras={
          <>
            <Pill tone={classInfo.tone}>{classInfo.label}</Pill>
            {dataset.grade && <GradeBadge grade={dataset.limited ? "limited" : dataset.grade} />}
          </>
        }
        subtitle={
          <>
            {dataset.dataset_id} · {dataset.node_name ?? dataset.node_id ?? "—"} ·{" "}
            {domainName(dataset.domain)} · 当前版本 {dataset.current_version_no ?? "—"}
          </>
        }
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => toast.info("登记新版本：POST /trace/datasets/{id}/versions 待接入（交互稿 dataset-detail.html）")}
            >
              <Layers />
              登记新版本
            </button>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => toast.info("上报血缘：POST /trace/lineage/events 待接入（交互稿 dataset-detail.html）")}
            >
              <GitBranch />
              上报血缘事件
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setEvaluateOpen(true)}>
              <Play />
              发起评价
            </button>
          </>
        }
      />

      {/* 统计条 */}
      <StatRow>
        <StatCard
          icon={Award}
          tone="ok"
          label="当前等级"
          value={dataset.limited ? "受限" : gradeLabel(dataset.grade)}
          to="/eval/reports"
        />
        <StatCard
          icon={Target}
          tone="main"
          label="总分 · 置信度"
          value={`${dataset.confidence !== undefined && dataset.confidence !== null ? fmtConf(dataset.confidence) : "—"}`}
        />
        <StatCard icon={Layers} tone="info" label={`当前版本 · 共 ${fmtNum(versions.length)} 个`} value={dataset.current_version_no ?? "—"} />
        <StatCard icon={TableProperties} tone="gray" label="记录数" value={fmtNum(dataset.record_count)} />
        <StatCard icon={BadgeCheck} tone="ok" label="有效凭证" value={fmtNum(validCreds)} to="/trace/credentials" />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0">
          {/* 分区页签 */}
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center border-b border-border px-3">
              {TABS.map((item) => {
                const on = tab === item.key;
                const count =
                  item.key === "lineage"
                    ? (lineageQuery.data?.edges ?? []).filter((edge) => edge.broken).length
                    : item.key === "creds"
                      ? credentials.length
                      : item.key === "history"
                        ? evalHistory.length
                        : undefined;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setTab(item.key)}
                    className={`-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                      on
                        ? "border-main-600 font-semibold text-main-600"
                        : "border-transparent text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {item.label}
                    {count !== undefined && count > 0 && (
                      <span
                        className={`rounded-full px-1.5 text-[10.5px] leading-4 tabular-nums ${
                          on ? "bg-main-50 text-main-600" : "bg-gray-100 text-gray-500"
                        }`}
                      >
                        {count}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {tab === "overview" && <OverviewPanel dataset={dataset} versions={versions} />}
            {tab === "lineage" && (
              <LineagePanel
                nodes={lineageQuery.data?.nodes ?? []}
                edges={lineageQuery.data?.edges ?? []}
                loading={lineageQuery.isLoading}
                error={lineageQuery.error instanceof Error ? lineageQuery.error.message : undefined}
              />
            )}
            {tab === "creds" && <CredentialsPanel credentials={credentials} />}
            {tab === "history" && <HistoryPanel history={evalHistory} />}
          </div>
        </div>

        {/* 右侧栏：快捷动作 */}
        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">动作</div>
            <div className="space-y-2">
              <button type="button" className="btn btn-primary w-full" onClick={() => setEvaluateOpen(true)}>
                <Play />
                发起评价
              </button>
              <button type="button" className="btn btn-outline w-full" onClick={() => void navigate("/trace/lineage")}>
                <GitBranch />
                查看血缘图
              </button>
              <button type="button" className="btn btn-outline w-full" onClick={() => void navigate("/eval/reports")}>
                评价报告
              </button>
            </div>
          </div>
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">说明</div>
            <div className="text-[11px] leading-relaxed text-muted-foreground">
              指纹变化会生成新版本并触发复评；高值数据只登记指纹与元数据，明细不出域。评价任务会锁定数据指纹与配置版本。
            </div>
          </div>
        </aside>
      </div>

      <EvaluateDialog open={evaluateOpen} onOpenChange={setEvaluateOpen} dataset={dataset} />
    </div>
  );
}

// ── 概览页签 ────────────────────────────────────────────────────────────────

function OverviewPanel({ dataset, versions }: { dataset: DatasetItem; versions: DatasetVersion[] }) {
  const domainDict = useDictItems("domain");
  const classDict = useDictItems("data_class");
  const domainName = (code: string | null | undefined) =>
    (domainDict.data?.items ?? []).find((i) => i.item_code === code)?.item_label ?? domainLabel(code ?? undefined);
  const dicClassLabel = (classDict.data?.items ?? []).find((i) => i.item_code === dataset.data_class)?.item_label;
  const classInfo = (() => {
    const base = dataClassInfo(dataset.data_class);
    return dicClassLabel ? { ...base, label: dicClassLabel } : base;
  })();
  const versionColumns: DataColumn<DatasetVersion>[] = [
    {
      key: "version",
      header: "版本",
      render: (row) => {
        const no = row.version_no ?? row.version ?? "—";
        const current = row.is_current || no === dataset.current_version_no;
        return (
          <div className="flex items-center gap-1.5 font-medium tabular-nums">
            {no}
            {current && <span className="pill pill-main">当前</span>}
          </div>
        );
      },
    },
    {
      key: "fingerprint",
      header: "指纹",
      className: "px-3 py-2 align-middle",
      render: (row) => <div className="mono break-all">{row.fingerprint ?? "—"}</div>,
    },
    {
      key: "records",
      header: "记录数",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row) => fmtNum(row.record_count),
    },
    {
      key: "note",
      header: "变更说明",
      className: "px-3 py-2 align-middle min-w-[220px] whitespace-normal",
      render: (row) => row.change_note ?? "—",
    },
    { key: "by", header: "登记人", render: (row) => row.registered_by ?? "—" },
    {
      key: "at",
      header: "登记时间",
      className: "px-3 py-2 tabular-nums text-muted-foreground",
      render: (row) => fmtDateTime(row.registered_at ?? row.created_at),
    },
  ];
  return (
    <div className="p-4">
      <dl className="desc-grid">
        <dt>标识</dt>
        <dd className="mono break-all">{dataset.dataset_id}</dd>
        <dt>节点</dt>
        <dd>
          {dataset.node_name ?? "—"}
          {dataset.node_id && <span className="ml-2 font-mono text-[11px] text-gray-500">{dataset.node_id}</span>}
        </dd>
        <dt>领域</dt>
        <dd>{domainName(dataset.domain)}</dd>
        <dt>分级</dt>
        <dd className="flex items-center gap-2">
          <Pill tone={classInfo.tone}>{classInfo.label}</Pill>
        </dd>
        <dt>许可</dt>
        <dd>{dataset.license ?? "—"}</dd>
        <dt>模板标识</dt>
        <dd className="mono">{dataset.template_ref ?? "—"}</dd>
        <dt>当前指纹</dt>
        <dd className="mono break-all">{dataset.fingerprint ?? "—"}</dd>
        <dt>注册时间</dt>
        <dd className="tabular-nums">{fmtDateTime(dataset.registered_at ?? dataset.created_at)}</dd>
        <dt>来源系统</dt>
        <dd>{dataset.source_system ?? "数据集成平台 · 节点推送接口"}</dd>
      </dl>

      <div className="mt-5 flex items-center gap-2">
        <span className="text-[13px] font-semibold">版本列表</span>
        <span className="text-[12px] text-muted-foreground">指纹变化即生成新版本并触发复评</span>
        <span className="flex-1" />
      </div>
      <div className="mt-2 overflow-hidden rounded-lg border border-border">
        <DataTable
          columns={versionColumns}
          rows={versions}
          rowKey={(row, i) => row.version_no ?? row.version ?? String(i)}
        />
      </div>
    </div>
  );
}

// ── 血缘页签（节点/边列表卡，不画布） ───────────────────────────────────────

const TONE_CLASS: Record<string, string> = {
  in: "bg-info-50 text-info-700",
  trans: "bg-main-50 text-main-600",
  out: "bg-success-50 text-success-700",
  warn: "bg-warn-50 text-warn-700",
};

function LineagePanel({
  nodes,
  edges,
  loading,
  error,
}: {
  nodes: LineageNode[];
  edges: LineageEdge[];
  loading?: boolean;
  error?: string;
}) {
  const brokenCount = edges.filter((edge) => edge.broken).length;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <div className="text-[13px] font-semibold">血缘图</div>
        <span className="text-[12px] text-muted-foreground">
          节点 {nodes.length} · 边 {edges.length} · 断点 {brokenCount}
        </span>
        <span className="flex-1" />
        <span className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <span className="inline-block size-2 rounded-sm bg-info-700" />
          采集 / 来源
        </span>
        <span className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <span className="inline-block size-2 rounded-sm" style={{ background: "#7c3aed" }} />
          加工 / 转换
        </span>
        <span className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <span className="inline-block size-2 rounded-sm bg-success-500" />
          数据集 / 产出
        </span>
        <span className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <span className="inline-block size-2 rounded-sm bg-warn-700" />
          人工补录
        </span>
      </div>
      <div className="p-4">
        {loading ? (
          <div className="py-8 text-center text-[13px] text-muted-foreground">血缘图加载中…</div>
        ) : error ? (
          <EmptyState icon={GitBranch} title="血缘图加载失败" hint={error} />
        ) : nodes.length === 0 ? (
          <EmptyState icon={GitBranch} title="暂无血缘数据" hint="上报血缘事件后在此展示上下游关系" />
        ) : (
          <>
            <div className="flex flex-wrap gap-3">
              {nodes.map((node) => (
                <div
                  key={node.key}
                  data-tone={node.tone ?? "trans"}
                  className="flex min-w-[180px] flex-1 items-center gap-2 rounded-lg border border-border bg-card px-2.5 py-2"
                >
                  <span
                    className={`grid size-[30px] shrink-0 place-items-center rounded-lg ${TONE_CLASS[node.tone ?? "trans"] ?? TONE_CLASS.trans}`}
                  >
                    <GitBranch className="size-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate text-[12.5px] font-semibold">{node.label}</span>
                    <span className="block truncate text-[10.5px] text-muted-foreground">{node.sub ?? "—"}</span>
                  </span>
                </div>
              ))}
            </div>
            <div className="mt-4 overflow-hidden rounded-lg border border-border">
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border bg-gray-25">
                    <th className="px-3 py-2 text-left text-xs font-medium whitespace-nowrap text-muted-foreground">上游节点</th>
                    <th className="px-3 py-2 text-center text-xs font-medium text-muted-foreground" aria-label="方向">
                      →
                    </th>
                    <th className="px-3 py-2 text-left text-xs font-medium whitespace-nowrap text-muted-foreground">下游节点</th>
                    <th className="px-3 py-2 text-left text-xs font-medium whitespace-nowrap text-muted-foreground">连续性</th>
                  </tr>
                </thead>
                <tbody>
                  {edges.map((edge, index) => {
                    const source = nodes.find((n) => n.key === edge.source);
                    const target = nodes.find((n) => n.key === edge.target);
                    return (
                      <tr
                        key={`${edge.source}-${edge.target}-${index}`}
                        className="border-b border-border last:border-0 hover:bg-gray-25"
                      >
                        <td className="px-3 py-2">{source?.label ?? edge.source}</td>
                        <td className="px-3 py-2 text-center text-gray-400">→</td>
                        <td className="px-3 py-2">{target?.label ?? edge.target}</td>
                        <td className="px-3 py-2">
                          {edge.broken ? <Pill tone="err">断点</Pill> : <Pill tone="ok">连续</Pill>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
              断点边表示输入指纹与上游输出指纹不衔接，计入 TRU-04 指纹连续性扣分；完整画布视图见血缘图页（交互稿 trace-lineage.html）。
            </div>
          </>
        )}
      </div>
    </div>
  );
}

// ── 凭证页签 ────────────────────────────────────────────────────────────────

const CRED_STATUS: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" }> = {
  valid: { label: "有效", tone: "ok" },
  expiring: { label: "临期", tone: "warn" },
  expired: { label: "过期", tone: "err" },
  revoked: { label: "已吊销", tone: "gray" },
};

function CredentialsPanel({ credentials }: { credentials: DatasetCredential[] }) {
  const credTypeDict = useDictItems("cred_type");
  const credTypeLabel = (code: string | null | undefined) => {
    if (!code) return "—";
    return (credTypeDict.data?.items ?? []).find((i) => i.item_code === code)?.item_label ?? code;
  };
  const columns: DataColumn<DatasetCredential>[] = [
    {
      key: "id",
      header: "凭证编号",
      render: (row) => <div className="mono">{row.credential_id ?? row.cred_id ?? "—"}</div>,
    },
    { key: "type", header: "类型", render: (row) => credTypeLabel(row.cred_type) },
    { key: "issuer", header: "签发方", render: (row) => row.issuer ?? "—" },
    { key: "subject", header: "绑定对象", render: (row) => row.subject ?? "—" },
    {
      key: "valid",
      header: "有效期至",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.valid_until ?? row.expires_at),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = CRED_STATUS[(row.status ?? "").toLowerCase()] ?? {
          label: row.status ?? "—",
          tone: "gray" as const,
        };
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "anchor",
      header: "存证",
      render: (row) =>
        row.anchored === undefined ? (
          "—"
        ) : row.anchored ? (
          <Pill tone="ok">已锚定</Pill>
        ) : (
          <Pill tone="main">已入链</Pill>
        ),
    },
  ];
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <div className="text-[13px] font-semibold">来源凭证</div>
        <span className="text-[12px] text-muted-foreground">共 {credentials.length} 条</span>
      </div>
      <DataTable
        columns={columns}
        rows={credentials}
        rowKey={(row, i) => row.credential_id ?? row.cred_id ?? String(i)}
        empty={<EmptyState icon={BadgeCheck} title="暂无凭证" hint="登记来源凭证后在此展示" />}
      />
    </div>
  );
}

// ── 评价历史页签 ────────────────────────────────────────────────────────────

function HistoryPanel({ history }: { history: DatasetEvalHistory[] }) {
  if (history.length === 0) {
    return (
      <div className="p-4">
        <EmptyState icon={Award} title="暂无评价历史" hint="发起评价并发布报告后在此展示版本链" />
      </div>
    );
  }
  return (
    <div className="p-4">
      <ol className="relative ml-3 border-l border-border">
        {history.map((item, index) => {
          const status = reportStatusInfo(item.status);
          const first = index === 0;
          return (
            <li key={item.report_id ?? index} className={`relative ml-5${index === history.length - 1 ? "" : " pb-5"}`}>
              <span
                className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                  first ? "bg-main-600 ring-4 ring-main-50" : "bg-gray-300"
                }`}
              />
              <div className="text-[13px]">
                <span className="font-semibold">{item.version ?? "—"}</span>
                <GradeBadge grade={item.limited ? "limited" : item.grade} className="ml-2" />
                <Pill tone={status.tone} className="ml-1">
                  {status.label}
                </Pill>
                <span className="ml-2 text-muted-foreground">
                  {fmtDateTime(item.published_at ?? item.created_at)} · {triggerLabel(item.trigger_type)} · 总分{" "}
                  {fmtScore(item.total_score)}
                </span>
              </div>
              <div className="mt-0.5 text-[11px] text-muted-foreground">
                报告 {item.report_id ?? "—"}
                {item.task_id ? ` · 任务 ${item.task_id}` : ""}
                {item.confidence !== undefined && item.confidence !== null ? ` · 置信度 ${fmtConf(item.confidence)}` : ""}
              </div>
            </li>
          );
        })}
      </ol>
      <div className="mt-3 text-[11px] text-muted-foreground">
        已发布的报告只能被新版本替代；任一历史版本都可按其锁定的字典、权重与算子版本复算。
      </div>
    </div>
  );
}
