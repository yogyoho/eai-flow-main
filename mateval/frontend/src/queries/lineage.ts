/**
 * 溯源 P0 查询层（PATCH-V0.1）：版本谱系、数据级 Merkle 存证、三类证据交叉核验。
 *
 * 与 `trace.ts` 的事件存证链（`/trace/proofs`、`/trace/anchors`）分对象、分路由：
 * 本文件只走 `/api/mateval/lineage/*`，P-02 页面同时使用两者。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

// ── 版本谱系 ────────────────────────────────────────────────────────────────

export interface DatasetVersionNode {
  id?: number;
  dataset_id: string;
  version_no: number;
  parent_version_no?: number | null;
  fingerprint: string;
  hash_algo?: string;
  record_count?: number | null;
  size_bytes?: number | null;
  snapshot_uri?: string | null;
  change_note?: string | null;
  change_summary?: string | null;
  change_type?: string | null;
  proof_id?: string | null;
  created_by?: string | null;
  created_at?: string | null;
  registered_at?: string | null;
}

export interface DatasetVersionTreeNode {
  version_no: number;
  parent_version_no?: number | null;
  children: DatasetVersionTreeNode[];
}

export interface DatasetVersionsData {
  dataset_id: string;
  current_version_no: number;
  items: DatasetVersionNode[];
  tree: DatasetVersionTreeNode[];
}

export function useDatasetVersions(datasetId: string | undefined) {
  return useQuery({
    queryKey: ["dataset-versions", datasetId],
    enabled: Boolean(datasetId),
    queryFn: () => apiGet<DatasetVersionsData>(`${API_BASE}/lineage/datasets/${encodeURIComponent(datasetId!)}/versions`),
  });
}

export interface DatasetVersionCreateBody {
  parent_version_no?: number | null;
  fingerprint: string;
  hash_algo?: "sha256" | "sha3_256" | "sm3";
  change_summary: string;
  change_type: "append" | "correct" | "reprocess" | "retract";
  proof_id?: string | null;
  record_count?: number | null;
  size_bytes?: number | null;
  snapshot_uri?: string | null;
}

export function useCreateDatasetVersion(datasetId: string | undefined) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: DatasetVersionCreateBody) =>
      apiPost<DatasetVersionNode>(`${API_BASE}/lineage/datasets/${encodeURIComponent(datasetId!)}/versions`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["dataset-versions", datasetId] });
      void qc.invalidateQueries({ queryKey: ["datasets"] });
      void qc.invalidateQueries({ queryKey: ["dataset", datasetId] });
    },
  });
}

// ── 数据级 Merkle 存证 ──────────────────────────────────────────────────────

export interface VerifyDetail {
  hash: boolean;
  sig: boolean;
  ts: boolean;
  ver: boolean;
}

export interface LineageProofItem {
  proof_id: string;
  dataset_id: string;
  dataset_version_no?: number | null;
  merkle_root: string;
  leaf_count: number;
  leaf_hashes?: string[] | null;
  leaf_hashes_uri?: string | null;
  proof_path?: Record<string, unknown>;
  signature: string;
  signer_id: string;
  tsa_receipt?: Record<string, unknown> | null;
  notarized_by: string;
  notarized_at: string;
  verify_status: "unverified" | "pass" | "fail" | "expired" | string;
  verified_at?: string | null;
  verify_detail?: VerifyDetail | null;
  created_at?: string | null;
}

export interface LineageProofDetail extends LineageProofItem {
  dataset?: {
    dataset_id: string;
    node_id: string;
    domain: string;
    title?: string | null;
    data_class?: string;
    current_version_no?: number;
    current_fingerprint?: string;
  };
  version?: DatasetVersionNode | null;
}

export interface ProofFailure {
  code: string;
  stage: "hash" | "sig" | "ts" | "ver" | string;
  message: string;
  evidence?: Record<string, unknown>;
}

export interface LineageProofVerifyResult {
  proof_id: string;
  verify_status: string;
  verified_at?: string | null;
  verify_detail: VerifyDetail;
  failures: ProofFailure[];
}

export interface ProofMerklePath {
  proof_id: string;
  merkle_root: string;
  leaf_count: number;
  leaf_index?: number | null;
  leaf_hash?: string | null;
  path: string[];
  path_source: "computed" | "stored" | "unavailable" | string;
  root_matches?: boolean | null;
  message?: string | null;
}

export function useLineageProofPath(proofId: string | undefined, leafIndex: number | null) {
  return useQuery({
    queryKey: ["lineage-proof-path", proofId, leafIndex],
    enabled: Boolean(proofId) && leafIndex !== null && leafIndex >= 0,
    queryFn: () =>
      apiGet<ProofMerklePath>(`${API_BASE}/lineage/proofs/${encodeURIComponent(proofId!)}/merkle-path`, {
        leaf_index: leafIndex,
      }),
  });
}

export interface LineageProofCreateBody {
  dataset_id: string;
  dataset_version_no?: number | null;
  merkle_root: string;
  leaf_count: number;
  leaf_hashes?: string[] | null;
  leaf_hashes_uri?: string | null;
  proof_path?: Record<string, unknown>;
  signature: string;
  signer_id: string;
  tsa_receipt?: Record<string, unknown> | null;
  notarized_by: string;
  notarized_at: string;
}

export interface LineageProofsQuery {
  page?: number;
  pageSize?: number;
  datasetId?: string;
  datasetVersionNo?: number;
  verifyStatus?: string;
  signerId?: string;
  notarizedFrom?: string;
  notarizedTo?: string;
  /** 未加载数据集时关闭请求，避免把全库最新存证误当作目标数据集。 */
  enabled?: boolean;
}

export function useLineageProofs(query: LineageProofsQuery = {}) {
  const page = query.page ?? 1;
  const pageSize = query.pageSize ?? 10;
  return useQuery({
    queryKey: ["lineage-proofs", { ...query, page, pageSize }],
    enabled: query.enabled ?? true,
    queryFn: () =>
      apiGet<PageData<LineageProofItem>>(`${API_BASE}/lineage/proofs`, {
        page,
        page_size: pageSize,
        dataset_id: query.datasetId,
        dataset_version_no: query.datasetVersionNo,
        verify_status: query.verifyStatus,
        signer_id: query.signerId,
        notarized_from: query.notarizedFrom,
        notarized_to: query.notarizedTo,
      }),
  });
}

export function useLineageProof(proofId: string | undefined) {
  return useQuery({
    queryKey: ["lineage-proof", proofId],
    enabled: Boolean(proofId),
    queryFn: () => apiGet<LineageProofDetail>(`${API_BASE}/lineage/proofs/${encodeURIComponent(proofId!)}`),
  });
}

export function useCreateLineageProof() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: LineageProofCreateBody) =>
      apiPost<LineageProofItem>(`${API_BASE}/lineage/proofs`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["lineage-proofs"] });
      void qc.invalidateQueries({ queryKey: ["lineage-proof"] });
    },
  });
}

export function useVerifyLineageProof() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ proofId, expectedRoot }: { proofId: string; expectedRoot?: string }) =>
      apiPost<LineageProofVerifyResult>(`${API_BASE}/lineage/proofs/${encodeURIComponent(proofId)}/verify`, {
        expected_root: expectedRoot || undefined,
      }),
    onSuccess: (_data, variables) => {
      void qc.invalidateQueries({ queryKey: ["lineage-proofs"] });
      void qc.invalidateQueries({ queryKey: ["lineage-proof", variables.proofId] });
    },
  });
}

// ── 三类证据交叉核验 ────────────────────────────────────────────────────────

export interface CrossCheckItem {
  check_id: string;
  dataset_id: string;
  record_key?: string | null;
  evidence_kind: "exp_record" | "calc_log" | "literature" | string;
  evidence_ref: string;
  compared_field?: string | null;
  observed: Record<string, unknown>;
  expected: Record<string, unknown>;
  deviation?: number | null;
  matched?: boolean | null;
  tolerance_profile_ver?: string | null;
  mismatch_detail?: Record<string, unknown> | null;
  rag_hits?: Array<Record<string, unknown>> | null;
  verdict: "consistent" | "partial" | "inconsistent" | "insufficient" | string;
  evidence_uri: string;
  checked_by: string;
  occurred_at?: string | null;
}

export interface CrossCheckSummaryItem {
  record_key?: string | null;
  compared_field?: string | null;
  evidence_kinds: string[];
  missing_kinds: string[];
  complete: boolean;
  verdict: string;
  matched?: boolean | null;
  last_occurred_at?: string | null;
  checks: Array<{
    check_id: string;
    evidence_kind: string;
    verdict: string;
    matched?: boolean | null;
    occurred_at?: string | null;
  }>;
}

export interface CrossCheckSummary {
  dataset_id: string;
  total_records: number;
  complete_records: number;
  incomplete_records: number;
  items: CrossCheckSummaryItem[];
}

export function useCrossCheckSummary(datasetId: string | undefined, recordKey?: string, enabled = true) {
  return useQuery({
    queryKey: ["cross-check-summary", datasetId, recordKey ?? ""],
    enabled: Boolean(datasetId) && enabled,
    queryFn: () =>
      apiGet<CrossCheckSummary>(`${API_BASE}/lineage/datasets/${encodeURIComponent(datasetId!)}/cross-check-summary`, {
        record_key: recordKey || undefined,
      }),
  });
}

export interface CrossCheckCreateBody {
  dataset_id: string;
  record_key?: string | null;
  evidence_kind: "exp_record" | "calc_log" | "literature";
  evidence_ref: string;
  compared_field?: string | null;
  observed: Record<string, unknown>;
  expected: Record<string, unknown>;
  tolerance_profile_ver: string;
  mismatch_detail?: Record<string, unknown> | null;
  rag_hits?: Array<Record<string, unknown>> | null;
  verdict: "consistent" | "partial" | "inconsistent" | "insufficient";
  evidence_uri: string;
  checked_by: string;
  occurred_at?: string | null;
}

export interface CrossChecksQuery {
  page?: number;
  pageSize?: number;
  datasetId?: string;
  recordKey?: string;
  evidenceKind?: string;
  verdict?: string;
  enabled?: boolean;
}

export function useCrossChecks(query: CrossChecksQuery = {}) {
  const page = query.page ?? 1;
  const pageSize = query.pageSize ?? 10;
  return useQuery({
    queryKey: ["cross-checks", { ...query, page, pageSize }],
    enabled: query.enabled ?? true,
    queryFn: () =>
      apiGet<PageData<CrossCheckItem>>(`${API_BASE}/lineage/cross-checks`, {
        page,
        page_size: pageSize,
        dataset_id: query.datasetId,
        record_key: query.recordKey,
        evidence_kind: query.evidenceKind,
        verdict: query.verdict,
      }),
  });
}

export function useCreateCrossCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CrossCheckCreateBody) => apiPost<CrossCheckItem>(`${API_BASE}/lineage/cross-checks`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["cross-checks"] });
    },
  });
}
