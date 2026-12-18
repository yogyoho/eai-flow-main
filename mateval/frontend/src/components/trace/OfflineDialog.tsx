/**
 * dlg-offline：离线验签说明弹窗（复用 OfflineVerifyGuide）。
 */
import { OfflineVerifyGuide } from "./OfflineVerifyGuide";

export function OfflineDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  if (!open) return null;
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-offline-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-offline-title">
            离线验签
          </div>
          <div className="dialog-description">无网络或第三方复核时，用证据包与叶哈希清单在本地复算。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <OfflineVerifyGuide compact />
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-primary" onClick={onClose}>
            关闭
          </button>
        </div>
      </div>
    </div>
  );
}
