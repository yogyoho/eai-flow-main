/**
 * P-02 / P-02b 指标条：Merkle 根、叶子数、锚定/验签状态与缺失边。
 * 纯展示组件，数据由容器页查询后传入，避免两页各自重复定义指标口径。
 */
import { BadgeCheck, Database, GitBranch, Link2, ShieldAlert } from "lucide-react";

import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtNum } from "@/lib/format";

function shortHash(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 18 ? `${value.slice(0, 12)}…${value.slice(-4)}` : value;
}

function verifyTone(status: string | undefined): "ok" | "warn" | "err" | "gray" {
  if (status === "pass") return "ok";
  if (status === "fail" || status === "expired") return "err";
  if (status === "unverified") return "warn";
  return "gray";
}

function verifyLabel(status: string | undefined): string {
  switch (status) {
    case "pass":
      return "验签通过";
    case "fail":
      return "验签失败";
    case "expired":
      return "已过期";
    case "unverified":
      return "待核验";
    default:
      return "未登记";
  }
}

export interface ProofSummaryStripProps {
  variant?: "p02" | "p02b";
  merkleRoot?: string | null;
  leafCount?: number | null;
  localRoot?: string | null;
  localLeafCount?: number | null;
  anchorCount?: number;
  verifyStatus?: string;
  missingEdges?: number;
  matched?: boolean | null;
}

export function ProofSummaryStrip({
  variant = "p02",
  merkleRoot,
  leafCount,
  localRoot,
  localLeafCount,
  anchorCount = 0,
  verifyStatus,
  missingEdges = 0,
  matched,
}: ProofSummaryStripProps) {
  if (variant === "p02b") {
    return (
      <StatRow className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <StatCard
          icon={Database}
          tone="info"
          label="本地复算根"
          value={<span className="mono text-[12px]" title={localRoot ?? undefined}>{shortHash(localRoot)}</span>}
        />
        <StatCard
          icon={GitBranch}
          tone="main"
          label="链上 Merkle 根"
          value={<span className="mono text-[12px]" title={merkleRoot ?? undefined}>{shortHash(merkleRoot)}</span>}
        />
        <StatCard icon={Database} tone="gray" label="本地叶子数" value={localRoot ? fmtNum(localLeafCount ?? 0) : "—"} />
        <StatCard
          icon={BadgeCheck}
          tone={matched === true ? "ok" : matched === false ? "err" : "warn"}
          label="本地根比对"
          value={matched === true ? "一致" : matched === false ? "不一致" : "待比对"}
        />
        <StatCard icon={ShieldAlert} tone={missingEdges > 0 ? "warn" : "ok"} label="缺 proof_uri 边" value={fmtNum(missingEdges)} />
      </StatRow>
    );
  }

  return (
    <StatRow className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
      <StatCard
        icon={GitBranch}
        tone="main"
        label="数据级 Merkle 根"
        value={<span className="mono text-[12px]" title={merkleRoot ?? undefined}>{shortHash(merkleRoot)}</span>}
      />
      <StatCard icon={Database} tone="info" label="叶子数" value={fmtNum(leafCount ?? 0)} />
      <StatCard icon={Link2} tone={anchorCount > 0 ? "ok" : "warn"} label="锚定批次" value={fmtNum(anchorCount)} />
      <StatCard icon={BadgeCheck} tone={verifyTone(verifyStatus)} label="最近验签" value={verifyLabel(verifyStatus)} />
      <StatCard icon={ShieldAlert} tone={missingEdges > 0 ? "warn" : "ok"} label="缺 proof_uri 边" value={fmtNum(missingEdges)} />
    </StatRow>
  );
}
