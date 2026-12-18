/**
 * 数据级 Merkle 本地复算（P-02b）：与后端 `app/common/proof.py::dataset_merkle_root`
 * 保持同一口径，全部在浏览器内完成，不上传文件、不发本地根。
 *
 * 叶子是 32 字节摘要（接受 `sha256:<64hex>` 或 64 位 hex）；相邻两两拼接再
 * SHA-256，右子缺失时复制左子；叶子顺序由调用方按 record_key 升序给定。
 */

const LEAF_PATTERN = /^[0-9a-f]{64}$/;

export function normalizeLeaf(value: string): string {
  const text = value.trim().toLowerCase();
  const bare = text.startsWith("sha256:") ? text.slice(7) : text;
  if (!LEAF_PATTERN.test(bare)) {
    throw new Error(`非法叶子哈希：${value.slice(0, 32)}`);
  }
  return bare;
}

export function isValidLeaf(value: string): boolean {
  try {
    normalizeLeaf(value);
    return true;
  } catch {
    return false;
  }
}

function hexToBytes(hex: string): Uint8Array {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i += 1) {
    out[i] = Number.parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function sha256Bytes(bytes: Uint8Array): Promise<Uint8Array> {
  const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return new Uint8Array(digest);
}

export async function fileSha256(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  return `sha256:${bytesToHex(await sha256Bytes(bytes))}`;
}

/** 按后端口径复算数据集 Merkle 根。 */
export async function datasetMerkleRoot(leafHashes: string[]): Promise<string> {
  if (leafHashes.length === 0) {
    throw new Error("datasetMerkleRoot 需要至少一个叶子");
  }
  let level = leafHashes.map((leaf) => hexToBytes(normalizeLeaf(leaf)));
  while (level.length > 1) {
    const next: Uint8Array[] = [];
    for (let i = 0; i < level.length; i += 2) {
      const left = level[i]!;
      const right = level[i + 1] ?? left;
      const joined = new Uint8Array(left.length + right.length);
      joined.set(left, 0);
      joined.set(right, left.length);
      next.push(await sha256Bytes(joined));
    }
    level = next;
  }
  return `sha256:${bytesToHex(level[0]!)}`;
}

/** 从文本证据清单解析叶子：JSON 的 leaf_hashes/leaves 数组、逐行文本或 CSV 首列。 */
export function parseLeafHashes(text: string): string[] {
  const trimmed = text.trim();
  if (!trimmed) return [];
  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    const parsed: unknown = JSON.parse(trimmed);
    const candidate =
      Array.isArray(parsed)
        ? parsed
        : parsed && typeof parsed === "object"
          ? ((parsed as Record<string, unknown>).leaf_hashes ??
            (parsed as Record<string, unknown>).leaves ??
            (parsed as Record<string, unknown>).leafHashes)
          : null;
    if (Array.isArray(candidate)) {
      return candidate.map((item) => String(item)).filter(isValidLeaf);
    }
    return [];
  }
  const leaves: string[] = [];
  for (const rawLine of trimmed.split(/\r?\n/)) {
    const first = rawLine.split(/[,\t;]/)[0]?.trim().replace(/^"|"$/g, "") ?? "";
    if (isValidLeaf(first)) leaves.push(first);
  }
  return leaves;
}

/** 把任意字符串（本地失败演示）的某个十六进制字符翻转，得到可比较的“错误根”。 */
export function flipHex(value: string): string {
  const hex = value.startsWith("sha256:") ? value.slice(7) : value;
  if (!hex) return value;
  const head = hex.slice(0, -1);
  const last = hex.slice(-1);
  return `sha256:${head}${last === "0" ? "1" : "0"}`;
}
