/**
 * dlg-backfill：缺失边存证补录说明。
 *
 * P0 的事实表只追加：已有事件的 `proof_uri` 不能原地改写，补录应通过新事件
 * 或数据级存证完成。本弹窗展示待补信息并提供复制/跳转，不提交伪造存证。
 */
import { Copy, ExternalLink, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import type { LineageEventItem } from "@/queries/trace";

export function ProofBackfillDialog({
  open,
  edge,
  onClose,
}: {
  open: boolean;
  edge: LineageEventItem | null;
  onClose: () => void;
}) {
  if (!open || !edge) return null;

  const copy = () => {
    const payload = {
      edge_id: edge.edge_id,
      dataset_id: edge.dataset_id,
      event_type: edge.event_type,
      operator: edge.operator,
      operator_version: edge.operator_version,
      output_fingerprint: edge.output_fingerprint,
      note: "P0 补录：新增事件或登记数据级存证，不原地改写既有事件 proof_uri。",
    };
    void navigator.clipboard
      .writeText(JSON.stringify(payload, null, 2))
      .then(() => toast.success("补录信息已复制"))
      .catch(() => toast.error("复制失败，请手动选择"));
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-backfill-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-backfill-title">
            补录缺失边存证
          </div>
          <div className="dialog-description mono break-all">
            {edge.edge_id} · {edge.event_type ?? "—"}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="alert-bar alert-bar-warn !mb-3">
            <ShieldAlert className="size-4 shrink-0" />
            <span>该事件没有 proof_uri。P0 不原地改写事实表；请新增事件或登记数据级存证后再验签。</span>
          </div>
          <dl className="desc-grid grid-cols-[96px_minmax(0,1fr)]">
            <dt>数据集</dt>
            <dd className="mono min-w-0 break-all">{edge.dataset_id ?? "—"}</dd>
            <dt>阶段</dt>
            <dd>{edge.event_type ?? "—"}</dd>
            <dt>算子</dt>
            <dd className="mono">
              {edge.operator ?? "—"}@{edge.operator_version ?? "—"}
            </dd>
            <dt>输出指纹</dt>
            <dd className="mono min-w-0 break-all text-[11px]">{edge.output_fingerprint ?? "—"}</dd>
            <dt>存证序号</dt>
            <dd className="tabular-nums">{edge.proof_seq ?? "未登记"}</dd>
          </dl>
          <div className="mt-3 space-y-2">
            <div>
              <div className="mb-1 text-[12px] text-muted-foreground">建议 proof_uri</div>
              <input className="input mono w-full" placeholder="proof://lineage/<edge_id>/<date>" readOnly />
            </div>
            <div>
              <div className="mb-1 text-[12px] text-muted-foreground">补录说明</div>
              <textarea
                className="input h-20 w-full resize-none py-1.5"
                placeholder="说明该阶段的输入输出、可回溯的原始证据位置；补录后重新验签。"
                readOnly
              />
            </div>
          </div>
          <div className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
            本入口只准备补录信息，不调用写接口、不生成假 proof_uri；关闭后可到血缘事件页补登或到 P-02 登记数据级存证。
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-outline" onClick={copy}>
            <Copy className="size-3.5" />
            复制补录信息
          </button>
          <Link
            to={`/trace/events?dataset_id=${encodeURIComponent(edge.dataset_id ?? "")}&proof_status=missing`}
            className="btn btn-primary"
            onClick={onClose}
          >
            <ExternalLink className="size-3.5" />
            去血缘事件
          </Link>
        </div>
      </div>
    </div>
  );
}
