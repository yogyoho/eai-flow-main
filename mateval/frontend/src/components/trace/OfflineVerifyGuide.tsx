/**
 * P-02b 离线验签说明：命令与口径块，可直接复制。
 * 离线脚本由运维/评审方提供，页面不承诺尚未随包发布的 CLI 已存在。
 */
import { Copy, Terminal } from "lucide-react";
import { toast } from "sonner";

const COMMAND = `python -m mateval.verify_bundle \\
  --bundle ./mateval-proof-<dataset>-v<version> \\
  --leaf-hashes ./leaves.csv \\
  --root <chain_merkle_root>`;

export function OfflineVerifyGuide({ compact = false }: { compact?: boolean }) {
  const copy = () => {
    void navigator.clipboard
      .writeText(COMMAND)
      .then(() => toast.success("离线验签命令已复制"))
      .catch(() => toast.error("复制失败，请手动选择"));
  };

  return (
    <div className={compact ? "" : "rounded-lg border border-border bg-card p-4"}>
      <div className="mb-2 flex items-center gap-2">
        <Terminal className="size-4 text-main-600" />
        <span className="text-[13px] font-semibold">离线验签说明</span>
        <button type="button" className="btn btn-ghost btn-text ml-auto" onClick={copy}>
          <Copy className="size-3" />
          复制命令
        </button>
      </div>
      <pre className="eai-thin-scrollbar overflow-x-auto rounded-lg bg-gray-1000 px-3 py-2.5 text-[11px] leading-relaxed text-gray-50">
        <code>{COMMAND}</code>
      </pre>
      <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-muted-foreground">
        <li>1. 从证据包读取叶哈希，按 record_key 升序排列；右子缺失时复制左子。</li>
        <li>2. 叶哈希去 `sha256:` 前缀后转 32 字节，两两拼接再 SHA-256，得到复算根。</li>
        <li>3. 与链上登记根比对；签名与 TSA 分项单独展示，未接入的能力不判通过。</li>
      </ul>
    </div>
  );
}
