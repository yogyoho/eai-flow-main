/**
 * P-21 插件管理与审核（照原型 p-21-plugin-management.html）。
 *
 * 平台不执行插件代码：只登记 manifest、代码包地址与回归结果。
 * 通过率 < 100% 禁止发布；LLM 生成插件必须人工审核后才能进入回归。
 */
import {
  Ban,
  Blocks,
  Bot,
  CircleCheck,
  CircleX,
  Download,
  Flag,
  KeyRound,
  ListChecks,
  Lock,
  PackageCheck,
  Plus,
  RefreshCw,
  Server,
  TriangleAlert,
  Upload,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { API_BASE, apiDownload } from "@/lib/api";
import { fmtDateTime, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useCreatePlugin,
  usePlugin,
  usePluginStats,
  usePlugins,
  usePublishPlugin,
  useRecordRegression,
  useReviewPlugin,
  useRetirePlugin,
  useSubmitPlugin,
} from "@/queries/plugins";
import type { PluginItem, PluginRegression, PluginRegressionCase } from "@/queries/plugins";

const KIND_OPTIONS = [
  { value: "", label: "全部类型" },
  { value: "parser", label: "解析器" },
  { value: "validator", label: "校验器" },
  { value: "detector", label: "检测器" },
  { value: "adapter", label: "适配器" },
];

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "parsed", label: "已解析" },
  { value: "in_review", label: "审核中" },
  { value: "reviewed", label: "已审核" },
  { value: "regression_failed", label: "回归失败" },
  { value: "regression_passed", label: "回归通过" },
  { value: "published", label: "已发布" },
  { value: "rejected", label: "已驳回" },
  { value: "retired", label: "已退役" },
];

const SOURCE_OPTIONS = [
  { value: "", label: "全部来源" },
  { value: "human", label: "人工" },
  { value: "llm", label: "LLM 生成" },
];

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  parsed: { label: "已解析", tone: "info" },
  in_review: { label: "审核中", tone: "warn" },
  reviewed: { label: "已审核", tone: "info" },
  regression_failed: { label: "回归失败", tone: "err" },
  regression_passed: { label: "回归通过", tone: "ok" },
  published: { label: "已发布", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  retired: { label: "已退役", tone: "gray" },
};

function rateOf(plugin: PluginItem): number | null {
  const regression = plugin.latest_regression;
  return regression ? regression.passed_rate : null;
}

function UploadDialog({ onClose }: { onClose: () => void }) {
  const create = useCreatePlugin();
  const [pluginId, setPluginId] = useState("");
  const [version, setVersion] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState("parser");
  const [generatedBy, setGeneratedBy] = useState("human");
  const [author, setAuthor] = useState("");
  const [description, setDescription] = useState("");
  const [entrypoint, setEntrypoint] = useState("");
  const [codeUri, setCodeUri] = useState("");
  const [codeDigest, setCodeDigest] = useState("");
  const [network, setNetwork] = useState(false);

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-plugin-upload">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-plugin-upload">
            上传插件
          </div>
          <div className="dialog-description">
            上传后进入解析与人工审核；LLM 生成的插件同样走人工审核分支。平台只登记，不执行代码。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="label text-[13px]">插件标识 *</span>
              <input className="input w-full mono" placeholder="plugin-xrd-parser" value={pluginId} onChange={(e) => setPluginId(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">版本 *</span>
              <input className="input w-full mono" placeholder="1.4.4" value={version} onChange={(e) => setVersion(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">插件名 *</span>
              <input className="input w-full" value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">类型</span>
              <Select ariaLabel="插件类型" value={kind} onChange={setKind} options={KIND_OPTIONS.slice(1)} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">来源</span>
              <Select ariaLabel="插件来源" value={generatedBy} onChange={setGeneratedBy} options={SOURCE_OPTIONS.slice(1)} width="w-full" />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">作者</span>
              <input className="input w-full" value={author} onChange={(e) => setAuthor(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">入口 entrypoint *</span>
              <input className="input w-full mono" placeholder="plugin_xrd.parser:parse" value={entrypoint} onChange={(e) => setEntrypoint(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">代码包地址</span>
              <input className="input w-full mono" placeholder="mev/plugins/xrd-parser-1.4.4.zip" value={codeUri} onChange={(e) => setCodeUri(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">代码包指纹</span>
              <input className="input w-full mono" placeholder="sha256:<64 hex>" value={codeDigest} onChange={(e) => setCodeDigest(e.target.value)} />
            </label>
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">说明</span>
              <textarea className="input min-h-[60px] w-full" value={description} onChange={(e) => setDescription(e.target.value)} />
            </label>
          </div>
          <label className="flex items-center gap-2 text-[13px]">
            <input type="checkbox" className="checkbox size-3.5" checked={network} onChange={(e) => setNetwork(e.target.checked)} />
            需要网络访问（默认禁止；声明后仍需人工审核）
          </label>
          <div className="flex items-start gap-2 rounded-lg border border-border bg-gray-25 p-3 text-[12px] text-muted-foreground">
            <Lock className="mt-0.5 size-4 shrink-0" />
            <span>版本不可覆盖：同名插件已存在时只能升版，旧版本继续供历史任务使用。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={create.isPending}
            onClick={() => {
              if (!pluginId.trim() || !version.trim() || !name.trim() || !entrypoint.trim()) {
                toast.error("插件标识、版本、名称与 entrypoint 必填");
                return;
              }
              if (codeDigest.trim() && !/^sha256:[0-9a-f]{64}$/.test(codeDigest.trim())) {
                toast.error("代码包指纹格式应为 sha256:<64 hex>");
                return;
              }
              create.mutate(
                {
                  plugin_id: pluginId.trim(),
                  version: version.trim(),
                  name: name.trim(),
                  kind,
                  generated_by: generatedBy,
                  author: author.trim() || null,
                  description: description.trim() || null,
                  manifest: { entrypoint: entrypoint.trim(), kind, permissions: { network } },
                  code_uri: codeUri.trim() || null,
                  code_digest: codeDigest.trim() || null,
                  sandbox: { network, filesystem: "readonly:/work", cpu: 2, memory_gb: 2, timeout_seconds: 60 },
                },
                {
                  onSuccess: () => {
                    toast.success("插件已登记，状态为已解析");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
                },
              );
            }}
          >
            <Upload className="size-3.5" />
            登记插件
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function ReviewDialog({ plugin, onClose }: { plugin: PluginItem; onClose: () => void }) {
  const review = useReviewPlugin();
  const [note, setNote] = useState("");

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-plugin-review">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-plugin-review">
            插件审核
          </div>
          <div className="dialog-description">
            <span className="mono">{plugin.plugin_id}</span> {plugin.version} · {plugin.source_label} · {plugin.kind_label}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          {plugin.generated_by === "llm" && (
            <div className="alert-bar alert-bar-warn !mb-0">
              <Bot className="size-4" />
              <span>该插件由 LLM 生成，必须人工逐项审核；不得跳过审核直接进入回归。</span>
            </div>
          )}
          <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
            <dt>入口</dt>
            <dd className="mono break-all">{String(plugin.manifest?.entrypoint ?? "—")}</dd>
            <dt>代码包</dt>
            <dd className="mono break-all">{plugin.code_uri ?? "未登记"}</dd>
            <dt>指纹</dt>
            <dd className="mono break-all">{plugin.code_digest ?? "未登记"}</dd>
            <dt>签名</dt>
            <dd>{plugin.signature ? <Pill tone="ok">已签名</Pill> : <Pill tone="gray">未签名</Pill>}</dd>
            <dt>作者</dt>
            <dd>{plugin.author ?? "—"}</dd>
          </dl>
          <div className="space-y-2 text-[13px]">
            <div className="flex items-start gap-2">
              <CircleCheck className="mt-0.5 size-4 shrink-0 text-success-700" />
              <span>manifest 结构校验通过（entrypoint / permissions）</span>
            </div>
            <div className="flex items-start gap-2">
              <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn-700" />
              <span>平台未执行代码包；请在平台外完成静态扫描与依赖核对。</span>
            </div>
          </div>
          <label className="block space-y-1.5">
            <span className="label text-[13px]">
              审核意见<span className="text-error-700">*</span>
            </span>
            <textarea className="input min-h-[80px] w-full" value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-ghost text-error-600"
            disabled={review.isPending}
            onClick={() => {
              if (!note.trim()) {
                toast.error("驳回必须填写原因");
                return;
              }
              review.mutate(
                { pluginId: plugin.plugin_id, version: plugin.version, approve: false, note: note.trim() },
                {
                  onSuccess: () => {
                    toast.success("插件已驳回");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "驳回失败"),
                },
              );
            }}
          >
            驳回
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={review.isPending}
            onClick={() => {
              review.mutate(
                { pluginId: plugin.plugin_id, version: plugin.version, approve: true, note: note.trim() || undefined },
                {
                  onSuccess: () => {
                    toast.success("审核通过，进入回归队列");
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "审核失败"),
                },
              );
            }}
          >
            通过并进入回归
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function RegressionDialog({ plugin, onClose }: { plugin: PluginItem; onClose: () => void }) {
  const record = useRecordRegression();
  const [suiteId, setSuiteId] = useState("parser-fixtures@2026-11");
  const [total, setTotal] = useState("50");
  const [passed, setPassed] = useState("50");
  const [duration, setDuration] = useState("41");
  const [failures, setFailures] = useState<PluginRegressionCase[]>([]);

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-plugin-regression">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-plugin-regression">
            回传回归结果
          </div>
          <div className="dialog-description">
            <span className="mono">{plugin.plugin_id}</span> {plugin.version} · 回归执行在平台外完成，这里只登记结果。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5 sm:col-span-2">
              <span className="label text-[13px]">回归用例集 *</span>
              <input className="input w-full mono" value={suiteId} onChange={(e) => setSuiteId(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">用例总数 *</span>
              <input className="input w-full tabular-nums" value={total} onChange={(e) => setTotal(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">通过数 *</span>
              <input className="input w-full tabular-nums" value={passed} onChange={(e) => setPassed(e.target.value)} />
            </label>
            <label className="space-y-1.5">
              <span className="label text-[13px]">耗时（秒）</span>
              <input className="input w-full tabular-nums" value={duration} onChange={(e) => setDuration(e.target.value)} />
            </label>
            <div className="space-y-1.5">
              <span className="label text-[13px]">失败数</span>
              <div className="flex h-8 items-center rounded-md border border-border px-2.5 text-[13px] tabular-nums">
                {Math.max(0, (Number(total) || 0) - (Number(passed) || 0))}
              </div>
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-border">
            <div className="flex items-center gap-2 border-b border-border bg-gray-25 px-3 py-2 text-[12px] text-muted-foreground">
              <span>失败用例明细（可选）</span>
              <span className="flex-1" />
              <button
                type="button"
                className="btn btn-ghost btn-text"
                onClick={() => setFailures((prev) => [...prev, { case: "", input: "", expected: "", actual: "", result: "fail" }])}
              >
                <Plus className="size-3.5" />
                添加
              </button>
            </div>
            {failures.length === 0 ? (
              <div className="px-3 py-3 text-[12px] text-muted-foreground">暂无失败用例明细。</div>
            ) : (
              <div className="space-y-2 p-3">
                {failures.map((item, index) => (
                  <div key={index} className="grid gap-1.5 sm:grid-cols-4">
                    {(["case", "input", "expected", "actual"] as const).map((field) => (
                      <input
                        key={field}
                        className="input h-7 mono text-[11px]"
                        placeholder={field}
                        value={(item[field] as string | null | undefined) ?? ""}
                        onChange={(event) =>
                          setFailures((prev) =>
                            prev.map((row, i) => (i === index ? { ...row, [field]: event.target.value } : row)),
                          )
                        }
                      />
                    ))}
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="alert-bar alert-bar-info !mb-0">
            <Flag className="size-4" />
            <span>通过率 = 通过数 / 总数，由服务端计算；最新一次结果决定能否发布。</span>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={record.isPending}
            onClick={() => {
              const totalNum = Number(total);
              const passedNum = Number(passed);
              if (!suiteId.trim() || totalNum <= 0 || passedNum < 0 || passedNum > totalNum) {
                toast.error("请填写用例集与合法计数");
                return;
              }
              record.mutate(
                {
                  pluginId: plugin.plugin_id,
                  version: plugin.version,
                  body: {
                    suite_id: suiteId.trim(),
                    total: totalNum,
                    passed: passedNum,
                    duration_seconds: Number(duration) || null,
                    detail: failures.filter((item) => item.case.trim()),
                  },
                },
                {
                  onSuccess: (data) => {
                    toast.success(
                      `回归结果已登记：${data.status === "regression_passed" ? "通过" : "未通过"} ${fmtPercent(data.latest_regression?.passed_rate ?? 0)}`,
                    );
                    onClose();
                  },
                  onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
                },
              );
            }}
          >
            登记回归结果
          </button>
        </div>
        <button type="button" className="btn btn-ghost btn-icon-sm absolute top-2 right-2" onClick={onClose} aria-label="关闭">
          <X />
        </button>
      </div>
    </div>
  );
}

function FailureDialog({ regression, plugin, onClose }: { regression: PluginRegression; plugin: PluginItem; onClose: () => void }) {
  const failures = regression.detail.filter((item) => item.result === "fail");
  const columns: DataColumn<PluginRegressionCase>[] = [
    { key: "case", header: "用例", render: (row) => <span className="mono">{row.case}</span> },
    { key: "input", header: "输入", render: (row) => <span className="mono text-muted-foreground">{row.input ?? "—"}</span> },
    { key: "expected", header: "期望", render: (row) => row.expected ?? "—" },
    { key: "actual", header: "实际", render: (row) => <span className="text-error-700">{row.actual ?? "—"}</span> },
    { key: "result", header: "结果", render: () => <Pill tone="err">失败</Pill> },
  ];
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-plugin-failure">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-plugin-failure">
            回归失败详情
          </div>
          <div className="dialog-description">
            <span className="mono">{plugin.plugin_id}</span> {plugin.version} · {regression.suite_id} ·{' '}
            {regression.passed}/{regression.total} 通过
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <DataTable
            columns={columns}
            rows={failures}
            rowKey={(row, index) => `${row.case}-${index}`}
            empty={<EmptyState icon={CircleX} title="没有失败用例明细" hint="回归结果只回传了计数，未附失败明细。" />}
          />
          <div className="alert-bar alert-bar-warn !mb-0">
            <TriangleAlert className="size-4" />
            <span>通过率 {fmtPercent(regression.passed_rate)} 未达 100%，发布按钮保持禁用；退回作者修复后升版重新回归。</span>
          </div>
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

export function ConfigPlugins() {
  const { can } = usePermissions();
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [keyword, setKeyword] = useState("");
  const [selectedKey, setSelectedKey] = useState("");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [reviewTarget, setReviewTarget] = useState<PluginItem | null>(null);
  const [regressionTarget, setRegressionTarget] = useState<PluginItem | null>(null);
  const [failureTarget, setFailureTarget] = useState<{ plugin: PluginItem; regression: PluginRegression } | null>(null);

  const list = usePlugins({
    page: 1,
    pageSize: 100,
    kind: kind || undefined,
    status: status || undefined,
    generatedBy: source || undefined,
    keyword: keyword || undefined,
  });
  const stats = usePluginStats();
  const rows = list.data?.items ?? [];

  useEffect(() => {
    if (selectedKey) return;
    const first = rows[0];
    if (first) setSelectedKey(`${first.plugin_id}@${first.version}`);
  }, [rows, selectedKey]);

  const splitIndex = selectedKey.indexOf("@");
  const focusId = splitIndex > 0 ? selectedKey.slice(0, splitIndex) : "";
  const focusVersion = splitIndex > 0 ? selectedKey.slice(splitIndex + 1) : "";
  const detail = usePlugin(focusId || undefined, focusVersion || undefined);
  const focus = detail.data ?? rows.find((row) => `${row.plugin_id}@${row.version}` === selectedKey) ?? null;

  const submitMut = useSubmitPlugin();
  const publishMut = usePublishPlugin();
  const retireMut = useRetirePlugin();

  const fail = (error: unknown, fallback: string) => toast.error(error instanceof Error ? error.message : fallback);

  const doSubmit = (plugin: PluginItem) => {
    submitMut.mutate(
      { pluginId: plugin.plugin_id, version: plugin.version },
      { onSuccess: () => toast.success("已提交审核"), onError: (error) => fail(error, "提交失败") },
    );
  };

  const doPublish = (plugin: PluginItem) => {
    const rate = rateOf(plugin);
    if (rate !== null && rate < 1) {
      toast.error("回归通过率不足 100%，不能发布");
      return;
    }
    if (!window.confirm(`确认发布 ${plugin.plugin_id}@${plugin.version}？发布后版本不可覆盖。`)) return;
    publishMut.mutate(
      { pluginId: plugin.plugin_id, version: plugin.version },
      { onSuccess: () => toast.success("插件已发布"), onError: (error) => fail(error, "发布失败") },
    );
  };

  const doRetire = (plugin: PluginItem) => {
    const reason = window.prompt("退役理由（必填）", "");
    if (!reason?.trim()) return;
    retireMut.mutate(
      { pluginId: plugin.plugin_id, version: plugin.version, reason: reason.trim() },
      { onSuccess: () => toast.success("插件已退役"), onError: (error) => fail(error, "退役失败") },
    );
  };

  const exportList = () => {
    const params = new URLSearchParams();
    if (kind) params.set("kind", kind);
    if (status) params.set("status", status);
    if (source) params.set("generated_by", source);
    if (keyword.trim()) params.set("keyword", keyword.trim());
    const qs = params.toString();
    void apiDownload(`${API_BASE}/meta/plugins/export${qs ? `?${qs}` : ""}`, "plugins.csv")
      .then(() => toast.success("插件清单已开始下载"))
      .catch((error: unknown) => fail(error, "导出失败"));
  };

  const columns: DataColumn<PluginItem>[] = [
    {
      key: "plugin",
      header: "插件",
      render: (row) => (
        <div className="min-w-[180px]">
          <button
            type="button"
            className="text-left font-medium hover:text-main-600"
            onClick={() => setSelectedKey(`${row.plugin_id}@${row.version}`)}
          >
            {row.name}
          </button>
          <div className="mono text-[11px] text-gray-500">{row.plugin_id}</div>
        </div>
      ),
    },
    { key: "kind", header: "类型", render: (row) => row.kind_label ?? row.kind },
    { key: "version", header: "版本", render: (row) => <span className="mono">{row.version}</span> },
    {
      key: "source",
      header: "来源",
      render: (row) => <Pill tone={row.generated_by === "llm" ? "warn" : "gray"}>{row.source_label ?? row.generated_by}</Pill>,
    },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={STATUS_INFO[row.status]?.tone ?? "gray"}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>,
    },
    {
      key: "rate",
      header: "回归通过率",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right tabular-nums",
      render: (row) => {
        const rate = rateOf(row);
        if (rate === null) return <span className="text-muted-foreground">—</span>;
        return <span className={rate < 1 ? "text-error-700" : undefined}>{fmtPercent(rate)}</span>;
      },
    },
    { key: "updated", header: "更新时间", render: (row) => <span className="mono text-[11px] text-gray-500">{fmtDateTime(row.updated_at)}</span> },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          {row.status === "parsed" && can("mateval:config") && (
            <button type="button" className="btn btn-ghost btn-text" onClick={() => doSubmit(row)}>
              提交审核
            </button>
          )}
          {row.status === "in_review" && can("mateval:approve") && (
            <button type="button" className="btn btn-ghost btn-text" onClick={() => setReviewTarget(row)}>
              审核
            </button>
          )}
          {["reviewed", "regression_failed", "regression_passed"].includes(row.status) && can("mateval:config") && (
            <button type="button" className="btn btn-ghost btn-text" onClick={() => setRegressionTarget(row)}>
              回传回归
            </button>
          )}
          {row.status === "regression_failed" && row.latest_regression && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() => setFailureTarget({ plugin: row, regression: row.latest_regression! })}
            >
              查看失败
            </button>
          )}
          {row.status === "regression_passed" && can("mateval:approve") && (
            <button type="button" className="btn btn-ghost btn-text" onClick={() => doPublish(row)}>
              发布
            </button>
          )}
          {row.status === "published" && (
            <button
              type="button"
              className="btn btn-ghost btn-text"
              onClick={() => toast.success(`代码包：${row.code_uri ?? "未登记"}`)}
            >
              代码包
            </button>
          )}
          {row.status === "published" && can("mateval:approve") && (
            <button type="button" className="btn btn-ghost btn-text text-error-600" onClick={() => doRetire(row)}>
              退役
            </button>
          )}
        </div>
      ),
    },
  ];

  const regression = focus?.latest_regression ?? null;
  const rate = regression ? regression.passed_rate : null;
  const llmPending = stats.data?.llm_pending_review ?? 0;
  const sandbox = (focus?.sandbox ?? {}) as Record<string, unknown>;

  return (
    <div className="p-5">
      <PageHeader
        icon={Blocks}
        title="插件管理与审核"
        subtitle="标准与配置 / 解析 · 校验 · 检测插件 · 状态机 解析 → 审核 → 回归 → 发布 · 回归通过率 < 100% 禁止发布"
        extras={<Pill tone="info">P-21</Pill>}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => void list.refetch()}>
              <RefreshCw />
              刷新
            </button>
            {can("mateval:config") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setUploadOpen(true)}>
                <Upload />
                上传插件
              </button>
            )}
          </>
        }
      />

      <StatRow>
        <StatCard icon={CircleCheck} tone="ok" label="已发布" value={stats.data?.by_status.published ?? 0} />
        <StatCard icon={ListChecks} tone="warn" label="审核中" value={stats.data?.by_status.in_review ?? 0} />
        <StatCard icon={CircleX} tone="err" label="回归失败" value={stats.data?.by_status.regression_failed ?? 0} />
        <StatCard icon={Bot} tone="info" label="LLM 生成待人工审核" value={llmPending} />
      </StatRow>

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">类型：</span>
          <Select ariaLabel="插件类型" value={kind} onChange={setKind} options={KIND_OPTIONS} width="w-[120px]" />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="插件状态" value={status} onChange={setStatus} options={STATUS_OPTIONS} width="w-[120px]" />
          <span className="text-[13px] text-muted-foreground">来源：</span>
          <Select ariaLabel="插件来源" value={source} onChange={setSource} options={SOURCE_OPTIONS} width="w-[120px]" />
          <input
            className="input w-[200px]"
            placeholder="插件名 / 版本 / 作者"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
          <span className="flex-1" />
          <Pill tone="gray">共 {stats.data?.all ?? 0} 个</Pill>
          <button type="button" className="btn btn-outline btn-sm" onClick={exportList}>
            <Download />
            导出清单
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          插件版本不可覆盖，只能升版；已发布版本进入报告与任务锁定字段。平台不执行插件代码，只登记 manifest、代码包地址与回归结果。
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
              <ListChecks className="size-4 text-main-600" />
              <div className="text-[13px] font-semibold">插件清单</div>
              <span className="text-[12px] text-muted-foreground">
                共 {stats.data?.all ?? 0} 个 · 已发布 {stats.data?.by_status.published ?? 0} · 审核中 {stats.data?.by_status.in_review ?? 0} · 回归失败 {stats.data?.by_status.regression_failed ?? 0}
              </span>
              <span className="flex-1" />
              <span className="text-[11px] text-muted-foreground">版本不可覆盖，只能升版</span>
            </div>
            <DataTable
              columns={columns}
              rows={rows}
              loading={list.isLoading}
              rowKey={(row) => `${row.plugin_id}@${row.version}`}
              empty={
                list.isError ? (
                  <EmptyState icon={Blocks} title="插件加载失败" hint={list.error instanceof Error ? list.error.message : "请稍后重试"} />
                ) : (
                  <EmptyState icon={Blocks} title="暂无插件" hint="点击右上角上传插件，登记 manifest 与代码包地址。" />
                )
              }
            />
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <TriangleAlert className="size-4 text-warn-700" />
              <span className="text-sm font-semibold">回归用例结果</span>
              <span className="text-[11px] text-muted-foreground mono">
                {focus ? `${focus.plugin_id} ${focus.version}` : "未选择插件"}
              </span>
              <span className="flex-1" />
              {regression ? (
                <Pill tone={regression.passed_rate >= 1 ? "ok" : "err"}>
                  {regression.passed} / {regression.total} 通过
                </Pill>
              ) : (
                <Pill tone="gray">暂无回归</Pill>
              )}
            </div>
            <div className="p-4">
              {regression ? (
                <>
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    <Pill tone="ok">通过 {regression.passed}</Pill>
                    <Pill tone="err">失败 {regression.failed}</Pill>
                    {regression.duration_seconds !== null && <Pill tone="info">耗时 {regression.duration_seconds}s</Pill>}
                    <span className="text-[11px] text-muted-foreground">
                      回归集：<span className="mono">{regression.suite_id}</span>
                    </span>
                  </div>
                  <DataTable
                    columns={[
                      { key: "case", header: "用例", render: (row: PluginRegressionCase) => <span className="mono">{row.case}</span> },
                      { key: "input", header: "输入", render: (row: PluginRegressionCase) => <span className="mono text-gray-500">{row.input ?? "—"}</span> },
                      { key: "expected", header: "期望", render: (row: PluginRegressionCase) => row.expected ?? "—" },
                      {
                        key: "actual",
                        header: "实际",
                        render: (row: PluginRegressionCase) => (
                          <span className={row.result === "fail" ? "text-error-700" : undefined}>{row.actual ?? "—"}</span>
                        ),
                      },
                      {
                        key: "result",
                        header: "结果",
                        render: (row: PluginRegressionCase) => (
                          <Pill tone={row.result === "fail" ? "err" : "ok"}>{row.result === "fail" ? "失败" : "通过"}</Pill>
                        ),
                      },
                    ]}
                    rows={regression.detail.slice(0, 10)}
                    rowKey={(row, index) => `${row.case}-${index}`}
                    empty={<EmptyState icon={Flag} title="只回传了计数" hint="本次回归未附用例明细。" />}
                  />
                </>
              ) : (
                <EmptyState icon={Flag} title="暂无回归结果" hint="选择插件并在审核通过后回传回归结果。" />
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-border bg-gray-25 px-4 py-2 text-xs text-muted-foreground">
              <Ban className="size-3.5 shrink-0 text-error-700" />
              <span>
                通过率 &lt; 100%，「发布」按钮禁用；退回作者修复后重新回归。
              </span>
              <span className="flex-1" />
              {focus && rate !== null && rate < 1 && (
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() => setFailureTarget({ plugin: focus, regression: regression! })}
                >
                  查看失败用例
                </button>
              )}
              {focus && focus.status === "regression_passed" && can("mateval:approve") && (
                <button type="button" className="btn btn-primary btn-sm" onClick={() => doPublish(focus)}>
                  发布
                </button>
              )}
            </div>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">发布状态机</span>
              <span className="pill pill-gray ml-auto mono">{focus?.plugin_id ?? "—"}</span>
            </div>
            <ol className="relative ml-3 border-l border-border">
              <li className="relative ml-5 pb-5 last:pb-0">
                <span className="absolute top-1 -left-[27px] size-2.5 rounded-full bg-main-600 ring-4 ring-main-50" />
                <div className="text-[13px]">
                  <span className="font-semibold">1 解析</span>
                  <Pill tone="ok" className="ml-2">
                    完成
                  </Pill>
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">manifest 结构校验通过</div>
              </li>
              <li className="relative ml-5 pb-5 last:pb-0">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    focus?.reviewed_at ? "bg-main-600 ring-4 ring-main-50" : focus?.status === "in_review" ? "bg-warn-600 ring-4 ring-warn-50" : "bg-gray-300"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">2 审核</span>
                  {focus?.reviewed_at ? (
                    <Pill tone="ok" className="ml-2">
                      完成
                    </Pill>
                  ) : (
                    <Pill tone="gray" className="ml-2">
                      待审核
                    </Pill>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  {focus?.reviewed_at ? `人工审核通过 · ${fmtDateTime(focus.reviewed_at)}` : "LLM 生成插件必须人工审核"}
                </div>
              </li>
              <li className="relative ml-5 pb-5 last:pb-0">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    rate === null ? "bg-gray-300" : rate >= 1 ? "bg-success-600 ring-4 ring-success-50" : "bg-error-500 ring-4 ring-error-50"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">3 回归</span>
                  {rate === null ? (
                    <Pill tone="gray" className="ml-2">
                      未开始
                    </Pill>
                  ) : rate >= 1 ? (
                    <Pill tone="ok" className="ml-2">
                      通过
                    </Pill>
                  ) : (
                    <Pill tone="err" className="ml-2">
                      失败
                    </Pill>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  {rate === null ? "审核通过后回传回归结果" : `${fmtPercent(rate)} · ${regression?.suite_id ?? ""}`}
                </div>
              </li>
              <li className="relative ml-5">
                <span
                  className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                    focus?.status === "published" ? "bg-success-600 ring-4 ring-success-50" : "bg-gray-300"
                  }`}
                />
                <div className="text-[13px]">
                  <span className="font-semibold">4 发布</span>
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  {focus?.status === "published" ? `已发布 · ${fmtDateTime(focus.published_at)}` : "回归 100% 通过后开放"}
                </div>
              </li>
            </ol>
            <button
              type="button"
              className="btn btn-primary mt-3 w-full"
              disabled={!focus || rate === null || rate < 1 || focus.status !== "regression_passed" || !can("mateval:approve")}
              onClick={() => focus && doPublish(focus)}
            >
              {!focus || rate === null || rate < 1 ? <Ban className="size-3.5" /> : null}
              {rate === null || rate < 1 ? "发布（回归未通过）" : "发布"}
            </button>
            <div className="mt-2 text-[11px] text-muted-foreground">回归通过率 = 100% 是发布的前置条件，不可人工跳过。</div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">审核要求</span>
              <Pill tone="warn" className="ml-auto">
                强制
              </Pill>
            </div>
            <div className="space-y-2.5 text-[13px]">
              <div className="flex items-start gap-2">
                <Ban className="mt-0.5 size-4 shrink-0 text-error-700" />
                <span>回归用例通过率 &lt; 100% 时「发布」禁用。</span>
              </div>
              <div className="flex items-start gap-2">
                <Bot className="mt-0.5 size-4 shrink-0 text-warn-700" />
                <span>LLM 生成的插件必须走人工审核分支，不得自动发布。</span>
              </div>
              <div className="flex items-start gap-2">
                <KeyRound className="mt-0.5 size-4 shrink-0 text-info-700" />
                <span>插件需签名并绑定作者；升级版本不覆盖旧版本。</span>
              </div>
              <div className="flex items-start gap-2">
                <Server className="mt-0.5 size-4 shrink-0 text-info-700" />
                <span>插件运行在沙箱中，禁止网络与文件系统越权访问。</span>
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">沙箱权限</div>
            <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
              <dt>网络访问</dt>
              <dd>{sandbox.network ? <Pill tone="err">允许</Pill> : <Pill tone="ok">禁止</Pill>}</dd>
              <dt>文件系统</dt>
              <dd className="mono">{String(sandbox.filesystem ?? "readonly:/work")}</dd>
              <dt>CPU 限额</dt>
              <dd className="tabular-nums">{String(sandbox.cpu ?? 2)} 核</dd>
              <dt>内存限额</dt>
              <dd className="tabular-nums">{String(sandbox.memory_gb ?? 2)} GB</dd>
              <dt>超时</dt>
              <dd className="tabular-nums">{String(sandbox.timeout_seconds ?? 60)} s</dd>
            </dl>
          </div>

          <div className="alert-bar alert-bar-info !mb-0">
            <PackageCheck className="size-4" />
            <span>已发布插件的版本号进入报告与任务锁定字段，升级后历史任务仍用原版本。</span>
          </div>
          <div className="alert-bar alert-bar-warn !mb-0">
            <Lock className="size-4" />
            <span>
              <b>审核通过不等于可发布</b>
              <br />
              必须回归通过率 100% 后才能发布，发布后版本不可覆盖。
            </span>
          </div>
        </aside>
      </div>

      {uploadOpen && <UploadDialog onClose={() => setUploadOpen(false)} />}
      {reviewTarget && <ReviewDialog plugin={reviewTarget} onClose={() => setReviewTarget(null)} />}
      {regressionTarget && <RegressionDialog plugin={regressionTarget} onClose={() => setRegressionTarget(null)} />}
      {failureTarget && (
        <FailureDialog plugin={failureTarget.plugin} regression={failureTarget.regression} onClose={() => setFailureTarget(null)} />
      )}
    </div>
  );
}
