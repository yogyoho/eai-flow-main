/**
 * 鉴定 / 可靠性 / 复现 / 价值 域查询与写操作。
 *
 * 浏览器侧路径以 /api/mateval 为前缀（nginx 改写为后端 /api/v1/*）。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

// ── AI 生成鉴定 ─────────────────────────────────────────────────────────────

export interface GenAssayItem {
  assay_id: string;
  dataset_id?: string;
  dataset_fingerprint?: string;
  eval_task_id?: string | null;
  modalities?: string[];
  sample_size?: number;
  sampling?: string;
  random_seed?: number;
  detector_profile_id?: string;
  detector_profile_version?: string;
  label_check?: Record<string, unknown>;
  detector_scores?: {
    fusion?: { score?: number; method?: string; verdict?: string };
    detectors?: Record<string, { score?: number; detail?: string; category?: string; status?: string }>;
    degraded?: unknown[];
    confidence?: number;
  };
  fusion_score?: number | null;
  confidence?: number | null;
  verdict?: string;
  synthetic_ratio?: number | null;
  ratio_ci?: unknown;
  gate_hits?: string[];
  review_status?: string;
  review_decision?: unknown;
  status?: string;
  evidence_uri?: string | null;
  created_at?: string;
  finished_at?: string;
}

export function useGenAssays(query: { page: number; pageSize: number; datasetId?: string; status?: string }) {
  return useQuery({
    queryKey: ["gen-assays", query],
    queryFn: () =>
      apiGet<PageData<GenAssayItem>>(`${API_BASE}/gen/assays`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        status: query.status,
      }),
  });
}

export function useGenAssay(id: string | undefined) {
  return useQuery({
    queryKey: ["gen-assay", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<GenAssayItem>(`${API_BASE}/gen/assays/${id}`),
  });
}

export function useReviewGenAssay() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      assayId,
      body,
    }: {
      assayId: string;
      body: { decision: "approve" | "reject" | "confirm_conflict"; note?: string; human_verdict?: string };
    }) => apiPost<GenAssayItem>(`${API_BASE}/gen/assays/${assayId}/review`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["gen-assays"] });
      void qc.invalidateQueries({ queryKey: ["gen-assay"] });
    },
  });
}

export interface DetectorItem {
  detector_id: string;
  modality?: string;
  version?: string;
  status?: string;
  phase?: number;
  requires?: string;
  description?: string;
}

export function useDetectors() {
  return useQuery({
    queryKey: ["gen-detectors"],
    queryFn: () => apiGet<DetectorItem[]>(`${API_BASE}/gen/detectors`),
    staleTime: 60_000,
  });
}

// ── 可靠性校核 ─────────────────────────────────────────────────────────────

export interface RelCheckItem {
  check_id: string;
  eval_task_id?: string | null;
  dataset_id?: string;
  dataset_fingerprint?: string;
  rule_set_id?: string;
  rule_set_version?: string;
  checks?: string[];
  status?: string;
  total_records?: number;
  checked_records?: number;
  violation_count_error?: number;
  violation_count_warn?: number;
  evidence_uri?: string | null;
  error_code?: string | null;
  score?: number | null;
  reason?: string | null;
  created_at?: string;
  finished_at?: string;
}

export function useRelChecks(query: { page: number; pageSize: number; datasetId?: string; status?: string }) {
  return useQuery({
    queryKey: ["rel-checks", query],
    queryFn: () =>
      apiGet<PageData<RelCheckItem>>(`${API_BASE}/rel/checks`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        status: query.status,
      }),
  });
}

export function useRelCheck(id: string | undefined) {
  return useQuery({
    queryKey: ["rel-check", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<RelCheckItem>(`${API_BASE}/rel/checks/${id}`),
  });
}

export interface RelViolationItem {
  violation_id: string;
  check_id?: string;
  dataset_id?: string;
  rule_id?: string;
  rule_set_version?: string;
  severity?: string;
  field?: string;
  record_ref?: string;
  detail?: unknown;
  created_at?: string;
}

export function useRelViolations(checkId: string | undefined, query: { page: number; pageSize: number }) {
  return useQuery({
    queryKey: ["rel-violations", checkId, query],
    enabled: Boolean(checkId),
    queryFn: () =>
      apiGet<PageData<RelViolationItem>>(`${API_BASE}/rel/checks/${checkId}/violations`, {
        page: query.page,
        page_size: query.pageSize,
      }),
  });
}

export interface RuleSetItem {
  rule_set_id: string;
  version?: string;
  domain?: string;
  status?: string;
  rules?: unknown[];
  [key: string]: unknown;
}

export function useRuleSets() {
  return useQuery({
    queryKey: ["rel-rule-sets"],
    queryFn: () => apiGet<RuleSetItem[]>(`${API_BASE}/rel/rule-sets`),
  });
}

// ── 复现评测 ───────────────────────────────────────────────────────────────

export interface ReproTaskItem {
  task_id: string;
  snapshot_id?: string;
  dataset_id?: string;
  eval_task_id?: string | null;
  tolerance_profile_id?: string;
  tolerance_profile_version?: string;
  executor?: string;
  node_id?: string | null;
  sample_ratio?: number | null;
  timeout_minutes?: number;
  status?: string;
  executor_ref?: string | null;
  progress?: number | null;
  success_rate?: number | null;
  deviation_mean?: number | null;
  failure_taxonomy?: unknown[];
  verdict?: string | null;
  result_uri?: string | null;
  result_fingerprint?: string | null;
  failure_reason?: string | null;
  created_by?: string | null;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
}

export function useReproTasks(query: { page: number; pageSize: number; datasetId?: string; status?: string }) {
  return useQuery({
    queryKey: ["repro-tasks", query],
    queryFn: () =>
      apiGet<PageData<ReproTaskItem>>(`${API_BASE}/repro/tasks`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        status: query.status,
      }),
  });
}

export function useReproTask(id: string | undefined) {
  return useQuery({
    queryKey: ["repro-task", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<ReproTaskItem>(`${API_BASE}/repro/tasks/${id}`),
  });
}

export interface ReproDeviationItem {
  record_fingerprint?: string;
  metric?: string;
  original_value?: number | null;
  reproduced_value?: number | null;
  tolerance?: number | null;
  within_tolerance?: boolean | null;
}

export function useReproResult(id: string | undefined) {
  return useQuery({
    queryKey: ["repro-result", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<ReproTaskItem & { deviations?: ReproDeviationItem[] }>(`${API_BASE}/repro/tasks/${id}/result`),
  });
}

export interface ToleranceProfileItem {
  profile_id?: string;
  version?: string;
  domain?: string;
  payload?: Record<string, unknown>;
  status?: string;
  [key: string]: unknown;
}

export function useToleranceProfiles() {
  return useQuery({
    queryKey: ["repro-tolerance-profiles"],
    queryFn: () => apiGet<ToleranceProfileItem[]>(`${API_BASE}/repro/tolerance-profiles`),
  });
}

// ── 价值评估 ───────────────────────────────────────────────────────────────

export interface ValueAssessmentItem {
  assess_id: string;
  dataset_id?: string;
  quality_report_id?: string;
  quality_score?: number;
  quality_grade?: string;
  scenario?: string;
  weight_profile_id?: string;
  weight_profile_version?: string;
  window_months?: number;
  value_score?: number | null;
  confidence?: number | null;
  low_confidence?: boolean;
  dims?: Record<string, number> | Array<{ dim?: string; name?: string; score?: number; weight?: number }>;
  attribution?: unknown[];
  econ_reference?: unknown;
  peer_cohort?: string | null;
  peer_rank?: number | null;
  peer_total?: number | null;
  status?: string;
  created_at?: string;
  finished_at?: string;
  disclaimer?: string;
  cohort_effective?: string;
}

export function useValueAssessments(query: {
  page: number;
  pageSize: number;
  datasetId?: string;
  scenario?: string;
  status?: string;
}) {
  return useQuery({
    queryKey: ["value-assessments", query],
    queryFn: () =>
      apiGet<PageData<ValueAssessmentItem>>(`${API_BASE}/value/assessments`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        scenario: query.scenario,
        status: query.status,
      }),
  });
}

export function useValueAssessment(id: string | undefined) {
  return useQuery({
    queryKey: ["value-assessment", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<ValueAssessmentItem>(`${API_BASE}/value/assessments/${id}`),
  });
}

export function useCreateValueAssessment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { dataset_id: string; quality_report_id: string; scenario: "training" | "trading" | "regulation"; window_months?: number }) =>
      apiPost<ValueAssessmentItem>(`${API_BASE}/value/assessments`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["value-assessments"] });
    },
  });
}

export interface ScenarioProfileItem {
  scenario?: string;
  profile_id?: string;
  version?: string;
  payload?: Record<string, unknown>;
  [key: string]: unknown;
}

export function useScenarioProfiles() {
  return useQuery({
    queryKey: ["value-scenario-profiles"],
    queryFn: () => apiGet<ScenarioProfileItem[]>(`${API_BASE}/value/scenario-profiles`),
  });
}

export interface ValueBenchmarkItem {
  dataset_id?: string;
  cohort?: string;
  rank?: number;
  total?: number;
  score?: number;
  [key: string]: unknown;
}

export function useValueBenchmarks(query?: { cohort?: string; scenario?: string }) {
  return useQuery({
    queryKey: ["value-benchmarks", query],
    queryFn: () =>
      apiGet<ValueBenchmarkItem[]>(`${API_BASE}/value/benchmarks`, {
        cohort: query?.cohort,
        scenario: query?.scenario,
      }),
  });
}
