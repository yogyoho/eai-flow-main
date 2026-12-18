/**
 * 自助验签（P-02b）：登录内只读核验。
 *
 * 选数据集版本/存证记录与本地证据文件，在浏览器 `crypto.subtle` 复算数据集
 * Merkle 根并与链上登记根比对；文件、本地根、文件名都不上传。
 * 未接入的 SM2/TSA、链注册表（非本链）如实显示“待补/未接入”，不伪造通过。
 */
import { Copy, History, ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { BundleContentsCard } from "@/components/trace/BundleContentsCard";
import { BundleDialog } from "@/components/trace/BundleDialog";
import { CompareResultTable } from "@/components/trace/CompareResultTable";
import { FailureDemoDialog } from "@/components/trace/FailureDemoDialog";
import { FailureReasonsPanel } from "@/components/trace/FailureReasonsPanel";
import { LocalVerifyForm } from "@/components/trace/LocalVerifyForm";
import { OfflineDialog } from "@/components/trace/OfflineDialog";
import { OfflineVerifyGuide } from "@/components/trace/OfflineVerifyGuide";
import { ProofSummaryStrip } from "@/components/trace/ProofSummaryStrip";
import { fmtDateTime, fmtNum } from "@/lib/format";
import { datasetMerkleRoot, fileSha256, parseLeafHashes } from "@/lib/merkle";
import { useDatasets } from "@/queries/datasets";
import { useDatasetVersions, useLineageProofs } from "@/queries/lineage";
import { useLineageEventSummary } from "@/queries/trace";

interface LocalResult {
  fileName: string;
  localRoot: string;
  leafCount: number;
  fileSha: string;
}

export function SelfVerify() {
  const [params] = useSearchParams();
  const [datasetInput, setDatasetInput] = useState(params.get("dataset_id") ?? "");
  const [datasetId, setDatasetId] = useState(params.get("dataset_id") ?? "");
  const [versionNo, setVersionNo] = useState("");
  const [proofId, setProofId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [local, setLocal] = useState<LocalResult | null>(null);
  const [localError, setLocalError] = useState("");
  const [busy, setBusy] = useState(false);
  const [bundleOpen, setBundleOpen] = useState(false);
  const [offlineOpen, setOfflineOpen] = useState(false);
  const [failOpen, setFailOpen] = useState(false);

  const versions = useDatasetVersions(datasetId || undefined);
  const datasetList = useDatasets({ page: 1, pageSize: 200 });
  const proofs = useLineageProofs({
    datasetId: datasetId || undefined,
    datasetVersionNo: versionNo ? Number(versionNo) : undefined,
    page: 1,
    pageSize: 50,
    enabled: Boolean(datasetId),
  });
  const events = useLineageEventSummary({ datasetId: datasetId || undefined });
  const proofItems = proofs.data?.items ?? [];
  const selectedProof = proofItems.find((item) => item.proof_id === proofId);
  const matched = local && selectedProof ? local.localRoot === selectedProof.merkle_root : null;
  const missingEdges = events.data?.missing_proof;

  useEffect(() => {
    if (proofItems.length === 0) {
      if (proofId) setProofId("");
      return;
    }
    if (!proofId || !proofItems.some((item) => item.proof_id === proofId)) {
      setProofId(proofItems[0]!.proof_id);
    }
  }, [proofId, proofItems]);

  const loadDataset = () => {
    const next = datasetInput.trim();
    setDatasetId(next);
    setVersionNo("");
    setProofId("");
    setLocal(null);
    setLocalError("");
  };

  const reset = () => {
    setFile(null);
    setLocal(null);
    setLocalError("");
  };

  const compare = async () => {
    if (!file) {
      setLocalError("请先选择本地证据文件");
      return;
    }
    if (!selectedProof) {
      setLocalError("请选择一条链上存证记录");
      return;
    }
    setBusy(true);
    setLocalError("");
    try {
      if (!globalThis.crypto?.subtle) {
        throw new Error("当前浏览器环境不支持 Web Crypto，无法本地复算");
      }
      const digest = await fileSha256(file);
      let leaves: string[] = [];
      try {
        const text = await file.text();
        leaves = parseLeafHashes(text);
      } catch {
        leaves = [];
      }
      if (leaves.length === 0) leaves = [digest];
      const root = await datasetMerkleRoot(leaves);
      setLocal({ fileName: file.name, localRoot: root, leafCount: leaves.length, fileSha: digest });
    } catch (error) {
      setLocal(null);
      setLocalError(error instanceof Error ? error.message : "本地复算失败");
    } finally {
      setBusy(false);
    }
  };

  const copyRecord = () => {
    const record = {
      generated_at: new Date().toISOString(),
      proof_id: selectedProof?.proof_id ?? null,
      dataset_id: datasetId,
      dataset_version_no: selectedProof?.dataset_version_no ?? null,
      chain_root: selectedProof?.merkle_root ?? null,
      local_root: local?.localRoot ?? null,
      local_leaf_count: local?.leafCount ?? null,
      file_sha256: local?.fileSha ?? null,
      matched,
      verify_status: selectedProof?.verify_status ?? null,
      verify_detail: selectedProof?.verify_detail ?? null,
      note: "本地浏览器复算记录；未上传文件。",
    };
    void navigator.clipboard
      .writeText(JSON.stringify(record, null, 2))
      .then(() => toast.success("验签记录已复制"))
      .catch(() => toast.error("复制失败，请手动选择"));
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={ShieldCheck}
        title="自助验签"
        subtitle="溯源认证 / 本地复算数据集 Merkle 根，与链上存证比对（文件不上传）"
        backTo="/trace/proofs"
        backLabel="返回证据链"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setFailOpen(true)}>
              <ShieldAlert />
              失败态示例
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={copyRecord} disabled={!local}>
              <Copy />
              复制验签记录
            </button>
            <button type="button" className="btn btn-primary btn-sm" disabled={busy || !proofId} onClick={() => void compare()}>
              <History />
              {busy ? "复算中…" : "重新计算并比对"}
            </button>
          </>
        }
      />

      <ProofSummaryStrip
        variant="p02b"
        merkleRoot={selectedProof?.merkle_root}
        leafCount={selectedProof?.leaf_count}
        localRoot={local?.localRoot}
        localLeafCount={local?.leafCount}
        matched={matched}
        missingEdges={missingEdges}
      />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          <LocalVerifyForm
            datasetInput={datasetInput}
            onDatasetInput={setDatasetInput}
            onLoadDataset={loadDataset}
            datasetOptions={(datasetList.data?.items ?? []).map((item) => ({
              datasetId: item.dataset_id,
              title: item.title,
            }))}
            versions={versions.data?.items ?? []}
            versionNo={versionNo}
            onVersionNo={(value) => {
              setVersionNo(value);
              setProofId("");
              setLocal(null);
            }}
            proofs={proofItems}
            proofId={proofId}
            onProofId={(value) => {
              setProofId(value);
              setLocal(null);
            }}
            fileName={file?.name}
            localRoot={local?.localRoot}
            localLeafCount={local?.leafCount}
            fileSha={local?.fileSha}
            localError={localError}
            busy={busy}
            onFile={(next) => {
              setFile(next);
              setLocal(null);
              setLocalError("");
            }}
            onCompare={() => void compare()}
            onReset={reset}
            onOpenBundle={() => setBundleOpen(true)}
            onOpenOffline={() => setOfflineOpen(true)}
          />

          <CompareResultTable
            proof={selectedProof}
            localRoot={local?.localRoot}
            localLeafCount={local?.leafCount}
            matched={matched}
          />

          <FailureReasonsPanel proof={selectedProof} matched={matched} missingEdges={datasetId ? missingEdges : undefined} />
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">选中存证概要</span>
              {selectedProof && (
                <Pill tone={selectedProof.verify_status === "pass" ? "ok" : selectedProof.verify_status === "fail" ? "err" : "warn"}>
                  {selectedProof.verify_status === "pass"
                    ? "已验签"
                    : selectedProof.verify_status === "fail"
                      ? "验签失败"
                      : selectedProof.verify_status === "expired"
                        ? "已过期"
                        : "待核验"}
                </Pill>
              )}
            </div>
            {!selectedProof ? (
              <div className="text-[12px] leading-relaxed text-muted-foreground">
                先加载数据集并选择存证记录；没有存证记录时先到 P-02 登记结构化存证。
              </div>
            ) : (
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>存证记录</dt>
                <dd className="mono min-w-0 break-all">{selectedProof.proof_id}</dd>
                <dt>版本</dt>
                <dd className="tabular-nums">{selectedProof.dataset_version_no ?? "—"}</dd>
                <dt>叶子数</dt>
                <dd className="tabular-nums">{fmtNum(selectedProof.leaf_count)}</dd>
                <dt>存证主体</dt>
                <dd className="mono min-w-0 break-all">{selectedProof.signer_id}</dd>
                <dt>存证时间</dt>
                <dd className="tabular-nums">{fmtDateTime(selectedProof.notarized_at)}</dd>
                <dt>验签四分项</dt>
                <dd className="flex flex-wrap gap-1">
                  {(["hash", "sig", "ts", "ver"] as const).map((key) => (
                    <Pill key={key} tone={selectedProof.verify_detail?.[key] ? "ok" : "warn"}>
                      {key.toUpperCase()}
                    </Pill>
                  ))}
                </dd>
              </dl>
            )}
          </div>

          <BundleContentsCard onOpen={() => setBundleOpen(true)} />
          <OfflineVerifyGuide />
          <div className="rounded-lg border border-border bg-card p-4 text-[11px] leading-relaxed text-muted-foreground">
            只读提示：本页不提供上传、不改写存证/事件链；如发现本地根不一致，保留原证据并回到 P-02 补登或走纠错流程。
          </div>
        </aside>
      </div>

      <BundleDialog
        open={bundleOpen}
        proof={selectedProof}
        localRoot={local?.localRoot}
        localLeafCount={local?.leafCount}
        fileSha={local?.fileSha}
        onClose={() => setBundleOpen(false)}
      />
      <OfflineDialog open={offlineOpen} onClose={() => setOfflineOpen(false)} />
      <FailureDemoDialog
        open={failOpen}
        onClose={() => setFailOpen(false)}
        chainRoot={selectedProof?.merkle_root}
        localRoot={local?.localRoot}
      />
    </div>
  );
}
