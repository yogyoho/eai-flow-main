/**
 * bid-write API client（Gateway `/api/extensions/bid-write/*`）。
 *
 * 共享 `@/core/api/fetcher` 的 fetch：credentials + CSRF + 401 登录跳转。
 * 非 2xx 抛 ApiError（保留 status，行级 422 由调用方 toast 展示后端 detail）。
 */

import { fetch } from "@/core/api/fetcher";
import type {
  BidDocContent,
  LocateTarget,
} from "@/extensions/bid-review/api";
import type { AssertPayload } from "@/extensions/bid-write/editor/decor";
import type { AstJsonNode } from "@/extensions/bid-write/editor/schema.gen";

import type {
  ApprovalActionInput,
  ApprovalSubmitInput,
  ExportDownload,
  ExportGateResponse,
  ExportHistoryResponse,
  FormatProfileResponse,
  GapsResponse,
  GenerateKnobs,
  GenerateResponse,
  MaterialIn,
  MaterialOut,
  MaterialPatch,
  MatrixResponse,
  MatrixRowOut,
  MatrixRowPatch,
  PolicyBody,
  RegistryResponse,
  TaskApprovalResponse,
  TaskDocumentResponse,
  TaskMetricsResponse,
  WriteTaskListResponse,
  WriteTaskOut,
} from "./types";

const API_BASE = "/api/extensions/bid-write";

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function detailOf(data: unknown): string | null {
  if (!data || typeof data !== "object") return null;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((entry) => {
        if (typeof entry === "string") return entry;
        if (entry && typeof entry === "object") {
          const msg = (entry as { msg?: unknown }).msg;
          if (typeof msg === "string") return msg;
        }
        return "";
      })
      .filter(Boolean)
      .join("；");
  }
  return null;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const data = await res
      .clone()
      .json()
      .catch(() => null);
    throw new ApiError(
      detailOf(data) ?? `请求失败（HTTP ${res.status}）`,
      res.status,
    );
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export async function listTasks(): Promise<WriteTaskListResponse> {
  return requestJson<WriteTaskListResponse>("/tasks");
}

export async function getTask(taskId: string): Promise<WriteTaskOut> {
  return requestJson<WriteTaskOut>(`/tasks/${encodeURIComponent(taskId)}`);
}

export async function createTask(input: {
  files: File[];
  projectName: string;
  lotName: string;
  tenderNo: string;
}): Promise<WriteTaskOut> {
  const body = new FormData();
  for (const file of input.files) body.append("tender_files", file);
  body.append("project_name", input.projectName);
  body.append("lot_name", input.lotName);
  body.append("tender_no", input.tenderNo);
  return requestJson<WriteTaskOut>("/tasks", { method: "POST", body });
}

export async function getMatrix(taskId: string): Promise<MatrixResponse> {
  return requestJson<MatrixResponse>(
    `/tasks/${encodeURIComponent(taskId)}/matrix`,
  );
}

export async function getFormatProfile(
  taskId: string,
): Promise<FormatProfileResponse> {
  return requestJson<FormatProfileResponse>(
    `/tasks/${encodeURIComponent(taskId)}/format-profile`,
  );
}

export async function extractFormatProfile(
  taskId: string,
): Promise<FormatProfileResponse> {
  return requestJson<FormatProfileResponse>(
    `/tasks/${encodeURIComponent(taskId)}/format-profile/extract`,
    { method: "POST" },
  );
}

export async function patchMatrixRow(
  taskId: string,
  clauseId: string,
  patch: MatrixRowPatch,
): Promise<MatrixRowOut> {
  return requestJson<MatrixRowOut>(
    `/tasks/${encodeURIComponent(taskId)}/matrix/${encodeURIComponent(clauseId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    },
  );
}

export async function getGaps(taskId: string): Promise<GapsResponse> {
  return requestJson<GapsResponse>(`/tasks/${encodeURIComponent(taskId)}/gaps`);
}

export async function getRegistry(): Promise<RegistryResponse> {
  return requestJson<RegistryResponse>("/registry");
}

// ── 批廿五 P1-δ:生成/导出/素材/policy/metrics 七组端点 ──────────────────

/** 生成+门禁+L4 审查(body 旋钮合并 meta.knobs,None 键不覆盖);409=矩阵未就绪。 */
export async function generateTask(
  taskId: string,
  knobs: GenerateKnobs,
): Promise<GenerateResponse> {
  return requestJson<GenerateResponse>(
    `/tasks/${encodeURIComponent(taskId)}/generate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(knobs),
    },
  );
}

/** 导出前置校验只读重算(D0 断言+L1 fatal+L4 advisory);零落库无副作用。 */
export async function exportPrecheck(
  taskId: string,
): Promise<ExportGateResponse> {
  return requestJson<ExportGateResponse>(
    `/tasks/${encodeURIComponent(taskId)}/export-precheck`,
    { method: "POST" },
  );
}

export async function listMaterials(
  entityType?: string,
): Promise<{ items: MaterialOut[] }> {
  const query = entityType
    ? `?entity_type=${encodeURIComponent(entityType)}`
    : "";
  return requestJson<{ items: MaterialOut[] }>(`/materials${query}`);
}

export async function createMaterial(input: MaterialIn): Promise<MaterialOut> {
  return requestJson<MaterialOut>("/materials", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function patchMaterial(
  materialId: string,
  patch: MaterialPatch,
): Promise<MaterialOut> {
  return requestJson<MaterialOut>(
    `/materials/${encodeURIComponent(materialId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    },
  );
}

export async function deleteMaterial(
  materialId: string,
): Promise<{ deleted: boolean }> {
  return requestJson<{ deleted: boolean }>(
    `/materials/${encodeURIComponent(materialId)}`,
    { method: "DELETE" },
  );
}

export async function getMaterialProfile(): Promise<{
  profile: Record<string, unknown>;
}> {
  return requestJson<{ profile: Record<string, unknown> }>(
    "/materials/profile",
  );
}

export async function putMaterialProfile(
  profile: Record<string, unknown>,
): Promise<{ profile: Record<string, unknown> }> {
  return requestJson<{ profile: Record<string, unknown> }>(
    "/materials/profile",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile }),
    },
  );
}

export async function getPolicy(): Promise<{
  policy: Record<string, unknown>;
}> {
  return requestJson<{ policy: Record<string, unknown> }>("/policy");
}

/** policy 合并语义(只改传入键);ghost 键/税率越界 422 由后端拒。 */
export async function putPolicy(
  body: PolicyBody,
): Promise<{ policy: Record<string, unknown> }> {
  return requestJson<{ policy: Record<string, unknown> }>("/policy", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function getTaskMetrics(
  taskId: string,
): Promise<TaskMetricsResponse> {
  return requestJson<TaskMetricsResponse>(
    `/tasks/${encodeURIComponent(taskId)}/metrics`,
  );
}

/** 正文 AST 读取(批廿八 M2;未保存 ast=null)。 */
export async function getTaskDocument(
  taskId: string,
): Promise<TaskDocumentResponse> {
  return requestJson<TaskDocumentResponse>(
    `/tasks/${encodeURIComponent(taskId)}/document`,
  );
}

/** 正文 AST 保存(PUT 全量幂等;根非 doc / semver 非法 422 由后端拒)。 */
export async function putTaskDocument(
  taskId: string,
  input: { ast: AstJsonNode; schema_version: string },
): Promise<TaskDocumentResponse> {
  return requestJson<TaskDocumentResponse>(
    `/tasks/${encodeURIComponent(taskId)}/document`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

/** 编辑器真执行器(批三十):任务 ctx + AST → 43 条断言结果 → states 侧信道。
 *  只读,不落 skill_run。非 2xx 抛 ApiError(调用方据此显示「校验未完成」)。 */
export async function assertTaskDocument(
  taskId: string,
  input: { ast: AstJsonNode; skills?: string[] },
): Promise<AssertPayload> {
  return requestJson<AssertPayload>(
    `/tasks/${encodeURIComponent(taskId)}/assert`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

// ── 批三十二:审批修订面 ───────────────────────────────────────────────────

/** 最新修订 + workflow 审批实例；任务 owner / 被指派审批人可读。 */
export async function getTaskApproval(
  taskId: string,
): Promise<TaskApprovalResponse> {
  return requestJson<TaskApprovalResponse>(
    `/tasks/${encodeURIComponent(taskId)}/approval`,
  );
}

/** 冻结当前 AST 为新修订并启动审批；owner 专属。 */
export async function submitTaskApproval(
  taskId: string,
  input: ApprovalSubmitInput,
): Promise<TaskApprovalResponse> {
  return requestJson<TaskApprovalResponse>(
    `/tasks/${encodeURIComponent(taskId)}/approval/submit`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

/** 指定审批人批准/驳回；重复动作 409，非指定审批人 403。 */
export async function actTaskApproval(
  taskId: string,
  input: ApprovalActionInput,
): Promise<TaskApprovalResponse> {
  return requestJson<TaskApprovalResponse>(
    `/tasks/${encodeURIComponent(taskId)}/approval/action`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

// ── 批三十三:批准修订 DOCX 交付包 ─────────────────────────────────────────

export function filenameFromDisposition(value: string | null): string | null {
  if (!value) return null;
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(value);
  if (encoded?.[1]) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      return encoded[1];
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(value);
  return plain?.[1] ?? null;
}

/** 生成批准修订的 DOCX 分册交付包（ZIP）；失败抛 ApiError 保留后端 detail。 */
export async function exportTaskRevision(
  taskId: string,
  revisionId: string,
): Promise<ExportDownload> {
  const res = await fetch(
    `${API_BASE}/tasks/${encodeURIComponent(taskId)}/revisions/${encodeURIComponent(revisionId)}/export`,
    { method: "POST" },
  );
  if (!res.ok) {
    const data = await res
      .clone()
      .json()
      .catch(() => null);
    throw new ApiError(
      detailOf(data) ?? `导出失败（HTTP ${res.status}）`,
      res.status,
    );
  }
  const blob = await res.blob();
  return {
    blob,
    filename:
      filenameFromDisposition(res.headers.get("Content-Disposition")) ??
      "bid-write-delivery.zip",
    exportId: res.headers.get("X-Export-Id") ?? "",
    sha256: res.headers.get("X-Export-Sha256") ?? "",
    fileCount: Number(res.headers.get("X-Export-Files") ?? "") || 0,
    totalBytes: Number(res.headers.get("X-Export-Bytes") ?? "") || blob.size,
    watermarked: res.headers.get("X-Export-Watermarked") === "true",
  };
}

/** 成功导出审计历史（owner-only；不含 blob）。 */
export async function listTaskExports(
  taskId: string,
): Promise<ExportHistoryResponse> {
  return requestJson<ExportHistoryResponse>(
    `/tasks/${encodeURIComponent(taskId)}/exports`,
  );
}

// ── 溯源定位（响应矩阵「溯源」按钮；审查端同口径 write 端点镜像）──────────

/** GET /tasks/{id}/docs/{doc_id}/content?quote=|page= —— 溯源定位窗口（quote
 * 空白折叠命中段 ±10 段 / pdf 真页码整页）。404 = 未定位到原文（调用方如实呈现）。 */
export function fetchWriteDocContent(
  taskId: string,
  docId: string,
  params: { quote?: string; page?: number },
): Promise<BidDocContent> {
  const q = new URLSearchParams();
  if (params.quote) q.set("quote", params.quote);
  if (params.page != null) q.set("page", String(params.page));
  const qs = q.toString();
  return requestJson<BidDocContent>(
    `/tasks/${encodeURIComponent(taskId)}/docs/${encodeURIComponent(docId)}/content${qs ? `?${qs}` : ""}`,
  );
}

/** 原始上传文件 URL（溯源页对照解析文本与原件；owner 过滤在端点侧）。 */
export function writeDocRawUrl(taskId: string, docId: string): string {
  return `${API_BASE}/tasks/${encodeURIComponent(taskId)}/docs/${encodeURIComponent(docId)}/raw`;
}

/** 原图 URL（OCR 扫描页原件预览；<img src> 直接消费，owner 过滤在端点侧）。 */
export function writeDocAssetUrl(
  taskId: string,
  docId: string,
  assetId: string,
): string {
  return `${API_BASE}/tasks/${encodeURIComponent(taskId)}/docs/${encodeURIComponent(docId)}/assets/${encodeURIComponent(assetId)}`;
}

export type { LocateTarget };
