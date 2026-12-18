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
  status?: string;
  keyword?: string;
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
        status: query.status,
        keyword: query.keyword,
        revoked: query.revoked === undefined ? undefined : String(query.revoked),
      }),
  });
}

export interface CredentialSummary {
  all: number;
  valid: number;
  expiring: number;
  expired: number;
  revoked: number;
}

export function useCredentialSummary() {
  return useQuery({
    queryKey: ["credential-summary"],
    queryFn: () => apiGet<CredentialSummary>(`${API_BASE}/trace/credentials/summary`),
  });
}

export interface CredentialRegisterBody {
  subject_type: "dataset" | "node" | "org" | "instrument" | "literature";
  subject_id: string;
  type: "org_qualification" | "instrument_calibration" | "literature_doi" | "node_signature";
  payload_uri?: string | null;
  payload_fingerprint?: string | null;
  payload_b64?: string | null;
  issuer_signature?: string | null;
  issued_by?: string | null;
  issued_at: string;
  expires_at?: string | null;
}

export function useRegisterCredential() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CredentialRegisterBody) => apiPost<CredentialItem>(`${API_BASE}/trace/credentials`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["credentials"] });
      void qc.invalidateQueries({ queryKey: ["credential-summary"] });
    },
  });
}

export function useBatchVerifyCredentials() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (credIds: string[]) =>
      apiPost<{ checked?: number; passed?: string[]; failed?: Array<{ cred_id: string; reason?: string }> }>(
        `${API_BASE}/trace/credentials/batch-verify`,
        { cred_ids: credIds },
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["credentials"] });
    },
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
  sub_type?: string | null;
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
  proofStatus?: string;
  keyword?: string;
  occurredFrom?: string;
  occurredTo?: string;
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
        proof_status: query.proofStatus,
        keyword: query.keyword,
        occurred_from: query.occurredFrom,
        occurred_to: query.occurredTo,
      }),
  });
}

export interface LineageEventSummary {
  total: number;
  anchored: number;
  missing_proof: number;
  broken: number;
  manual: number;
  voided: number;
}

export function useLineageEventSummary(query?: { datasetId?: string }) {
  return useQuery({
    queryKey: ["lineage-event-summary", query],
    queryFn: () =>
      apiGet<LineageEventSummary>(`${API_BASE}/trace/lineage/events/summary`, {
        dataset_id: query?.datasetId,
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

export interface ProofTimelineRow {
  seq: number;
  event_type?: string;
  target_type?: string;
  target_id?: string;
  payload_hash?: string;
  prev_hash?: string | null;
  hash?: string;
  anchor_id?: string | null;
  created_at?: string | null;
}

export interface ProofAnchor {
  anchor_id?: string;
  first_seq?: number;
  last_seq?: number;
  merkle_root?: string;
  head_hash?: string;
  signature_alg?: string;
  signature?: string | null;
  signature_ok?: boolean | null;
  head_ok?: boolean;
  merkle_ok?: boolean;
  anchor_type?: string;
  external_ref?: string | null;
  created_at?: string | null;
}

export interface ProofBundleDetail {
  proof_id: string;
  target_type?: string;
  target_id?: string;
  from_seq?: number;
  to_seq?: number;
  chain_verified?: boolean;
  head_hash_ok?: boolean;
  merkle_verified?: boolean;
  signature_status?: "valid" | "invalid" | "missing";
  verified?: boolean;
  anchor_count?: number;
  full_chain_covered?: boolean;
  gaps?: number[][];
  chain_head_seq?: number;
  created_at?: string;
  download_url?: string;
  bundle?: {
    proof_id?: string;
    generated_at?: string;
    chain_verified?: boolean;
    head_hash_ok?: boolean;
    merkle_verified?: boolean;
    signature_status?: "valid" | "invalid" | "missing";
    verified?: boolean;
    interval?: { from_seq?: number; to_seq?: number };
    full_chain_covered?: boolean;
    gaps?: number[][];
    chain_head_seq?: number;
    anchors?: ProofAnchor[];
    timeline?: ProofTimelineRow[];
  };
}

export interface ProofItem {
  proof_id: string;
  target_type?: string;
  target_id?: string;
  from_seq?: number;
  to_seq?: number;
  verified?: boolean;
  chain_verified?: boolean;
  head_hash_ok?: boolean;
  anchor_count?: number;
  created_at?: string;
}

export function useVerifyProof() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { target_type: string; target_id: string }) =>
      apiPost<{ proof_id?: string; verified?: boolean; download_url?: string }>(`${API_BASE}/trace/proofs/verify`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["proofs"] });
      void qc.invalidateQueries({ queryKey: ["proof"] });
    },
  });
}

/** 证据包登记列表（按目标回看历次核验）。 */
export function useProofs(query: { page?: number; pageSize?: number; targetType?: string; targetId?: string }) {
  const page = query.page ?? 1;
  const pageSize = query.pageSize ?? 10;
  return useQuery({
    queryKey: ["proofs", { page, pageSize, targetType: query.targetType, targetId: query.targetId }],
    queryFn: () =>
      apiGet<PageData<ProofItem>>(`${API_BASE}/trace/proofs`, {
        page,
        page_size: pageSize,
        target_type: query.targetType || undefined,
        target_id: query.targetId || undefined,
      }),
  });
}

/** 证据包详情：登记行 + 对象存储整包（时间线与锚定）+ 下载地址。 */
export function useProof(proofId: string | undefined) {
  return useQuery({
    queryKey: ["proof", proofId],
    enabled: Boolean(proofId),
    queryFn: () => apiGet<ProofBundleDetail>(`${API_BASE}/trace/proofs/${proofId}`),
  });
}

// ── 锚定批次与全链覆盖（二期） ──────────────────────────────────────────────

export interface AnchorItem {
  anchor_id: number;
  first_seq: number;
  last_seq: number;
  row_count?: number;
  merkle_root?: string;
  head_hash?: string;
  signature_alg?: string;
  signature?: string | null;
  signature_status?: "valid" | "missing" | string;
  anchor_type?: string;
  external_ref?: string | null;
  external_provider?: string | null;
  external_receipt?: unknown;
  head_ok?: boolean;
  merkle_ok?: boolean;
  signature_ok?: boolean | null;
  created_at?: string | null;
}

export interface AnchorCoverage {
  tip: number;
  first_seq: number;
  anchor_count: number;
  covered_ranges: number[][];
  gaps: number[][];
  full_covered: boolean;
  merkle_ok: boolean;
  head_ok: boolean;
  signature_status: "valid" | "invalid" | "missing";
  anchors: AnchorItem[];
}

export function useAnchorCoverage() {
  return useQuery({
    queryKey: ["anchor-coverage"],
    queryFn: () => apiGet<AnchorCoverage>(`${API_BASE}/trace/anchors/coverage`),
  });
}

export function useAnchors(query: { page?: number; pageSize?: number; anchorType?: string } = {}) {
  const page = query.page ?? 1;
  const pageSize = query.pageSize ?? 20;
  return useQuery({
    queryKey: ["anchors", { page, pageSize, anchorType: query.anchorType }],
    queryFn: () =>
      apiGet<PageData<AnchorItem>>(`${API_BASE}/trace/anchors`, {
        page,
        page_size: pageSize,
        anchor_type: query.anchorType || undefined,
      }),
  });
}

export interface AnchorCreateResult {
  anchor_id?: number;
  first_seq?: number;
  last_seq?: number;
  row_count?: number;
  merkle_root?: string;
  head_hash?: string;
  signature_alg?: string;
  signature?: string | null;
  signature_status?: "valid" | "missing";
  anchor_type?: string;
  external_ref?: string | null;
  external_provider?: string | null;
  external_receipt?: unknown;
  created_at?: string;
}

/** 运维创建锚定批次（缺省区间：上次锚定之后到链尾）。 */
export function useCreateAnchor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { from_seq?: number; to_seq?: number; anchor_type?: "internal" | "external"; external_ref?: string }) =>
      apiPost<AnchorCreateResult>(`${API_BASE}/trace/anchors`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["proofs"] });
      void qc.invalidateQueries({ queryKey: ["proof"] });
    },
  });
}
