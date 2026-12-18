/**
 * P-27 模型注册与 P-28 报告留痕查询。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface ModelEvalItem {
  eval_id: string;
  test_split_id?: string | null;
  metrics: Record<string, number>;
  calibration_curve: unknown[];
  ece: number | null;
  brier: number | null;
  rule_consistency: number | null;
  passed: boolean;
  evaluated_at?: string | null;
}

export interface ModelItem {
  model_id: string;
  version: string;
  name: string;
  kind?: string | null;
  training_job_ref?: string | null;
  training_data_ref?: string | null;
  test_split_id?: string | null;
  artifact_uri?: string | null;
  artifact_digest: string;
  metrics: Record<string, number>;
  ece: number | null;
  brier: number | null;
  rule_consistency: number | null;
  usage_mode: string;
  usage_mode_label?: string;
  status: string;
  status_label?: string;
  created_at?: string | null;
  published_at?: string | null;
  retired_at?: string | null;
  evals?: ModelEvalItem[];
}

export interface ModelStats {
  all: number;
  by_status: Record<string, number>;
  by_mode: Record<string, number>;
  evaluated: number;
  calibrated: number;
  uncalibrated: number;
  thresholds: {
    ece_max: number;
    rule_review_min: number;
    primary: number;
    assistant: number;
  };
}

export interface ModelBody {
  model_id: string;
  version: string;
  name: string;
  kind?: string | null;
  training_job_ref?: string | null;
  training_data_ref?: string | null;
  test_split_id?: string | null;
  artifact_uri?: string | null;
  artifact_digest: string;
  metrics?: Record<string, number>;
}

export interface ModelEvalBody {
  test_split_id?: string | null;
  metrics?: Record<string, number>;
  calibration_curve?: unknown[];
  ece: number;
  brier?: number | null;
  rule_consistency?: number | null;
}

export function useModels(query: {
  page: number;
  pageSize: number;
  usageMode?: string;
  status?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["models", query],
    queryFn: () =>
      apiGet<PageData<ModelItem>>(`${API_BASE}/models`, {
        page: query.page,
        page_size: query.pageSize,
        usage_mode: query.usageMode,
        status: query.status,
        keyword: query.keyword,
      }),
  });
}

export function useModel(modelId?: string, version?: string) {
  return useQuery({
    queryKey: ["model", modelId, version],
    queryFn: () => apiGet<ModelItem>(`${API_BASE}/models/${encodeURIComponent(modelId!)}/${encodeURIComponent(version!)}`),
    enabled: Boolean(modelId && version),
  });
}

export function useModelStats() {
  return useQuery({
    queryKey: ["model-stats"],
    queryFn: () => apiGet<ModelStats>(`${API_BASE}/models/stats`),
  });
}

function useModelInvalidate() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["models"] });
    void qc.invalidateQueries({ queryKey: ["model"] });
    void qc.invalidateQueries({ queryKey: ["model-stats"] });
  };
}

export function useCreateModel() {
  const invalidate = useModelInvalidate();
  return useMutation({
    mutationFn: (body: ModelBody) => apiPost<ModelItem>(`${API_BASE}/models`, body),
    onSuccess: invalidate,
  });
}

export function useEvaluateModel() {
  const invalidate = useModelInvalidate();
  return useMutation({
    mutationFn: ({ modelId, version, body }: { modelId: string; version: string; body: ModelEvalBody }) =>
      apiPost<ModelItem>(`${API_BASE}/models/${encodeURIComponent(modelId)}/${encodeURIComponent(version)}/evaluate`, body),
    onSuccess: invalidate,
  });
}

export function usePublishModel() {
  const invalidate = useModelInvalidate();
  return useMutation({
    mutationFn: ({ modelId, version }: { modelId: string; version: string }) =>
      apiPost<ModelItem>(`${API_BASE}/models/${encodeURIComponent(modelId)}/${encodeURIComponent(version)}/publish`, {}),
    onSuccess: invalidate,
  });
}

export function useRetireModel() {
  const invalidate = useModelInvalidate();
  return useMutation({
    mutationFn: ({ modelId, version, reason }: { modelId: string; version: string; reason: string }) =>
      apiPost<ModelItem>(`${API_BASE}/models/${encodeURIComponent(modelId)}/${encodeURIComponent(version)}/retire`, { reason }),
    onSuccess: invalidate,
  });
}

// ── P-28 报告留痕 ─────────────────────────────────────────────────────────────

export interface ProvenanceAnchor {
  type: "indicator" | "clause";
  ref: string;
}

export interface ProvenanceFeature {
  id: number;
  feature: string;
  indicator_id?: string | null;
  contribution?: number | null;
  direction: "positive" | "negative" | "na";
  method: string;
  rank?: number | null;
  note?: string | null;
  created_at?: string | null;
}

export interface ProvenanceSection {
  id: number;
  section_no: number;
  version_no: number;
  title?: string | null;
  text: string;
  anchors: ProvenanceAnchor[];
  has_anchor: boolean;
  edit_note?: string | null;
  edited_by?: string | null;
  created_at?: string | null;
}

export interface ProvenanceData {
  report_id: string;
  dataset_id: string;
  report_status: string;
  llm_report_uri?: string | null;
  explanation_confirmed_by?: string | null;
  clause_refs: string[];
  report_feature_contribution: Record<string, number>;
  features: ProvenanceFeature[];
  sections: ProvenanceSection[];
  no_anchor_sections: number[];
  edited_sections: number;
  section_versions: number;
  anchor_coverage: number | null;
}

export function useProvenance(reportId: string | undefined) {
  return useQuery({
    queryKey: ["report-provenance", reportId],
    queryFn: () => apiGet<ProvenanceData>(`${API_BASE}/eval/reports/${encodeURIComponent(reportId!)}/provenance`),
    enabled: Boolean(reportId),
  });
}

export function useEditLlmSection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      reportId,
      sectionNo,
      body,
    }: {
      reportId: string;
      sectionNo: number;
      body: { title?: string | null; text: string; anchors: ProvenanceAnchor[]; edit_note: string };
    }) =>
      apiPost<ProvenanceSection>(
        `${API_BASE}/eval/reports/${encodeURIComponent(reportId)}/llm-sections/${sectionNo}/edit`,
        body,
      ),
    onSuccess: (_data, variables) => {
      void qc.invalidateQueries({ queryKey: ["report-provenance", variables.reportId] });
    },
  });
}
