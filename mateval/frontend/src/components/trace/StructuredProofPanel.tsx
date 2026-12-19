/**
 * P-02 结构化存证面板：读 `/lineage/proofs`，展示数据集版本、Merkle 根、
 * 叶子/凭证、`verify_detail` 四分项，并支持触发验签与查看 Merkle 路径。
 *
 * 与上方事件存证链（`/trace/proofs`）分对象：这里只读数据级 `lineage.proof`，
 * 不改写事件链，也不复用证据包登记表。
 */
import { Copy, Fingerprint, PackagePlus, RefreshCw, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { Pill } from "@/components/eui/pill";
import { Toolbar, ToolbarSpacer } from "@/components/eui/toolbar";
import { fmtDateTime, fmtNum } from "@/lib/format";
import type { LineageProofItem, LineageProofVerifyResult, VerifyDetail } from "@/queries/lineage";
import { useLineageProof, useVerifyLineageProof } from "@/queries/lineage";

import { ProofCreateDialog } from "./ProofCreateDialog";
import { ProofMerklePathPanel } from "./ProofMerklePathPanel";
import { ProofVerifyDialog } from "./ProofVerifyDialog";

const VERIFY_LABEL: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" }> = {
  pass: { label: "通过", tone: "ok" },
  fail: { label: "失败", tone: "err" },
  expired: { label: "已过期", tone: "err" },
  unverified: { label: "待核验", tone: "warn" },
};

function verifyInfo(status: string | undefined) {
  return VERIFY_LABEL[status ?? ""] ?? { label: status ?? "未登记", tone: "gray" as const };
}

function detailPill(value: boolean | undefined, label: string) {
  return (
    <span
      key={label}
      className={`inline-flex h-5 items-center rounded px-1.5 text-[10px] font-medium ${
        value ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"
      }`}
      title={value ? `${label}：通过` : `${label}：待补/未通过`}
    >
      {label}
    </span>
  );
}

function shortHash(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 22 ? `${value.slice(0, 14)}…${value.slice(-6)}` : value;
}

export interface StructuredProofPanelProps {
  datasetId: string;
  proofs: LineageProofItem[];
  total: number;
  loading?: boolean;
  canVerify: boolean;
  onRefresh: () => void;
}

export function StructuredProofPanel({
  datasetId,
  proofs,
  total,
  loading,
  canVerify,
  onRefresh,
}: StructuredProofPanelProps) {
  const [detailId, setDetailId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [verifyResult, setVerifyResult] = useState<LineageProofVerifyResult | null>(null);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const detail = useLineageProof(detailId ?? undefined);
  const verify = useVerifyLineageProof();

  const runVerify = (row: LineageProofItem) => {
    setVerifyingId(row.proof_id);
    verify.mutate(
      { proofId: row.proof_id },
      {
        onSuccess: (data) => {
          setVerifyResult(data);
          toast.success(
            data.verify_status === "pass"
              ? "存证验签通过"
              : data.verify_status === "fail"
                ? "存证验签失败，已记录失败项"
                : "已记录验签结果；未接入项如实标记待补",
          );
          onRefresh();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "验签失败"),
        onSettled: () => setVerifyingId(null),
      },
    );
  };

  const copy = (value: string | undefined, label: string) => {
    if (!value) return;
    void navigator.clipboard
      .writeText(value)
      .then(() => toast.success(`${label}已复制`))
      .catch(() => toast.error("复制失败，请手动选择"));
  };

  const columns: DataColumn<LineageProofItem>[] = [
    {
      key: "proof",
      header: "存证记录",
      render: (row) => (
        <div className="max-w-[210px]">
          <button
            type="button"
            className="mono text-left text-[11px] text-main-700 hover:underline"
            onClick={() => setDetailId(row.proof_id)}
          >
            {row.proof_id}
          </button>
          <div className="text-[11px] text-muted-foreground">
            版本 {row.dataset_version_no ?? "—"} · 叶子 {fmtNum(row.leaf_count)}
          </div>
        </div>
      ),
    },
    {
      key: "root",
      header: "Merkle 根",
      render: (row) => (
        <span className="mono text-[11px]" title={row.merkle_root}>
          {shortHash(row.merkle_root)}
        </span>
      ),
    },
    {
      key: "signer",
      header: "存证主体",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="max-w-[190px]">
          <div className="mono truncate text-[11px]" title={row.signer_id}>
            {row.signer_id}
          </div>
          <div className="truncate text-[11px] text-muted-foreground" title={row.notarized_by}>
            {row.notarized_by}
          </div>
        </div>
      ),
    },
    {
      key: "notarized",
      header: "存证时间",
      render: (row) => <span className="tabular-nums text-[11px]">{fmtDateTime(row.notarized_at)}</span>,
    },
    {
      key: "verify",
      header: "验签",
      render: (row) => {
        const info = verifyInfo(row.verify_status);
        const d = row.verify_detail;
        return (
          <div className="space-y-1">
            <Pill tone={info.tone}>{info.label}</Pill>
            {d && (
              <div className="flex flex-wrap gap-1">
                {detailPill(d.hash, "H")}
                {detailPill(d.sig, "S")}
                {detailPill(d.ts, "T")}
                {detailPill(d.ver, "V")}
              </div>
            )}
          </div>
        );
      },
    },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            className="btn btn-ghost btn-text"
            title={canVerify ? "重新复算并写回验签结果" : "需要 mateval:trace 权限"}
            disabled={!canVerify || verify.isPending}
            onClick={() => runVerify(row)}
          >
            <ShieldCheck className="size-3.5" />
            {verifyingId === row.proof_id ? "验签中…" : "验签"}
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={() => setDetailId(row.proof_id)}>
            详情
          </button>
        </div>
      ),
    },
  ];

  const selected = detail.data;
  const verifyDetail: VerifyDetail | null | undefined = selected?.verify_detail;

  return (
    <>
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <Toolbar>
          <Fingerprint className="size-4 text-main-600" />
          <span className="text-sm font-semibold">血缘存证包（字段级 Merkle 备份）</span>
          <span className="text-[11px] text-muted-foreground">
            {fmtNum(total)} 条 · 与左侧证据包（哈希链+锚定）是两类存证，供自助验签比对
          </span>
          <ToolbarSpacer />
          <button
            type="button"
            className="btn btn-outline btn-sm h-7 px-2"
            disabled={!canVerify}
            title={canVerify ? "登记数据级 Merkle 存证" : "需要 mateval:trace 权限"}
            onClick={() => setCreateOpen(true)}
          >
            <PackagePlus className="size-3.5" />
            登记存证
          </button>
          <button type="button" className="btn btn-ghost btn-sm h-7 px-2" onClick={onRefresh}>
            <RefreshCw className="size-3.5" />
            刷新
          </button>
        </Toolbar>
        <DataTable
          columns={columns}
          rows={proofs}
          loading={loading}
          rowKey={(row) => row.proof_id}
          empty={
            <EmptyState
              icon={Fingerprint}
              title="该数据集尚无结构化存证"
              hint="先登记数据级 Merkle 根；仅有事件链证据包时，本面板留空而不伪造数据级记录。"
            />
          }
        />
      </div>

      <ProofVerifyDialog open={Boolean(verifyResult)} result={verifyResult} onClose={() => setVerifyResult(null)} />
      <ProofCreateDialog
        open={createOpen}
        datasetId={datasetId}
        onClose={() => setCreateOpen(false)}
        onCreated={onRefresh}
      />

      {detailId && (
        <div className="dialog">
          <div className="dialog-overlay" onClick={() => setDetailId(null)} />
          <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-proof-detail-title">
            <div className="dialog-header">
              <div className="dialog-title" id="dlg-proof-detail-title">
                结构化存证详情
              </div>
              <div className="dialog-description mono break-all">{selected?.proof_id ?? detailId}</div>
            </div>
            <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
              {detail.isLoading ? (
                <div className="text-[12px] text-muted-foreground">加载中…</div>
              ) : !selected ? (
                <div className="text-[12px] text-muted-foreground">未找到存证记录。</div>
              ) : (
                <>
                  <dl className="desc-grid grid-cols-[104px_minmax(0,1fr)]">
                  <dt>数据集</dt>
                  <dd className="mono min-w-0 break-all">{selected.dataset_id}</dd>
                  <dt>版本</dt>
                  <dd className="tabular-nums">{selected.dataset_version_no ?? "—"}</dd>
                  <dt>Merkle 根</dt>
                  <dd className="flex min-w-0 items-start gap-2">
                    <span className="mono min-w-0 break-all text-[11px]">{selected.merkle_root}</span>
                    <button type="button" className="btn btn-ghost btn-text shrink-0" onClick={() => copy(selected.merkle_root, "Merkle 根")}>
                      <Copy className="size-3" />
                    </button>
                  </dd>
                  <dt>叶子数</dt>
                  <dd className="tabular-nums">{fmtNum(selected.leaf_count)}</dd>
                  <dt>叶哈希</dt>
                  <dd className="min-w-0 break-all text-[11px] text-muted-foreground">
                    {selected.leaf_hashes
                      ? `${selected.leaf_hashes.length} 个叶哈希直存`
                      : selected.leaf_hashes_uri
                        ? `仅登记 URI：${selected.leaf_hashes_uri}`
                        : "缺失"}
                  </dd>
                  <dt>存证主体</dt>
                  <dd className="mono min-w-0 break-all">
                    {selected.signer_id} · {selected.notarized_by}
                  </dd>
                  <dt>存证时间</dt>
                  <dd className="tabular-nums">{fmtDateTime(selected.notarized_at)}</dd>
                  <dt>验签状态</dt>
                  <dd>
                    <Pill tone={verifyInfo(selected.verify_status).tone}>{verifyInfo(selected.verify_status).label}</Pill>
                    {verifyDetail && (
                      <span className="ml-2 inline-flex gap-1 align-middle">
                        {detailPill(verifyDetail.hash, "H")}
                        {detailPill(verifyDetail.sig, "S")}
                        {detailPill(verifyDetail.ts, "T")}
                        {detailDetail(verifyDetail.ver)}
                      </span>
                    )}
                  </dd>
                  <dt>TSA 回执</dt>
                  <dd className="text-[11px] text-muted-foreground">
                    {selected.tsa_receipt ? "已登记回执；权威源核验未接入时 ts 仍为待补" : "未提供（ts 不伪造通过）"}
                  </dd>
                  <dt>Merkle 路径</dt>
                  <dd className="mono min-w-0 break-all text-[11px] text-muted-foreground">
                    {selected.proof_path && Object.keys(selected.proof_path).length > 0
                      ? JSON.stringify(selected.proof_path)
                      : "未登记路径"}
                  </dd>
                  <dt>所属数据集</dt>
                  <dd className="min-w-0 break-all">{selected.dataset?.title ?? "—"}</dd>
                </dl>
                <ProofMerklePathPanel proofId={selected.proof_id} leafCount={selected.leaf_count} />
                </>
              )}
            </div>
            <div className="dialog-footer">
              <button type="button" className="btn btn-outline" onClick={() => setDetailId(null)}>
                关闭
              </button>
              {selected && canVerify && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={verify.isPending}
                  onClick={() => runVerify(selected)}
                >
                  <ShieldCheck className="size-3.5" />
                  发起验签
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function detailDetail(value: boolean) {
  return detailPill(value, "V");
}
