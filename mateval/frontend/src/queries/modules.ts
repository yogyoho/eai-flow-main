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
  split_id?: string | null;
  modalities?: string[];
  sample_size?: number;
  sampling?: string;
  random_seed?: number;
  detector_profile_id?: string;
  detector_profile_version?: string;
  label_check?: Record<string, unknown>;
  detector_scores?: {
    fusion?: { score?: number; method?: string; verdict?: string };
    detectors?: Record<
      string,
      { score?: number; detail?: string; category?: string; status?: string; reason?: string }
    >;
    degraded?: Array<{ detector_id?: string; reason?: string; modality?: string }>;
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
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  duration_ms?: number | null;
  dataset_title?: string | null;
}

export interface GenAssaySummary {
  all: number;
  pending_review?: number;
  conflict?: number;
  done?: number;
}

export function useGenAssaySummary() {
  return useQuery({
    queryKey: ["gen-assays-summary"],
    queryFn: () => apiGet<GenAssaySummary>(`${API_BASE}/gen/assays/summary`),
  });
}

export function useGenAssays(query: {
  page: number;
  pageSize: number;
  datasetId?: string;
  status?: string;
  modality?: string;
  verdict?: string;
  reviewStatus?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["gen-assays", query],
    queryFn: () =>
      apiGet<PageData<GenAssayItem>>(`${API_BASE}/gen/assays`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        status: query.status,
        modality: query.modality,
        verdict: query.verdict,
        review_status: query.reviewStatus,
        keyword: query.keyword,
      }),
  });
}

export function useCreateGenAssay() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      dataset_id: string;
      modalities: Array<"text" | "image" | "numeric" | "mixed">;
      sample_size: number;
      sampling?: "stratified" | "random" | "full";
      detector_profile_id?: string | null;
      detector_profile_version?: string | null;
      eval_task_id?: string | null;
      split_id?: string | null;
    }) => apiPost<GenAssayItem>(`${API_BASE}/gen/assays`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["gen-assays"] });
      void qc.invalidateQueries({ queryKey: ["gen-assays-summary"] });
    },
  });
}

export interface GenAssaySampleItem {
  sample_id: number;
  assay_id?: string;
  sample_key?: string;
  modality?: string;
  record_fingerprint?: string | null;
  scores?: { score?: number; detail?: unknown } | null;
  machine_verdict?: string | null;
  human_verdict?: string | null;
  in_review_set?: boolean;
  evidence_uri?: string | null;
}

export function useGenAssaySamples(assayId: string | undefined, query: { page: number; pageSize: number }) {
  return useQuery({
    queryKey: ["gen-assay-samples", assayId, query],
    enabled: Boolean(assayId),
    queryFn: () =>
      apiGet<PageData<GenAssaySampleItem>>(`${API_BASE}/gen/assays/${assayId}/samples`, {
        page: query.page,
        page_size: query.pageSize,
      }),
  });
}

export interface GenAssayAnalysis {
  assay_id?: string;
  labeled_count?: number;
  sample_count?: number;
  confusion?: { tp: number; fp: number; fn: number; tn: number; total: number };
  rates?: {
    false_positive_rate?: number | null;
    false_negative_rate?: number | null;
    precision?: number | null;
    recall?: number | null;
  };
  inconsistent?: number;
  consistent?: number;
  note?: string;
  metrics?: Array<{
    profile_id?: string;
    profile_version?: string;
    modality?: string;
    review_set_size?: number;
    tp?: number;
    fp?: number;
    fn?: number;
    tn?: number;
    false_positive_rate?: number | null;
    false_negative_rate?: number | null;
    computed_at?: string | null;
  }>;
}

export function useGenAssayAnalysis(assayId: string | undefined) {
  return useQuery({
    queryKey: ["gen-assay-analysis", assayId],
    enabled: Boolean(assayId),
    queryFn: () => apiGet<GenAssayAnalysis>(`${API_BASE}/gen/assays/${assayId}/analysis`),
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
  evidence_source?: string;
  snapshot_id?: string;
  evidence_uri?: string | null;
  error_code?: string | null;
  score?: number | null;
  reason?: string | null;
  created_at?: string;
  finished_at?: string;
}

export function useRelChecks(query: { page: number; pageSize: number; datasetId?: string; status?: string; keyword?: string }) {
  return useQuery({
    queryKey: ["rel-checks", query],
    queryFn: () =>
      apiGet<PageData<RelCheckItem>>(`${API_BASE}/rel/checks`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        status: query.status,
        keyword: query.keyword,
      }),
  });
}

export interface RelChecksSummary {
  all: number;
  pending?: number;
  running?: number;
  succeeded?: number;
  failed?: number;
  not_evaluable?: number;
}

export function useRelChecksSummary() {
  return useQuery({
    queryKey: ["rel-checks-summary"],
    queryFn: () => apiGet<RelChecksSummary>(`${API_BASE}/rel/checks/stats`),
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
  field_path?: string | null;
  record_fingerprint?: string | null;
  observed?: unknown;
  expected?: unknown;
  message?: string | null;
  evidence_uri?: string | null;
  occurred_at?: string | null;
}

export interface RelRuleAggregate {
  rule_id: string;
  severity?: string;
  count: number;
}

export interface RelReferenceComparison {
  rule_id?: string;
  field_path?: string | null;
  record_fingerprint?: string | null;
  observed?: unknown;
  expected?: unknown;
  message?: string | null;
  severity?: string;
}

export interface RelCheckAnalysis {
  check?: RelCheckItem;
  summary?: {
    error_count?: number;
    warn_count?: number;
    total_records?: number;
    checked_records?: number;
    elapsed_seconds?: number | null;
    rel_score?: number | null;
  };
  by_rule?: RelRuleAggregate[];
  reference_comparison?: RelReferenceComparison[];
}

export function useRelCheckAnalysis(id: string | undefined) {
  return useQuery({
    queryKey: ["rel-check-analysis", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<RelCheckAnalysis>(`${API_BASE}/rel/checks/${id}/analysis`),
  });
}

export function useRerunRelCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (checkId: string) => apiPost<RelCheckItem>(`${API_BASE}/rel/checks/${checkId}/rerun`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["rel-checks"] });
      void qc.invalidateQueries({ queryKey: ["rel-checks-summary"] });
    },
  });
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

export interface ReproSnapshotItem {
  snapshot_id: string;
  dataset_id: string;
  dataset_fingerprint?: string;
  template_ref?: string;
  elements?: Record<string, { present?: boolean; uri?: string | null; fingerprint?: string | null; note?: string | null; value?: string | null }>;
  completeness?: number | null;
  missing_elements?: string[];
  image_ref?: string | null;
  script_uri?: string | null;
  random_seed?: string | null;
  env_uri?: string | null;
  bundle_uri?: string | null;
  bundle_fingerprint?: string;
  created_at?: string | null;
}

export interface ReproSnapshotBody {
  dataset_id: string;
  template_ref: "general@1.0" | "vasp@2.1" | "qe@1.4";
  elements: Record<string, { present: boolean; uri?: string | null; fingerprint?: string | null; note?: string | null; value?: string | null }>;
  image_ref?: string | null;
  script_uri?: string | null;
  random_seed?: string | null;
  env_uri?: string | null;
}

export function useReproSnapshots(query: { page: number; pageSize: number; datasetId?: string }) {
  return useQuery({
    queryKey: ["repro-snapshots", query],
    queryFn: () =>
      apiGet<PageData<ReproSnapshotItem>>(`${API_BASE}/repro/snapshots`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
      }),
  });
}

export function useCreateReproSnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ReproSnapshotBody) => apiPost<ReproSnapshotItem>(`${API_BASE}/repro/snapshots`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["repro-snapshots"] });
    },
  });
}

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
  heartbeat_at?: string | null;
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

export interface ReproStageItem {
  stage: string;
  at?: string | null;
  status?: string;
  progress?: number | null;
}

export interface ReproTimeline {
  task_id: string;
  status?: string;
  stages: ReproStageItem[];
  heartbeat_count: number;
  last_heartbeat_at?: string | null;
  max_interval_seconds?: number | null;
  now?: string;
}

export function useReproTimeline(id: string | undefined) {
  return useQuery({
    queryKey: ["repro-timeline", id],
    enabled: Boolean(id),
    refetchInterval: (query) =>
      query.state.data?.status === "running" || query.state.data?.status === "dispatched" ? 8000 : false,
    queryFn: () => apiGet<ReproTimeline>(`${API_BASE}/repro/tasks/${id}/timeline`),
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
  benchmark_id?: string | null;
  value_basis?: "expected" | "verified" | string;
  benchmark_contributions?: Array<{
    metric?: string;
    net_contribution?: number | null;
    ci_low?: number | null;
    ci_high?: number | null;
    conclusion?: string;
    verified?: boolean;
  }>;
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
  dataset_title?: string | null;
  dataset_domain?: string | null;
  peers?: ValuePeerItem[];
  peer_stats?: ValuePeerStats;
  usage?: ValueUsageSummary;
  enablement?: ValueEnablementSummary;
}

export interface ValuePeerItem {
  rank: number;
  total: number;
  dataset_id: string;
  dataset_title?: string | null;
  value_score?: number | null;
  quality_grade?: string | null;
  confidence?: number | null;
  cohort?: string;
  is_self?: boolean;
}

export interface ValuePeerStats {
  cohort?: string | null;
  scenario?: string;
  total?: number;
  sampled?: number;
  mean?: number | null;
  median?: number | null;
}

export interface ValueUsageSummary {
  window_start?: string;
  window_end?: string;
  months?: number;
  download?: number;
  view?: number;
  cite?: number;
  reuse?: number;
  train_job?: number;
  total?: number;
  by_type?: Record<string, number>;
}

export interface ValueEnablementSummary {
  count?: number;
  model_gain?: number | null;
  cycle_shortening?: number | null;
  latest_at?: string | null;
  sources?: string[];
  items?: Array<{
    id?: number;
    source_system?: string;
    external_ref?: string;
    model_gain?: number | null;
    cycle_shortening?: number | null;
    evidence_uri?: string | null;
    received_at?: string | null;
  }>;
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
    mutationFn: (body: { dataset_id: string; quality_report_id: string; scenario: "training" | "trading" | "regulation"; window_months?: number; benchmark_id?: string | null }) =>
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
