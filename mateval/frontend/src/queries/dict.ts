import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, apiPut, apiDelete } from "@/lib/api";

export interface DictTypeEntry {
  type: string;
  label: string;
}

export interface DictItem {
  dict_type: string;
  type_label?: string;
  item_code: string;
  item_label: string;
  parent_code?: string | null;
  sort_no?: number;
  enabled: boolean;
  remark?: string | null;
  updated_at?: string | null;
}

export interface DictItemsData {
  types: DictTypeEntry[];
  items: DictItem[];
  total: number;
}

export function useDictItems(dictType?: string, includeDisabled = false) {
  return useQuery({
    queryKey: ["dict-items", dictType ?? "all", includeDisabled],
    queryFn: () => {
      const params = new URLSearchParams();
      if (dictType) params.set("dict_type", dictType);
      if (includeDisabled) params.set("include_disabled", "true");
      const qs = params.toString();
      return apiGet<DictItemsData>(`${API_BASE}/dict-items${qs ? `?${qs}` : ""}`);
    },
    staleTime: 30_000,
  });
}

/** 字典映射 hook：code → 中文 label；字典未加载时回退显示原 code。 */
export function useDictLabelMap(dictType: string): Map<string, string> {
  const { data } = useDictItems(dictType);
  const map = new Map<string, string>();
  for (const item of data?.items ?? []) map.set(item.item_code, item.item_label);
  return map;
}

export async function createDictItem(body: {
  dict_type: string;
  item_code: string;
  item_label: string;
  sort_no?: number;
  remark?: string;
}) {
  return apiPost<DictItem>(`${API_BASE}/dict-items`, body);
}

export async function updateDictItem(
  dictType: string,
  itemCode: string,
  body: { item_label?: string; sort_no?: number; enabled?: boolean; remark?: string },
) {
  return apiPut<DictItem>(`${API_BASE}/dict-items/${encodeURIComponent(dictType)}/${encodeURIComponent(itemCode)}`, body);
}

export async function deleteDictItem(dictType: string, itemCode: string) {
  return apiDelete(`${API_BASE}/dict-items/${encodeURIComponent(dictType)}/${encodeURIComponent(itemCode)}`);
}

export function useInvalidateDictItems() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["dict-items"] });
}
