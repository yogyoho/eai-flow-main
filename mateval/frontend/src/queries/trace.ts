/**
 * 溯源域查询（凭证 / 血缘事件 / 血缘图 / 存证核验）。
 *
 * 浏览器侧路径以 /api/mateval 为前缀（nginx 改写为后端 /api/v1/*）。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

// ── 来源凭证 ────────────────────────────────────────────────────────────────

export interface CredentialItem {
  cred_id: string;
  subject_type?: string;
  subject_id?: string;
  type?: string;
  payload_uri?: string;
  payload_fingerprint?: string;
  issuer_signature?: string | null;
  issued_by?: string | null;
  issued_at?: string;
  expires_at?: string | null;
  revoked?: boolean;
  revoked_at?: string | null;
  revocation_reason?: string | null;
  last_verify?: unknown;
  last_verify_at?: string | null;
  proof_seq?: number | null;
}

export interface CredentialsQuery {
  page: number;
  pageSize: number;
  subjectId?: string;
  subjectType?: string;
  type?: string;
  revoked?: boolean;
}

export function useCredentials(query: CredentialsQuery) {
  return useQuery({
    queryKey: ["credentials", query],
    queryFn: () =>
      apiGet<PageData<CredentialItem>>(`${API_BASE}/trace/credentials`, {
        page: query.page,
        page_size: query.pageSize,
        subject_id: query.subjectId,
        subject_type: query.subjectType,
        type: query.type,
        revoked: query.revoked === undefined ? undefined : String(query.revoked),
      }),
  });
}

export function useVerifyCredential() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (credId: string) => apiPost<unknown>(`${API_BASE}/trace/credentials/${encodeURIComponent(credId)}/verify`, {}),
    onSuccess: (_data, credId) => {
      void qc.invalidateQueries({ queryKey: ["credentials"] });
      void qc.invalidateQueries({ queryKey: ["credential", credId] });
    },
  });
}

export function useRevokeCredential() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ credId, reason }: { credId: string; reason: string }) =>
      apiPost<unknown>(`${API_BASE}/trace/credentials/${encodeURIComponent(credId)}/revoke`, { reason }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["credentials"] });
    },
  });
}

// ── 血缘事件 ────────────────────────────────────────────────────────────────

export interface LineageNodeItem {
  key: string;
  label?: string;
  sub?: string;
  tone?: "in" | "trans" | "out" | "warn" | string;
}

export interface LineageEdgeItem {
  source: string;
  target: string;
  broken?: boolean;
}

export interface LineageGraphData {
  root?: string;
  nodes?: LineageNodeItem[];
  edges?: LineageEdgeItem[];
  completeness?: { present?: string[]; missing?: string[]; score?: number };
}

export interface LineageEventItem {
  edge_seq?: number;
  edge_id?: string;
  dataset_id?: string;
  event_type?: string;
  from_ref?: string;
  to_ref?: string;
  operator?: string;
  operator_version?: string;
  actor?: string;
  source?: string;
  input_fingerprint?: string;
  output_fingerprint?: string;
  payload_hash?: string;
  proof_seq?: number | null;
  continuity_broken?: boolean;
  voided?: boolean;
  void_reason?: string | null;
  occurred_at?: string;
  received_at?: string;
}

export interface LineageEventsQuery {
  page: number;
  pageSize: number;
  datasetId?: string;
  eventType?: string;
  source?: string;
}

export function useLineageEvents(query: LineageEventsQuery) {
  return useQuery({
    queryKey: ["lineage-events", query],
    queryFn: () =>
      apiGet<PageData<LineageEventItem>>(`${API_BASE}/trace/lineage/events`, {
        page: query.page,
        page_size: query.pageSize,
        dataset_id: query.datasetId,
        event_type: query.eventType,
        source: query.source,
      }),
  });
}

export function useLineageGraph(rootId: string | undefined, direction = "both", depth = 3) {
  return useQuery({
    queryKey: ["lineage-graph", rootId, direction, depth],
    enabled: Boolean(rootId),
    queryFn: () =>
      apiGet<LineageGraphData>(`${API_BASE}/trace/lineage/graph`, {
        root_id: rootId,
        direction,
        depth,
      }),
  });
}

export function useVoidLineageEdge() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ edgeId, reason }: { edgeId: string; reason: string }) =>
      apiPost<unknown>(`${API_BASE}/trace/lineage/edges/${encodeURIComponent(edgeId)}/void`, {
        void_reason: reason,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["lineage-events"] });
      void qc.invalidateQueries({ queryKey: ["lineage-graph"] });
    },
  });
}

// ── 存证核验 ────────────────────────────────────────────────────────────────

export function useVerifyProof() {
  return useMutation({
    mutationFn: (body: { target_type: string; target_id: string }) =>
      apiPost<unknown>(`${API_BASE}/trace/proofs/verify`, body),
  });
}
