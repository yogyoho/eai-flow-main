/**
 * dlg-bundle：生成并下载证据包清单。P0 仅生成本地 manifest（含存证元数据与
 * 本地复算根），不打包/上传原始数据文件。
 */
import { Download, PackageCheck } from "lucide-react";
import { toast } from "sonner";

import type { LineageProofItem } from "@/queries/lineage";

export interface BundleDialogProps {
  open: boolean;
  proof?: LineageProofItem;
  localRoot?: string;
  localLeafCount?: number;
  fileSha?: string;
  onClose: () => void;
}

const CONTENTS = [
  "manifest.json",
  "leaves.csv",
  "merkle_proofs/",
  "signature",
  "tsa.receipt",
  "root_anchor.json",
  "README.md",
];

export function BundleDialog({ open, proof, localRoot, localLeafCount, fileSha, onClose }: BundleDialogProps) {
  if (!open) return null;

  const download = () => {
    const manifest = {
      schema: "mateval.proof.bundle.manifest.v1",
      generated_at: new Date().toISOString(),
      generator: "mateval-frontend/p-02b-local-manifest",
      dataset_id: proof?.dataset_id ?? null,
      dataset_version_no: proof?.dataset_version_no ?? null,
      proof_id: proof?.proof_id ?? null,
      merkle_root: proof?.merkle_root ?? null,
      leaf_count: proof?.leaf_count ?? null,
      verify_status: proof?.verify_status ?? null,
      verify_detail: proof?.verify_detail ?? null,
      local_recompute: {
        merkle_root: localRoot ?? null,
        leaf_count: localLeafCount ?? null,
        file_sha256: fileSha ?? null,
      },
      contents: CONTENTS,
      note: "仅清单：浏览器端生成，不含原始文件；签名/TSA 未接入时对应字段为 false/缺失。",
    };
    const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mateval-proof-manifest-${proof?.proof_id ?? "local"}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
    toast.success("证据包清单已下载（仅元数据）");
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-xl" role="dialog" aria-modal="true" aria-labelledby="dlg-bundle-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-bundle-title">
            生成并下载证据包清单
          </div>
          <div className="dialog-description">
            P0 在浏览器生成清单文件；服务端证据包仍由对象存储管理，页面不重写、不上传原始文件。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <dl className="desc-grid grid-cols-[96px_minmax(0,1fr)]">
            <dt>存证记录</dt>
            <dd className="mono min-w-0 break-all">{proof?.proof_id ?? "—"}</dd>
            <dt>链上根</dt>
            <dd className="mono min-w-0 break-all">{proof?.merkle_root ?? "—"}</dd>
            <dt>本地根</dt>
            <dd className="mono min-w-0 break-all">{localRoot ?? "—"}</dd>
            <dt>文件摘要</dt>
            <dd className="mono min-w-0 break-all">{fileSha ?? "—"}</dd>
          </dl>
          <div className="mt-3 text-[12px] font-medium">清单包含</div>
          <ul className="mt-1 grid gap-1 text-[11px] text-muted-foreground sm:grid-cols-2">
            {CONTENTS.map((name) => (
              <li key={name} className="flex items-center gap-1.5">
                <PackageCheck className="size-3.5 text-gray-500" />
                <span className="mono">{name}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" onClick={download}>
            <Download className="size-3.5" />
            下载清单
          </button>
        </div>
      </div>
    </div>
  );
}
