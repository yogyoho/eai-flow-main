/**
 * P-29 考核指标查询。
 *
 * GET /api/mateval/ops/metrics/acceptance?from&to
 * GET /api/mateval/ops/metrics/daily?metric_key&from&to
 * POST /api/mateval/ops/metrics/snapshot
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost } from "@/lib/api";

export interface AcceptanceCard {
  metric_key: string;
  label: string;
  direction: "gte" | "lte";
  target: number | null;
  confirmed: boolean;
  unit: string;
  definition: string;
  note?: string | null;
  value: number | null;
  numerator: number;
  denominator: number;
  status: "met" | "missed" | "na" | "pending_source" | "no_target";
  source_sql?: string | null;
}

export interface AcceptanceData {
  window: { from: string; to: string };
  scope_type: string;
  scope_id: string;
  cards: AcceptanceCard[];
  met: number;
  missed: number;
  pending: number;
  disclaimer: string;
}

export interface DailyMetric {
  metric_date: string;
  metric_key: string;
  value: number | null;
  target: number | null;
  numerator?: number | null;
  denominator?: number | null;
  computed_at?: string | null;
}

export function useAcceptance(windowFrom?: string, windowTo?: string) {
  return useQuery({
    queryKey: ["acceptance-metrics", windowFrom, windowTo],
    queryFn: () =>
      apiGet<AcceptanceData>(`${API_BASE}/ops/metrics/acceptance`, {
        from: windowFrom,
        to: windowTo,
      }),
  });
}

export function useDailyMetrics(windowFrom?: string, windowTo?: string, metricKey?: string) {
  return useQuery({
    queryKey: ["metric-daily", windowFrom, windowTo, metricKey],
    queryFn: () =>
      apiGet<DailyMetric[]>(`${API_BASE}/ops/metrics/daily`, {
        from: windowFrom,
        to: windowTo,
        metric_key: metricKey,
      }),
  });
}

export function useSnapshotMetrics() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<{ metric_date: string; inserted: number }>(`${API_BASE}/ops/metrics/snapshot`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["metric-daily"] });
      void qc.invalidateQueries({ queryKey: ["acceptance-metrics"] });
    },
  });
}
