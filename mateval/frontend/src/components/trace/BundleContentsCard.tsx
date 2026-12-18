/**
 * P-02b 证据包内容清单：展示离线包应包含的文件；下载动作由页面弹窗承担。
 * 只读提示：P0 不在浏览器上传或重写服务端证据包。
 */
import { FileJson, PackageCheck } from "lucide-react";

import { Pill } from "@/components/eui/pill";

const CONTENTS = [
  { name: "manifest.json", note: "数据集/版本、存证记录与叶哈希清单摘要" },
  { name: "leaves.csv", note: "record_key, leaf_hash（按 record_key 升序）" },
  { name: "merkle_proofs/", note: "单条记录的 Merkle 路径" },
  { name: "signature", note: "签名值（算法未接入时为空并披露）" },
  { name: "tsa.receipt", note: "TSA 回执（未提供时标注缺失）" },
  { name: "root_anchor.json", note: "根锚点与外部回执（如有）" },
  { name: "README.md", note: "离线复算命令与口径说明" },
];

export function BundleContentsCard({ onOpen }: { onOpen: () => void }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <div className="mb-2 flex items-center gap-2">
        <PackageCheck className="size-4 text-main-600" />
        <span className="text-[13px] font-semibold">证据包内容</span>
        <Pill tone="gray">只读</Pill>
      </div>
      <ul className="space-y-1.5">
        {CONTENTS.map((item) => (
          <li key={item.name} className="flex items-start gap-2 text-[11px]">
            <FileJson className="mt-0.5 size-3.5 shrink-0 text-gray-500" />
            <div className="min-w-0">
              <div className="mono truncate">{item.name}</div>
              <div className="text-muted-foreground">{item.note}</div>
            </div>
          </li>
        ))}
      </ul>
      <button type="button" className="btn btn-outline btn-sm mt-3 w-full" onClick={onOpen}>
        生成并下载清单
      </button>
      <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
        本地验签不修改证据包：下载的清单只含存证元数据与本地根，不含原始文件内容。
      </p>
    </div>
  );
}
