/**
 * 来源凭证（照原型 trace-credentials.html）。
 *
 * GET  /api/mateval/trace/credentials?subject_id&subject_type&type&revoked&page&page_size
 * POST /api/mateval/trace/credentials/{cred_id}/verify  重算指纹并登记核验结果
 * POST /api/mateval/trace/credentials/{cred_id}/revoke  吊销（需 mateval:trace）
 */
import { BadgeCheck, FileKey2, Plus, Search, ShieldCheck, ShieldOff } from "lucide-react";
import { useState } from "react";
import type { ChangeEvent } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDictLabelMap, useDictItems } from "@/queries/dict";
import {
  useBatchVerifyCredentials,
  useCredentialSummary,
  useCredentials,
  useRegisterCredential,
  useRevokeCredential,
  useVerifyCredential,
} from "@/queries/trace";
import type { CredentialItem } from "@/queries/trace";

const PAGE_SIZE = 15;

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "valid", label: "有效" },
  { value: "expiring", label: "临期" },
  { value: "expired", label: "已过期" },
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
  const [keywordInput, setKeywordInput] = useState("");
  const [registerOpen, setRegisterOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [applied, setApplied] = useState<{ subject: string; type: string; status: string; keyword: string }>({
    subject: "",
    type: "",
    status: "",
    keyword: "",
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
    status: applied.status || undefined,
    keyword: applied.keyword || undefined,
  });
  const summary = useCredentialSummary();
  const verify = useVerifyCredential();
  const revoke = useRevokeCredential();
  const batchVerify = useBatchVerifyCredentials();
  const { can } = usePermissions();

  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const allSelected = rows.length > 0 && rows.every((row) => selected.includes(row.cred_id));

  const applySearch = () => {
    setPage(1);
    setApplied({ subject: subjectInput.trim(), type: typeInput, status: statusInput, keyword: keywordInput.trim() });
  };

  const toggleAll = () => setSelected(allSelected ? [] : rows.map((row) => row.cred_id));
  const toggleOne = (credId: string) =>
    setSelected((prev) => (prev.includes(credId) ? prev.filter((id) => id !== credId) : [...prev, credId]));

  const runBatchVerify = () => {
    if (selected.length === 0) {
      toast.error("请先勾选凭证");
      return;
    }
    batchVerify.mutate(selected, {
      onSuccess: (data) => {
        const failed = data?.failed?.length ?? 0;
        if (failed > 0) {
          toast.error(`核验完成：${(data?.passed ?? []).length} 通过，${failed} 失败`);
        } else {
          toast.success(`已核验 ${data?.checked ?? selected.length} 条凭证`);
        }
        setSelected([]);
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "批量核验失败"),
    });
  };

  const columns: DataColumn<CredentialItem>[] = [
    {
      key: "select",
      header: (
        <input type="checkbox" className="size-3.5" aria-label="全选凭证" checked={allSelected} onChange={toggleAll} />
      ),
      className: "px-3 py-2 align-middle",
      render: (row) => (
        <input
          type="checkbox"
          className="size-3.5"
          aria-label={`选择 ${row.cred_id}`}
          checked={selected.includes(row.cred_id)}
          onChange={() => toggleOne(row.cred_id)}
        />
      ),
    },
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
      render: (row) =>
        can("mateval:trace") ? (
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
        ) : (
          <span className="text-[12px] text-muted-foreground">只读</span>
        ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={FileKey2}
        title="来源凭证"
        subtitle="测评溯源 / 机构资质、仪器检定、文献 DOI 与节点签名的凭证台账"
        actions={
          can("mateval:trace") ? (
            <>
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={batchVerify.isPending || selected.length === 0}
                onClick={runBatchVerify}
              >
                <ShieldCheck />
                {batchVerify.isPending ? "核验中…" : `批量验签${selected.length > 0 ? `（${selected.length}）` : ""}`}
              </button>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setRegisterOpen(true)}>
                <Plus />
                登记凭证
              </button>
            </>
          ) : undefined
        }
      />

      <StatRow>
        <StatCard icon={FileKey2} tone="gray" label="全部凭证" value={summary.data?.all ?? 0} />
        <StatCard icon={BadgeCheck} tone="ok" label="有效" value={summary.data?.valid ?? 0} />
        <StatCard icon={BadgeCheck} tone="warn" label="临期（30 天）" value={summary.data?.expiring ?? 0} />
        <StatCard icon={ShieldOff} tone="err" label="已过期" value={summary.data?.expired ?? 0} />
        <StatCard icon={ShieldOff} tone="gray" label="已吊销" value={summary.data?.revoked ?? 0} />
      </StatRow>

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
                applySearch();
              }
            }}
          />
          <span className="text-[13px] text-muted-foreground">类型：</span>
          <Select ariaLabel="凭证类型" value={typeInput} onChange={setTypeInput} options={typeOptions} width="w-[130px]" />
          <span className="text-[13px] text-muted-foreground">状态：</span>
          <Select ariaLabel="凭证状态" value={statusInput} onChange={setStatusInput} options={STATUS_OPTIONS} width="w-[110px]" />
          <input
            className="input w-[190px]"
            placeholder="凭证号 / 绑定对象 / 签发方"
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") applySearch();
            }}
          />
          <button type="button" className="btn btn-primary h-8" onClick={applySearch}>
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
              setKeywordInput("");
              setPage(1);
              setApplied({ subject: "", type: "", status: "", keyword: "" });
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

      {registerOpen && <RegisterCredentialDialog onClose={() => setRegisterOpen(false)} />}
    </div>
  );
}

const SUBJECT_TYPE_OPTIONS = [
  { value: "dataset", label: "数据集" },
  { value: "node", label: "节点" },
  { value: "org", label: "机构" },
  { value: "instrument", label: "仪器" },
  { value: "literature", label: "文献" },
];

const CRED_TYPE_OPTIONS = [
  { value: "org_qualification", label: "机构资质" },
  { value: "instrument_calibration", label: "仪器检定" },
  { value: "literature_doi", label: "文献 DOI" },
  { value: "node_signature", label: "节点签名" },
];

/** 登记来源凭证（POST /trace/credentials；载荷只存指纹或对象存储地址）。 */
function RegisterCredentialDialog({ onClose }: { onClose: () => void }) {
  const mutation = useRegisterCredential();
  const [form, setForm] = useState({
    subject_type: "dataset",
    subject_id: "",
    type: "literature_doi",
    payload_uri: "",
    payload_fingerprint: "",
    issued_by: "",
    expires_at: "",
  });
  const set = (key: keyof typeof form) => (e: ChangeEvent<HTMLInputElement>) =>
    setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = () => {
    if (!form.subject_id.trim()) return toast.error("请填写绑定对象标识");
    if (form.payload_fingerprint.trim() && !/^sha256:[0-9a-f]{64}$/.test(form.payload_fingerprint.trim())) {
      return toast.error("载荷指纹需为 sha256: 加 64 位小写十六进制");
    }
    mutation.mutate(
      {
        subject_type: form.subject_type as "dataset" | "node" | "org" | "instrument" | "literature",
        subject_id: form.subject_id.trim(),
        type: form.type as "org_qualification" | "instrument_calibration" | "literature_doi" | "node_signature",
        payload_uri: form.payload_uri.trim() || null,
        payload_fingerprint: form.payload_fingerprint.trim() || null,
        issued_by: form.issued_by.trim() || null,
        issued_at: new Date().toISOString(),
        expires_at: form.expires_at ? new Date(form.expires_at).toISOString() : null,
      },
      {
        onSuccess: () => {
          toast.success("凭证已登记");
          onClose();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "登记失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-xl" role="dialog" aria-modal="true" aria-labelledby="dlg-cred-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-cred-title">
            登记来源凭证
          </div>
          <div className="dialog-description">凭证只追加不修改；载荷可只登记指纹与对象存储地址。</div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body space-y-3">
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <div className="label text-[13px]">绑定类型</div>
              <Select
                ariaLabel="绑定类型"
                value={form.subject_type}
                onChange={(v) => setForm((prev) => ({ ...prev, subject_type: v }))}
                options={SUBJECT_TYPE_OPTIONS}
                width="w-full"
              />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">凭证类型</div>
              <Select
                ariaLabel="凭证类型"
                value={form.type}
                onChange={(v) => setForm((prev) => ({ ...prev, type: v }))}
                options={CRED_TYPE_OPTIONS}
                width="w-full"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">绑定对象标识</div>
            <input
              className="input mono"
              placeholder="urn:mat:ds:… / 机构编号 / DOI"
              value={form.subject_id}
              onChange={set("subject_id")}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">载荷地址</div>
            <input
              className="input mono"
              placeholder="s3://…（可选）"
              value={form.payload_uri}
              onChange={set("payload_uri")}
            />
          </div>
          <div className="space-y-1.5">
            <div className="label text-[13px]">载荷指纹</div>
            <input
              className="input mono"
              placeholder="sha256:…（可选）"
              value={form.payload_fingerprint}
              onChange={set("payload_fingerprint")}
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <div className="label text-[13px]">签发方</div>
              <input className="input" placeholder="机构 / 人员（可选）" value={form.issued_by} onChange={set("issued_by")} />
            </div>
            <div className="space-y-1.5">
              <div className="label text-[13px]">有效期至</div>
              <input className="input tabular-nums" type="date" value={form.expires_at} onChange={set("expires_at")} />
            </div>
          </div>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={mutation.isPending} onClick={submit}>
            {mutation.isPending ? "登记中…" : "登记"}
          </button>
        </div>
      </div>
    </div>
  );
}
