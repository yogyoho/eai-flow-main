/**
 * 节点令牌弹窗：明文仅一次返回，提供复制与关闭（节点接入 / 节点看板共用）。
 */
import { Copy } from "lucide-react";
import { toast } from "sonner";

export function TokenDialog({ token, title, onClose }: { token: string; title: string; onClose: () => void }) {
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-token-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-token-title">
            {title}
          </div>
          <div className="dialog-description">令牌明文仅此一次返回，请立即复制并妥善保存。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="rounded-lg border border-border bg-gray-25 p-3">
            <div className="mono break-all text-[12px]">{token}</div>
          </div>
        </div>
        <div className="dialog-footer">
          <button
            type="button"
            className="btn btn-outline"
            onClick={() => {
              void navigator.clipboard?.writeText(token);
              toast.success("已复制到剪贴板");
            }}
          >
            <Copy className="size-3.5" />
            复制
          </button>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            完成
          </button>
        </div>
      </div>
    </div>
  );
}
