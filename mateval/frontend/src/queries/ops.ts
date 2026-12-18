/**
 * 运营域查询（工作台 / 侧栏状态卡共用）。
 *
 * 浏览器侧路径以 /api/mateval 为前缀（nginx 改写为后端 /api/v1/*）。
 * 契约见 `backend/app/modules/ops/service.py::ops_dashboard`：
 * `{datasets:{total,active_tasks}, metrics:{success_rate_30d,...},
 *   grades:{distribution:{A,B,C,D,...}, total}, gate_hits:{count_30d},
 *   trend:{labels, series:[{name,data}]}, todos:{open_disputes,pending_reviews,overdue_reviews},
 *   alerts:[...]}`；字段缺失由调用方兜底显示 "—"。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiDelete, apiGet, apiPost, apiPut, type PageData } from "@/lib/api";

export interface DashboardTrendSeries {
  name?: string;
  data?: number[];
}

export interface DashboardTodoItem {
  tag?: string;
  tone?: string;
  title?: string;
  link?: string;
  action_label?: string;
  at?: string;
}

export interface DashboardTodoCounts {
  open_disputes?: number;
  pending_reviews?: number;
  overdue_reviews?: number;
  items?: DashboardTodoItem[];
}

export interface DashboardAlert {
  kind?: string;
  id?: string;
  title?: string;
  detail?: string;
  at?: string;
  severity?: string;
  target_type?: string;
  target_id?: string;
}

export interface OpsDashboard {
  datasets?: { total?: number; active_tasks?: number };
  metrics?: {
    window_days?: number;
    tasks?: { total?: number; succeeded?: number; failed?: number };
    success_rate?: number;
    avg_duration_seconds?: number;
    gate_hit_rate?: number;
    gate_hits_count?: number;
    recompute_avg_deviation?: number;
  };
  grades?: { distribution?: Record<string, number>; total?: number };
  gate_hits?: { count_30d?: number };
  trend?: { labels?: string[]; series?: DashboardTrendSeries[] };
  todos?: DashboardTodoCounts;
  alerts?: DashboardAlert[];
}

export function useOpsDashboard() {
  return useQuery({
    queryKey: ["ops-dashboard"],
    queryFn: () => apiGet<OpsDashboard>(`${API_BASE}/ops/dashboard`),
    // 工作台统计条与侧栏状态卡共用；失败时整卡降级为 "—"（不重试打扰）。
    retry: 0,
    staleTime: 60_000,
  });
}

// ── 复核任务 ────────────────────────────────────────────────────────────────

export interface ReviewDecision {
  action?: "approve" | "reject" | "override";
  note?: string;
  overrides?: Record<string, number>;
}

export interface ReviewTaskItem {
  review_id: string;
  kind?: string;
  target_type?: string;
  target_id?: string;
  task_id?: string | null;
  title?: string;
  assignee_id?: string | null;
  assignee_role?: string | null;
  status?: string;
  decision?: ReviewDecision | null;
  decided_by?: string | null;
  decided_at?: string | null;
  sla_due_at?: string | null;
  workflow_instance_id?: string | null;
  created_at?: string;
}

export interface ReviewTasksQuery {
  page: number;
  pageSize: number;
  status?: string;
  kind?: string;
  keyword?: string;
  overdue?: boolean;
  mine?: boolean;
}

export function useReviewTasks(query: ReviewTasksQuery) {
  return useQuery({
    queryKey: ["review-tasks", query],
    queryFn: () =>
      apiGet<PageData<ReviewTaskItem>>(`${API_BASE}/ops/review-tasks`, {
        page: query.page,
        page_size: query.pageSize,
        status: query.status,
        kind: query.kind,
        keyword: query.keyword,
        overdue: query.overdue ? "true" : undefined,
        mine: query.mine ? "true" : undefined,
      }),
  });
}

export function useReviewTask(id: string | undefined) {
  return useQuery({
    queryKey: ["review-task", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<ReviewTaskItem>(`${API_BASE}/ops/review-tasks/${id}`),
  });
}

export interface ReviewContextItem {
  result_id?: number;
  indicator_id?: string;
  indicator_version?: string;
  score?: number | null;
  verdict?: string | null;
  na_flag?: boolean;
  na_reason?: string | null;
  audit_required?: boolean;
  chain_complete?: boolean;
  rule_hits?: string[];
  computed_at?: string | null;
}

export interface ReviewContextSummary {
  report_id?: string;
  task_id?: string;
  dataset_id?: string;
  dataset_title?: string;
  grade?: string | null;
  total_score?: number | null;
  confidence?: number | null;
  coverage?: number | null;
  limited?: boolean;
  status?: string;
  gate_hits?: Array<string | { gate?: string; code?: string }>;
  dim_scores?: Record<string, unknown>;
  evidence_complete?: boolean;
  published_at?: string | null;
  sample_count?: number;
  abnormal_count?: number;
  progress?: number | null;
}

export interface ReviewContext {
  summary?: ReviewContextSummary;
  pending?: ReviewContextItem[];
  samples?: ReviewContextItem[];
  timeline?: Array<{ at?: string | null; event?: string; actor?: string | null }>;
}

export function useReviewContext(id: string | undefined) {
  return useQuery({
    queryKey: ["review-context", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<ReviewContext>(`${API_BASE}/ops/review-tasks/${id}/context`),
  });
}

export function useBulkClaimReviews() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reviewIds: string[]) =>
      apiPost<{ claimed?: number }>(`${API_BASE}/ops/review-tasks/bulk-claim`, { review_ids: reviewIds }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["review-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-dashboard"] });
    },
  });
}

export function useAssignReview() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      reviewId,
      assigneeId,
      assigneeRole,
    }: {
      reviewId: string;
      assigneeId?: string;
      assigneeRole?: string;
    }) =>
      apiPost<ReviewTaskItem>(`${API_BASE}/ops/review-tasks/${reviewId}/assign`, {
        assignee_id: assigneeId || null,
        assignee_role: assigneeRole || null,
      }),
    onSuccess: (_data, vars) => {
      void queryClient.invalidateQueries({ queryKey: ["review-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["review-task", vars.reviewId] });
    },
  });
}

export function useDecideReviewTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ reviewId, decision }: { reviewId: string; decision: ReviewDecision }) =>
      apiPost<ReviewTaskItem>(`${API_BASE}/ops/review-tasks/${reviewId}/decision`, decision),
    onSuccess: (_data, vars) => {
      void queryClient.invalidateQueries({ queryKey: ["review-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["review-task", vars.reviewId] });
      void queryClient.invalidateQueries({ queryKey: ["ops-dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-report"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-reports"] });
    },
  });
}

// ── 节点接入 ────────────────────────────────────────────────────────────────

export interface NodeItem {
  node_id: string;
  name?: string;
  kind?: string;
  domains?: string[];
  status?: string;
  owner_dept_id?: string | null;
  contact_name?: string | null;
  contact_email?: string | null;
  agent_base_url?: string | null;
  registered_at?: string;
  updated_at?: string;
  dataset_count?: number;
  published_report_count?: number;
  grade_distribution?: Record<string, number>;
  last_active_at?: string | null;
  token_fingerprint?: string | null;
  tenant_id?: string | null;
  data_domain_refs?: string[] | null;
  isolation_rules?: Record<string, unknown> | null;
  access_reviewed_at?: string | null;
  access_reviewed_by?: string | null;
}

export function useNodes(query: { page: number; pageSize: number; status?: string; keyword?: string }) {
  return useQuery({
    queryKey: ["ops-nodes", query],
    queryFn: () =>
      apiGet<PageData<NodeItem>>(`${API_BASE}/ops/nodes`, {
        page: query.page,
        page_size: query.pageSize,
        status: query.status,
        keyword: query.keyword,
      }),
  });
}

export interface NodeStats {
  all: number;
  datasets?: number;
  published_reports?: number;
  active_24h?: number;
  stale?: number;
  [status: string]: number | undefined;
}

/** 节点统计条：状态分布、数据集/生效报告总量与近 24 小时活跃/沉默节点。 */
export function useNodeStats() {
  return useQuery({
    queryKey: ["ops-nodes-stats"],
    queryFn: () => apiGet<NodeStats>(`${API_BASE}/ops/nodes/stats`),
  });
}

export interface NodeDashboard {
  node: NodeItem;
  agent?: {
    online?: boolean;
    last_seen_at?: string | null;
    version?: string | null;
    capabilities?: Record<string, unknown>;
    inflight?: number;
    online_window_seconds?: number;
  };
  datasets: { total?: number; by_status?: Record<string, number> };
  grades: { distribution?: Record<string, number>; total?: number };
  tasks_last_30d: { total?: number; by_status?: Record<string, number> };
}

/** 节点质量看板：数据集状态、生效报告等级分布、近 30 天任务分布（§11.6 `/ops/nodes/:id`）。 */
export function useNodeDashboard(nodeId: string | undefined) {
  return useQuery({
    queryKey: ["ops-node-dashboard", nodeId],
    enabled: Boolean(nodeId),
    queryFn: () => apiGet<NodeDashboard>(`${API_BASE}/ops/nodes/${nodeId}/dashboard`),
  });
}

/** 节点批量评价：对节点下可评价数据集批量建任务（限流 200，服务端跳过不可评价项）。 */
export function useBatchEvalNode() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (nodeId: string) =>
      apiPost<{ created?: number; task_ids?: string[]; skipped?: unknown[]; limit?: number }>(
        `${API_BASE}/ops/nodes/${nodeId}/batch-eval`,
        { scope: ["TRU", "GEN", "REL", "REP", "AIU"], filter: {} },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops-node-dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-dashboard"] });
    },
  });
}

export function useCreateNode() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      node_id: string;
      name: string;
      kind: "center" | "node";
      domains: string[];
      contact_name?: string;
      contact_email?: string;
      agent_base_url?: string;
      tenant_id?: string;
      data_domain_refs?: string[];
      isolation_rules?: Record<string, unknown>;
    }) => apiPost<{ node?: NodeItem; token?: string; node_token?: string }>(`${API_BASE}/ops/nodes`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops-nodes"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-nodes-stats"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-dashboard"] });
    },
  });
}

export function useUpdateNodeIsolation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      nodeId,
      body,
    }: {
      nodeId: string;
      body: {
        tenant_id?: string | null;
        data_domain_refs?: string[];
        isolation_rules?: Record<string, unknown>;
        review?: boolean;
      };
    }) => apiPost<NodeItem>(`${API_BASE}/ops/nodes/${nodeId}/isolation`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops-nodes"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-node-dashboard"] });
    },
  });
}

export function useRotateNodeToken() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (nodeId: string) => apiPost<{ node_id?: string; token?: string }>(`${API_BASE}/ops/nodes/${nodeId}/token`, {}),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops-nodes"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-nodes-stats"] });
    },
  });
}

// ── 审计日志 ────────────────────────────────────────────────────────────────

export interface AuditLogItem {
  log_id: string;
  actor_id?: string | null;
  actor_type?: string;
  actor_name?: string | null;
  node_id?: string | null;
  action?: string;
  target_type?: string | null;
  target_id?: string | null;
  detail?: unknown;
  trace_id?: string | null;
  ip?: string | null;
  occurred_at?: string;
}

export interface AuditLogsQuery {
  page: number;
  pageSize: number;
  action?: string;
  actorId?: string;
  targetType?: string;
  targetId?: string;
  traceId?: string;
  occurredFrom?: string;
  occurredTo?: string;
}

export function useAuditLogs(query: AuditLogsQuery) {
  return useQuery({
    queryKey: ["audit-logs", query],
    queryFn: () =>
      apiGet<PageData<AuditLogItem>>(`${API_BASE}/ops/audit-logs`, {
        page: query.page,
        page_size: query.pageSize,
        action: query.action,
        actor_id: query.actorId,
        target_type: query.targetType,
        target_id: query.targetId,
        trace_id: query.traceId,
        occurred_from: query.occurredFrom,
        occurred_to: query.occurredTo,
      }),
  });
}

export interface AuditStats {
  all: number;
  today: number;
  last_7d: number;
  last_7d_high_risk: number;
  by_action?: Record<string, number>;
  latest_at?: string | null;
  chain_tip?: string;
  chain_window?: { from?: string; to?: string; checked?: number };
}

/** 审计统计条：总量、近 7 天关键/高危操作与近 7 天窗口摘要。 */
export function useAuditStats() {
  return useQuery({
    queryKey: ["audit-stats"],
    queryFn: () => apiGet<AuditStats>(`${API_BASE}/ops/audit-logs/stats`),
  });
}

export interface AuditChainVerifyResult {
  checked: number;
  tip_hash: string;
  expected_tip?: string | null;
  matched?: boolean | null;
  from_log_id?: string | null;
  to_log_id?: string | null;
}

/** 重算窗口链式摘要；带 expectedTip 时由服务端比较是否一致。 */
export function useVerifyAuditChain() {
  return useMutation({
    mutationFn: (body: { occurred_from?: string; occurred_to?: string; expected_tip?: string }) =>
      apiPost<AuditChainVerifyResult>(`${API_BASE}/ops/audit-logs/verify-chain`, body),
  });
}

// ── 指标总览 / 门控命中 ─────────────────────────────────────────────────────

export interface MetricsOverview {
  window_days?: number;
  tasks?: number;
  success_rate?: number;
  avg_duration_seconds?: number;
  gate_hit_rate?: number;
  gate_hits_count?: number;
  recompute_avg_deviation?: number;
}

export function useMetricsOverview() {
  return useQuery({
    queryKey: ["metrics-overview"],
    queryFn: () => apiGet<MetricsOverview>(`${API_BASE}/ops/metrics/overview`),
  });
}

export interface GateHitStatsItem {
  gate?: string;
  name?: string;
  count?: number;
  [key: string]: unknown;
}

export interface GateHitStats {
  window_days?: number;
  total?: number;
  by_gate?: GateHitStatsItem[];
}

export function useGateHitStats() {
  return useQuery({
    queryKey: ["gate-hit-stats"],
    queryFn: () => apiGet<GateHitStats>(`${API_BASE}/ops/gate-hits/stats`),
  });
}

// ── 申诉仲裁 ────────────────────────────────────────────────────────────────

export interface DisputeReviewRecord {
  log_id?: string;
  action?: string;
  actor_id?: string;
  actor_name?: string;
  detail?: unknown;
  occurred_at?: string;
}

export interface DisputeItem {
  dispute_id: string;
  report_id?: string;
  indicator_id?: string | null;
  scope?: string;
  applicant_id?: string;
  applicant_node_id?: string | null;
  reason?: string;
  requested_action?: string;
  evidence_uris?: string[];
  status?: string;
  arbitration_result?: { upheld?: boolean; recompute_indicators?: string[]; note?: string } | null;
  arbitrator_id?: string | null;
  arbitrated_at?: string | null;
  recompute_task_id?: string | null;
  sla_hours?: number;
  sla_due_at?: string;
  workflow_instance_id?: string | null;
  workflow_status?: string | null;
  temporal_workflow_id?: string | null;
  resolved_at?: string | null;
  created_at?: string;
  dataset_id?: string | null;
  dataset_title?: string | null;
  node_id?: string | null;
  report_grade?: string | null;
  report_status?: string | null;
  report_score?: number | null;
  review_records?: DisputeReviewRecord[];
}

export function useDisputes(query: {
  page: number;
  pageSize: number;
  status?: string;
  nodeId?: string;
  requestedAction?: string;
  keyword?: string;
}) {
  return useQuery({
    queryKey: ["disputes", query],
    queryFn: () =>
      apiGet<PageData<DisputeItem>>(`${API_BASE}/ops/disputes`, {
        page: query.page,
        page_size: query.pageSize,
        status: query.status,
        node_id: query.nodeId,
        requested_action: query.requestedAction,
        keyword: query.keyword,
      }),
  });
}

export interface DisputeStats {
  all: number;
  open: number;
  evidence_review: number;
  arbitrating: number;
  resolved: number;
  rejected: number;
  withdrawn: number;
}

/** 申诉页签角标计数（全量口径）。 */
export function useDisputeStats() {
  return useQuery({
    queryKey: ["disputes-stats"],
    queryFn: () => apiGet<DisputeStats>(`${API_BASE}/ops/disputes/stats`),
  });
}

export function useDispute(id: string | undefined) {
  return useQuery({
    queryKey: ["dispute", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<DisputeItem>(`${API_BASE}/ops/disputes/${id}`),
  });
}

export function useCreateDispute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      report_id: string;
      scope: "report" | "indicator";
      indicator_id?: string;
      reason: string;
      requested_action: "recompute" | "rule_review" | "withdraw";
      evidence_uris?: string[];
    }) => apiPost<DisputeItem>(`${API_BASE}/ops/disputes`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["disputes"] });
      void qc.invalidateQueries({ queryKey: ["disputes-stats"] });
      void qc.invalidateQueries({ queryKey: ["ops-dashboard"] });
    },
  });
}

export function useEvidenceReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      disputeId,
      conclusion,
      opinion,
    }: {
      disputeId: string;
      conclusion: "upheld" | "rejected";
      opinion: string;
    }) => apiPost<DisputeItem>(`${API_BASE}/ops/disputes/${disputeId}/evidence-review`, { conclusion, opinion }),
    onSuccess: (_data, vars) => {
      void qc.invalidateQueries({ queryKey: ["disputes"] });
      void qc.invalidateQueries({ queryKey: ["disputes-stats"] });
      void qc.invalidateQueries({ queryKey: ["dispute", vars.disputeId] });
    },
  });
}

export function useArbitrateDispute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      disputeId,
      upheld,
      recomputeIndicators,
      note,
    }: {
      disputeId: string;
      upheld: boolean;
      recomputeIndicators: string[];
      note: string;
    }) =>
      apiPost<DisputeItem>(`${API_BASE}/ops/disputes/${disputeId}/arbitrate`, {
        upheld,
        recompute_indicators: recomputeIndicators,
        note,
      }),
    onSuccess: (_data, vars) => {
      void qc.invalidateQueries({ queryKey: ["disputes"] });
      void qc.invalidateQueries({ queryKey: ["disputes-stats"] });
      void qc.invalidateQueries({ queryKey: ["dispute", vars.disputeId] });
      void qc.invalidateQueries({ queryKey: ["ops-dashboard"] });
    },
  });
}

export function useWithdrawDispute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (disputeId: string) => apiPost<DisputeItem>(`${API_BASE}/ops/disputes/${disputeId}/withdraw`, {}),
    onSuccess: (_data, disputeId) => {
      void qc.invalidateQueries({ queryKey: ["disputes"] });
      void qc.invalidateQueries({ queryKey: ["disputes-stats"] });
      void qc.invalidateQueries({ queryKey: ["dispute", disputeId] });
    },
  });
}

// ── 贡献计量 ────────────────────────────────────────────────────────────────

export interface ContributionItem {
  node_id: string;
  dataset_id: string;
  period?: string;
  reuse_cnt?: number;
  cite_cnt?: number;
  download_cnt?: number;
  model_gain?: number | null;
  quality_grade?: string | null;
  quality_factor?: number | null;
  score?: number;
  computed_at?: string;
}

export function useContributions(query: { page: number; pageSize: number; nodeId?: string; period?: string }) {
  return useQuery({
    queryKey: ["contributions", query],
    queryFn: () =>
      apiGet<PageData<ContributionItem>>(`${API_BASE}/ops/contributions`, {
        page: query.page,
        page_size: query.pageSize,
        node_id: query.nodeId,
        period: query.period,
      }),
  });
}

export interface ContributionsSummary {
  period?: string | null;
  total_score: number;
  nodes: number;
  datasets: number;
  top_node?: { node_id: string; score: number } | null;
  previous?: { period: string; total_score: number } | null;
  change_pct?: number | null;
}

/** 本期贡献汇总（不按页）：总贡献分、参与节点/数据集、Top 节点与较上期变化。 */
export function useContributionsSummary(query: { nodeId?: string; period?: string }) {
  return useQuery({
    queryKey: ["contributions-summary", query],
    queryFn: () =>
      apiGet<ContributionsSummary>(`${API_BASE}/ops/contributions/summary`, {
        node_id: query.nodeId,
        period: query.period,
      }),
  });
}

export function useRecomputeContributions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (period: string) => apiPost<unknown>(`${API_BASE}/ops/contributions/recompute`, { period }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["contributions"] });
      void qc.invalidateQueries({ queryKey: ["contributions-summary"] });
    },
  });
}

// ── 复评策略与批量排程 ──────────────────────────────────────────────────────

export interface ReevalPolicyItem {
  id: number;
  domain?: string | null;
  grade: string;
  interval_months: number;
  fingerprint_change_reval?: boolean;
  reval_delay_hours?: number;
  enabled?: boolean;
  created_by?: string;
  created_at?: string;
}

export function useReevalPolicies() {
  return useQuery({
    queryKey: ["reeval-policies"],
    queryFn: () => apiGet<ReevalPolicyItem[]>(`${API_BASE}/ops/reeval-policies`),
  });
}

export function useUpsertReevalPolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      domain: string | null;
      grade: "A" | "B" | "C" | "D";
      interval_months: number;
      fingerprint_change_reval: boolean;
      reval_delay_hours: number;
      enabled: boolean;
    }) => apiPut<ReevalPolicyItem>(`${API_BASE}/ops/reeval-policies`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["reeval-policies"] });
    },
  });
}

export interface BatchScheduleItem {
  id: number;
  name: string;
  node_id?: string | null;
  filter?: Record<string, unknown>;
  cron: string;
  scope?: string[];
  enabled?: boolean;
  last_run_at?: string | null;
  created_by?: string;
  created_at?: string;
}

export function useBatchSchedules(query: { page: number; pageSize: number }) {
  return useQuery({
    queryKey: ["batch-schedules", query],
    queryFn: () =>
      apiGet<PageData<BatchScheduleItem>>(`${API_BASE}/ops/batch-schedules`, {
        page: query.page,
        page_size: query.pageSize,
      }),
  });
}

export interface BatchScheduleSummary {
  all: number;
  enabled: number;
  disabled: number;
  last_run_at?: string | null;
}

/** 排程统计条：全部/启用/停用与最近一次执行（服务端聚合，不受分页影响）。 */
export function useBatchScheduleSummary() {
  return useQuery({
    queryKey: ["batch-schedules-summary"],
    queryFn: () => apiGet<BatchScheduleSummary>(`${API_BASE}/ops/batch-schedules/summary`),
  });
}

export function useCreateBatchSchedule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      node_id?: string;
      filter?: Record<string, unknown>;
      cron: string;
      scope?: string[];
      enabled?: boolean;
    }) => apiPost<BatchScheduleItem>(`${API_BASE}/ops/batch-schedules`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["batch-schedules"] });
      void qc.invalidateQueries({ queryKey: ["batch-schedules-summary"] });
    },
  });
}

export function useUpdateBatchSchedule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<BatchScheduleItem> }) =>
      apiPut<BatchScheduleItem>(`${API_BASE}/ops/batch-schedules/${id}`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["batch-schedules"] });
      void qc.invalidateQueries({ queryKey: ["batch-schedules-summary"] });
    },
  });
}

export function useDeleteBatchSchedule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiDelete<unknown>(`${API_BASE}/ops/batch-schedules/${id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["batch-schedules"] });
      void qc.invalidateQueries({ queryKey: ["batch-schedules-summary"] });
    },
  });
}

export function useRunBatchSchedule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiPost<unknown>(`${API_BASE}/ops/batch-schedules/${id}/run`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["batch-schedules"] });
      void qc.invalidateQueries({ queryKey: ["batch-schedules-summary"] });
      void qc.invalidateQueries({ queryKey: ["eval-tasks"] });
    },
  });
}
