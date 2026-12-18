/**
 * 评价配置查询（指标卡 / 算子 / 配置集 / 指标字典）。
 *
 * 契约见 `backend/app/modules/evalconfig/routers.py`：
 * - GET/POST /indicators，POST /indicators/{id}/versions/{ver}/publish|deprecate
 * - GET/POST /operators，POST /operators/{id}/versions/{ver}/activate|gray|retire
 * - GET/POST /config-profiles，POST /config-profiles/{id}/{ver}/submit|approve|reject|deprecate
 * - GET/POST /dict-releases
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

// ── 指标卡 ──────────────────────────────────────────────────────────────────

export interface IndicatorCardItem {
  id?: number;
  indicator_id: string;
  version: string;
  dim_l1?: string;
  dim_l2?: string;
  name?: string;
  definition?: string;
  formula?: string | null;
  operator_id?: string | null;
  operator_version?: string | null;
  inputs?: unknown[];
  value_domain?: Record<string, unknown> | null;
  thresholds?: Record<string, unknown> | null;
  na_rule?: string | null;
  default_weight?: number;
  base_indicator_id?: string | null;
  base_version?: string | null;
  is_key?: boolean;
  evaluation_level?: "record" | "dataset";
  sampling_mode?: "full" | "sample";
  applicability?: Record<string, unknown> | null;
  audit_level?: string;
  status?: string;
  published_at?: string | null;
  deprecated_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export function useIndicators(query: {
  page: number;
  pageSize: number;
  dimL1?: string;
  status?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["indicators", query],
    queryFn: () =>
      apiGet<PageData<IndicatorCardItem>>(`${API_BASE}/indicators`, {
        page: query.page,
        page_size: query.pageSize,
        dim_l1: query.dimL1,
        status: query.status,
        keyword: query.keyword,
      }),
  });
}

export interface IndicatorStats {
  all: number;
  by_status?: Record<string, number>;
  by_dim?: Record<string, number>;
}

/** 指标卡统计：按状态与维度计数（维度菜单与列表副标题，服务端聚合）。 */
export function useIndicatorStats() {
  return useQuery({
    queryKey: ["indicators-stats"],
    queryFn: () => apiGet<IndicatorStats>(`${API_BASE}/indicators/stats`),
  });
}

export interface OperatorStats {
  all: number;
  by_status?: Record<string, number>;
}

export function useOperatorStats() {
  return useQuery({
    queryKey: ["operators-stats"],
    queryFn: () => apiGet<OperatorStats>(`${API_BASE}/operators/stats`),
  });
}

export function useCreateIndicator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      indicator_id: string;
      version: string;
      dim_l1: string;
      dim_l2: string;
      name: string;
      definition: string;
      formula?: string;
      operator_id?: string;
      operator_version?: string;
      default_weight?: number;
      audit_level?: string;
      na_rule?: string;
      is_key?: boolean;
      evaluation_level?: "record" | "dataset";
      sampling_mode?: "full" | "sample";
      applicability?: Record<string, unknown> | null;
    }) => apiPost<IndicatorCardItem>(`${API_BASE}/indicators`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["indicators"] });
      void qc.invalidateQueries({ queryKey: ["indicators-stats"] });
    },
  });
}

export function usePublishIndicator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ indicatorId, version }: { indicatorId: string; version: string }) =>
      apiPost<IndicatorCardItem>(
        `${API_BASE}/indicators/${encodeURIComponent(indicatorId)}/versions/${encodeURIComponent(version)}/publish`,
        {},
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["indicators"] });
      void qc.invalidateQueries({ queryKey: ["indicators-stats"] });
    },
  });
}

export function useDeprecateIndicator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ indicatorId, version, note }: { indicatorId: string; version: string; note?: string }) =>
      apiPost<IndicatorCardItem>(
        `${API_BASE}/indicators/${encodeURIComponent(indicatorId)}/versions/${encodeURIComponent(version)}/deprecate`,
        { note },
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["indicators"] });
      void qc.invalidateQueries({ queryKey: ["indicators-stats"] });
    },
  });
}

// ── 算子 ────────────────────────────────────────────────────────────────────

export interface OperatorItem {
  operator_id: string;
  version: string;
  name?: string;
  dim_scope?: string[];
  input_schema?: Record<string, unknown> | null;
  output_schema?: Record<string, unknown> | null;
  entrypoint?: string;
  image_ref?: string | null;
  resource_class?: string;
  needs_gpu?: boolean;
  timeout_seconds?: number;
  status?: string;
  gray_percent?: number | null;
  registered_at?: string | null;
  retired_at?: string | null;
}

export function useOperators(query: {
  page: number;
  pageSize: number;
  operatorId?: string;
  status?: string;
  dim?: string;
}) {
  return useQuery({
    queryKey: ["operators", query],
    queryFn: () =>
      apiGet<PageData<OperatorItem>>(`${API_BASE}/operators`, {
        page: query.page,
        page_size: query.pageSize,
        operator_id: query.operatorId,
        status: query.status,
        dim: query.dim,
      }),
  });
}

export function useCreateOperator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      operator_id: string;
      version: string;
      name: string;
      dim_scope: string[];
      entrypoint: string;
      image_ref?: string;
      resource_class?: string;
      needs_gpu?: boolean;
      timeout_seconds?: number;
      gray_percent?: number;
    }) => apiPost<OperatorItem>(`${API_BASE}/operators`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["operators"] });
    },
  });
}

export function useOperatorAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      action,
      operatorId,
      version,
      grayPercent,
    }: {
      action: "activate" | "gray" | "retire";
      operatorId: string;
      version: string;
      grayPercent?: number;
    }) =>
      apiPost<OperatorItem>(
        `${API_BASE}/operators/${encodeURIComponent(operatorId)}/versions/${encodeURIComponent(version)}/${action}`,
        action === "gray" ? { gray_percent: grayPercent ?? 0 } : {},
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["operators"] });
    },
  });
}

// ── 配置集 ──────────────────────────────────────────────────────────────────

export interface ConfigProfileItem {
  id?: number;
  profile_type: string;
  profile_id: string;
  version: string;
  domain?: string | null;
  scenario?: string | null;
  payload?: Record<string, unknown> | null;
  payload_hash?: string;
  change_note?: string | null;
  status?: string;
  created_by?: string;
  submitted_by?: string | null;
  submitted_at?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  reject_reason?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export function useConfigProfiles(query: {
  page: number;
  pageSize: number;
  profileType?: string;
  domain?: string;
  status?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["config-profiles", query],
    queryFn: () =>
      apiGet<PageData<ConfigProfileItem>>(`${API_BASE}/config-profiles`, {
        page: query.page,
        page_size: query.pageSize,
        profile_type: query.profileType,
        domain: query.domain,
        status: query.status,
        keyword: query.keyword,
      }),
  });
}

export interface ConfigProfileStats {
  all: number;
  by_status?: Record<string, number>;
  by_type?: Record<string, number>;
}

/** 配置集统计：按状态与类型计数（列表副标题，服务端聚合）。 */
export function useConfigProfileStats() {
  return useQuery({
    queryKey: ["config-profiles-stats"],
    queryFn: () => apiGet<ConfigProfileStats>(`${API_BASE}/config-profiles/stats`),
  });
}

export function useCreateConfigProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      profile_type: string;
      profile_id: string;
      version: string;
      domain?: string;
      scenario?: string;
      payload: Record<string, unknown>;
      change_note?: string;
    }) => apiPost<ConfigProfileItem>(`${API_BASE}/config-profiles`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["config-profiles"] });
      void qc.invalidateQueries({ queryKey: ["config-profiles-stats"] });
    },
  });
}

export function useProfileAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      action,
      profileId,
      version,
      reason,
    }: {
      action: "submit" | "approve" | "reject" | "deprecate";
      profileId: string;
      version: string;
      reason?: string;
    }) =>
      apiPost<ConfigProfileItem>(
        `${API_BASE}/config-profiles/${encodeURIComponent(profileId)}/${encodeURIComponent(version)}/${action}`,
        action === "reject" ? { reason } : action === "deprecate" ? {} : {},
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["config-profiles"] });
      void qc.invalidateQueries({ queryKey: ["config-profiles-stats"] });
    },
  });
}

// ── 指标字典 ────────────────────────────────────────────────────────────────

export interface DictReleaseItem {
  dict_ver: string;
  cards?: Array<{ indicator_id: string; version: string }>;
  cards_hash?: string;
  note?: string | null;
  status?: string;
  published_by?: string;
  published_at?: string | null;
}

export function useDictReleases(query: { page: number; pageSize: number }) {
  return useQuery({
    queryKey: ["dict-releases", query],
    queryFn: () =>
      apiGet<PageData<DictReleaseItem>>(`${API_BASE}/dict-releases`, {
        page: query.page,
        page_size: query.pageSize,
      }),
  });
}

export function useCreateDictRelease() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { dict_ver: string; cards: Array<{ indicator_id: string; version: string }>; note?: string }) =>
      apiPost<DictReleaseItem>(`${API_BASE}/dict-releases`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["dict-releases"] });
    },
  });
}
