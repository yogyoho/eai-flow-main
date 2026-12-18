/**
 * P-02b 本地验签表单：选数据集版本/存证记录/本地证据文件，全部在浏览器
 * 计算；按钮触发复算与比对，不上传文件或本地根。
 */
import { FileUp, Play, RotateCcw, ShieldCheck } from "lucide-react";
import type { ChangeEvent } from "react";

import { Select } from "@/components/eui/select";
import type { DatasetVersionNode, LineageProofItem } from "@/queries/lineage";

export interface LocalVerifyFormProps {
  datasetInput: string;
  onDatasetInput: (value: string) => void;
  onLoadDataset: () => void;
  datasetOptions: Array<{ datasetId: string; title?: string | null }>;
  versions: DatasetVersionNode[];
  versionNo: string;
  onVersionNo: (value: string) => void;
  proofs: LineageProofItem[];
  proofId: string;
  onProofId: (value: string) => void;
  fileName?: string;
  localRoot?: string;
  localLeafCount?: number;
  fileSha?: string;
  localError?: string;
  busy?: boolean;
  onFile: (file: File | null) => void;
  onCompare: () => void;
  onReset: () => void;
  onOpenBundle: () => void;
  onOpenOffline: () => void;
}

export function LocalVerifyForm({
  datasetInput,
  onDatasetInput,
  onLoadDataset,
  datasetOptions,
  versions,
  versionNo,
  onVersionNo,
  proofs,
  proofId,
  onProofId,
  fileName,
  localRoot,
  localLeafCount,
  fileSha,
  localError,
  busy,
  onFile,
  onCompare,
  onReset,
  onOpenBundle,
  onOpenOffline,
}: LocalVerifyFormProps) {
  const versionOptions = [
    { value: "", label: "全部版本" },
    ...versions.map((v) => ({ value: String(v.version_no), label: `v${v.version_no} · ${v.fingerprint.slice(0, 14)}…` })),
  ];
  const proofOptions = [
    { value: "", label: proofs.length > 0 ? "请选择存证记录" : "暂无存证记录" },
    ...proofs.map((p) => ({
      value: p.proof_id,
      label: `${p.proof_id} · ${p.merkle_root.slice(0, 16)}…`,
    })),
  ];

  const pickFile = (event: ChangeEvent<HTMLInputElement>) => {
    onFile(event.target.files?.[0] ?? null);
  };

  return (
    <div className="rounded-lg border border-border bg-card">
      <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
        <ShieldCheck className="size-4 text-main-600" />
        <span className="text-sm font-semibold">本地验签</span>
        <span className="text-[11px] text-muted-foreground">文件不上传 · 浏览器内复算</span>
      </div>
      <div className="space-y-3 px-4 py-3">
        <div>
          <label className="mb-1 block text-[12px] text-muted-foreground" htmlFor="sv-dataset">
            数据集标识
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <input
              id="sv-dataset"
              className="input mono h-8 w-[360px]"
              placeholder="urn:mat:ds:..."
              list="sv-dataset-options"
              value={datasetInput}
              onChange={(e) => onDatasetInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") onLoadDataset();
              }}
            />
            <datalist id="sv-dataset-options">
              {datasetOptions.map((item) => (
                <option key={item.datasetId} value={item.datasetId}>
                  {item.title ?? item.datasetId}
                </option>
              ))}
            </datalist>
            <button type="button" className="btn btn-outline btn-sm" onClick={onLoadDataset}>
              加载版本与存证
            </button>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <div className="mb-1 text-[12px] text-muted-foreground">数据集版本</div>
            <Select ariaLabel="数据集版本" value={versionNo} onChange={onVersionNo} options={versionOptions} width="w-full" />
          </div>
          <div>
            <div className="mb-1 text-[12px] text-muted-foreground">链上存证记录</div>
            <Select ariaLabel="链上存证记录" value={proofId} onChange={onProofId} options={proofOptions} width="w-full" />
          </div>
        </div>

        <div>
          <div className="mb-1 text-[12px] text-muted-foreground">本地证据文件（JSON / CSV / 逐行叶哈希 / 任意文件）</div>
          <label
            className="flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-border px-3 py-3 text-[12px] text-muted-foreground hover:border-main-400 hover:bg-gray-25"
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              onFile(event.dataTransfer.files?.[0] ?? null);
            }}
          >
            <FileUp className="size-4 text-main-600" />
            <span className="min-w-0 truncate">{fileName ?? "选择文件，或拖拽到此处（P0 先在浏览器读取）"}</span>
            <input type="file" className="hidden" onChange={pickFile} />
          </label>
          {localError && <div className="mt-1 text-[11px] text-error-700">{localError}</div>}
        </div>

        {(localRoot || fileSha) && (
          <dl className="desc-grid grid-cols-[92px_minmax(0,1fr)] rounded-lg border border-border px-3 py-2 text-[11px]">
            <dt>本地根</dt>
            <dd className="mono min-w-0 break-all">{localRoot ?? "—"}</dd>
            <dt>本地叶子数</dt>
            <dd className="tabular-nums">{localLeafCount ?? "—"}</dd>
            <dt>文件摘要</dt>
            <dd className="mono min-w-0 break-all">{fileSha ?? "—"}</dd>
          </dl>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-primary h-8" disabled={busy || !proofId} onClick={onCompare}>
            <Play className="size-3.5" />
            {busy ? "复算中…" : "重新计算并比对"}
          </button>
          <button type="button" className="btn btn-outline btn-sm" onClick={onReset}>
            <RotateCcw className="size-3.5" />
            重置
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={onOpenOffline}>
            离线验签说明
          </button>
          <button type="button" className="btn btn-ghost btn-text" onClick={onOpenBundle}>
            生成证据包清单
          </button>
        </div>
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          比对只读取证据文件中的叶哈希清单（或单文件摘要），复算结果留在本页；不写入服务端，也不把本地路径/文件名提交。
        </p>
      </div>
    </div>
  );
}
