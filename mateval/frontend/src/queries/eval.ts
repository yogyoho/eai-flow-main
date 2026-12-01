/**
 * 评价域查询与写操作（任务 / 报告 / 申诉）。
 *
 * 浏览器侧路径以 /api/mateval 为前缀（nginx 改写为后端 /api/v1/*）。
 * 写操作成功后按查询键失效；任务类查询在状态为进行中时按 8s 轮询
 * （§11.9：任务类查询按状态设置 refetchInterval）。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

// ── 任务 ────────────────────────────────────────────────────────────────────

export interface EvalTaskItem {
  task_id: string;
  dataset_id?: string;
  dataset_title?: string;
  trigger_type?: string;
  scope?: string[];
  stage?: string;
  progress?: number;
  status?: string;
  confidence?: number;
  error_code?: string | null;
  created_at?: string;
  finished_at?: string;
}

export interface EvalTaskStats {
  total: number;
  pending: number;
  running: number;
  waiting_review: number;
  suspended: number;
  today_succeeded: number;
  today_failed: number;
}

export function useEvalTaskStats() {
  return useQuery({
    queryKey: ["eval-task-stats"],
    queryFn: () => apiGet<EvalTaskStats>(`${API_BASE}/eval/tasks/stats`),
  });
}

export interface EvalOperatorItem {
  operator_id: string;
  operator_version?: string;
  name?: string;
  resource_class?: string;
  needs_gpu?: boolean;
  duration_ms?: number | null;
  output_count?: number;
  na_count?: number;
  status?: string;
}

export interface EvalOperatorSet {
  task_id: string;
  operator_set_version?: string;
  workflow_id?: string | null;
  run_id?: string | null;
  operators: EvalOperatorItem[];
}

export function useTaskOperators(id: string | undefined) {
  return useQuery({
    queryKey: ["eval-task-operators", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<EvalOperatorSet>(`${API_BASE}/eval/tasks/${id}/operators`),
  });
}

export interface EvalLogLine {
  ts?: string | null;
  level?: string;
  stage?: string | null;
  message?: string;
}

export interface EvalLogs {
  task_id: string;
  workflow_id?: string | null;
  run_id?: string | null;
  lines: EvalLogLine[];
  text?: string;
}

export function useTaskLogs(id: string | undefined) {
  return useQuery({
    queryKey: ["eval-task-logs", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<EvalLogs>(`${API_BASE}/eval/tasks/${id}/logs`),
  });
}

export function useRetryEvalTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (taskId: string) => apiPost<{ task_id?: string }>(`${API_BASE}/eval/tasks/${taskId}/retry`, {}),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["eval-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-task-stats"] });
    },
  });
}

export function useCancelEvalTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (taskId: string) => apiPost<unknown>(`${API_BASE}/eval/tasks/${taskId}/cancel`, {}),
    onSuccess: (_data, taskId) => {
      void queryClient.invalidateQueries({ queryKey: ["eval-task", taskId] });
      void queryClient.invalidateQueries({ queryKey: ["eval-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-task-stats"] });
    },
  });
}

export interface BatchCreateResult {
  requested: number;
  created: number;
  failed_count: number;
  items: Array<{ dataset_id: string; task_id?: string; status?: string }>;
  failed: Array<{ dataset_id: string; reason?: string }>;
}

export function useBatchCreateEvalTasks() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { dataset_ids: string[]; scope?: string[]; trigger_type?: string; priority?: string }) =>
      apiPost<BatchCreateResult>(`${API_BASE}/eval/tasks/batch`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["eval-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-task-stats"] });
    },
  });
}

export interface EvalStage {
  stage: string;
  status?: string;
  started_at?: string;
  finished_at?: string;
  error_code?: string | null;
  /** 展示补充（可选）：耗时秒 / 备注。 */
  duration_seconds?: number;
  note?: string;
}

export interface EvalResult {
  indicator_id: string;
  indicator_version?: string;
  operator_id?: string;
  operator_version?: string;
  dim?: string;
  score?: number | null;
  verdict?: string;
  na_flag?: boolean;
  na_reason?: string | null;
  rule_hits?: string[];
  inputs?: Record<string, unknown>;
  input_fingerprint?: string;
  evidence_uri?: string;
  chain_complete?: boolean;
  duration_ms?: number;
}

export interface EvalTaskDetail {
  task: EvalTaskItem & {
    total_score?: number | null;
    grade?: string | null;
    limited?: boolean;
    gate_hits?: string[];
    report_id?: string | null;
    dataset_fingerprint?: string;
    node_name?: string;
    data_class?: string;
    weight_profile_id?: string;
    weight_profile_version?: string;
    dict_ver?: string;
    requested_by?: string;
    priority?: string;
    idempotency_key?: string;
  };
  stages?: EvalStage[];
  results?: EvalResult[];
}

export interface EvalTasksQuery {
  page: number;
  pageSize: number;
  status?: string;
  datasetId?: string;
  triggerType?: string;
  keyword?: string;
}

export function useEvalTasks(query: EvalTasksQuery) {
  return useQuery({
    queryKey: ["eval-tasks", query],
    queryFn: () =>
      apiGet<PageData<EvalTaskItem>>(`${API_BASE}/eval/tasks`, {
        page: query.page,
        page_size: query.pageSize,
        status: query.status,
        dataset_id: query.datasetId,
        trigger_type: query.triggerType,
        keyword: query.keyword,
      }),
  });
}

const RUNNING_STATUS = new Set(["running", "processing", "pending", "进行中", "排队中", "pending_review", "待复核"]);

export function useEvalTask(id: string | undefined) {
  return useQuery({
    queryKey: ["eval-task", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<EvalTaskDetail>(`${API_BASE}/eval/tasks/${id}`),
    refetchInterval: (query) => {
      const status = query.state.data?.task?.status ?? "";
      return RUNNING_STATUS.has(status) || RUNNING_STATUS.has(status.toLowerCase()) ? 8_000 : false;
    },
  });
}

export function useCreateEvalTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { dataset_id: string; scope: string[]; trigger: "manual" }) =>
      apiPost<{ task_id?: string; id?: string }>(`${API_BASE}/eval/tasks`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["eval-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["datasets"] });
    },
  });
}

// ── 报告 ────────────────────────────────────────────────────────────────────

export interface ReportItem {
  report_id: string;
  dataset_id?: string;
  dataset_title?: string;
  node_name?: string;
  data_class?: string;
  version?: string;
  total_score?: number;
  confidence?: number;
  coverage?: number;
  weighted_coverage?: number;
  grade?: string;
  limited?: boolean;
  status?: string;
  gate_hits?: Array<{ gate?: string; name?: string; [key: string]: unknown }>;
  signed_by_name?: string;
  published_at?: string;
  created_at?: string;
}

export interface ReportExplanation {
  source?: string;
  summary?: string;
  gate_notes?: string[];
  attribution?: string[];
  suggestions?: string[];
  citations?: Array<{ doc?: string; page?: number | null; snippet?: string; score?: number | null }>;
  citations_status?: string;
  channel_used?: string;
}

export interface DimScore {
  dim: string;
  score?: number;
  coverage?: number;
  weight?: number;
}

export interface ImprovementItem {
  dim?: string;
  title?: string;
  description?: string;
  owner?: string;
  deadline?: string;
  gain?: string;
}

export interface VersionChainItem {
  version?: string;
  grade?: string;
  status?: string;
  total_score?: number;
  trigger_type?: string;
  published_at?: string;
  created_at?: string;
  note?: string;
  report_id?: string;
  current?: boolean;
}

export interface ReportDetail {
  report: ReportItem & {
    dim_scores?: DimScore[];
    explanation?: string | ReportExplanation;
    explanation_confirmed_by?: string | null;
    improvement_plan?: ImprovementItem[];
    version_chain?: VersionChainItem[];
    weight_coverage?: number;
    evidence_complete?: number;
    evidence_total?: number;
    evidence_complete_count?: number;
    dataset_fingerprint?: string;
    node_id?: string;
    node_name?: string;
    data_class?: string;
    dict_ver?: string;
    weight_profile_id?: string;
    weight_profile_version?: string;
    trigger_type?: string;
    task_id?: string;
    report_no?: string;
  };
  results?: EvalResult[];
  gates?: Array<{ code: string; status: string }>;
}

export interface ReportStats {
  total: number;
  published: number;
  in_review: number;
  draft: number;
  gate_hits_30d: number;
  avg_confidence?: number | null;
}

export function useReportStats() {
  return useQuery({
    queryKey: ["report-stats"],
    queryFn: () => apiGet<ReportStats>(`${API_BASE}/eval/reports/stats`),
  });
}

export interface ReportsQuery {
  page: number;
  pageSize: number;
  grade?: string;
  status?: string;
  datasetId?: string;
  keyword?: string;
}

export function useEvalReports(query: ReportsQuery) {
  return useQuery({
    queryKey: ["eval-reports", query],
    queryFn: () =>
      apiGet<PageData<ReportItem>>(`${API_BASE}/eval/reports`, {
        page: query.page,
        page_size: query.pageSize,
        grade: query.grade,
        status: query.status,
        dataset_id: query.datasetId,
        keyword: query.keyword,
      }),
  });
}

export function useEvalReport(id: string | undefined) {
  return useQuery({
    queryKey: ["eval-report", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<ReportDetail>(`${API_BASE}/eval/reports/${id}`),
  });
}

export function usePublishReport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => apiPost<unknown>(`${API_BASE}/eval/reports/${reportId}/publish`, {}),
    onSuccess: (_data, reportId) => {
      void queryClient.invalidateQueries({ queryKey: ["eval-report", reportId] });
      void queryClient.invalidateQueries({ queryKey: ["eval-reports"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-task"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-dashboard"] });
    },
  });
}

export function useConfirmExplanation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) =>
      apiPost<unknown>(`${API_BASE}/eval/reports/${reportId}/explanation/confirm`, {}),
    onSuccess: (_data, reportId) => {
      void queryClient.invalidateQueries({ queryKey: ["eval-report", reportId] });
    },
  });
}

/** 生成/刷新报告解释；withCitations=true 时附带 RAGFlow 来源引用（未配置则为 disabled）。 */
export function useExplainReport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ reportId, withCitations }: { reportId: string; withCitations: boolean }) =>
      apiPost<{ report_id: string; explanation: ReportExplanation }>(
        `${API_BASE}/eval/reports/${encodeURIComponent(reportId)}/explain?with_citations=${withCitations ? "true" : "false"}`,
        {},
      ),
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: ["eval-report", variables.reportId] });
    },
  });
}

export function useRecomputeReport() {  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      reportId,
      indicators,
      reason,
    }: {
      reportId: string;
      indicators: string[];
      reason: string;
    }) => apiPost<unknown>(`${API_BASE}/eval/reports/${reportId}/recompute`, { indicators, reason }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["eval-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-reports"] });
    },
  });
}

// ── 申诉 ────────────────────────────────────────────────────────────────────

export interface DisputeBody {
  report_id: string;
  scope: "report";
  applicant_id: string;
  reason: string;
  requested_action: string;
}

export function useCreateDispute() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: DisputeBody) =>
      apiPost<{ dispute_id?: string; id?: string }>(`${API_BASE}/ops/disputes`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["eval-report"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-reports"] });
    },
  });
}
