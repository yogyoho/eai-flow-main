/**
 * 参考值库查询（REL-02 数据面）。
 *
 * 契约见 `backend/app/modules/rel/routers.py`：
 * GET/POST/PUT/DELETE /rel/reference-values，POST /rel/reference-values/lookup
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiDelete, apiGet, apiPost, apiPut, type PageData } from "@/lib/api";

export interface ReferenceValueItem {
  id: number;
  domain: string;
  material_system: string;
  property: string;
  value: number;
  uncertainty?: number | null;
  unit: string;
  conditions?: Record<string, unknown> | null;
  template_field?: string | null;
  source_type: string;
  source_ref: string;
  valid_from?: string | null;
  valid_to?: string | null;
  created_by?: string | null;
  created_at?: string | null;
}

export function useReferenceValues(query: {
  page: number;
  pageSize: number;
  domain?: string;
  materialSystem?: string;
  property?: string;
  sourceType?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["reference-values", query],
    queryFn: () =>
      apiGet<PageData<ReferenceValueItem>>(`${API_BASE}/rel/reference-values`, {
        page: query.page,
        page_size: query.pageSize,
        domain: query.domain,
        material_system: query.materialSystem,
        property: query.property,
        source_type: query.sourceType,
        keyword: query.keyword,
      }),
  });
}

export interface ReferenceValueStats {
  all: number;
  by_source?: Record<string, number>;
  source_labels?: Record<string, string>;
  updated_at?: string | null;
}

/** 参考值库统计：总数与按来源类型分布（列表卡副标题，服务端聚合）。 */
export function useReferenceValueStats() {
  return useQuery({
    queryKey: ["reference-values-stats"],
    queryFn: () => apiGet<ReferenceValueStats>(`${API_BASE}/rel/reference-values/stats`),
  });
}

export interface ReferenceValueBatchResult {
  created: number;
  rejected: Array<{
    row: number;
    material_system?: string;
    property?: string;
    source_ref?: string;
    code?: string;
    message?: string;
  }>;
}

/** 批量导入：逐行入库，重复/非法行汇总回传（部分成功）。 */
export function useBatchImportReferenceValues() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (items: Array<{
      domain: string;
      material_system: string;
      property: string;
      value: number;
      uncertainty?: number;
      unit: string;
      conditions?: Record<string, unknown>;
      template_field?: string;
      source_type: string;
      source_ref: string;
      valid_from?: string;
      valid_to?: string;
    }>) => apiPost<ReferenceValueBatchResult>(`${API_BASE}/rel/reference-values/batch`, { items }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reference-values"] });
      void qc.invalidateQueries({ queryKey: ["reference-values-stats"] });
    },
  });
}

export function useCreateReferenceValue() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      domain: string;
      material_system: string;
      property: string;
      value: number;
      uncertainty?: number;
      unit: string;
      conditions?: Record<string, unknown>;
      template_field?: string;
      source_type: string;
      source_ref: string;
      valid_from?: string;
      valid_to?: string;
    }) => apiPost<ReferenceValueItem>(`${API_BASE}/rel/reference-values`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reference-values"] });
      void qc.invalidateQueries({ queryKey: ["reference-values-stats"] });
    },
  });
}

export function useUpdateReferenceValue() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      id: number;
      value?: number;
      uncertainty?: number;
      unit?: string;
      conditions?: Record<string, unknown>;
      template_field?: string;
      source_type?: string;
      source_ref?: string;
      valid_from?: string;
      valid_to?: string;
    }) => apiPut<ReferenceValueItem>(`${API_BASE}/rel/reference-values`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reference-values"] });
      void qc.invalidateQueries({ queryKey: ["reference-values-stats"] });
    },
  });
}

export function useDeleteReferenceValue() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiDelete<unknown>(`${API_BASE}/rel/reference-values?id=${id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reference-values"] });
      void qc.invalidateQueries({ queryKey: ["reference-values-stats"] });
    },
  });
}
