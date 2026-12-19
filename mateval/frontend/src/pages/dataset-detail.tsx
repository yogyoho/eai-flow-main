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
  Coins,
  Database,
  Download,
  FileJson,
  FileText,
  GitBranch,
  GitCompare,
  Layers,
  Play,
  Plus,
  TableProperties,
  Target,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";
import type { ChangeEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { EvaluateDialog } from "@/components/mev/evaluate-dialog";
import { useCrumb } from "@/components/shell/AppShell";
import { useDictItems } from "@/queries/dict";
import { dataClassInfo, domainLabel, fmtConf, fmtDateTime, fmtNum, fmtScore, gradeLabel, reportStatusInfo, scenarioLabel, triggerLabel } from "@/lib/format";
import { API_BASE, apiFileUrl, apiGet } from "@/lib/api";
import { useDataset, useIngestLineageEvents, useLineageGraph, useRegisterDatasetVersion } from "@/queries/datasets";
import { useCreateSnapshot, useParseAndAttachDoc, useSnapshots } from "@/queries/data";
import type { DocParseAndAttachResult, SnapshotField, SnapshotItem, SnapshotModality } from "@/queries/data";
import { usePermissions } from "@/lib/permissions";
import { useValueAssessments } from "@/queries/modules";
import type { DatasetCredential, DatasetEvalHistory, DatasetItem, DatasetVersion, LineageEdge, LineageNode } from "@/queries/datasets";

const TABS = [
  { key: "overview", label: "概览" },
  { key: "lineage", label: "血缘图" },
  { key: "creds", label: "凭证" },
  { key: "history", label: "评价历史" },
  { key: "snapshots", label: "样本面" },
  { key: "value", label: "价值评估" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

export function DatasetDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [tab, setTab] = useState<TabKey>("overview");
  const [evaluateOpen, setEvaluateOpen] = useState(false);
  const [versionOpen, setVersionOpen] = useState(false);
  const [lineageOpen, setLineageOpen] = useState(false);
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
            {can("mateval:trace") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setVersionOpen(true)}>
                <Layers />
                登记新版本
              </button>
            )}
            {can("mateval:trace") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setLineageOpen(true)}>
                <GitBranch />
                上报血缘事件
              </button>
            )}
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => void navigate(`/trace/cross-checks?dataset_id=${encodeURIComponent(dataset.dataset_id)}`)}
            >
              <GitCompare />
              交叉核验
            </button>
            {can("mateval:evaluate") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setEvaluateOpen(true)}>
                <Play />
                发起评价
              </button>
            )}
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
            {tab === "snapshots" && (
              <SnapshotsPanel
                datasetId={dataset.dataset_id}
                highValue={dataset.data_class === "high_value"}
                canUpload={can("mateval:evaluate")}
                canHighValue={can("mateval:highvalue")}
              />
            )}
            {tab === "value" && <ValuePanel datasetId={dataset.dataset_id} />}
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
      {versionOpen && (
        <VersionDialog datasetId={dataset.dataset_id} onClose={() => setVersionOpen(false)} />
      )}
      {lineageOpen && <LineageDialog datasetId={dataset.dataset_id} onClose={() => setLineageOpen(false)} />}
    </div>
  );
}

// ── 概览页签 ────────────────────────────────────────────────────────────────

function OverviewPanel({ dataset, versions }: { dataset: DatasetItem; versions: DatasetVersion[] }) {
  const navigate = useNavigate();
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
    {
      key: "proof",
      header: "关联存证",
      className: "px-3 py-2 align-middle",
      render: (row) => (
        <span className="mono text-[11px] text-muted-foreground" title={row.proof_id ?? ""}>
          {row.proof_id ?? "—"}
        </span>
      ),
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
        <button
          type="button"
          className="btn btn-outline btn-sm"
          onClick={() => void navigate(`/trace/versions?dataset_id=${encodeURIComponent(dataset.dataset_id)}`)}
        >
          版本谱系
        </button>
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

// ── 价值评估页签 ────────────────────────────────────────────────────────────

function ValuePanel({ datasetId }: { datasetId: string }) {
  const navigate = useNavigate();
  const query = useValueAssessments({ page: 1, pageSize: 10, datasetId });
  const rows = query.data?.items ?? [];
  const latest = rows[0];

  if (query.isLoading) {
    return <div className="px-4 py-8 text-center text-[13px] text-muted-foreground">价值评估加载中…</div>;
  }
  if (query.isError) {
    return (
      <div className="p-4">
        <EmptyState
          icon={Coins}
          title="价值评估加载失败"
          hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
        />
      </div>
    );
  }
  if (!latest) {
    return (
      <div className="p-4">
        <EmptyState
          icon={Coins}
          title="暂无价值评估"
          hint="在评价报告发布后发起价值评估，按场景权重计量复用/交易/赋能成效"
        />
        <div className="mt-3 text-center">
          <button type="button" className="btn btn-primary btn-sm" onClick={() => void navigate("/value/assessments")}>
            <Plus />
            发起价值评估
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4">
      <dl className="desc-grid">
        <dt>评估编号</dt>
        <dd className="mono break-all">{latest.assess_id}</dd>
        <dt>场景</dt>
        <dd>{scenarioLabel(latest.scenario)}</dd>
        <dt>权重配置</dt>
        <dd className="mono break-all">
          {latest.weight_profile_id ?? "—"}
          {latest.weight_profile_version ? `@${latest.weight_profile_version}` : ""}
        </dd>
        <dt>评估窗口</dt>
        <dd className="tabular-nums">{latest.window_months ?? "—"} 个月</dd>
        <dt>价值分</dt>
        <dd className="font-semibold tabular-nums">{fmtScore(latest.value_score)}</dd>
        <dt>置信度</dt>
        <dd className="tabular-nums">
          {fmtConf(latest.confidence)}
          {latest.low_confidence && <Pill tone="warn" className="ml-2">低置信</Pill>}
        </dd>
        <dt>同类排名</dt>
        <dd className="tabular-nums">
          {latest.peer_rank != null && latest.peer_total != null
            ? `第 ${latest.peer_rank} / ${latest.peer_total}`
            : "—"}
        </dd>
        <dt>状态</dt>
        <dd>{latest.status ?? "—"}</dd>
      </dl>
      <div className="mt-4 flex items-center gap-2">
        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => void navigate(`/value/assessments/${encodeURIComponent(latest.assess_id)}`)}
        >
          查看完整评估
        </button>
        <span className="text-[11px] text-muted-foreground">
          共 {query.data?.total ?? rows.length} 次评估；按场景权重与窗口口径计算，低置信结果仅作参考。
        </span>
      </div>
    </div>
  );
}

// ── 登记新版本弹窗 ──────────────────────────────────────────────────────────

function VersionDialog({ datasetId, onClose }: { datasetId: string; onClose: () => void }) {
  const mutation = useRegisterDatasetVersion(datasetId);
  const [fingerprint, setFingerprint] = useState("");
  const [recordCount, setRecordCount] = useState("");
  const [snapshotUri, setSnapshotUri] = useState("");
  const [changeType, setChangeType] = useState("append");
  const [summary, setSummary] = useState("");

  const submit = () => {
    if (!/^sha256:[0-9a-f]{64}$/.test(fingerprint.trim())) {
      toast.error("请填写新版本指纹（sha256:<64hex>）");
      return;
    }
    if (summary.trim().length < 10) {
      toast.error("变更摘要不少于 10 个字符（写入版本谱系，登记后不可修改）");
      return;
    }
    mutation.mutate(
      {
        fingerprint: fingerprint.trim(),
        change_summary: summary.trim(),
        change_type: changeType as "append" | "correct" | "reprocess" | "retract",
        record_count: recordCount.trim() ? Number(recordCount) : null,
        snapshot_uri: snapshotUri.trim() || null,
      },
      {
        onSuccess: () => {
          toast.success("新版本已登记，等待复评");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "登记版本失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-version-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-version-title">
            登记新版本
          </div>
          <div className="dialog-description">
            指纹变化即生成新版本并触发复评；同指纹重复登记会被拒绝。版本只追加不改写，变更类型与摘要将进入版本谱系。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="label text-[13px]">数据集</div>
            <input className="input mono" value={datasetId} readOnly />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">新版本指纹</div>
            <input
              className="input mono"
              placeholder="sha256:…"
              value={fingerprint}
              onChange={(e) => setFingerprint(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">变更类型 *</div>
              <Select
                ariaLabel="变更类型"
                value={changeType}
                onChange={setChangeType}
                options={[
                  { value: "append", label: "追加" },
                  { value: "correct", label: "更正" },
                  { value: "reprocess", label: "重处理" },
                  { value: "retract", label: "撤回" },
                ]}
                width="w-full"
              />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">记录数</div>
              <input
                className="input tabular-nums"
                inputMode="numeric"
                placeholder="可选"
                value={recordCount}
                onChange={(e) => setRecordCount(e.target.value)}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">快照地址</div>
            <input
              className="input mono"
              placeholder="s3://…（可选）"
              value={snapshotUri}
              onChange={(e) => setSnapshotUri(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">变更摘要 *（≥10 字）</div>
            <textarea
              className="textarea h-20 w-full text-[13px]"
              placeholder="说明本次变化的处理内容、来源与影响范围"
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
            />
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={mutation.isPending} onClick={submit}>
            {mutation.isPending ? "登记中…" : "登记版本"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── 上报血缘事件弹窗 ────────────────────────────────────────────────────────

const EVENT_TYPE_OPTIONS = [
  { value: "collect", label: "采集（collect）" },
  { value: "extract", label: "提取（extract）" },
  { value: "clean", label: "清洗（clean）" },
  { value: "crop", label: "裁剪（crop）" },
  { value: "denoise", label: "去噪（denoise）" },
  { value: "parse", label: "解析（parse）" },
  { value: "transform", label: "加工（transform）" },
  { value: "annotate", label: "标注（annotate）" },
  { value: "evaluate", label: "评价（evaluate）" },
  { value: "authorize", label: "授权（authorize）" },
  { value: "publish", label: "发布（publish）" },
];

function LineageDialog({ datasetId, onClose }: { datasetId: string; onClose: () => void }) {
  const mutation = useIngestLineageEvents();
  const [form, setForm] = useState({
    edge_id: "",
    event_type: "transform",
    from_ref: "",
    to_ref: "",
    operator: "",
    operator_version: "",
    actor: "",
    source: "manual",
    input_fingerprint: "",
    output_fingerprint: "",
  });
  const set = (key: keyof typeof form) => (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = () => {
    const missing: string[] = [];
    (["edge_id", "from_ref", "to_ref", "operator", "operator_version", "actor", "input_fingerprint", "output_fingerprint"] as const).forEach(
      (key) => {
        if (!form[key].trim()) missing.push(key);
      },
    );
    if (missing.length > 0) {
      toast.error(`请填写：${missing.join("、")}`);
      return;
    }
    mutation.mutate(
      [
        {
          edge_id: form.edge_id.trim(),
          dataset_id: datasetId,
          event_type: form.event_type,
          from_ref: form.from_ref.trim(),
          to_ref: form.to_ref.trim(),
          operator: form.operator.trim(),
          operator_version: form.operator_version.trim(),
          actor: form.actor.trim(),
          source: form.source,
          input_fingerprint: form.input_fingerprint.trim(),
          output_fingerprint: form.output_fingerprint.trim(),
        },
      ],
      {
        onSuccess: (data) => {
          const rejected = data?.rejected ?? [];
          if (rejected.length > 0) {
            toast.error(`事件被拒绝：${rejected[0]?.reason ?? "校验未通过"}`);
            return;
          }
          toast.success("血缘事件已上报");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "上报失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-lineage-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-lineage-title">
            上报血缘事件
          </div>
          <div className="dialog-description">输入输出指纹不衔接时自动打标断点，计入 TRU-04 扣分。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">事件编号</div>
              <input className="input mono" placeholder="edge-…" value={form.edge_id} onChange={set("edge_id")} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">事件类型</div>
              <Select
                ariaLabel="事件类型"
                value={form.event_type}
                onChange={(v) => setForm((prev) => ({ ...prev, event_type: v }))}
                options={EVENT_TYPE_OPTIONS}
                width="w-full"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">上游对象</div>
              <input className="input mono" placeholder="urn:…" value={form.from_ref} onChange={set("from_ref")} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">下游对象</div>
              <input className="input mono" placeholder="urn:…" value={form.to_ref} onChange={set("to_ref")} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">算子</div>
              <input className="input mono" placeholder="mat.operator.…" value={form.operator} onChange={set("operator")} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">算子版本</div>
              <input
                className="input mono"
                placeholder="1.0.0"
                value={form.operator_version}
                onChange={set("operator_version")}
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="label text-[13px]">操作人</div>
              <input className="input" placeholder="姓名 / 工号" value={form.actor} onChange={set("actor")} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">来源</div>
              <Select
                ariaLabel="来源"
                value={form.source}
                onChange={(v) => setForm((prev) => ({ ...prev, source: v }))}
                options={[
                  { value: "manual", label: "人工补录" },
                  { value: "pipeline", label: "流水线" },
                  { value: "agent", label: "代理" },
                ]}
                width="w-full"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">输入指纹</div>
            <input
              className="input mono"
              placeholder="sha256:…"
              value={form.input_fingerprint}
              onChange={set("input_fingerprint")}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">输出指纹</div>
            <input
              className="input mono"
              placeholder="sha256:…"
              value={form.output_fingerprint}
              onChange={set("output_fingerprint")}
            />
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={mutation.isPending} onClick={submit}>
            {mutation.isPending ? "上报中…" : "上报事件"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── 样本面页签（二期数据快照，设计 §4） ──────────────────────────────────────

const SNAPSHOT_MODALITY_LABELS: Record<string, string> = {
  text: "文本",
  image: "图像",
  tabular: "表格",
  mixed: "混合",
};

const SNAPSHOT_MODALITY_OPTIONS = [
  { value: "", label: "全部模态" },
  { value: "text", label: "文本" },
  { value: "tabular", label: "表格" },
  { value: "image", label: "图像" },
  { value: "mixed", label: "混合" },
];

const SNAPSHOT_PAGE_SIZE = 10;

function schemaSummary(schema: SnapshotField[] | null | undefined): string {
  const names = (schema ?? []).map((field) => field.name).filter(Boolean);
  if (names.length === 0) return "—";
  const shown = names.slice(0, 4).join("、");
  return names.length > 4 ? `${shown} 等 ${names.length} 列` : shown;
}

function SnapshotsPanel({
  datasetId,
  highValue,
  canUpload,
  canHighValue,
}: {
  datasetId: string;
  highValue: boolean;
  canUpload: boolean;
  canHighValue: boolean;
}) {
  const [modality, setModality] = useState("");
  const [page, setPage] = useState(1);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [docOpen, setDocOpen] = useState(false);
  const query = useSnapshots({ datasetId, modality, page, pageSize: SNAPSHOT_PAGE_SIZE });
  const download = useMutation({
    mutationFn: (snapshotId: string) =>
      apiGet<SnapshotItem>(`${API_BASE}/data/snapshots/${encodeURIComponent(snapshotId)}`),
    onSuccess: (data) => {
      const url = apiFileUrl(data.download_url);
      if (!url) {
        toast.error("快照下载地址缺失");
        return;
      }
      window.open(url, "_blank", "noopener");
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "下载失败"),
  });

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const blocked = highValue && !canHighValue;

  const columns: DataColumn<SnapshotItem>[] = [
    {
      key: "id",
      header: "快照编号",
      render: (row) => (
        <div>
          <div className="mono text-[12px]">{row.snapshot_id}</div>
          <div className="mono text-[10.5px] text-gray-500">{row.storage_fingerprint ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "modality",
      header: "模态",
      render: (row) => <Pill tone="gray">{SNAPSHOT_MODALITY_LABELS[row.modality ?? ""] ?? row.modality ?? "—"}</Pill>,
    },
    {
      key: "count",
      header: "样本量",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => fmtNum(row.sample_count),
    },
    {
      key: "schema",
      header: "列定义",
      className: "px-3 py-2 align-middle min-w-[200px] whitespace-normal",
      render: (row) => <span className="text-[12px] text-muted-foreground">{schemaSummary(row.schema)}</span>,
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
        <button
          type="button"
          className="btn btn-ghost btn-text"
          disabled={blocked || download.isPending}
          onClick={() => download.mutate(row.snapshot_id)}
        >
          <Download className="size-3.5" />
          下载
        </button>
      ),
    },
  ];

  if (blocked) {
    return (
      <div className="p-4">
        <EmptyState
          icon={FileJson}
          title="高值数据集样本面受限"
          hint="样本整包不出域：登记与下载均需 mateval:highvalue 权限，请向数据管理员申请。"
        />
      </div>
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
        <div className="text-[13px] font-semibold">样本面</div>
        <span className="text-[12px] text-muted-foreground">共 {total} 个快照</span>
        <Select
          ariaLabel="样本模态"
          value={modality}
          onChange={(value) => {
            setPage(1);
            setModality(value);
          }}
          options={SNAPSHOT_MODALITY_OPTIONS}
          width="w-[120px]"
        />
        <span className="flex-1" />
        {canUpload && (
          <button type="button" className="btn btn-outline btn-sm" onClick={() => setDocOpen(true)}>
            <FileText />
            上传说明文档
          </button>
        )}
        {canUpload && (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setUploadOpen(true)}>
            <Upload />
            上传样本面
          </button>
        )}
      </div>
      <DataTable
        columns={columns}
        rows={rows}
        loading={query.isLoading}
        rowKey={(row) => row.snapshot_id}
        empty={
          query.isError ? (
            <EmptyState
              icon={FileJson}
              title="样本面加载失败"
              hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
            />
          ) : (
            <EmptyState
              icon={FileJson}
              title="暂无数据快照"
              hint="上传样本面后，GEN 文本/图像探针与 REL 表格扫描将直接读取最近快照。"
            />
          )
        }
        footer={
          <TablePagination page={page} pageSize={SNAPSHOT_PAGE_SIZE} total={total} onPageChange={setPage} />
        }
      />
      <div className="border-t border-border px-4 py-3 text-[11px] leading-relaxed text-muted-foreground">
        样本整包以 canonical JSON 存对象存储，库内只保留 key、指纹与列定义；上传与下载计入审计。
      </div>
      {uploadOpen && (
        <SnapshotDialog datasetId={datasetId} highValue={highValue} onClose={() => setUploadOpen(false)} />
      )}
      {docOpen && <DocParseDialog datasetId={datasetId} onClose={() => setDocOpen(false)} />}
    </div>
  );
}

/** 上传样本面：记录为 JSON 数组；图像模态要求每条带 image_b64（base64，PNG/JPEG）。 */
function SnapshotDialog({
  datasetId,
  highValue,
  onClose,
}: {
  datasetId: string;
  highValue: boolean;
  onClose: () => void;
}) {
  const create = useCreateSnapshot();
  const [modality, setModality] = useState<SnapshotModality>("tabular");
  const [records, setRecords] = useState("");
  const [schema, setSchema] = useState("");
  const [declaredRatio, setDeclaredRatio] = useState("");

  const parseJsonArray = (raw: string, label: string): unknown[] | null | undefined => {
    if (!raw.trim()) return label === "列定义" ? null : undefined;
    try {
      const value: unknown = JSON.parse(raw);
      if (!Array.isArray(value)) {
        toast.error(`${label}必须是 JSON 数组`);
        return undefined;
      }
      return value;
    } catch (error) {
      toast.error(`${label}解析失败：${error instanceof Error ? error.message : "JSON 格式错误"}`);
      return undefined;
    }
  };

  const submit = () => {
    const parsedRecords = parseJsonArray(records, "记录");
    if (!parsedRecords || parsedRecords.length === 0) {
      toast.error("请填写至少一条记录（JSON 数组）");
      return;
    }
    const parsedSchema = parseJsonArray(schema, "列定义");
    if (parsedSchema === undefined) return;
    // 申报合成占比（GEN-02 对账面，GEN-02@1.1.0 起参与公式）：可空；填了须为 0~1 数值。
    let declared: number | undefined;
    if (declaredRatio.trim()) {
      const value = Number(declaredRatio.trim());
      if (!Number.isFinite(value) || value < 0 || value > 1) {
        toast.error("申报合成占比须为 0~1 之间的数值");
        return;
      }
      declared = value;
    }
    create.mutate(
      {
        dataset_id: datasetId,
        modality,
        records: parsedRecords as Array<Record<string, unknown>>,
        schema: parsedSchema as SnapshotField[] | null,
        metadata: declared === undefined ? undefined : { declared_synthesis_ratio: declared },
      },
      {
        onSuccess: (data) => {
          toast.success(`样本面已登记（${fmtNum(data.sample_count)} 条）`);
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "上传样本面失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-snapshot-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-snapshot-title">
            上传样本面
          </div>
          <div className="dialog-description">
            样本整包按 canonical JSON 存对象存储，库内只留存 key、指纹与列定义。
            {highValue ? " 高值数据集另需 mateval:highvalue 权限。" : ""}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="space-y-1.5">
            <div className="label text-[13px]">数据集 · 模态</div>
            <div className="grid grid-cols-[minmax(0,1fr)_160px] gap-3">
              <input className="input mono" value={datasetId} readOnly />
              <Select
                ariaLabel="样本模态"
                value={modality}
                onChange={(value) => setModality(value as SnapshotModality)}
                options={[
                  { value: "tabular", label: "表格" },
                  { value: "text", label: "文本" },
                  { value: "image", label: "图像" },
                  { value: "mixed", label: "混合" },
                ]}
                width="w-full"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">记录（JSON 数组）</div>
            <textarea
              className="textarea mono h-40 w-full text-[12px]"
              placeholder={
                modality === "image"
                  ? '[{"key":"img-1","media_type":"image/png","image_b64":"iVBORw0KGgo…"}]'
                  : modality === "text"
                    ? '[{"text":"900℃ 持久寿命 320 h，断口为沿晶。"}]'
                    : '[{"composition.total":100.0,"tensile_strength":812.0}]'
              }
              value={records}
              onChange={(e) => setRecords(e.target.value)}
            />
            <div className="text-[11px] text-muted-foreground">
              表格按列名取值；图像每条须带 image_b64（base64）；混合记录可同时带 text 与 image_b64。
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">列定义（可选，JSON 数组）</div>
            <textarea
              className="textarea mono h-20 w-full text-[12px]"
              placeholder='[{"name":"composition.total","type":"number","unit":"wt%"}]'
              value={schema}
              onChange={(e) => setSchema(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">申报合成占比（可选，0~1）</div>
            <input
              className="input mono w-[160px]"
              placeholder="如 0.30"
              value={declaredRatio}
              onChange={(e) => setDeclaredRatio(e.target.value)}
            />
            <div className="text-[11px] text-muted-foreground">
              GEN-02「合成占比透明度」的申报面：填写后与鉴定检出占比对账计分；不填走融合分档代理口径。
            </div>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            {create.isPending ? "上传中…" : "上传样本面"}
          </button>
        </div>
      </div>
    </div>
  );
}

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

/** 上传说明文档（DOC 生产端 P2）：docx/pdf → 解析为 document_parse 并随快照落库。 */
const DOC_BASIC_FIELDS: Array<[string, string]> = [
  ["title", "标题"],
  ["material_system", "材料体系"],
  ["process", "工艺"],
  ["test_standard", "测试标准"],
  ["version", "版本"],
  ["owner", "责任人"],
];
const DOC_CONTENT_FIELDS: Array<[string, string]> = [
  ["composition", "成分"],
  ["process", "工艺"],
  ["performance", "性能"],
  ["conclusion", "结论"],
];

function DocFieldState({ label, filled }: { label: string; filled: boolean }) {
  return (
    <span className={`text-[12px] ${filled ? "text-gray-800" : "text-muted-foreground"}`}>
      <span className={filled ? "text-green-600" : "text-gray-400"}>{filled ? "✓" : "✗"}</span> {label}
    </span>
  );
}

function DocParseDialog({ datasetId, onClose }: { datasetId: string; onClose: () => void }) {
  const parse = useParseAndAttachDoc(datasetId);
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<DocParseAndAttachResult | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const acceptFile = (f: File | undefined | null) => {
    if (!f) return;
    const ext = f.name.split(".").pop()?.toLowerCase();
    if (ext !== "docx" && ext !== "pdf") {
      toast.error("仅支持 .docx 或 .pdf 文件");
      return;
    }
    setFile(f);
    setResult(null);
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    acceptFile(e.dataTransfer.files?.[0]);
  };

  const submit = () => {
    if (!file) {
      toast.error("请选择 docx 或 pdf 文件");
      return;
    }
    parse.mutate(file, {
      onSuccess: (data) => {
        setResult(data);
        toast.success("说明文档已解析并登记快照");
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "解析失败"),
    });
  };

  const basic = result?.document_parse?.basic ?? {};
  const content = result?.document_parse?.content ?? {};
  const extraction = result?.extraction;
  const filledCount =
    DOC_BASIC_FIELDS.filter(([k]) => basic[k]).length +
    DOC_CONTENT_FIELDS.filter(([k]) => content[k]).length;

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-doc-parse-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-doc-parse-title">
            上传说明文档
          </div>
          <div className="dialog-description">
            docx 按模板契约直接解析（不调 LLM）；pdf 或非模板 docx 走平台 OCR + LLM 抽取，
            逐字段附原文引用并通过硬门校验——模型猜的值不会进入产物。产物随数据快照落库
            （append-only），重跑评价任务后 DOC-01/02 与报告门槛即生效。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div
            role="button"
            tabIndex={0}
            className={`mt-1 flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors ${
              dragOver ? "border-main-400 bg-main-50" : "border-border hover:border-ring/60"
            }`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={onDrop}
            onClick={() => fileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") fileInputRef.current?.click();
            }}
          >
            <FileText className="size-8 text-muted-foreground" />
            {file ? (
              <div>
                <div className="text-[13px] font-medium text-gray-800">{file.name}</div>
                <div className="text-[11px] text-muted-foreground">{(file.size / 1024).toFixed(0)} KB · 点击更换</div>
              </div>
            ) : (
              <div>
                <div className="text-[13px] text-gray-700">拖拽文件到此处，或点击选择</div>
                <div className="text-[11px] text-muted-foreground">支持 .docx / .pdf</div>
              </div>
            )}
            <input
              ref={fileInputRef}
              type="file"
              accept=".docx,.pdf"
              className="hidden"
              onChange={(e) => acceptFile(e.target.files?.[0])}
            />
          </div>
          {parse.isPending && (
            <div className="flex items-center gap-2 rounded-lg bg-main-50 px-3 py-2 text-[12px] text-main-700">
              <div className="size-3 animate-spin rounded-full border-2 border-main-600 border-t-transparent" />
              正在解析{file?.name.endsWith(".pdf") ? "（OCR + LLM，可能需要数分钟）" : "…"}
            </div>
          )}
          {result && (
            <div className="space-y-2 rounded-lg border border-border bg-gray-25 p-3">
              <div className="flex items-center gap-2 text-[12px]">
                <Pill tone={result.producer === "doc-engine" ? "info" : "main"}>
                  {result.producer === "doc-engine" ? "模板契约直配" : "OCR + LLM 抽取"}
                </Pill>
                <span className="mono text-[11px] text-muted-foreground">{result.snapshot_id}</span>
                <span className="ml-auto text-[11px] font-medium text-gray-700">已填写 {filledCount}/10 项</span>
              </div>
              <div className="space-y-1">
                <div className="text-[11px] font-medium text-muted-foreground">基本信息（DOC-01，6 项）</div>
                <div className="grid grid-cols-3 gap-x-3 gap-y-0.5">
                  {DOC_BASIC_FIELDS.map(([key, label]) => (
                    <DocFieldState key={key} label={label} filled={Boolean(basic[key])} />
                  ))}
                </div>
              </div>
              <div className="space-y-1">
                <div className="text-[11px] font-medium text-muted-foreground">内容章节（DOC-02，4 项）</div>
                <div className="grid grid-cols-4 gap-x-3 gap-y-0.5">
                  {DOC_CONTENT_FIELDS.map(([key, label]) => (
                    <DocFieldState key={key} label={label} filled={Boolean(content[key])} />
                  ))}
                </div>
              </div>
              {extraction && (extraction.dropped_fields?.length || extraction.low_confidence_fields?.length) ? (
                <div className="space-y-1 rounded border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                  {extraction.dropped_fields?.length ? (
                    <div>引用校验未通过（已丢弃）：{extraction.dropped_fields.join("、")}</div>
                  ) : null}
                  {extraction.low_confidence_fields?.length ? (
                    <div>低置信未采纳（补齐后可重传）：{extraction.low_confidence_fields.join("、")}</div>
                  ) : null}
                </div>
              ) : null}
              <div className="text-[11px] text-muted-foreground">
                重跑评价任务后，DOC-01/02 按本产物计分；doc_score &lt; 0.60 时报告受限。
              </div>
            </div>
          )}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            关闭
          </button>
          <button type="button" className="btn btn-primary" disabled={!file || parse.isPending} onClick={submit}>
            {parse.isPending ? "解析中…" : "解析并登记"}
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          ×
        </button>
      </div>
    </div>
  );
}
