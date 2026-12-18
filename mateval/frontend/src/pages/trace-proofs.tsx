/**
 * 存证核验（照原型 trace-proofs.html）。
 *
 * POST /api/mateval/trace/proofs/verify   {target_type, target_id} → {proof_id, verified, download_url}
 * GET  /api/mateval/trace/proofs          证据包登记列表（按目标回看历次核验）
 * GET  /api/mateval/trace/proofs/{id}     登记行 + 整包（时间线/锚定）+ 15 分钟下载地址
 *
 * 篡改演示为本地重算：按后端行哈希口径 seq|event_type|target_type|target_id|payload_hash|prev_hash
 * 重算并定位首个断点，不写入链、不修改任何服务端数据。签名校验二期接入，页面如实标注。
 */
import { Copy, Download, History, Link2, PackageCheck, ShieldAlert, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { MissingProofEdgesPanel } from "@/components/trace/MissingProofEdgesPanel";
import { ProofSummaryStrip } from "@/components/trace/ProofSummaryStrip";
import { StructuredProofPanel } from "@/components/trace/StructuredProofPanel";
import { fmtDateTime, fmtNum } from "@/lib/format";
import { apiFileUrl } from "@/lib/api";
import { usePermissions } from "@/lib/permissions";
import { useLineageProofs } from "@/queries/lineage";
import { useAnchorCoverage, useCreateAnchor, useLineageEventSummary, useProof, useProofs, useVerifyProof } from "@/queries/trace";
import type { ProofItem, ProofTimelineRow } from "@/queries/trace";

const TARGET_OPTIONS = [
  { value: "dataset", label: "数据集" },
  { value: "report", label: "评价报告" },
  { value: "credential", label: "凭证" },
  { value: "snapshot", label: "复现快照" },
  { value: "lineage_node", label: "血缘节点" },
];

const TARGET_LABELS: Record<string, string> = Object.fromEntries(TARGET_OPTIONS.map((o) => [o.value, o.label]));

const HISTORY_PAGE_SIZE = 8;

async function sha256Hex(input: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
  return `sha256:${Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")}`;
}

interface BreakInfo {
  index: number;
  seq: number;
  expected: string;
  recorded: string;
}

/** 本地重算：把指定行的载荷哈希替换后，返回首个哈希不一致的位置。 */
async function findFirstBreak(timeline: ProofTimelineRow[], tamperedIndex: number): Promise<BreakInfo | null> {
  let prev: string | null = timeline[0]?.prev_hash ?? null;
  for (let i = 0; i < timeline.length; i += 1) {
    const row = timeline[i];
    if (!row) continue;
    const payloadHash = i === tamperedIndex ? `sha256:${"0".repeat(64)}` : (row.payload_hash ?? "");
    const expected = await sha256Hex(
      `${row.seq}|${row.event_type ?? ""}|${row.target_type ?? ""}|${row.target_id ?? ""}|${payloadHash}|${prev ?? ""}`,
    );
    if (expected !== row.hash) {
      return { index: i, seq: row.seq, expected, recorded: row.hash ?? "" };
    }
    prev = row.hash ?? null;
  }
  return null;
}

function downloadCsv(rows: ProofTimelineRow[], targetId: string) {
  const header = ["链序号", "事件类型", "目标类型", "目标标识", "载荷哈希", "上一行哈希", "行哈希", "锚定批次", "时间"];
  const body = rows.map((row) => [
    row.seq,
    row.event_type ?? "",
    row.target_type ?? "",
    row.target_id ?? "",
    row.payload_hash ?? "",
    row.prev_hash ?? "",
    row.hash ?? "",
    row.anchor_id ?? "",
    row.created_at ?? "",
  ]);
  const csv = [header, ...body]
    .map((cols) => cols.map((c) => `"${String(c ?? "").replace(/"/g, '""')}"`).join(","))
    .join("\r\n");
  const blob = new Blob([`\ufeff${csv}`], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `mateval-proof-${targetId.slice(-12)}.csv`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function TraceProofs() {
  const [params] = useSearchParams();
  const [targetType, setTargetType] = useState(params.get("target_type") ?? "dataset");
  const [targetId, setTargetId] = useState(params.get("target_id") ?? "");
  const [proofId, setProofId] = useState<string | null>(params.get("proof_id"));
  const [onlyAbnormal, setOnlyAbnormal] = useState(false);
  const [tamper, setTamper] = useState<{ row: ProofTimelineRow; residue: number; info: BreakInfo | null } | null>(null);
  const [tamperBusy, setTamperBusy] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyPage, setHistoryPage] = useState(1);
  const [externalOpen, setExternalOpen] = useState(false);
  const [externalRef, setExternalRef] = useState("");

  const verify = useVerifyProof();
  const createAnchor = useCreateAnchor();
  const coverage = useAnchorCoverage();
  const { can, isAdmin } = usePermissions();
  const canAnchor = isAdmin || can("mateval:ops");
  const detail = useProof(proofId ?? undefined);
  const history = useProofs({ page: historyPage, pageSize: HISTORY_PAGE_SIZE });
  const proof = detail.data;
  const timeline = useMemo(() => proof?.bundle?.timeline ?? [], [proof]);
  const datasetTarget = targetType === "dataset" ? targetId.trim() : "";
  const lineage = useLineageProofs({ datasetId: datasetTarget || undefined, page: 1, pageSize: 5, enabled: Boolean(datasetTarget) });
  const lineageSummary = useLineageEventSummary({ datasetId: datasetTarget || undefined });
  const latestLineage = lineage.data?.items[0];

  const visibleTimeline = useMemo(
    () => (onlyAbnormal ? timeline.filter((row) => !row.anchor_id) : timeline),
    [onlyAbnormal, timeline],
  );
  const headHash = timeline.length > 0 ? timeline[timeline.length - 1]?.hash : undefined;
  const anchors = proof?.bundle?.anchors ?? [];

  const runVerify = (type: string, id: string) => {
    if (!id.trim()) {
      toast.error("目标标识必填");
      return;
    }
    verify.mutate(
      { target_type: type, target_id: id.trim() },
      {
        onSuccess: (data) => {
          setProofId(data.proof_id ?? null);
          toast.success(data.verified ? "链完整且锚定一致，核验通过" : "证据包已生成，但核验未通过");
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "核验失败"),
      },
    );
  };

  const submit = () => runVerify(targetType, targetId);

  const anchorNow = () => {
    createAnchor.mutate(
      { anchor_type: "internal" },
      {
        onSuccess: (data) => {
          const signed = data.signature_status === "valid";
          toast.success(
            `已锚定 ${fmtNum(data.first_seq ?? 0)} – ${fmtNum(data.last_seq ?? 0)}（${fmtNum(data.row_count ?? 0)} 行）${
              signed ? "，已签名" : "，签名待补（未配置签名密钥）"
            }`,
          );
          void coverage.refetch();
          // 锚定后立即重跑一次核验，页面直接反映最新结论。
          if (targetId.trim()) {
            setProofId(null);
            runVerify(targetType, targetId);
          }
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "创建锚定批次失败"),
      },
    );
  };

  const anchorExternal = () => {
    createAnchor.mutate(
      { anchor_type: "external", external_ref: externalRef.trim() || undefined },
      {
        onSuccess: (data) => {
          setExternalOpen(false);
          setExternalRef("");
          toast.success(
            `外部锚定已完成：${data.external_ref ?? "已回写回执"}（${fmtNum(data.first_seq ?? 0)} – ${fmtNum(data.last_seq ?? 0)}，${fmtNum(data.row_count ?? 0)} 行）`,
          );
          void coverage.refetch();
          if (targetId.trim()) {
            setProofId(null);
            runVerify(targetType, targetId);
          }
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "外部锚定失败"),
      },
    );
  };

  const runTamper = async () => {
    if (timeline.length === 0) {
      toast.error("先完成一次核验再演示");
      return;
    }
    setTamperBusy(true);
    try {
      if (!globalThis.crypto?.subtle) {
        toast.error("当前浏览器环境不支持 Web Crypto，无法本地重算");
        return;
      }
      const index = Math.max(0, timeline.length - 3);
      const info = await findFirstBreak(timeline, index);
      const row = timeline[index];
      if (!row) {
        toast.error("当前区间没有可演示的行");
        return;
      }
      setTamper({ row, residue: timeline.length - index - 1, info });
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "重算失败");
    } finally {
      setTamperBusy(false);
    }
  };

  const copyHead = () => {
    if (!headHash) return;
    void navigator.clipboard
      .writeText(headHash)
      .then(() => toast.success("链头哈希已复制"))
      .catch(() => toast.error("复制失败，请手动选择"));
  };

  const downloadBundle = () => {
    if (!proof?.download_url) {
      toast.error("当前没有可下载的证据包");
      return;
    }
    window.open(apiFileUrl(proof.download_url), "_blank", "noopener");
  };

  const columns: DataColumn<ProofTimelineRow>[] = [
    {
      key: "seq",
      header: "链序号",
      className: "px-3 py-2 whitespace-nowrap tabular-nums font-medium",
      render: (row) => fmtNum(row.seq),
    },
    {
      key: "event",
      header: "事件类型",
      render: (row) => <Pill tone="gray">{row.event_type ?? "—"}</Pill>,
    },
    {
      key: "target",
      header: "目标",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="max-w-[240px]">
          <div className="mono truncate text-[12px]" title={row.target_id}>
            {row.target_id ?? "—"}
          </div>
          <div className="text-[11px] text-muted-foreground">{TARGET_LABELS[row.target_type ?? ""] ?? row.target_type}</div>
        </div>
      ),
    },
    {
      key: "payload",
      header: "载荷哈希",
      render: (row) => (
        <span className="mono text-[11px] text-gray-700" title={row.payload_hash}>
          {row.payload_hash ? `${row.payload_hash.slice(0, 14)}…${row.payload_hash.slice(-4)}` : "—"}
        </span>
      ),
    },
    {
      key: "hash",
      header: "行哈希",
      render: (row) => (
        <span className="mono text-[11px] text-gray-700" title={row.hash}>
          {row.hash ? `${row.hash.slice(0, 14)}…${row.hash.slice(-4)}` : "—"}
        </span>
      ),
    },
    {
      key: "anchor",
      header: "锚定批次",
      render: (row) => <span className="mono text-[11px]">{row.anchor_id ?? "—"}</span>,
    },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={row.anchor_id ? "ok" : "warn"}>{row.anchor_id ? "已锚定" : "待锚定"}</Pill>,
    },
  ];

  const historyColumns: DataColumn<ProofItem>[] = [
    {
      key: "proof",
      header: "证据包",
      render: (row) => (
        <button
          type="button"
          className="mono text-left text-[11px] hover:text-main-600"
          onClick={() => {
            setProofId(row.proof_id);
            setTargetType(row.target_type ?? targetType);
            setTargetId(row.target_id ?? "");
            setHistoryOpen(false);
          }}
        >
          {row.proof_id.slice(0, 26)}…
        </button>
      ),
    },
    {
      key: "target",
      header: "目标",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="max-w-[220px]">
          <div className="text-[12px]">{TARGET_LABELS[row.target_type ?? ""] ?? row.target_type}</div>
          <div className="mono truncate text-[11px] text-muted-foreground">{row.target_id}</div>
        </div>
      ),
    },
    {
      key: "seq",
      header: "区间",
      render: (row) => (
        <span className="tabular-nums text-[11px]">
          {fmtNum(row.from_seq ?? 0)} – {fmtNum(row.to_seq ?? 0)}
        </span>
      ),
    },
    {
      key: "verified",
      header: "结论",
      render: (row) => <Pill tone={row.verified ? "ok" : "err"}>{row.verified ? "通过" : "未通过"}</Pill>,
    },
    {
      key: "at",
      header: "核验时间",
      render: (row) => <span className="tabular-nums text-[11px]">{fmtDateTime(row.created_at)}</span>,
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={ShieldCheck}
        title="溯源证据链"
        subtitle="溯源认证 / 数据集存证、Merkle 根与验签记录"
        actions={
          <>
            <Link to="/trace/self-verify" className="btn btn-outline btn-sm">
              <ShieldCheck />
              自助验签
            </Link>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setHistoryOpen((v) => !v)}>
              <History />
              核验历史
            </button>
            {canAnchor && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={createAnchor.isPending}
                onClick={anchorNow}
                title="为上次锚定之后的链区间创建锚定批次（需 mateval:ops）"
              >
                <Link2 className="size-3.5" />
                {createAnchor.isPending ? "锚定中…" : "创建锚定批次"}
              </button>
            )}
            {canAnchor && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => setExternalOpen(true)}
                title="把 Merkle 根提交到外部锚定服务，或人工回填外部回执号"
              >
                <ShieldCheck className="size-3.5" />
                外部锚定
              </button>
            )}
            {coverage.data && (
              <span
                className={`inline-flex h-7 items-center gap-1 rounded-full px-2.5 text-[11px] font-medium ${
                  coverage.data.full_covered
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-amber-50 text-amber-700"
                }`}
                title={coverage.data.gaps.length > 0 ? `未锚定缺口：${coverage.data.gaps.map(([a, b]) => `${a}–${b}`).join("，")}` : "全链已锚定"}
              >
                {coverage.data.full_covered ? "全链已锚定" : `全链缺口 ${coverage.data.gaps.length}`}
              </span>
            )}
            <button type="button" className="btn btn-outline btn-sm" onClick={downloadBundle}>
              <PackageCheck />
              下载证据包
            </button>
          </>
        }
      />

      <ProofSummaryStrip
        merkleRoot={latestLineage?.merkle_root}
        leafCount={latestLineage?.leaf_count}
        anchorCount={coverage.data?.anchor_count ?? anchors.length}
        verifyStatus={latestLineage?.verify_status}
        missingEdges={lineageSummary.data?.missing_proof ?? 0}
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">目标类型：</span>
          <Select ariaLabel="存证目标类型" value={targetType} onChange={setTargetType} options={TARGET_OPTIONS} width="w-[140px]" />
          <span className="text-[13px] text-muted-foreground">目标标识：</span>
          <input
            className="input mono w-[300px]"
            placeholder="如 urn:mat:ds:... 或 mev.evalreport..."
            value={targetId}
            onChange={(e) => setTargetId(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") submit();
            }}
          />
          <span className="text-[13px] text-muted-foreground">范围：</span>
          <span className="text-[12px] text-muted-foreground">关联全部（目标区间全部存证行）</span>
          <button type="button" className="btn btn-primary h-8" disabled={verify.isPending} onClick={submit}>
            <ShieldCheck className="size-3.5" />
            {verify.isPending ? "核验中…" : "核验"}
          </button>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-muted-foreground">
            核验从目标区间首行重算逐行哈希并核对锚定头哈希，已签名的锚定批次同时验签；行哈希口径为
            seq|event_type|target_type|target_id|payload_hash|prev_hash。
          </span>
          <div className="ml-auto flex items-center gap-3">
            <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground" title="配置签名密钥后自动验签，未签名锚定按“签名待补”展示">
              <input type="checkbox" className="checkbox size-3.5" checked disabled />
              校验锚定签名
            </label>
            <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
              <input
                type="checkbox"
                className="checkbox size-3.5"
                checked={onlyAbnormal}
                onChange={(e) => setOnlyAbnormal(e.target.checked)}
              />
              仅看未锚定
            </label>
          </div>
        </div>
      </div>

      <div className="alert-bar alert-bar-err mb-4">
        <ShieldAlert className="size-4 shrink-0" />
        <span>
          篡改演示：任一行载荷被改动后，重算的载荷哈希与链上记录不一致，行哈希断裂，其后各行衔接校验全部失败。
          演示在本地重算，不写入链。
        </span>
        <button type="button" className="btn btn-outline btn-sm ml-auto shrink-0" disabled={tamperBusy} onClick={() => void runTamper()}>
          {tamperBusy ? "重算中…" : "查看失败位置"}
        </button>
      </div>

      {datasetTarget && (
        <div className="mb-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
          <StructuredProofPanel
            datasetId={datasetTarget}
            proofs={lineage.data?.items ?? []}
            total={lineage.data?.total ?? 0}
            loading={lineage.isLoading}
            canVerify={isAdmin || can("mateval:trace")}
            onRefresh={() => {
              void lineage.refetch();
              void lineageSummary.refetch();
            }}
          />
          <MissingProofEdgesPanel datasetId={datasetTarget} />
        </div>
      )}

      {historyOpen && (
        <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
            <div className="text-[13px] font-semibold">核验历史</div>
            <span className="text-[12px] text-muted-foreground">共 {history.data?.total ?? 0} 个证据包</span>
            <span className="flex-1" />
            <button type="button" className="btn btn-ghost btn-text" onClick={() => setHistoryOpen(false)}>
              收起
            </button>
          </div>
          <DataTable
            columns={historyColumns}
            rows={history.data?.items ?? []}
            loading={history.isLoading}
            rowKey={(row) => row.proof_id}
            empty={<EmptyState icon={History} title="暂无核验记录" hint="完成一次核验后可在此回看" />}
            footer={
              <TablePagination
                page={historyPage}
                pageSize={HISTORY_PAGE_SIZE}
                total={history.data?.total ?? 0}
                onPageChange={setHistoryPage}
              />
            }
          />
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
            <span className="text-sm font-semibold">存证链</span>
            {proof && (
              <span className="text-[12px] text-muted-foreground">
                核验完成于 {fmtDateTime(proof.created_at)} · 覆盖 {fmtNum(proof.from_seq ?? 0)} – {fmtNum(proof.to_seq ?? 0)}
              </span>
            )}
            <span className="flex-1" />
            <button
              type="button"
              className="btn btn-ghost btn-sm h-6 px-1.5 text-[13px] text-main-600"
              disabled={timeline.length === 0}
              onClick={() => downloadCsv(timeline, targetId)}
            >
              导出明细
            </button>
          </div>
          {!proof ? (
            <EmptyState
              icon={ShieldCheck}
              title="尚未核验"
              hint="填写目标类型与标识后点击核验，此处展示存证链与锚定情况"
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
                <Pill tone={proof.chain_verified ? "ok" : "err"}>{proof.chain_verified ? "链完整" : "链断裂"}</Pill>
                <Pill tone={(proof.anchor_count ?? 0) > 0 ? "ok" : "warn"}>
                  {(proof.anchor_count ?? 0) > 0 ? "已锚定" : "未锚定"}
                </Pill>
                <Pill tone={proof.head_hash_ok ? "ok" : "err"}>{proof.head_hash_ok ? "头哈希一致" : "头哈希不一致"}</Pill>
                <Pill tone={proof.merkle_verified ? "ok" : "err"}>
                  {proof.merkle_verified ? "Merkle 根一致" : "Merkle 根不一致"}
                </Pill>
                <Pill
                  tone={
                    proof.signature_status === "valid"
                      ? "ok"
                      : proof.signature_status === "invalid"
                        ? "err"
                        : "warn"
                  }
                >
                  {proof.signature_status === "valid"
                    ? "签名有效"
                    : proof.signature_status === "invalid"
                      ? "签名无效"
                      : "签名待补"}
                </Pill>
                <span className="text-[12px] text-muted-foreground">
                  对象相关 {fmtNum(timeline.length)} 行 · 锚定批次 {proof.anchor_count ?? 0}
                </span>
                <span className="ml-auto flex items-center gap-1.5 text-[12px] text-muted-foreground">
                  链头哈希
                  <span className="mono text-gray-800">{headHash ? `${headHash.slice(0, 16)}…${headHash.slice(-4)}` : "—"}</span>
                  <button type="button" className="btn btn-ghost btn-text" onClick={copyHead}>
                    <Copy className="size-3" />
                    复制
                  </button>
                </span>
              </div>
              <DataTable
                columns={columns}
                rows={visibleTimeline}
                rowKey={(row) => String(row.seq)}
                empty={<EmptyState icon={ShieldCheck} title="无匹配行" hint="取消“仅看未锚定”查看全部" />}
              />
            </>
          )}
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">核验结论</div>
            {!proof ? (
              <div className="space-y-1.5 text-[12px] text-muted-foreground">
                <div>判定口径：链完整 且 区间存在锚定、区间头部哈希与锚定头哈希一致；已签名的锚定批次验签通过。</div>
                <div>高值数据需要 mateval:highvalue 权限；下载地址 15 分钟内有效。</div>
              </div>
            ) : (
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>结论</dt>
                <dd>
                  <Pill tone={proof.verified ? "ok" : "err"}>{proof.verified ? "核验通过" : "核验未通过"}</Pill>
                </dd>
                <dt>证据包</dt>
                <dd className="mono min-w-0 break-all">{proof.proof_id}</dd>
                <dt>目标类型</dt>
                <dd>{TARGET_LABELS[proof.target_type ?? ""] ?? proof.target_type}</dd>
                <dt>目标标识</dt>
                <dd className="mono min-w-0 break-all">{proof.target_id}</dd>
                <dt>签名</dt>
                <dd>
                  <Pill
                    tone={
                      proof.signature_status === "valid"
                        ? "ok"
                        : proof.signature_status === "invalid"
                          ? "err"
                          : "warn"
                    }
                  >
                    {proof.signature_status === "valid"
                      ? "签名有效"
                      : proof.signature_status === "invalid"
                        ? "签名无效"
                        : "签名待补"}
                  </Pill>
                </dd>
                <dt>锚定批次</dt>
                <dd className="tabular-nums">{anchors.length} 个</dd>
              </dl>
            )}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">跨窗口覆盖</span>
              {coverage.isLoading ? (
                <span className="text-[11px] text-muted-foreground">加载中…</span>
              ) : coverage.data ? (
                <Pill tone={coverage.data.full_covered ? "ok" : "warn"}>
                  {coverage.data.full_covered ? "全链已锚定" : "存在缺口"}
                </Pill>
              ) : null}
            </div>
            {coverage.data ? (
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>链尾序号</dt>
                <dd className="tabular-nums">{fmtNum(coverage.data.tip)}</dd>
                <dt>锚定批次</dt>
                <dd className="tabular-nums">{fmtNum(coverage.data.anchor_count)} 个</dd>
                <dt>已覆盖</dt>
                <dd className="text-[11px]">
                  {coverage.data.covered_ranges.length === 0
                    ? "—"
                    : coverage.data.covered_ranges.map(([a, b]) => `${fmtNum(a)}–${fmtNum(b)}`).join("，")}
                </dd>
                <dt>缺口</dt>
                <dd className={`text-[11px] ${coverage.data.gaps.length > 0 ? "text-amber-700" : ""}`}>
                  {coverage.data.gaps.length === 0
                    ? "无"
                    : coverage.data.gaps.map(([a, b]) => `${fmtNum(a)}–${fmtNum(b)}`).join("，")}
                </dd>
                <dt>逐批复算</dt>
                <dd className="flex flex-wrap gap-1">
                  <Pill tone={coverage.data.merkle_ok ? "ok" : "err"}>
                    {coverage.data.merkle_ok ? "Merkle 一致" : "Merkle 不一致"}
                  </Pill>
                  <Pill tone={coverage.data.head_ok ? "ok" : "err"}>
                    {coverage.data.head_ok ? "头哈希一致" : "头哈希不一致"}
                  </Pill>
                  <Pill
                    tone={
                      coverage.data.signature_status === "valid"
                        ? "ok"
                        : coverage.data.signature_status === "invalid"
                          ? "err"
                          : "warn"
                    }
                  >
                    {coverage.data.signature_status === "valid"
                      ? "签名有效"
                      : coverage.data.signature_status === "invalid"
                        ? "签名无效"
                        : "签名待补"}
                  </Pill>
                </dd>
              </dl>
            ) : (
              <div className="text-[12px] text-muted-foreground">暂无锚定批次。</div>
            )}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">锚定批次</span>
              <span className="text-[11px] text-muted-foreground">{anchors.length} 个</span>
            </div>
            {anchors.length === 0 ? (
              <div className="text-[12px] text-muted-foreground">目标区间尚无可覆盖的锚定批次。</div>
            ) : (
              <div className="space-y-2.5">
                {anchors.map((anchor) => (
                  <div key={anchor.anchor_id} className="rounded-lg border border-border px-3 py-2">
                    <div className="flex items-center gap-2">
                      <span className="mono text-[11px]">B-{anchor.anchor_id}</span>
                      <Pill tone={anchor.merkle_ok ? "ok" : "err"}>{anchor.merkle_ok ? "根一致" : "根不一致"}</Pill>
                      <Pill tone={anchor.signature_ok === true ? "ok" : anchor.signature_ok === false ? "err" : "warn"}>
                        {anchor.signature_ok === true ? "签名有效" : anchor.signature_ok === false ? "签名无效" : "签名待补"}
                      </Pill>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                      <span>
                        {fmtNum(anchor.first_seq ?? 0)} – {fmtNum(anchor.last_seq ?? 0)} · {anchor.signature_alg ?? "—"}
                      </span>
                      {anchor.anchor_type === "external" && (
                        <Pill tone="ok">外部锚定</Pill>
                      )}
                      {anchor.external_ref && (
                        <span className="mono truncate text-[11px]" title={anchor.external_ref}>
                          {anchor.external_ref}
                        </span>
                      )}
                    </div>
                    <div className="mono mt-0.5 truncate text-[11px] text-gray-700" title={anchor.head_hash}>
                      {anchor.head_hash}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-lg border border-border bg-card p-4 text-[11px] leading-relaxed text-muted-foreground">
            核验动作写入审计（proof.verify），证据包落对象存储并可离线复核；锚定批次由运维创建（proof.anchor）。
            配置 `MATEVAL_SIGNING_KEY_FILE` 后锚定以 Ed25519 对 Merkle 根签名，未配置时页面标注“签名待补”。
            跨窗口覆盖按「创世→链尾」检查锚定连续性；外部锚定需配置适配器或人工回填回执号，未配置时不伪造回执。
          </div>
        </aside>
      </div>

      {externalOpen && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setExternalOpen(false)} />
          <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-external-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-external-title">
                外部锚定
              </div>
              <div className="dialog-description">
                为「上次锚定之后到链尾」的区间计算 Merkle 根，并提交给外部锚定服务；也可人工回填外部回执号（离线锚定）。
              </div>
            </div>
            <div className="dialog-body eai-thin-dialog-body">
              <label className="mb-1.5 block text-[12px] text-muted-foreground">外部回执号（可选）</label>
              <input
                className="input mono w-full"
                placeholder="留空则调用配置的外部锚定适配器；填写则按人工回填处理"
                value={externalRef}
                onChange={(e) => setExternalRef(e.target.value)}
              />
              <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                未配置 `MATEVAL_EXTERNAL_ANCHOR_MODE` 且未填写回执号时，服务端返回失败且不落批次；页面不会伪造外部回执。
              </p>
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setExternalOpen(false)}>
                取消
              </button>
              <button type="button" className="btn btn-primary" disabled={createAnchor.isPending} onClick={anchorExternal}>
                {createAnchor.isPending ? "锚定中…" : "提交外部锚定"}
              </button>
            </div>
          </div>
        </div>
      )}

      {tamper && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setTamper(null)} />
          <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-tamper-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-tamper-title">
                篡改演示 · 失败位置
              </div>
              <div className="dialog-description">
                本地重算：把第 {fmtNum(tamper.row.seq)} 行的载荷哈希替换后，从区间首行逐行重算。
              </div>
            </div>
            <div className="dialog-body eai-thin-dialog-body">
              {tamper.info ? (
                <div className="space-y-2 text-[12px]">
                  <div className="flex items-center gap-2">
                    <Pill tone="err">首个断点</Pill>
                    <span className="tabular-nums">第 {fmtNum(tamper.info.seq)} 行</span>
                  </div>
                  <div className="text-muted-foreground">
                    重算行哈希与链上记录不一致，该行及其后 {fmtNum(tamper.residue)} 行的衔接校验随之失败。
                  </div>
                  <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                    <dt>重算哈希</dt>
                    <dd className="mono min-w-0 break-all">{tamper.info.expected}</dd>
                    <dt>链上哈希</dt>
                    <dd className="mono min-w-0 break-all">{tamper.info.recorded}</dd>
                  </dl>
                </div>
              ) : (
                <div className="text-[12px] text-muted-foreground">本次本地重算未发现断点（区间数据可能不含该行哈希）。</div>
              )}
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-primary" onClick={() => setTamper(null)}>
                知道了
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
