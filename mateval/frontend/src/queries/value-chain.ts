/**
 * P-23～P-26 价值链路查询。
 *
 * POST /api/mateval/value/weights/preview
 * GET/POST /api/mateval/value/benchmark-runs，POST /{id}/check|start|complete
 * GET/POST /api/mateval/value/rerun-stats，GET /summary|/export
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface WeightPreview {
  weights: Record<string, number>;
  thresholds: Record<string, number>;
  scenario?: string | null;
  sample_size: number;
  changed: number;
  upgrades: number;
  downgrades: number;
  change_ratio: number;
  old_counts: Record<string, number>;
  new_counts: Record<string, number>;
  requires_reason: boolean;
  note?: string | null;
}

export function usePreviewValueWeights() {
  return useMutation({
    mutationFn: (body: { weights: Record<string, number>; thresholds?: Record<string, number>; scenario?: string }) =>
      apiPost<WeightPreview>(`${API_BASE}/value/weights/preview`, body),
  });
}

export interface ArmConfig {
  sample_size?: number | null;
  note?: string | null;
}

export interface BenchmarkRun {
  benchmark_id: string;
  dataset_id: string;
  scenario: string;
  reference_model: string;
  test_split_id: string;
  test_split_frozen: boolean;
  test_split_note?: string | null;
  train_pipeline: string;
  budget: { gpu_h?: number; hours?: number; cost?: number };
  arms: Record<string, ArmConfig>;
  repeat_cnt: number;
  random_seed: string;
  metrics: string[];
  check_result: {
    passed?: boolean;
    checks?: Array<{ key: string; label: string; passed: boolean; detail: string }>;
    missing_arms?: string[];
  };
  status: string;
  status_label?: string;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  contributions?: ContributionItem[];
}

export interface ContributionItem {
  contribution_id: string;
  benchmark_id: string;
  dataset_id: string;
  metric: string;
  direction: string;
  before?: number | null;
  after?: number | null;
  same_size_ctrl?: number | null;
  quality_ctrl?: number | null;
  delta?: number | null;
  net_contribution?: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  conclusion: string;
  verified: boolean;
  created_at?: string | null;
}

export interface BenchmarkCreateBody {
  benchmark_id?: string;
  dataset_id: string;
  scenario: "training" | "trading" | "regulation";
  reference_model: string;
  test_split_id: string;
  test_split_frozen: boolean;
  test_split_note?: string | null;
  train_pipeline: string;
  budget: { gpu_h: number; hours: number; cost: number };
  arms: Record<string, { sample_size?: number | null; note?: string | null }>;
  repeat_cnt: number;
  random_seed: string;
  metrics: string[];
}

export interface MetricResultBody {
  metric: string;
  direction: "lower_better" | "higher_better";
  before: number;
  after: number;
  same_size_ctrl: number;
  quality_ctrl: number;
  ci_low?: number | null;
  ci_high?: number | null;
}

export function useBenchmarkRuns(query: { page: number; pageSize: number; datasetId?: string; status?: string }) {
  return useQuery({
    queryKey: ["benchmark-runs", query],
    queryFn: () =>
      apiGet<PageData<BenchmarkRun>>(`${API_BASE}/value/benchmark-runs`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        status: query.status,
      }),
  });
}

export function useBenchmarkRun(id: string | undefined) {
  return useQuery({
    queryKey: ["benchmark-run", id],
    queryFn: () => apiGet<BenchmarkRun>(`${API_BASE}/value/benchmark-runs/${encodeURIComponent(id!)}`),
    enabled: Boolean(id),
  });
}

function useBenchmarkInvalidate() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["benchmark-runs"] });
    void qc.invalidateQueries({ queryKey: ["benchmark-run"] });
  };
}

export function useCreateBenchmarkRun() {
  const invalidate = useBenchmarkInvalidate();
  return useMutation({
    mutationFn: (body: BenchmarkCreateBody) => apiPost<BenchmarkRun>(`${API_BASE}/value/benchmark-runs`, body),
    onSuccess: invalidate,
  });
}

export function useRecheckBenchmarkRun() {
  const invalidate = useBenchmarkInvalidate();
  return useMutation({
    mutationFn: (benchmarkId: string) =>
      apiPost<BenchmarkRun>(`${API_BASE}/value/benchmark-runs/${encodeURIComponent(benchmarkId)}/check`, {}),
    onSuccess: invalidate,
  });
}

export function useStartBenchmarkRun() {
  const invalidate = useBenchmarkInvalidate();
  return useMutation({
    mutationFn: (benchmarkId: string) =>
      apiPost<BenchmarkRun>(`${API_BASE}/value/benchmark-runs/${encodeURIComponent(benchmarkId)}/start`, {}),
    onSuccess: invalidate,
  });
}

export function useCompleteBenchmarkRun() {
  const invalidate = useBenchmarkInvalidate();
  return useMutation({
    mutationFn: ({ benchmarkId, metrics }: { benchmarkId: string; metrics: MetricResultBody[] }) =>
      apiPost<BenchmarkRun>(`${API_BASE}/value/benchmark-runs/${encodeURIComponent(benchmarkId)}/complete`, {
        metrics,
      }),
    onSuccess: invalidate,
  });
}

export interface RerunStat {
  rerun_id: string;
  assess_id: string;
  run_no: number;
  value_score: number;
  grade: string;
  outlier: boolean;
  excluded_reason?: string | null;
  run_at?: string | null;
}

export interface RerunSummary {
  assess_id: string;
  total_runs: number;
  effective_runs: number;
  outlier_runs: number;
  mean: number | null;
  std: number | null;
  cv: number | null;
  min_score: number | null;
  max_score: number | null;
  grade_counts: Record<string, number>;
  mode_grade: string | null;
  grade_consistency: number;
  stability: "stable" | "moderate" | "unstable" | "insufficient";
  conclusion_forced_uncertain: boolean;
  threshold: number;
}

export function useRerunStats(assessId: string | undefined) {
  return useQuery({
    queryKey: ["rerun-stats", assessId],
    queryFn: () => apiGet<RerunStat[]>(`${API_BASE}/value/rerun-stats`, { assess_id: assessId }),
    enabled: Boolean(assessId),
  });
}

export function useRerunSummary(assessId: string | undefined) {
  return useQuery({
    queryKey: ["rerun-summary", assessId],
    queryFn: () => apiGet<RerunSummary>(`${API_BASE}/value/rerun-stats/summary`, { assess_id: assessId }),
    enabled: Boolean(assessId),
  });
}

export function useRecordRerun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      assess_id: string;
      run_no: number;
      value_score: number;
      outlier?: boolean;
      excluded_reason?: string | null;
    }) => apiPost<RerunStat>(`${API_BASE}/value/rerun-stats`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["rerun-stats"] });
      void qc.invalidateQueries({ queryKey: ["rerun-summary"] });
    },
  });
}
