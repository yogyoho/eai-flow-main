/**
 * P-21 插件管理查询（契约：docs/designs/2026-12-16-mateval-p21-plugin-registry-contract.md）。
 *
 * GET  /api/mateval/meta/plugins?kind&status&generated_by&keyword&page&page_size
 * GET  /api/mateval/meta/plugins/stats | /export | /{plugin_id}/{version}
 * POST /api/mateval/meta/plugins
 * POST /api/mateval/meta/plugins/{plugin_id}/{version}/submit|review|regression|publish|retire
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface PluginRegressionCase {
  case: string;
  input?: string | null;
  expected?: string | null;
  actual?: string | null;
  result: "pass" | "fail";
}

export interface PluginRegression {
  id: number;
  suite_id: string;
  total: number;
  passed: number;
  failed: number;
  passed_rate: number;
  duration_seconds?: number | null;
  detail: PluginRegressionCase[];
  run_at?: string | null;
}

export interface PluginItem {
  plugin_id: string;
  version: string;
  name: string;
  kind: string;
  kind_label?: string;
  status: string;
  status_label?: string;
  generated_by: string;
  source_label?: string;
  author?: string | null;
  description?: string | null;
  manifest: Record<string, unknown>;
  code_uri?: string | null;
  code_digest?: string | null;
  signature?: string | null;
  sandbox: Record<string, unknown>;
  reviewed_at?: string | null;
  review_note?: string | null;
  published_at?: string | null;
  retired_at?: string | null;
  retire_reason?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  latest_regression?: PluginRegression | null;
  regressions?: PluginRegression[];
}

export interface PluginStats {
  all: number;
  by_status: Record<string, number>;
  by_kind: Record<string, number>;
  by_source: Record<string, number>;
  llm_pending_review: number;
}

export interface PluginBody {
  plugin_id: string;
  version: string;
  name: string;
  kind: string;
  generated_by: string;
  author?: string | null;
  description?: string | null;
  manifest: Record<string, unknown>;
  code_uri?: string | null;
  code_digest?: string | null;
  signature?: string | null;
  sandbox: {
    network: boolean;
    filesystem: string;
    cpu: number;
    memory_gb: number;
    timeout_seconds: number;
  };
}

export interface RegressionBody {
  suite_id: string;
  total: number;
  passed: number;
  failed?: number;
  duration_seconds?: number | null;
  detail: PluginRegressionCase[];
}

export function usePlugins(query: {
  page: number;
  pageSize: number;
  kind?: string;
  status?: string;
  generatedBy?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["plugins", query],
    queryFn: () =>
      apiGet<PageData<PluginItem>>(`${API_BASE}/meta/plugins`, {
        page: query.page,
        page_size: query.pageSize,
        kind: query.kind,
        status: query.status,
        generated_by: query.generatedBy,
        keyword: query.keyword,
      }),
  });
}

export function usePlugin(pluginId?: string, version?: string) {
  return useQuery({
    queryKey: ["plugin", pluginId, version],
    queryFn: () =>
      apiGet<PluginItem>(
        `${API_BASE}/meta/plugins/${encodeURIComponent(pluginId!)}/${encodeURIComponent(version!)}`,
      ),
    enabled: Boolean(pluginId && version),
  });
}

export function usePluginStats() {
  return useQuery({
    queryKey: ["plugin-stats"],
    queryFn: () => apiGet<PluginStats>(`${API_BASE}/meta/plugins/stats`),
  });
}

function usePluginInvalidate() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["plugins"] });
    void qc.invalidateQueries({ queryKey: ["plugin"] });
    void qc.invalidateQueries({ queryKey: ["plugin-stats"] });
  };
}

export function useCreatePlugin() {
  const invalidate = usePluginInvalidate();
  return useMutation({
    mutationFn: (body: PluginBody) => apiPost<PluginItem>(`${API_BASE}/meta/plugins`, body),
    onSuccess: invalidate,
  });
}

export function useSubmitPlugin() {
  const invalidate = usePluginInvalidate();
  return useMutation({
    mutationFn: ({ pluginId, version, note }: { pluginId: string; version: string; note?: string }) =>
      apiPost<PluginItem>(
        `${API_BASE}/meta/plugins/${encodeURIComponent(pluginId)}/${encodeURIComponent(version)}/submit`,
        { note },
      ),
    onSuccess: invalidate,
  });
}

export function useReviewPlugin() {
  const invalidate = usePluginInvalidate();
  return useMutation({
    mutationFn: ({
      pluginId,
      version,
      approve,
      note,
    }: {
      pluginId: string;
      version: string;
      approve: boolean;
      note?: string;
    }) =>
      apiPost<PluginItem>(
        `${API_BASE}/meta/plugins/${encodeURIComponent(pluginId)}/${encodeURIComponent(version)}/review`,
        { approve, note },
      ),
    onSuccess: invalidate,
  });
}

export function useRecordRegression() {
  const invalidate = usePluginInvalidate();
  return useMutation({
    mutationFn: ({ pluginId, version, body }: { pluginId: string; version: string; body: RegressionBody }) =>
      apiPost<PluginItem>(
        `${API_BASE}/meta/plugins/${encodeURIComponent(pluginId)}/${encodeURIComponent(version)}/regression`,
        body,
      ),
    onSuccess: invalidate,
  });
}

export function usePublishPlugin() {
  const invalidate = usePluginInvalidate();
  return useMutation({
    mutationFn: ({ pluginId, version }: { pluginId: string; version: string }) =>
      apiPost<PluginItem>(
        `${API_BASE}/meta/plugins/${encodeURIComponent(pluginId)}/${encodeURIComponent(version)}/publish`,
        {},
      ),
    onSuccess: invalidate,
  });
}

export function useRetirePlugin() {
  const invalidate = usePluginInvalidate();
  return useMutation({
    mutationFn: ({ pluginId, version, reason }: { pluginId: string; version: string; reason: string }) =>
      apiPost<PluginItem>(
        `${API_BASE}/meta/plugins/${encodeURIComponent(pluginId)}/${encodeURIComponent(version)}/retire`,
        { reason },
      ),
    onSuccess: invalidate,
  });
}
