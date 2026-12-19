/**
 * 溯源域查询（数据集 / 版本 / 凭证 / 血缘图）。
 *
 * 后端契约（§9.3 / 任务书）：统一信封，分页 data={items,page,page_size,total}。
 * 浏览器侧路径以 /api/mateval 为前缀（nginx 改写为后端 /api/v1/*）。
 * 聚合详情（数据集+版本+凭证+评价历史）由 GET /trace/datasets/{id} 返回。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface DatasetItem {
  dataset_id: string;
  title: string;
  node_id?: string;
  node_name?: string;
  domain?: string;
  data_class?: string;
  current_version_no?: string;
  record_count?: number;
  grade?: string;
  confidence?: number;
  /** 高值/受限时评价不完整，列表徽标降级为"受限"。 */
  limited?: boolean;
  updated_at?: string;
  /** 生效报告的总分与报告号（列表接口附加）。 */
  total_score?: number | null;
  report_id?: string | null;
  /** 评价状态：evaluated/evaluating/pending_evidence/unevaluated。 */
  eval_status?: string;
  /** 聚合详情里的扩展字段（可选）。 */
  license?: string;
  template_ref?: string;
  fingerprint?: string;
  registered_at?: string;
  source_system?: string;
  source_subject?: string | null;
  sample_object?: string | null;
  instrument_software?: string | null;
  generation_conditions?: string | null;
  raw_record_ref?: string | null;
  processing_version?: string | null;
  six_elements_complete?: boolean;
  created_at?: string;
}

export interface DatasetVersion {
  version_no?: string;
  version?: string;
  fingerprint?: string;
  record_count?: number;
  change_note?: string;
  proof_id?: string;
  registered_by?: string;
  registered_at?: string;
  created_at?: string;
  is_current?: boolean;
}

export interface DatasetCredential {
  credential_id?: string;
  cred_id?: string;
  cred_type?: string;
  type?: string;
  issuer?: string;
  issued_by?: string;
  subject?: string;
  subject_id?: string;
  valid_until?: string;
  expires_at?: string;
  status?: string;
  revoked?: boolean;
  anchored?: boolean;
  proof_seq?: number | null;
}

export interface DatasetEvalHistory {
  report_id?: string;
  task_id?: string;
  version?: string;
  grade?: string;
  /** 受限/高值导致评价不完整时为 true。 */
  limited?: boolean;
  total_score?: number;
  confidence?: number;
  status?: string;
  trigger_type?: string;
  published_at?: string;
  created_at?: string;
}

export interface DatasetDetail {
  dataset: DatasetItem;
  versions?: DatasetVersion[];
  credentials?: DatasetCredential[];
  eval_history?: DatasetEvalHistory[];
}

export interface LineageNode {
  key: string;
  label: string;
  sub?: string;
  tone?: "in" | "trans" | "out" | "warn";
}

export interface LineageEdge {
  source: string;
  target: string;
  broken?: boolean;
}

export interface LineageGraph {
  nodes: LineageNode[];
  edges: LineageEdge[];
}

export interface DatasetsQuery {
  page: number;
  pageSize: number;
  keyword?: string;
  nodeId?: string;
  domain?: string;
  dataClass?: string;
  evalStatus?: string;
}

export function useDatasets(query: DatasetsQuery) {
  return useQuery({
    queryKey: ["datasets", query],
    queryFn: () =>
      apiGet<PageData<DatasetItem>>(`${API_BASE}/trace/datasets`, {
        page: query.page,
        page_size: query.pageSize,
        keyword: query.keyword,
        node_id: query.nodeId,
        domain: query.domain,
        data_class: query.dataClass,
        eval_status: query.evalStatus,
      }),
  });
}

export interface DatasetStats {
  all: number;
  evaluated: number;
  evaluating: number;
  pending_evidence: number;
  unevaluated: number;
}

export function useDatasetStats() {
  return useQuery({
    queryKey: ["dataset-stats"],
    queryFn: () => apiGet<DatasetStats>(`${API_BASE}/trace/datasets/stats`),
  });
}

export interface DatasetRegisterBody {
  node_id: string;
  domain: string;
  title?: string | null;
  template_ref?: string | null;
  mapping_ref?: string | null;
  data_class?: "public" | "internal" | "high_value";
  license?: string | null;
  fingerprint: string;
  record_count?: number | null;
  size_bytes?: number | null;
  snapshot_uri?: string | null;
  change_note?: string | null;
  external_ref?: string | null;
  source_system?: string | null;
  source_subject?: string | null;
  sample_object?: string | null;
  instrument_software?: string | null;
  generation_conditions?: string | null;
  raw_record_ref?: string | null;
  processing_version?: string | null;
}

export function useRegisterDataset() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: DatasetRegisterBody) =>
      apiPost<{ dataset_id?: string }>(`${API_BASE}/trace/datasets`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["datasets"] });
      void queryClient.invalidateQueries({ queryKey: ["dataset-stats"] });
    },
  });
}

export function useRegisterDatasetVersion(datasetId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    // 走 /lineage 新契约入口（change_type/change_summary 必填）；/trace 同路径为 legacy 兼容入口
    mutationFn: (body: {
      fingerprint: string;
      change_summary: string;
      change_type: "append" | "correct" | "reprocess" | "retract";
      record_count?: number | null;
      size_bytes?: number | null;
      snapshot_uri?: string | null;
    }) => apiPost<unknown>(`${API_BASE}/lineage/datasets/${encodeURIComponent(datasetId ?? "")}/versions`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["dataset", datasetId] });
      void queryClient.invalidateQueries({ queryKey: ["datasets"] });
      void queryClient.invalidateQueries({ queryKey: ["dataset-versions", datasetId] });
    },
  });
}

export function useIngestLineageEvents() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (events: Array<Record<string, unknown>>) =>
      apiPost<{ accepted?: number; rejected?: Array<{ reason?: string }> }>(`${API_BASE}/trace/lineage/events`, events),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["lineage-events"] });
      void queryClient.invalidateQueries({ queryKey: ["lineage-graph"] });
      void queryClient.invalidateQueries({ queryKey: ["lineage"] });
    },
  });
}

export function useDataset(id: string | undefined) {
  return useQuery({
    queryKey: ["dataset", id],
    enabled: Boolean(id),
    queryFn: () => apiGet<DatasetDetail>(`${API_BASE}/trace/datasets/${id}`),
  });
}

export function useLineageGraph(rootId: string | undefined, direction = "both", depth = 2) {
  return useQuery({
    queryKey: ["lineage", rootId, direction, depth],
    enabled: Boolean(rootId),
    queryFn: () =>
      apiGet<LineageGraph>(`${API_BASE}/trace/lineage/graph`, {
        root_id: rootId,
        direction,
        depth,
      }),
  });
}
