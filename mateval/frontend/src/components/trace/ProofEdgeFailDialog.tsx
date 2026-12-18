/**
 * dlg-edge：缺失 proof_uri / 验签失败边的详情。
 * 明确展示失败原因与当前证据状态，纠错入口指向补录说明，不伪造通过。
 */
import { OctagonX, ShieldAlert } from "lucide-react";

import { Pill } from "@/components/eui/pill";
import { fmtDateTime } from "@/lib/format";
import type { LineageEventItem } from "@/queries/trace";

export function ProofEdgeFailDialog({
  open,
  edge,
  onClose,
  onBackfill,
}: {
  open: boolean;
  edge: LineageEventItem | null;
  onClose: () => void;
  onBackfill: () => void;
}) {
  if (!open || !edge) return null;
  const missingProof = edge.proof_seq == null;
  const broken = Boolean(edge.continuity_broken);
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-edge-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-edge-title">
            事件存证异常
          </div>
          <div className="dialog-description mono break-all">
            {edge.edge_id} · {edge.event_type ?? "—"}
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          <div className="alert-bar alert-bar-err !mb-3">
            <OctagonX className="size-4 shrink-0" />
            <span>
              {missingProof
                ? "该事件没有登记 proof_seq/proof_uri，无法纳入当前存证链区间。"
                : broken
                  ? "该事件指纹与上游不衔接；血缘保留断点，需补证或说明。"
                  : "该事件存在存证异常，请查看详情。"}
            </span>
          </div>
          <dl className="desc-grid grid-cols-[96px_minmax(0,1fr)]">
            <dt>事件编号</dt>
            <dd className="mono min-w-0 break-all">{edge.edge_id ?? "—"}</dd>
            <dt>阶段</dt>
            <dd>{edge.event_type ?? "—"}</dd>
            <dt>失败原因</dt>
            <dd>
              {missingProof ? (
                <Pill tone="err">proof_uri 为空</Pill>
              ) : (
                <Pill tone="err">指纹断点 / 存证异常</Pill>
              )}
            </dd>
            <dt>数据责任方</dt>
            <dd className="mono">{edge.dataset_id ?? "—"}</dd>
            <dt>发生时间</dt>
            <dd className="tabular-nums">{fmtDateTime(edge.occurred_at)}</dd>
            <dt>算子</dt>
            <dd className="mono">
              {edge.operator ?? "—"}@{edge.operator_version ?? "—"}
            </dd>
            <dt>当前状态</dt>
            <dd>
              <Pill tone="err">待补录/待复核</Pill>
            </dd>
          </dl>
          {broken && (
            <div className="mt-3 flex items-start gap-2 text-[11px] leading-relaxed text-muted-foreground">
              <ShieldAlert className="mt-0.5 size-3.5 shrink-0 text-warn-700" />
              指纹断点不等于数据不合格：保留原事件并说明原因，补证后再评价；不要删除或覆盖原血缘记录。
            </div>
          )}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            关闭
          </button>
          <button type="button" className="btn btn-primary" onClick={onBackfill}>
            去补录
          </button>
        </div>
      </div>
    </div>
  );
}
