/**
 * 存证核验（照原型 trace-proofs.html）。
 *
 * POST /api/mateval/trace/proofs/verify  {target_type, target_id}
 *   → {proof_id, verified, download_url}；证据包入对象存储并按 15 分钟签名下载。
 *
 * 后端当前只提供按目标生成证据包，未暴露全链列表，因此本页以核验控制台为主。
 */
import { ExternalLink, PackageCheck, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";

import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtDateTime } from "@/lib/format";
import { useVerifyProof } from "@/queries/trace";

const TARGET_OPTIONS = [
  { value: "dataset", label: "数据集" },
  { value: "report", label: "评价报告" },
  { value: "credential", label: "凭证" },
  { value: "snapshot", label: "复现快照" },
  { value: "lineage_node", label: "血缘节点" },
];

interface VerifyResult {
  proof_id?: string;
  verified?: boolean;
  download_url?: string;
}

export function TraceProofs() {
  const [params] = useSearchParams();
  const [targetType, setTargetType] = useState(params.get("target_type") ?? "dataset");
  const [targetId, setTargetId] = useState(params.get("target_id") ?? "");
  const [result, setResult] = useState<VerifyResult | null>(null);
  const [generatedAt, setGeneratedAt] = useState<string | null>(null);
  const verify = useVerifyProof();

  const submit = () => {
    if (!targetId.trim()) {
      toast.error("目标标识必填");
      return;
    }
    verify.mutate(
      { target_type: targetType, target_id: targetId.trim() },
      {
        onSuccess: (data) => {
          const typed = data as VerifyResult;
          setResult(typed);
          setGeneratedAt(new Date().toISOString());
          toast.success(typed?.verified ? "链完整且锚定一致，核验通过" : "证据包已生成，但核验未通过");
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "核验失败"),
      },
    );
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={ShieldCheck}
        title="存证核验"
        subtitle="溯源认证 / 按目标生成存证证据包并校验链完整性与锚定头哈希"
      />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 text-[13px] font-semibold">核验对象</div>
          <div className="grid gap-3 sm:grid-cols-[160px_minmax(0,1fr)]">
            <div className="space-y-1.5">
              <div className="label text-[13px]">目标类型</div>
              <Select ariaLabel="存证目标类型" value={targetType} onChange={setTargetType} options={TARGET_OPTIONS} width="w-full" />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">目标标识</div>
              <input
                className="input w-full"
                placeholder="如 urn:mat:ds:... 或 mev.evalreport..."
                value={targetId}
                onChange={(e) => setTargetId(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") submit();
                }}
              />
            </div>
          </div>
          <div className="mt-3 flex items-center gap-2">
            <button type="button" className="btn btn-primary" disabled={verify.isPending} onClick={submit}>
              <PackageCheck className="size-3.5" />
              {verify.isPending ? "核验中…" : "生成证据包并核验"}
            </button>
            <span className="text-[11px] text-muted-foreground">
              核验会重算目标区间链哈希并核对锚定批次；高值数据需要 mateval:highvalue 权限。
            </span>
          </div>

          <div className="mt-4 rounded-lg border border-border bg-gray-25 p-3 text-[11px] leading-relaxed text-muted-foreground">
            判定口径：verified = 链完整 且 覆盖区间存在锚定、且区间头部哈希与锚定头哈希一致。核验动作写入审计（proof.verify），证据包下载地址 15 分钟内有效。
          </div>
        </div>

        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 text-[13px] font-semibold">核验结果</div>
          {!result ? (
            <EmptyState icon={ShieldCheck} title="尚未核验" hint="填写目标后生成证据包，此处展示结论与下载入口" />
          ) : (
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <Pill tone={result.verified ? "ok" : "err"}>{result.verified ? "核验通过" : "核验未通过"}</Pill>
                {generatedAt && <span className="text-[11px] text-muted-foreground">{fmtDateTime(generatedAt)}</span>}
              </div>
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>证据包</dt>
                <dd className="mono min-w-0 break-all">{result.proof_id ?? "—"}</dd>
                <dt>目标类型</dt>
                <dd>{targetType}</dd>
                <dt>目标标识</dt>
                <dd className="mono min-w-0 break-all">{targetId}</dd>
              </dl>
              {result.download_url ? (
                <a
                  className="btn btn-outline w-full"
                  href={result.download_url}
                  target="_blank"
                  rel="noreferrer noopener"
                >
                  <ExternalLink className="size-3.5" />
                  下载证据包（15 分钟有效）
                </a>
              ) : (
                <div className="text-[11px] text-muted-foreground">未返回下载地址</div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
