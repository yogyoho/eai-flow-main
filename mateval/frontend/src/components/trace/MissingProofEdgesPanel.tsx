/**
 * P-02 缺失 proof_uri 边治理清单：读 `/trace/lineage/events?proof_status=missing`。
 * 只展示与跳转，不在本页改写事件链；补录入口归血缘事件/数据集详情页。
 */
import { ArrowRight, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState } from "@/components/eui/empty-state";
import { Pill } from "@/components/eui/pill";
import { Toolbar, ToolbarSpacer } from "@/components/eui/toolbar";
import { fmtDateTime, fmtNum } from "@/lib/format";
import { useLineageEventSummary, useLineageEvents } from "@/queries/trace";
import type { LineageEventItem } from "@/queries/trace";

import { ProofBackfillDialog } from "./ProofBackfillDialog";
import { ProofEdgeFailDialog } from "./ProofEdgeFailDialog";

export function MissingProofEdgesPanel({ datasetId }: { datasetId: string }) {
  const summary = useLineageEventSummary({ datasetId });
  const events = useLineageEvents({ page: 1, pageSize: 5, datasetId, proofStatus: "missing" });
  const missing = summary.data?.missing_proof ?? events.data?.total ?? 0;
  const [selected, setSelected] = useState<LineageEventItem | null>(null);
  const [backfill, setBackfill] = useState<LineageEventItem | null>(null);

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card">
      <Toolbar>
        <ShieldAlert className={`size-4 ${missing > 0 ? "text-warn-700" : "text-success-700"}`} />
        <span className="text-sm font-semibold">缺 proof_uri 的边</span>
        <Pill tone={missing > 0 ? "warn" : "ok"}>{fmtNum(missing)}</Pill>
        <ToolbarSpacer />
        <Link
          to={`/trace/events?dataset_id=${encodeURIComponent(datasetId)}&proof_status=missing`}
          className="btn btn-ghost btn-text"
        >
          去血缘事件
          <ArrowRight className="size-3" />
        </Link>
      </Toolbar>
      {events.isLoading ? (
        <div className="px-4 py-6 text-[12px] text-muted-foreground">加载中…</div>
      ) : (events.data?.items.length ?? 0) === 0 ? (
        <EmptyState
          icon={ShieldAlert}
          title="没有缺失存证的边"
          hint="缺失边按事件是否已有 proof_seq 判定；缺失不等于数据不合格，但会记入治理清单。"
        />
      ) : (
        <ul className="divide-y divide-border">
          {events.data?.items.map((row) => (
            <li key={row.edge_id ?? String(row.edge_seq)} className="px-4 py-2.5">
              <div className="flex items-center gap-2">
                <span className="mono truncate text-[11px]" title={row.edge_id}>
                  {row.edge_id ?? "—"}
                </span>
                <Pill tone="warn">待补</Pill>
                <span className="ml-auto flex items-center gap-1">
                  <button type="button" className="btn btn-ghost btn-text" onClick={() => setSelected(row)}>
                    查看
                  </button>
                  <button type="button" className="btn btn-ghost btn-text" onClick={() => setBackfill(row)}>
                    补录
                  </button>
                </span>
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                <span>{row.event_type ?? "—"}</span>
                <span>·</span>
                <span>
                  {row.operator ?? "—"}@{row.operator_version ?? "—"}
                </span>
                <span>·</span>
                <span className="tabular-nums">{fmtDateTime(row.occurred_at)}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
      <div className="border-t border-border px-4 py-2 text-[11px] leading-relaxed text-muted-foreground">
        处理方式：在血缘事件补登事件或为该数据集登记结构化存证；本清单只读，不在 P-02 直接篡改事件链。
      </div>
      <ProofEdgeFailDialog
        open={Boolean(selected)}
        edge={selected}
        onClose={() => setSelected(null)}
        onBackfill={() => {
          setBackfill(selected);
          setSelected(null);
        }}
      />
      <ProofBackfillDialog open={Boolean(backfill)} edge={backfill} onClose={() => setBackfill(null)} />
    </div>
  );
}
