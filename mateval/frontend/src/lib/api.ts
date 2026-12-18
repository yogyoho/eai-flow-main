/**
 * MatEval API 客户端（EAI-CUSTOM）。
 *
 * - 浏览器侧 API 前缀为 /api/mateval（主系统 nginx 改写为后端 /api/v1/*，
 *   见 docker/nginx/nginx.conf 的 location /api/mateval/）。
 * - 全部请求 credentials:"include"（同源 cookie 会话，经主系统 nginx 转发）。
 * - 写方法自动带 X-CSRF-Token（读 csrf_token cookie）与 Idempotency-Key（每次随机）。
 * - 统一信封 {code,message,data,trace_id,ts}：code !== "OK" 视为业务失败抛错。
 * - 401 抛 UnauthorizedApiError，供路由/页面渲染"前往主系统登录"提示。
 */

/** MatEval 后端在主系统 nginx 上的对外前缀（nginx rewrite /api/mateval/* → /api/v1/*）。 */
export const API_BASE = "/api/mateval";

/**
 * 后端签发的文件地址以 `/api/v1/` 开头（如存证下载、数据快照包），浏览器侧要走
 * nginx 的 `/api/mateval/` 通道；其余地址原样返回。
 */
export function apiFileUrl(url: string | null | undefined): string {
  if (!url) return "";
  return url.startsWith("/api/v1/") ? `${API_BASE}/${url.slice("/api/v1/".length)}` : url;
}

export interface Envelope<T> {
  code: string;
  message: string;
  data: T;
  trace_id?: string;
  ts?: number;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  details?: unknown;
  traceId?: string;

  constructor(message: string, opts: { status: number; code?: string; details?: unknown; traceId?: string }) {
    super(message);
    this.name = "ApiError";
    this.status = opts.status;
    this.code = opts.code;
    this.details = opts.details;
    this.traceId = opts.traceId;
  }
}

export class UnauthorizedApiError extends ApiError {
  constructor(message = "登录态已失效，请回主系统重新登录", traceId?: string) {
    super(message, { status: 401, code: "UNAUTHORIZED", traceId });
    this.name = "UnauthorizedApiError";
  }
}

function readCookie(name: string): string {
  const prefix = `${encodeURIComponent(name)}=`;
  for (const part of document.cookie.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return "";
}

type QueryValue = string | number | boolean | null | undefined;

/** GET（路径以 API_BASE 开头，如 `${API_BASE}/trace/datasets`）；params 中的 null/undefined/"" 会被剔除。 */
export async function apiGet<T>(path: string, params?: Record<string, QueryValue>): Promise<T> {
  let url = path;
  if (params) {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === null || value === undefined || value === "") continue;
      search.set(key, String(value));
    }
    const qs = search.toString();
    if (qs) url = `${path}?${qs}`;
  }
  return request<T>(url, { method: "GET" });
}

/** POST（路径以 API_BASE 开头）：自动带 CSRF 与幂等键。 */
export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": readCookie("csrf_token"),
      "Idempotency-Key": newIdempotencyKey(),
    },
    body: body === undefined ? "{}" : JSON.stringify(body),
  });
}

/** POST multipart（路径以 API_BASE 开头）：自动带 CSRF；Content-Type 由浏览器按 FormData 设定。 */
export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "X-CSRF-Token": readCookie("csrf_token") },
    body: form,
  });
}

/** PUT（路径以 API_BASE 开头）：自动带 CSRF。 */
export async function apiPut<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": readCookie("csrf_token"),
    },
    body: body === undefined ? "{}" : JSON.stringify(body),
  });
}

/** DELETE（路径以 API_BASE 开头）：自动带 CSRF。 */
export async function apiDelete<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "DELETE",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": readCookie("csrf_token"),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

/**
 * 下载文件（GET）：带 cookie 会话与 CSRF 无关（只读）；失败按统一信封抛错。
 * 返回服务端 Content-Disposition 里的文件名（缺省用 fallbackName）。
 */
export async function apiDownload(path: string, fallbackName: string, params?: Record<string, QueryValue>): Promise<string> {
  let url = path;
  if (params) {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === null || value === undefined || value === "") continue;
      search.set(key, String(value));
    }
    const qs = search.toString();
    if (qs) url = `${path}?${qs}`;
  }
  let res: Response;
  try {
    res = await fetch(url, { method: "GET", credentials: "include" });
  } catch (cause) {
    throw new ApiError("网络请求失败，请稍后重试", { status: 0, details: cause });
  }
  if (res.status === 401) {
    throw new UnauthorizedApiError(undefined, res.headers.get("x-trace-id") ?? undefined);
  }
  if (!res.ok) {
    let message = `下载失败（HTTP ${res.status}）`;
    try {
      const envelope = (await res.json()) as Envelope<unknown>;
      message = envelope.message || message;
    } catch {
      // 非 JSON 错误体：沿用 HTTP 状态
    }
    throw new ApiError(message, { status: res.status });
  }
  const disposition = res.headers.get("content-disposition") ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  const filename = match?.[1] ? decodeURIComponent(match[1]) : fallbackName;
  const blob = await res.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(objectUrl);
  return filename;
}

function newIdempotencyKey(): string {  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

async function request<T>(url: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { ...init, credentials: "include" });
  } catch (cause) {
    throw new ApiError("网络请求失败，请稍后重试", { status: 0, details: cause });
  }

  if (res.status === 401) {
    throw new UnauthorizedApiError(undefined, res.headers.get("x-trace-id") ?? undefined);
  }

  let envelope: Envelope<T> | null = null;
  try {
    envelope = (await res.json()) as Envelope<T>;
  } catch {
    // 非 JSON（如网关 502 HTML）：走下面统一错误
  }

  if (!res.ok) {
    throw new ApiError(envelope?.message || `请求失败（HTTP ${res.status}）`, {
      status: res.status,
      code: envelope?.code,
      details: envelope?.data,
      traceId: envelope?.trace_id,
    });
  }
  if (!envelope || envelope.code !== "OK") {
    throw new ApiError(envelope?.message || "业务处理失败", {
      status: res.status,
      code: envelope?.code ?? "BAD_ENVELOPE",
      details: envelope?.data,
      traceId: envelope?.trace_id,
    });
  }
  return envelope.data;
}

/** 统一分页信封 data 形状（§11.6 / §9.3）。 */
export interface PageData<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}
