/**
 * 二期数据快照查询（设计 §4.2）。
 *
 * 后端：POST /api/mateval/data/snapshots（上传，mateval:evaluate；高值另需
 * mateval:highvalue）、GET /api/mateval/data/snapshots?dataset_id&modality&page。
 * 样本整包存对象存储，库内只留 key/指纹/列定义；下载地址由详情接口签发。
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_BASE, apiGet, apiPost, apiPostForm, type PageData } from "@/lib/api";

export type SnapshotModality = "text" | "image" | "tabular" | "mixed";

export interface SnapshotField {
  name: string;
  type?: string;
  unit?: string;
  [key: string]: unknown;
}

export interface SnapshotItem {
  snapshot_id: string;
  dataset_id: string;
  dataset_fingerprint?: string;
  modality?: SnapshotModality | string;
  sample_count?: number;
  storage_key?: string;
  storage_fingerprint?: string;
  schema?: SnapshotField[] | null;
  metadata?: Record<string, unknown>;
  created_at?: string;
  download_url?: string;
}

export interface SnapshotUploadBody {
  dataset_id: string;
  modality: SnapshotModality;
  records: Array<Record<string, unknown>>;
  schema?: SnapshotField[] | null;
  metadata?: Record<string, unknown>;
}

export function useSnapshots(query: {
  datasetId?: string;
  modality?: string;
  page?: number;
  pageSize?: number;
}) {
  return useQuery({
    queryKey: ["data-snapshots", query],
    enabled: Boolean(query.datasetId),
    queryFn: () =>
      apiGet<PageData<SnapshotItem>>(`${API_BASE}/data/snapshots`, {
        dataset_id: query.datasetId,
        modality: query.modality,
        page: query.page ?? 1,
        page_size: query.pageSize ?? 20,
      }),
  });
}

export function useCreateSnapshot() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: SnapshotUploadBody) => apiPost<SnapshotItem>(`${API_BASE}/data/snapshots`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["data-snapshots"] });
    },
  });
}

/** DOC 生产端 P2：上传说明文档（docx/pdf）→ 解析为 document_parse 并随快照落库。 */
export interface DocParseDisclosure {
  path?: string;
  dropped_fields?: string[];
  low_confidence_fields?: string[];
  truncated?: boolean;
  input_chars?: number;
  ocr_pages?: number;
  llm_channel?: string;
}

export interface DocParseAndAttachResult extends SnapshotItem {
  producer?: "doc-engine" | "ocr_llm";
  document_parse?: {
    basic?: Record<string, string>;
    content?: Record<string, string>;
  };
  extraction?: DocParseDisclosure;
}

export function useParseAndAttachDoc(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      form.append("dataset_id", datasetId);
      return apiPostForm<DocParseAndAttachResult>(`${API_BASE}/doc/parse-and-attach`, form);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["data-snapshots"] });
    },
  });
}

export function useSnapshot(snapshotId: string | undefined) {
  return useQuery({
    queryKey: ["data-snapshot", snapshotId],
    enabled: Boolean(snapshotId),
    queryFn: () => apiGet<SnapshotItem>(`${API_BASE}/data/snapshots/${encodeURIComponent(snapshotId ?? "")}`),
  });
}
