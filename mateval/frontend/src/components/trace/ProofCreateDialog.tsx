/**
 * 登记数据级 Merkle 存证：调用 `POST /lineage/proofs`。
 *
 * 叶哈希清单可粘贴，服务端复算根并校验签名主体凭证；Merkle 根不一致返回
 * `MAT-LINEAGE-42101`，凭证失效返回 `MAT-LINEAGE-42102`。TSA/外部验签未接入时
 * 保持 `unverified`，页面不伪造通过。
 */
import { PackagePlus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import type { LineageProofCreateBody } from "@/queries/lineage";
import { useCreateLineageProof } from "@/queries/lineage";

export interface ProofCreateDialogProps {
  open: boolean;
  datasetId: string;
  versionNo?: number | null;
  onClose: () => void;
  onCreated: () => void;
}

function nowLocalInput(): string {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 16);
}

const MERKLE_PATTERN = /^sha256:[0-9a-f]{64}$/;

export function ProofCreateDialog({ open, datasetId, versionNo, onClose, onCreated }: ProofCreateDialogProps) {
  const create = useCreateLineageProof();
  const [merkleRoot, setMerkleRoot] = useState("");
  const [leafText, setLeafText] = useState("");
  const [leafUri, setLeafUri] = useState("");
  const [leafCount, setLeafCount] = useState("");
  const [signature, setSignature] = useState("");
  const [signerId, setSignerId] = useState("");
  const [notarizedBy, setNotarizedBy] = useState("");
  const [notarizedAt, setNotarizedAt] = useState(nowLocalInput);
  const [proofPath, setProofPath] = useState('{\n  "record_key": "",\n  "path": []\n}');
  const [error, setError] = useState("");

  if (!open) return null;

  const submit = () => {
    setError("");
    const leaves = leafText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (!MERKLE_PATTERN.test(merkleRoot.trim())) {
      setError("Merkle 根格式应为 sha256:<64 位小写十六进制>");
      return;
    }
    if (leaves.length === 0 && !leafUri.trim()) {
      setError("叶哈希清单与叶哈希 URI 至少提供一项");
      return;
    }
    if (leaves.length === 0 && !(Number(leafCount) >= 1)) {
      setError("仅登记 URI 时，叶子数必填且不小于 1");
      return;
    }
    if (!signature.trim() || !signerId.trim() || !notarizedBy.trim()) {
      setError("签名、签名主体与存证单位必填");
      return;
    }
    let parsedPath: Record<string, unknown> = {};
    try {
      parsedPath = proofPath.trim() ? (JSON.parse(proofPath) as Record<string, unknown>) : {};
    } catch {
      setError("Merkle 路径必须是合法 JSON");
      return;
    }
    const body: LineageProofCreateBody = {
      dataset_id: datasetId,
      dataset_version_no: versionNo ?? null,
      merkle_root: merkleRoot.trim(),
      leaf_count: leaves.length > 0 ? leaves.length : Number(leafCount || 0),
      leaf_hashes: leaves.length > 0 ? leaves : null,
      leaf_hashes_uri: leafUri.trim() || null,
      proof_path: parsedPath,
      signature: signature.trim(),
      signer_id: signerId.trim(),
      notarized_by: notarizedBy.trim(),
      notarized_at: new Date(notarizedAt).toISOString(),
    };
    create.mutate(body, {
      onSuccess: (data) => {
        toast.success(`存证已登记：${data.proof_id}`);
        onCreated();
        onClose();
      },
      onError: (err) => setError(err instanceof Error ? err.message : "登记存证失败"),
    });
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-proof-create-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-proof-create-title">
            登记数据级存证
          </div>
          <div className="dialog-description mono break-all">{datasetId}</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[12px] text-muted-foreground">Merkle 根</label>
              <input
                className="input mono w-full"
                placeholder="sha256:<64hex>"
                value={merkleRoot}
                onChange={(event) => setMerkleRoot(event.target.value)}
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[12px] text-muted-foreground">叶哈希清单（每行一个，按 record_key 升序）</label>
              <textarea
                className="input mono h-28 w-full resize-none py-1.5 text-[11px]"
                placeholder={"sha256:...\nsha256:..."}
                value={leafText}
                onChange={(event) => setLeafText(event.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">叶哈希 URI（无清单时使用）</label>
              <input
                className="input mono w-full"
                placeholder="oss://..."
                value={leafUri}
                onChange={(event) => setLeafUri(event.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">叶子数（无清单时必填）</label>
              <input
                type="number"
                min={1}
                className="input w-full"
                placeholder="18422"
                value={leafCount}
                onChange={(event) => setLeafCount(event.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">签名主体</label>
              <input
                className="input mono w-full"
                placeholder="node-SH-03"
                value={signerId}
                onChange={(event) => setSignerId(event.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">签名值</label>
              <input
                className="input mono w-full"
                placeholder="base64:..."
                value={signature}
                onChange={(event) => setSignature(event.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">存证单位</label>
              <input
                className="input w-full"
                placeholder="国家新材料数据存证中心"
                value={notarizedBy}
                onChange={(event) => setNotarizedBy(event.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] text-muted-foreground">存证时间</label>
              <input
                type="datetime-local"
                className="input w-full"
                value={notarizedAt}
                onChange={(event) => setNotarizedAt(event.target.value)}
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[12px] text-muted-foreground">Merkle 路径（JSON，可选）</label>
              <textarea
                className="input mono h-20 w-full resize-none py-1.5 text-[11px]"
                value={proofPath}
                onChange={(event) => setProofPath(event.target.value)}
              />
            </div>
          </div>
          <div className="mt-3 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
            服务端会复算 Merkle 根并校验签名主体凭证；TSA/外部验签未接入时只登记，不把 `unverified` 显示为通过。
          </div>
          {error && <div className="mt-2 text-[12px] text-error-700">{error}</div>}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
            <PackagePlus className="size-3.5" />
            {create.isPending ? "登记中…" : "登记存证"}
          </button>
        </div>
      </div>
    </div>
  );
}
