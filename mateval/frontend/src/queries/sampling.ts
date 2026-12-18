/**
 * P-20 抽样方案查询（契约：docs/designs/2026-12-16-mateval-p20-sampling-plan-contract.md）。
 *
 * GET  /api/mateval/meta/sampling-plans?status&domain&keyword&page&page_size
 * GET  /api/mateval/meta/sampling-plans/stats | /published | /{plan_id}/{version}
 * POST /api/mateval/meta/sampling-plans | /preview
 * POST /api/mateval/meta/sampling-plans/{plan_id}/{version}/update|submit|review|deprecate
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface SamplingStratum {
  key: string;
  population: number;
  allocated?: number;
  min_required?: number;
  shortfall?: number;
  sufficient?: boolean;
  exception_note?: string | null;
}

export interface SamplingKeyItem {
  item: string;
  field?: string | null;
  rule?: string | null;
  weight?: number;
  required?: boolean;
}

export interface SamplingPlanItem {
  plan_id: string;
  version: string;
  name: string;
  domain?: string | null;
  dataset_id?: string | null;
  linked_indicator?: string | null;
  sampling_method: string;
  sampling_method_label?: string;
  round_no?: string | null;
  strata_dimensions: string[];
  strata: SamplingStratum[];
  key_items: SamplingKeyItem[];
  population_size?: number | null;
  confidence: number;
  margin: number;
  min_per_stratum: number;
  extra_samples: number;
  sample_size: number;
  total_samples: number;
  ratio?: number | null;
  status: string;
  status_label?: string;
  note?: string | null;
  review_note?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  submitted_at?: string | null;
  reviewed_at?: string | null;
  previous?: {
    version: string;
    confidence: number;
    margin: number;
    sample_size: number;
    total_samples: number;
    strata_count: number;
  } | null;
}

export interface SamplingStats {
  all: number;
  by_status: Record<string, number>;
  by_method: Record<string, number>;
}

export interface SamplingPreview {
  strata_dimensions: string[];
  strata: SamplingStratum[];
  key_items: SamplingKeyItem[];
  population_size?: number | null;
  confidence: number;
  margin: number;
  z: number;
  n0: number;
  min_per_stratum: number;
  extra_samples: number;
  sample_size: number;
  total_samples: number;
  ratio?: number | null;
  warnings: string[];
}

export interface SamplingPlanBody {
  name: string;
  domain?: string | null;
  dataset_id?: string | null;
  linked_indicator?: string | null;
  sampling_method: string;
  round_no?: string | null;
  population_size?: number | null;
  confidence: number;
  margin: number;
  min_per_stratum: number;
  extra_samples: number;
  strata_dimensions: string[];
  strata: Array<{ key: string; population: number; exception_note?: string | null }>;
  key_items: SamplingKeyItem[];
  note?: string | null;
}

export interface PublishedSamplingPlan {
  plan_id: string;
  version: string;
  name: string;
  domain?: string | null;
  dataset_id?: string | null;
  sample_size: number;
  total_samples: number;
}

export function useSamplingPlans(query: {
  page: number;
  pageSize: number;
  status?: string;
  domain?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["sampling-plans", query],
    queryFn: () =>
      apiGet<PageData<SamplingPlanItem>>(`${API_BASE}/meta/sampling-plans`, {
        page: query.page,
        page_size: query.pageSize,
        status: query.status,
        domain: query.domain,
        keyword: query.keyword,
      }),
  });
}

export function useSamplingPlan(planId?: string, version?: string) {
  return useQuery({
    queryKey: ["sampling-plan", planId, version],
    queryFn: () =>
      apiGet<SamplingPlanItem>(
        `${API_BASE}/meta/sampling-plans/${encodeURIComponent(planId!)}/${encodeURIComponent(version!)}`,
      ),
    enabled: Boolean(planId && version),
  });
}

export function useSamplingStats() {
  return useQuery({
    queryKey: ["sampling-stats"],
    queryFn: () => apiGet<SamplingStats>(`${API_BASE}/meta/sampling-plans/stats`),
  });
}

export function usePublishedSamplingPlans() {
  return useQuery({
    queryKey: ["sampling-plans-published"],
    queryFn: () => apiGet<PublishedSamplingPlan[]>(`${API_BASE}/meta/sampling-plans/published`),
  });
}

export function usePreviewSamplingPlan() {
  return useMutation({
    mutationFn: (body: SamplingPlanBody) =>
      apiPost<SamplingPreview>(`${API_BASE}/meta/sampling-plans/preview`, body),
  });
}

function useSamplingInvalidate() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["sampling-plans"] });
    void qc.invalidateQueries({ queryKey: ["sampling-plan"] });
    void qc.invalidateQueries({ queryKey: ["sampling-stats"] });
    void qc.invalidateQueries({ queryKey: ["sampling-plans-published"] });
  };
}

export function useCreateSamplingPlan() {
  const invalidate = useSamplingInvalidate();
  return useMutation({
    mutationFn: (body: SamplingPlanBody & { plan_id: string; version: string }) =>
      apiPost<SamplingPlanItem>(`${API_BASE}/meta/sampling-plans`, body),
    onSuccess: invalidate,
  });
}

export function useUpdateSamplingPlan() {
  const invalidate = useSamplingInvalidate();
  return useMutation({
    mutationFn: ({ planId, version, body }: { planId: string; version: string; body: SamplingPlanBody }) =>
      apiPost<SamplingPlanItem>(
        `${API_BASE}/meta/sampling-plans/${encodeURIComponent(planId)}/${encodeURIComponent(version)}/update`,
        body,
      ),
    onSuccess: invalidate,
  });
}

export function useSubmitSamplingPlan() {
  const invalidate = useSamplingInvalidate();
  return useMutation({
    mutationFn: ({ planId, version, note }: { planId: string; version: string; note?: string }) =>
      apiPost<SamplingPlanItem>(
        `${API_BASE}/meta/sampling-plans/${encodeURIComponent(planId)}/${encodeURIComponent(version)}/submit`,
        { note },
      ),
    onSuccess: invalidate,
  });
}

export function useReviewSamplingPlan() {
  const invalidate = useSamplingInvalidate();
  return useMutation({
    mutationFn: ({
      planId,
      version,
      approve,
      note,
    }: {
      planId: string;
      version: string;
      approve: boolean;
      note?: string;
    }) =>
      apiPost<SamplingPlanItem>(
        `${API_BASE}/meta/sampling-plans/${encodeURIComponent(planId)}/${encodeURIComponent(version)}/review`,
        { approve, note },
      ),
    onSuccess: invalidate,
  });
}

export function useDeprecateSamplingPlan() {
  const invalidate = useSamplingInvalidate();
  return useMutation({
    mutationFn: ({ planId, version, reason }: { planId: string; version: string; reason: string }) =>
      apiPost<SamplingPlanItem>(
        `${API_BASE}/meta/sampling-plans/${encodeURIComponent(planId)}/${encodeURIComponent(version)}/deprecate`,
        { reason },
      ),
    onSuccess: invalidate,
  });
}

export interface SamplingRun {
  run_id: string;
  plan_id: string;
  plan_version: string;
  dataset_id: string;
  task_id?: string | null;
  snapshot_id?: string | null;
  sample_size: number;
  selected_keys: string[];
  strata_summary: Array<{ key: string; population: number; selected: number }>;
  key_item_results: Array<{
    item?: string;
    field?: string | null;
    required?: boolean;
    checked: number;
    passed: number;
    passed_rate?: number | null;
  }>;
  status: string;
  created_at?: string | null;
}

export function useExecuteSamplingPlan() {
  return useMutation({
    mutationFn: ({ planId, version, datasetId, taskId }: { planId: string; version: string; datasetId: string; taskId?: string }) =>
      apiPost<SamplingRun>(
        `${API_BASE}/meta/sampling-plans/${encodeURIComponent(planId)}/${encodeURIComponent(version)}/execute`,
        { dataset_id: datasetId, task_id: taskId ?? null },
      ),
  });
}
