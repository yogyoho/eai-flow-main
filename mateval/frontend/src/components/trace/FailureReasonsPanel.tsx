/**
 * P-02b 失败原因区：4 类口径固定展示。没有能力依据的项标“未接入”，
 * 不把缺失/未核验解释成失败，也不伪造通过。
 */
import { CheckCircle2, CircleDashed, ShieldAlert } from "lucide-react";

import { Pill } from "@/components/eui/pill";
import type { LineageProofItem } from "@/queries/lineage";

type State = "ok" | "bad" | "pending" | "unavailable";

const STATE_META: Record<State, { label: string; tone: "ok" | "warn" | "err" | "gray" }> = {
  ok: { label: "通过", tone: "ok" },
  bad: { label: "需处理", tone: "err" },
  pending: { label: "待比对", tone: "warn" },
  unavailable: { label: "未接入", tone: "gray" },
};

export interface FailureReasonsPanelProps {
  proof?: LineageProofItem;
  matched: boolean | null;
  missingEdges?: number;
}

export function FailureReasonsPanel({ proof, matched, missingEdges }: FailureReasonsPanelProps) {
  const signature: State = !proof ? "pending" : proof.verify_detail?.sig ? "ok" : proof.signature ? "bad" : "pending";
  const reasons: Array<{ title: string; state: State; detail: string }> = [
    {
      title: "哈希不一致",
      state: matched === true ? "ok" : matched === false ? "bad" : "pending",
      detail:
        matched === false
          ? "本地复算根与链上 Merkle 根不同：先核对叶哈希顺序、记录范围与是否有缺失/替换文件。"
          : "按 record_key 升序重算叶子并逐层 SHA-256；右子缺失复制左子。",
    },
    {
      title: "签名过期或被吊销",
      state: signature,
      detail:
        signature === "bad"
          ? "签名主体凭证当前无效（缺失、吊销或过期）；P0 未接入外部公钥验签时不把签名本身判为通过。"
          : "签名主体凭证状态与 TSA 权威源未接入时，页面只展示登记状态，不伪造签名有效。",
    },
    {
      title: "缺 proof_uri",
      state: missingEdges === undefined ? "pending" : missingEdges > 0 ? "bad" : "ok",
      detail:
        missingEdges === undefined
          ? "先加载数据集，再统计其血缘事件中未登记存证序号的边。"
          : missingEdges > 0
            ? `该数据集还有 ${missingEdges} 条血缘事件没有存证序号；先补登事件/存证，再做全链离线复核。`
            : "目标数据集的血缘事件均已登记存证序号。",
    },
    {
      title: "非本链",
      state: "unavailable",
      detail: "P0 的存证记录尚无 chain_id/链注册表，无法判定“非本链”；需要链注册表评审后再启用该失败原因。",
    },
  ];

  return (
    <div className="rounded-lg border border-border bg-card">
      <div className="border-b border-border px-4 py-2.5 text-sm font-semibold">失败原因</div>
      <ul className="divide-y divide-border">
        {reasons.map((reason) => {
          const meta = STATE_META[reason.state];
          const Icon = reason.state === "ok" ? CheckCircle2 : reason.state === "unavailable" ? CircleDashed : ShieldAlert;
          return (
            <li key={reason.title} className="px-4 py-3">
              <div className="flex items-center gap-2">
                <Icon className={`size-4 ${reason.state === "ok" ? "text-success-700" : reason.state === "unavailable" ? "text-gray-500" : "text-warn-700"}`} />
                <span className="text-[12.5px] font-medium">{reason.title}</span>
                <Pill tone={meta.tone}>{meta.label}</Pill>
              </div>
              <div className="mt-1 pl-6 text-[11px] leading-relaxed text-muted-foreground">{reason.detail}</div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
