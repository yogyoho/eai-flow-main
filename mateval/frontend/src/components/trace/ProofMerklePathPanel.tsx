/**
 * 单条记录 Merkle 路径查看：按 `<proof_id, leaf_index>` 调后端现算；
 * 只有登记 proof_path 时后端返回 stored，页面明确区分“现算/登记”，不混用。
 */
import { GitBranch, Play } from "lucide-react";
import { useState } from "react";

import { Pill } from "@/components/eui/pill";
import { useLineageProofPath } from "@/queries/lineage";

export function ProofMerklePathPanel({ proofId, leafCount }: { proofId: string; leafCount?: number | null }) {
  const [indexInput, setIndexInput] = useState("0");
  const [applied, setApplied] = useState<number | null>(null);
  const query = useLineageProofPath(proofId, applied);

  const compute = () => {
    const index = Number(indexInput);
    if (!Number.isInteger(index) || index < 0 || (leafCount != null && index >= leafCount)) {
      setApplied(null);
      return;
    }
    setApplied(index);
  };

  const data = query.data;

  return (
    <div className="mt-3 rounded-lg border border-border">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <GitBranch className="size-4 text-main-600" />
        <span className="text-[12px] font-semibold">Merkle 路径</span>
        <span className="text-[11px] text-muted-foreground">按叶子下标现算，或读取登记 proof_path</span>
        <span className="flex-1" />
        <input
          type="number"
          min={0}
          max={(leafCount ?? 1) - 1}
          className="input h-7 w-[86px] tabular-nums"
          value={indexInput}
          onChange={(event) => setIndexInput(event.target.value)}
          aria-label="叶子下标"
        />
        <button type="button" className="btn btn-outline btn-sm h-7 px-2" onClick={compute}>
          <Play className="size-3" />
          计算路径
        </button>
      </div>
      <div className="px-3 py-2">
        {!data && !query.isLoading && (
          <div className="text-[11px] text-muted-foreground">输入叶子下标后计算；不传下标时后端只返回已登记路径。</div>
        )}
        {query.isLoading && <div className="text-[11px] text-muted-foreground">计算中…</div>}
        {data && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Pill tone={data.path_source === "computed" ? "ok" : data.path_source === "stored" ? "warn" : "gray"}>
                {data.path_source === "computed" ? "本地现算" : data.path_source === "stored" ? "登记路径" : "不可用"}
              </Pill>
              {data.root_matches != null && (
                <Pill tone={data.root_matches ? "ok" : "err"}>{data.root_matches ? "根一致" : "根不一致"}</Pill>
              )}
              {data.leaf_hash && <span className="mono text-[10.5px] text-muted-foreground">叶子 {data.leaf_hash}</span>}
            </div>
            {data.path.length > 0 ? (
              <ol className="space-y-1">
                {data.path.map((sibling, index) => (
                  <li key={`${sibling}-${index}`} className="flex items-center gap-2 text-[11px]">
                    <span className="w-12 shrink-0 text-muted-foreground">L{index + 1}</span>
                    <span className="mono min-w-0 break-all">{sibling}</span>
                  </li>
                ))}
              </ol>
            ) : (
              <div className="text-[11px] text-muted-foreground">{data.message ?? "没有可展示的路径"}</div>
            )}
            {data.message && data.path.length > 0 && (
              <div className="text-[11px] text-muted-foreground">{data.message}</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
