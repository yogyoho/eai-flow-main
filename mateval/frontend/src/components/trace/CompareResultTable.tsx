/**
 * P-02b 比对结果表：本地根 vs 链上根、叶子数、签名、时间戳与结论。
 * 签名/时间戳未接入时显示“待补”，不显示通过。
 */
import { Pill } from "@/components/eui/pill";
import { fmtNum } from "@/lib/format";
import type { LineageProofItem } from "@/queries/lineage";

function verifyLabel(value: boolean | null | undefined, capabilityMissing = false): { label: string; tone: "ok" | "warn" | "err" } {
  if (capabilityMissing) return { label: "未接入/待补", tone: "warn" };
  if (value === true) return { label: "通过", tone: "ok" };
  if (value === false) return { label: "不一致", tone: "err" };
  return { label: "待核验", tone: "warn" };
}

export interface CompareResultTableProps {
  proof?: LineageProofItem;
  localRoot?: string;
  localLeafCount?: number;
  matched?: boolean | null;
}

export function CompareResultTable({ proof, localRoot, localLeafCount, matched }: CompareResultTableProps) {
  const rows: Array<{ label: string; local: string; chain: string; verdict: { label: string; tone: "ok" | "warn" | "err" } }> = [
    {
      label: "Merkle 根",
      local: localRoot ? `${localRoot.slice(0, 18)}…${localRoot.slice(-6)}` : "—",
      chain: proof ? `${proof.merkle_root.slice(0, 18)}…${proof.merkle_root.slice(-6)}` : "—",
      verdict:
        matched === true
          ? { label: "一致", tone: "ok" }
          : matched === false
            ? { label: "不一致", tone: "err" }
            : { label: "待比对", tone: "warn" },
    },
    {
      label: "叶子数",
      local: localLeafCount ? fmtNum(localLeafCount) : "—",
      chain: proof ? fmtNum(proof.leaf_count) : "—",
      verdict:
        localLeafCount && proof && localLeafCount === proof.leaf_count
          ? { label: "一致", tone: "ok" }
          : localLeafCount
            ? { label: "不一致", tone: "err" }
            : { label: "待比对", tone: "warn" },
    },
    {
      label: "签名主体",
      local: "—",
      chain: proof ? proof.signer_id : "—",
      verdict: verifyLabel(proof?.verify_detail?.sig),
    },
    {
      label: "时间戳（TSA）",
      local: "—",
      chain: proof ? (proof.tsa_receipt ? "已登记回执" : "未提供") : "—",
      verdict: verifyLabel(proof?.verify_detail?.ts, true),
    },
    {
      label: "结论",
      local: matched === true ? "本地与链上一致" : "—",
      chain: proof?.verify_status ?? "—",
      verdict:
        matched === true
          ? { label: "本地复算一致", tone: "ok" }
          : matched === false
            ? { label: "本地复算不一致", tone: "err" }
            : { label: "待比对", tone: "warn" },
    },
  ];

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card">
      <div className="border-b border-border px-4 py-2.5 text-sm font-semibold">比对结果</div>
      <div className="eai-thin-scrollbar overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead>
            <tr className="border-b border-border bg-gray-25 text-muted-foreground">
              <th className="px-3 py-2 text-left font-medium">核验项</th>
              <th className="px-3 py-2 text-left font-medium">本地复算</th>
              <th className="px-3 py-2 text-left font-medium">链上登记</th>
              <th className="px-3 py-2 text-left font-medium">判定</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-b border-border last:border-0">
                <td className="whitespace-nowrap px-3 py-2 font-medium">{row.label}</td>
                <td className="mono px-3 py-2 text-[11px]">{row.local}</td>
                <td className="mono px-3 py-2 text-[11px]">{row.chain}</td>
                <td className="px-3 py-2">
                  <Pill tone={row.verdict.tone}>{row.verdict.label}</Pill>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
