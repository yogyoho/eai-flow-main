/**
 * 来源凭证（照原型 trace-credentials.html）。
 *
 * GET  /api/mateval/trace/credentials?subject_id&subject_type&type&revoked&page&page_size
 * POST /api/mateval/trace/credentials/{cred_id}/verify  重算指纹并登记核验结果
 * POST /api/mateval/trace/credentials/{cred_id}/revoke  吊销（需 mateval:trace）
 */
import { BadgeCheck, FileKey2, Search, ShieldOff } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtDateTime } from "@/lib/format";
import { useDictLabelMap, useDictItems } from "@/queries/dict";
import { useCredentials, useRevokeCredential, useVerifyCredential } from "@/queries/trace";
import type { CredentialItem } from "@/queries/trace";

const PAGE_SIZE = 15;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "valid", label: "有效" },
  { value: "revoked", label: "已吊销" },
];

function credentialStatus(row: CredentialItem): { label: string; tone: "ok" | "err" | "warn" } {
  if (row.revoked) return { label: "已吊销", tone: "err" };
  if (row.expires_at && new Date(row.expires_at).getTime() < Date.now()) return { label: "已过期", tone: "warn" };
  return { label: "有效", tone: "ok" };
}

export function TraceCredentials() {
  const [page, setPage] = useState(1);
  const [subjectInput, setSubjectInput] = useState("");
  const [typeInput, setTypeInput] = useState("");
  const [statusInput, setStatusInput] = useState("");
  const [applied, setApplied] = useState<{ subject: string; type: string; status: string }>({
    subject: "",
    type: "",
    status: "",
  });

  const typeLabels = useDictLabelMap("cred_type");
  const typeDict = useDictItems("cred_type");
  const typeOptions = [
    { value: "", label: "全部类型" },
    ...(typeDict.data?.items ?? []).map((item) => ({ value: item.item_code, label: item.item_label })),
  ];

  const query = useCredentials({
    page,
    pageSize: PAGE_SIZE,
    subjectId: applied.subject || undefined,
    type: applied.type || undefined,
    revoked: applied.status === "" ? undefined : applied.status === "revoked",
  });
  const verify = useVerifyCredential();
  const revoke = useRevokeCredential();

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const columns: DataColumn<CredentialItem>[] = [
    {
      key: "cred",
      header: "凭证编号",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => <div className="mono max-w-[260px] break-all text-[12px]">{row.cred_id}</div>,
    },
    {
      key: "type",
      header: "类型",
      render: (row) => <Pill tone="gray">{typeLabels.get(row.type ?? "") ?? row.type ?? "—"}</Pill>,
    },
    {
      key: "subject",
      header: "绑定对象",
      className: "px-3 py-2 align-middle whitespace-normal",
      render: (row) => (
        <div className="min-w-[200px] max-w-[300px]">
          <div className="text-[12px] text-muted-foreground">{row.subject_type ?? "—"}</div>
          <div className="mono break-all text-[12px]">{row.subject_id ?? "—"}</div>
        </div>
      ),
    },
    {
      key: "issuer",
      header: "签发方",
      render: (row) => <span className="text-[12px]">{row.issued_by ?? "—"}</span>,
    },
    {
      key: "issued",
      header: "签发时间",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.issued_at),
    },
    {
      key: "expires",
      header: "有效期至",
      className: "px-3 py-2 tabular-nums",
      render: (row) => fmtDateTime(row.expires_at),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => {
        const info = credentialStatus(row);
        return <Pill tone={info.tone}>{info.label}</Pill>;
      },
    },
    {
      key: "proof",
      header: "存证",
      render: (row) =>
        row.proof_seq !== null && row.proof_seq !== undefined ? (
          <span className="tabular-nums text-[12px]">#{row.proof_seq}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
    {
      key: "actions",
      header: "操作",
      headerClassName: "sticky right-0 z-20 bg-gray-25 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]",
      className:
        "sticky right-0 z-10 bg-card px-3 py-2 shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25",
      render: (row) => (
        <div className="flex items-center justify-end gap-0.5">
          <button
            type="button"
            className="btn btn-ghost btn-text"
            disabled={verify.isPending}
            onClick={() =>
              verify.mutate(row.cred_id, {
                onSuccess: () => toast.success("凭证核验完成"),
                onError: (error) => toast.error(error instanceof Error ? error.message : "核验失败"),
              })
            }
          >
            <BadgeCheck className="size-3.5" />
            核验
          </button>
          {!row.revoked && (
            <button
              type="button"
              className="btn btn-ghost btn-text text-error-600"
              onClick={() => {
                const reason = window.prompt("吊销原因（将写入审计）", "");
                if (!reason?.trim()) return;
                revoke.mutate(
                  { credId: row.cred_id, reason: reason.trim() },
                  {
                    onSuccess: () => toast.success("凭证已吊销"),
                    onError: (error) => toast.error(error instanceof Error ? error.message : "吊销失败"),
                  },
                );
              }}
            >
              <ShieldOff className="size-3.5" />
              吊销
            </button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={FileKey2}
        title="来源凭证"
        subtitle="测评溯源 / 机构资质、仪器检定、文献 DOI 与节点签名的凭证台账"
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">绑定对象：</span>
          <input
            className="input w-[260px]"
            placeholder="数据集 / 报告标识"
            value={subjectInput}
            onChange={(e) => setSubjectInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(1);
                setApplied({ subject: subjectInput.trim(), type: typeInput, status: statusInput });
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">类型：</span>
          <Select ariaLabel="凭证类型" value={typeInput} onChange={setTypeInput} options={typeOptions} width="w-[130px]" />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="凭证状态" value={statusInput} onChange={setStatusInput} options={STATUS_OPTIONS} width="w-[110px]" />
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setPage(1);
              setApplied({ subject: subjectInput.trim(), type: typeInput, status: statusInput });
            }}
          >
            <Search className="size-3.5" />
            查询
          </button>
          <button
            type="button"
            className="btn btn-outline h-8"
            onClick={() => {
              setSubjectInput("");
              setTypeInput("");
              setStatusInput("");
              setPage(1);
              setApplied({ subject: "", type: "", status: "" });
            }}
          >
            重置
          </button>
        </div>
        <div className="mt-2 text-[11px] text-muted-foreground">
          凭证只追加不修改；核验会重算载荷指纹并记录 last_verify，吊销后不可恢复。
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <div className="text-[13px] font-semibold">凭证台账</div>
          <span className="text-[12px] text-muted-foreground">共 {total} 条</span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={query.isLoading}
          rowKey={(row) => row.cred_id}
          empty={
            query.isError ? (
              <EmptyState
                icon={FileKey2}
                title="凭证加载失败"
                hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
              />
            ) : (
              <EmptyState icon={FileKey2} title="暂无凭证" hint="节点登记凭证或在数据集详情上报来源凭证后在此展示" />
            )
          }
          footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={total} onPageChange={setPage} />}
        />
      </div>
    </div>
  );
}
