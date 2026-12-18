/**
 * P-19 标准条款台账查询（契约：docs/designs/2026-12-16-mateval-p19-clause-registry-contract.md）。
 *
 * GET  /api/mateval/meta/clauses?standard_id&standard_version&dimension&status&keyword&page&page_size
 * GET  /api/mateval/meta/clauses/stats | /coverage | /standards | /export
 * POST /api/mateval/meta/clauses
 * POST /api/mateval/meta/clauses/{id}/update|confirm|map|verify|deprecate
 * POST /api/mateval/meta/clauses/import
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, type PageData } from "@/lib/api";

export interface ClauseIndicatorRef {
  indicator_id: string;
  indicator_version?: string | null;
}

export interface ClauseItem {
  clause_id: string;
  standard_id: string;
  standard_version: string;
  dimension: string;
  dimension_label?: string;
  sub_indicator: string;
  intent: string;
  source_ref?: string | null;
  note?: string | null;
  status: string;
  status_label?: string;
  primary: ClauseIndicatorRef[];
  supporting: ClauseIndicatorRef[];
  verified_by?: string | null;
  verified_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ClauseStats {
  all: number;
  by_status: Record<string, number>;
  by_dimension: Record<string, number>;
}

export interface ClauseCoverage {
  standard_id: string;
  standard_version: string;
  total: number;
  pending: number;
  mapped: number;
  verified: number;
  deprecated: number;
  coverage_rate: number;
  pending_clauses: string[];
  clauses_without_primary: string[];
  unregistered_indicators: string[];
  by_dimension: Record<string, number>;
}

export interface ClauseStandard {
  standard_id: string;
  standard_version: string;
  clauses: number;
}

export function useClauseStandards() {
  return useQuery({
    queryKey: ["clause-standards"],
    queryFn: () => apiGet<ClauseStandard[]>(`${API_BASE}/meta/clauses/standards`),
  });
}

export function useClauses(query: {
  standardId?: string;
  standardVersion?: string;
  dimension?: string;
  status?: string;
  keyword?: string;
  page: number;
  pageSize: number;
}) {
  return useQuery({
    queryKey: ["clauses", query],
    queryFn: () =>
      apiGet<PageData<ClauseItem>>(`${API_BASE}/meta/clauses`, {
        standard_id: query.standardId,
        standard_version: query.standardVersion,
        dimension: query.dimension,
        status: query.status,
        keyword: query.keyword,
        page: query.page,
        page_size: query.pageSize,
      }),
    enabled: Boolean(query.standardId && query.standardVersion),
  });
}

export function useClauseStats(standardId?: string, standardVersion?: string) {
  return useQuery({
    queryKey: ["clause-stats", standardId, standardVersion],
    queryFn: () =>
      apiGet<ClauseStats>(`${API_BASE}/meta/clauses/stats`, {
        standard_id: standardId,
        standard_version: standardVersion,
      }),
  });
}

export function useClauseCoverage(standardId?: string, standardVersion?: string) {
  return useQuery({
    queryKey: ["clause-coverage", standardId, standardVersion],
    queryFn: () =>
      apiGet<ClauseCoverage>(`${API_BASE}/meta/clauses/coverage`, {
        standard_id: standardId,
        standard_version: standardVersion,
      }),
    enabled: Boolean(standardId && standardVersion),
  });
}

function useClauseInvalidate() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["clauses"] });
    void qc.invalidateQueries({ queryKey: ["clause-stats"] });
    void qc.invalidateQueries({ queryKey: ["clause-coverage"] });
    void qc.invalidateQueries({ queryKey: ["clause-standards"] });
  };
}

export interface ClauseCreateBody {
  clause_id: string;
  standard_id: string;
  standard_version: string;
  dimension: string;
  sub_indicator: string;
  intent: string;
  source_ref?: string;
  note?: string;
}

export function useCreateClause() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: (body: ClauseCreateBody) => apiPost<ClauseItem>(`${API_BASE}/meta/clauses`, body),
    onSuccess: invalidate,
  });
}

export interface ClauseMappingBody {
  source_ref?: string;
  primary: ClauseIndicatorRef[];
  supporting: ClauseIndicatorRef[];
  note?: string;
}

export function useConfirmClause() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: ({ clauseId, body }: { clauseId: string; body: ClauseMappingBody }) =>
      apiPost<ClauseItem>(`${API_BASE}/meta/clauses/${encodeURIComponent(clauseId)}/confirm`, body),
    onSuccess: invalidate,
  });
}

export function useMapClause() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: ({ clauseId, body }: { clauseId: string; body: ClauseMappingBody }) =>
      apiPost<ClauseItem>(`${API_BASE}/meta/clauses/${encodeURIComponent(clauseId)}/map`, body),
    onSuccess: invalidate,
  });
}

export function useVerifyClause() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: (clauseId: string) =>
      apiPost<ClauseItem>(`${API_BASE}/meta/clauses/${encodeURIComponent(clauseId)}/verify`, {}),
    onSuccess: invalidate,
  });
}

export function useUpdateClause() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: ({
      clauseId,
      body,
    }: {
      clauseId: string;
      body: { dimension?: string; sub_indicator?: string; intent?: string; source_ref?: string | null; note?: string | null };
    }) => apiPost<ClauseItem>(`${API_BASE}/meta/clauses/${encodeURIComponent(clauseId)}/update`, body),
    onSuccess: invalidate,
  });
}

export function useDeprecateClause() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: ({ clauseId, reason }: { clauseId: string; reason: string }) =>
      apiPost<ClauseItem>(`${API_BASE}/meta/clauses/${encodeURIComponent(clauseId)}/deprecate`, { reason }),
    onSuccess: invalidate,
  });
}

export function useImportClauses() {
  const invalidate = useClauseInvalidate();
  return useMutation({
    mutationFn: (content: string) =>
      apiPost<{ inserted: number; skipped: number; errors: Array<{ line: number; message: string }> }>(
        `${API_BASE}/meta/clauses/import`,
        { content },
      ),
    onSuccess: invalidate,
  });
}
