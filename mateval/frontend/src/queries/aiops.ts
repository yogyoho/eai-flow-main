/**
 * P-07/P-08/P-10/P-12/P-13/P-14 查询与写操作。
 *
 * 浏览器侧前缀 /api/mateval 由 nginx 改写为后端 /api/v1/*。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface CorpusSummary {
  corpus_id: string;
  total: number;
  categories: Record<string, number>;
  category_labels: Record<string, string>;
  modalities: Record<string, number>;
  modality_labels: Record<string, string>;
  licenses: Record<string, number>;
  license_labels: Record<string, string>;
  batches: Record<string, number>;
  sources: Array<{ source: string; count: number; ratio: number | null }>;
  single_source_over_40: boolean;
  restricted: number;
  restricted_exceptions: number;
  blocked: number;
  in_training: number;
  duplicate_groups: Array<{ fingerprint: string; sample_ids: string[] }>;
  duplicate_count: number;
}

export interface CorpusSample {
  sample_id: string;
  corpus_id: string;
  modality: string;
  modality_label: string;
  category: string;
  category_label: string;
  attribute?: string | null;
  source?: string | null;
  batch?: string | null;
  license: string;
  license_label: string;
  fingerprint?: string | null;
  group_key?: string | null;
  in_training: boolean;
  blocked: boolean;
  status: string;
  created_at?: string | null;
}

export interface CorpusSampleIn {
  sample_id: string;
  modality: "image" | "tabular" | "text";
  category: "real" | "ai_generated" | "partially_synthetic" | "processed";
  attribute?: string | null;
  source?: string | null;
  batch?: string | null;
  license?: "open" | "internal_only" | "restricted";
  fingerprint?: string | null;
  group_key?: string | null;
  in_training?: boolean;
}

export function useCorpusSummary(corpusId: string) {
  return useQuery({
    queryKey: ["aiops-corpus-summary", corpusId],
    queryFn: () => apiGet<CorpusSummary>(`${API_BASE}/aiops/corpus/summary`, { corpus_id: corpusId }),
  });
}

export function useCorpusSamples(query: {
  corpusId: string;
  page: number;
  pageSize: number;
  modality?: string;
  category?: string;
  license?: string;
  batch?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["aiops-corpus-samples", query],
    queryFn: () =>
      apiGet<PageData<CorpusSample>>(`${API_BASE}/aiops/corpus/samples`, {
        corpus_id: query.corpusId,
        page: query.page,
        page_size: query.pageSize,
        modality: query.modality,
        category: query.category,
        license: query.license,
        batch: query.batch,
        keyword: query.keyword,
      }),
  });
}

export function useCreateCorpusSamples() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { corpus_id: string; samples: CorpusSampleIn[] }) =>
      apiPost<{ corpus_id: string; inserted: number; skipped: number; errors: unknown[] }>(
        `${API_BASE}/aiops/corpus/samples`,
        body,
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-corpus"] });
    },
  });
}

export interface SplitItem {
  split_id: string;
  corpus_id: string;
  version: number;
  parent_split_id?: string | null;
  status: string;
  group_keys: string[];
  ratios: Record<string, number>;
  seed?: string | null;
  min_per_stratum: number;
  sample_count: number;
  excluded_restricted: number;
  merged_duplicates: number;
  check_result?: SplitCheckResult;
  proof_no?: string | null;
  frozen_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SplitCheckResult {
  violations?: Array<{ group_key: string; distribution: Record<string, number>; samples: number }>;
  small_groups?: Array<{ group_key: string; samples: number; distribution: Record<string, number> }>;
  distribution?: Record<string, number>;
  total?: number;
  violation_count?: number;
  violation_samples?: number;
  small_group_count?: number;
  checked_at?: string;
}

export interface SplitDetail extends SplitItem {
  groups: Array<{ group_key: string; split_type: string; sample_count: number; sample_ids: string[] }>;
  matrix: Array<Record<string, string | number>>;
}

export function useSplits(query: { corpusId: string; page: number; pageSize: number }) {
  return useQuery({
    queryKey: ["aiops-splits", query],
    queryFn: () =>
      apiGet<PageData<SplitItem>>(`${API_BASE}/aiops/splits`, {
        corpus_id: query.corpusId,
        page: query.page,
        page_size: query.pageSize,
      }),
  });
}

export function useSplit(splitId: string | undefined) {
  return useQuery({
    queryKey: ["aiops-split", splitId],
    enabled: Boolean(splitId),
    queryFn: () => apiGet<SplitDetail>(`${API_BASE}/aiops/splits/${splitId}`),
  });
}

export function useGenerateSplit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      corpus_id: string;
      group_keys: string[];
      ratios: Record<string, number>;
      seed: string;
      min_per_stratum: number;
    }) => apiPost<SplitDetail>(`${API_BASE}/aiops/splits/generate`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-splits"] });
    },
  });
}

export function useCheckSplit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (splitId: string) => apiPost<SplitDetail>(`${API_BASE}/aiops/splits/${splitId}/check`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-split"] });
      void qc.invalidateQueries({ queryKey: ["aiops-splits"] });
    },
  });
}

export function useFreezeSplit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { splitId: string; proofNo: string }) =>
      apiPost<SplitDetail>(`${API_BASE}/aiops/splits/${input.splitId}/freeze`, { proof_no: input.proofNo }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-split"] });
      void qc.invalidateQueries({ queryKey: ["aiops-splits"] });
    },
  });
}

export function useMoveSplitGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { splitId: string; groupKey: string; target: "train" | "calib" | "test"; proofNo?: string }) =>
      apiPost<SplitDetail>(
        `${API_BASE}/aiops/splits/${input.splitId}/groups/${encodeURIComponent(input.groupKey)}/move`,
        { target: input.target, proof_no: input.proofNo },
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-splits"] });
    },
  });
}

export interface AnomalySampleItem {
  sample_key: string;
  region_count: number;
  max_score: number | null;
}

export interface AnomalyRegion {
  region_id: string;
  assay_id?: string | null;
  sample_key: string;
  region_type: string;
  score: number | null;
  area_ratio: number | null;
  x: number | null;
  y: number | null;
  w: number | null;
  h: number | null;
  description?: string | null;
  confidence_level?: string | null;
  mask_uri?: string | null;
  coords?: Record<string, unknown> | null;
  created_at?: string | null;
}

export interface AnomalyDetail {
  sample_key: string;
  assay_id?: string | null;
  regions: AnomalyRegion[];
  summary: {
    region_count: number;
    high: number;
    medium: number;
    low: number;
    max_score: number | null;
    median_score: number | null;
    high_area_ratio: number;
  };
}

export function useAnomalySamples(query: { assayId?: string; page: number; pageSize: number }) {
  return useQuery({
    queryKey: ["aiops-anomaly-samples", query],
    queryFn: () =>
      apiGet<PageData<AnomalySampleItem>>(`${API_BASE}/aiops/anomalies/samples`, {
        assay_id: query.assayId,
        page: query.page,
        page_size: query.pageSize,
      }),
  });
}

export function useAnomalySample(sampleKey: string | undefined) {
  return useQuery({
    queryKey: ["aiops-anomaly", sampleKey],
    enabled: Boolean(sampleKey),
    queryFn: () => apiGet<AnomalyDetail>(`${API_BASE}/aiops/anomalies/samples/${encodeURIComponent(sampleKey!)}`),
  });
}

export function useReviewAnomaly() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { sampleKey: string; note: string; decision: "confirm" | "reject" | "uncertain" }) =>
      apiPost<{ review_id: string; sample_key: string; status: string }>(
        `${API_BASE}/aiops/anomalies/samples/${encodeURIComponent(input.sampleKey)}/review`,
        { note: input.note, decision: input.decision },
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["review-tasks"] });
    },
  });
}

export interface ConsistencyCheck {
  check_id: string;
  dataset_id?: string | null;
  generation_ref?: string | null;
  declaration: Record<string, unknown>;
  run_log: Record<string, unknown>;
  evidence: Record<string, unknown>;
  items: Array<{
    item: string;
    declared?: string | null;
    observed?: string | null;
    verdict: string;
    note?: string | null;
  }>;
  verdict: string;
  note?: string | null;
  status: string;
  checked_by?: string | null;
  checked_at?: string | null;
  created_at?: string | null;
}

export function useConsistencyChecks(query: { page: number; pageSize: number; datasetId?: string }) {
  return useQuery({
    queryKey: ["aiops-consistency", query],
    queryFn: () =>
      apiGet<PageData<ConsistencyCheck>>(`${API_BASE}/aiops/consistency`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
      }),
  });
}

export function useConsistencyCheck(checkId: string | undefined) {
  return useQuery({
    queryKey: ["aiops-consistency-detail", checkId],
    enabled: Boolean(checkId),
    queryFn: () => apiGet<ConsistencyCheck>(`${API_BASE}/aiops/consistency/${checkId}`),
  });
}

export function useConfirmConsistency() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (checkId: string) => apiPost<ConsistencyCheck>(`${API_BASE}/aiops/consistency/${checkId}/confirm`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-consistency"] });
    },
  });
}

export function useCreateConsistency() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      dataset_id?: string | null;
      generation_ref?: string | null;
      declaration: Record<string, unknown>;
      run_log: Record<string, unknown>;
      evidence: Record<string, unknown>;
      items: Array<{
        item: string;
        declared?: string | null;
        observed?: string | null;
        verdict: string;
        note?: string | null;
      }>;
      verdict: string;
      note?: string | null;
    }) => apiPost<ConsistencyCheck>(`${API_BASE}/aiops/consistency`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-consistency"] });
    },
  });
}

export interface TrainingJob {
  job_id: string;
  job_type: string;
  model_ref: string;
  dataset_id?: string | null;
  status: string;
  progress: number;
  gpu_count: number;
  duration_minutes?: number | null;
  artifact_uri?: string | null;
  artifact_fingerprint?: string | null;
  metrics: Record<string, unknown>;
  failure_reason?: string | null;
  retry_count: number;
  submitted_at?: string | null;
  finished_at?: string | null;
}

export interface TrainingSummary {
  total: number;
  counts: Record<string, number>;
  gpu_in_use: number;
  artifact_rate: number | null;
  failures: TrainingJob[];
  note?: string;
}

export function useTrainingJobs(query: { page: number; pageSize: number; jobType?: string; status?: string }) {
  return useQuery({
    queryKey: ["aiops-training-jobs", query],
    queryFn: () =>
      apiGet<PageData<TrainingJob>>(`${API_BASE}/aiops/training-jobs`, {
        page: query.page,
        page_size: query.pageSize,
        job_type: query.jobType,
        status: query.status,
      }),
  });
}

export function useTrainingSummary() {
  return useQuery({
    queryKey: ["aiops-training-summary"],
    queryFn: () => apiGet<TrainingSummary>(`${API_BASE}/aiops/training-jobs/summary`),
  });
}

export function useCreateTrainingJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      model_ref: string;
      dataset_id?: string | null;
      job_type: "train" | "inference";
      gpu_count: number;
      metrics?: Record<string, unknown>;
    }) => apiPost<TrainingJob>(`${API_BASE}/aiops/training-jobs`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-training"] });
    },
  });
}

export function useRetryTrainingJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => apiPost<TrainingJob>(`${API_BASE}/aiops/training-jobs/${jobId}/retry`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-training"] });
    },
  });
}

export function useCancelTrainingJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => apiPost<TrainingJob>(`${API_BASE}/aiops/training-jobs/${jobId}/cancel`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-training"] });
    },
  });
}

export function useRegisterTrainingArtifact() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { jobId: string; artifactUri: string; fingerprint: string; metrics?: Record<string, unknown> }) =>
      apiPost<TrainingJob>(`${API_BASE}/aiops/training-jobs/${input.jobId}/artifact`, {
        artifact_uri: input.artifactUri,
        artifact_fingerprint: input.fingerprint,
        metrics: input.metrics ?? {},
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-training"] });
    },
  });
}

export interface RobustnessRow {
  perturbation: string;
  strength?: string | null;
  auc?: number | null;
  f1?: number | null;
  accuracy?: number | null;
  status: string;
}

export interface RobustnessReport {
  report_id: string;
  model_ref: string;
  test_split_id: string;
  status: string;
  baseline_auc?: number | null;
  worst_auc?: number | null;
  max_degradation?: number | null;
  coverage: { covered?: number; total?: number; gaps?: string[] };
  rows: RobustnessRow[];
  conclusion?: string | null;
  generated_at?: string | null;
  confirmed_at?: string | null;
}

export function useRobustnessReports(query: { page: number; pageSize: number; modelRef?: string }) {
  return useQuery({
    queryKey: ["aiops-robustness", query],
    queryFn: () =>
      apiGet<PageData<RobustnessReport>>(`${API_BASE}/aiops/robustness`, {
        page: query.page,
        page_size: query.pageSize,
        model_ref: query.modelRef,
      }),
  });
}

export function useRobustnessReport(reportId: string | undefined) {
  return useQuery({
    queryKey: ["aiops-robustness-detail", reportId],
    enabled: Boolean(reportId),
    queryFn: () => apiGet<RobustnessReport>(`${API_BASE}/aiops/robustness/${reportId}`),
  });
}

export function useConfirmRobustness() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => apiPost<RobustnessReport>(`${API_BASE}/aiops/robustness/${reportId}/confirm`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-robustness"] });
    },
  });
}

export function useCreateRobustness() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      model_ref: string;
      test_split_id: string;
      rows: Array<{
        perturbation: string;
        strength?: string | null;
        auc?: number | null;
        f1?: number | null;
        accuracy?: number | null;
        status: string;
      }>;
      conclusion?: string | null;
    }) => apiPost<RobustnessReport>(`${API_BASE}/aiops/robustness`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["aiops-robustness"] });
    },
  });
}
