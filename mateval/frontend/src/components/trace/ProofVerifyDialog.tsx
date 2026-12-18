/**
 * dlg-verify：结构化存证验签结果。四个固定分项（hash/sig/ts/ver）缺项即 false，
 * TSA/外部验签未接入时如实展示“待补”，不把未核验当作通过。
 */
import { ShieldCheck } from "lucide-react";

import { Pill } from "@/components/eui/pill";
import { fmtDateTime } from "@/lib/format";
import type { LineageProofVerifyResult, VerifyDetail } from "@/queries/lineage";

const CHECK_LABELS: Array<{ key: keyof VerifyDetail; label: string; missingHint: string }> = [
  { key: "hash", label: "Merkle 根复算", missingHint: "叶哈希缺失或仅登记 URI，无法本地复算" },
  { key: "sig", label: "签名主体凭证", missingHint: "签名凭证缺失、吊销或过期，或签名算法未接入" },
  { key: "ts", label: "时间戳（TSA）", missingHint: "TSA 权威源尚未接入，不伪造通过" },
  { key: "ver", label: "版本/叶子口径", missingHint: "叶子数或数据集版本与登记不一致" },
];

export function ProofVerifyDialog({
  open,
  result,
  onClose,
}: {
  open: boolean;
  result: LineageProofVerifyResult | null;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="dlg-verify-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-verify-title">
            结构化存证验签
          </div>
          <div className="dialog-description mono break-all">{result?.proof_id ?? "—"}</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          {!result ? (
            <div className="text-[12px] text-muted-foreground">尚未发起验签。</div>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <Pill
                  tone={
                    result.verify_status === "pass" ? "ok" : result.verify_status === "fail" ? "err" : "warn"
                  }
                >
                  {result.verify_status === "pass"
                    ? "验签通过"
                    : result.verify_status === "fail"
                      ? "验签失败"
                      : result.verify_status === "expired"
                        ? "已过期"
                        : "待核验"}
                </Pill>
                <span className="text-[11px] text-muted-foreground">核验时间 {fmtDateTime(result.verified_at)}</span>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                {CHECK_LABELS.map((item) => {
                  const ok = result.verify_detail[item.key];
                  return (
                    <div key={item.key} className="rounded-lg border border-border px-3 py-2">
                      <div className="flex items-center gap-2 text-[12px] font-medium">
                        <ShieldCheck className={`size-3.5 ${ok ? "text-success-700" : "text-warn-700"}`} />
                        {item.label}
                        <Pill tone={ok ? "ok" : "warn"}>{ok ? "通过" : "待补"}</Pill>
                      </div>
                      {!ok && <div className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{item.missingHint}</div>}
                    </div>
                  );
                })}
              </div>
              <div>
                <div className="mb-1.5 text-[12px] font-semibold">失败/缺失明细</div>
                {result.failures.length === 0 ? (
                  <div className="text-[12px] text-muted-foreground">无失败项。</div>
                ) : (
                  <ul className="space-y-1.5">
                    {result.failures.map((failure) => (
                      <li key={`${failure.stage}-${failure.code}-${failure.message}`} className="rounded-lg border border-border px-3 py-2 text-[11px]">
                        <div className="flex flex-wrap items-center gap-2">
                          <Pill tone={failure.stage === "ts" ? "warn" : "err"}>{failure.stage}</Pill>
                          <span className="mono">{failure.code}</span>
                        </div>
                        <div className="mt-1 text-muted-foreground">{failure.message}</div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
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
