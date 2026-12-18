/**
 * dlg-fail：失败态示例。把链上根末位十六进制翻转，展示“本地根不一致”的
 * 典型失败；仅本地演示，不写入链、不修改服务端存证。
 */
import { ShieldAlert } from "lucide-react";

import { Pill } from "@/components/eui/pill";
import { flipHex } from "@/lib/merkle";

export function FailureDemoDialog({
  open,
  onClose,
  chainRoot,
  localRoot,
}: {
  open: boolean;
  onClose: () => void;
  chainRoot?: string;
  localRoot?: string;
}) {
  if (!open) return null;
  const base = chainRoot ?? "sha256:" + "0".repeat(64);
  const wrong = flipHex(base);
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-fail-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-fail-title">
            失败态示例 · 本地根不一致
          </div>
          <div className="dialog-description">演示“本地证据被替换/漏项”时的定位方式；不写入链、不上传文件。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="mb-3 flex items-center gap-2">
            <ShieldAlert className="size-4 text-error-700" />
            <Pill tone="err">Merkle 根不一致</Pill>
            <span className="text-[11px] text-muted-foreground">本地复算根末位被翻转</span>
          </div>
          <dl className="desc-grid grid-cols-[96px_minmax(0,1fr)]">
            <dt>链上根</dt>
            <dd className="mono min-w-0 break-all">{base}</dd>
            <dt>本地根</dt>
            <dd className="mono min-w-0 break-all">{localRoot ?? wrong}</dd>
            <dt>示例错误根</dt>
            <dd className="mono min-w-0 break-all text-error-700">{wrong}</dd>
          </dl>
          <ul className="mt-3 space-y-1 text-[11px] leading-relaxed text-muted-foreground">
            <li>定位：从 manifest/leaves.csv 核对叶子顺序与数量，再逐层复算；不要只比较单个文件摘要。</li>
            <li>结论：根不一致时判“哈希不一致”，不把缺失项解释为“数据不合格”。</li>
            <li>纠错：保留原证据，补充/更正后重新登记存证，不直接改写既有记录。</li>
          </ul>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-primary" onClick={onClose}>
            知道了
          </button>
        </div>
      </div>
    </div>
  );
}
