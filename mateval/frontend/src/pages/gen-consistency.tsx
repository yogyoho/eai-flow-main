/**
 * P-12 声明—日志—证据一致性核验（原型 p-12-consistency-check.html）。
 *
 * 三栏任一类证据缺失时，结论只能为“证据不足”，不得用两栏一致推断整体一致。
 */
import { CheckCircle2, FileSearch, Link2, Plus, ShieldAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum } from "@/lib/format";
import {
  useConfirmConsistency,
  useConsistencyCheck,
  useConsistencyChecks,
  useCreateConsistency,
} from "@/queries/aiops";
import type { ConsistencyCheck } from "@/queries/aiops";

const PAGE_SIZE = 20;

const VERDICT_INFO: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" | "info" }> = {
  consistent: { label: "一致", tone: "ok" },
  partial: { label: "部分一致", tone: "warn" },
  inconsistent: { label: "不一致", tone: "err" },
  insufficient: { label: "证据不足", tone: "gray" },
};

const EMPTY_DECLARATION = JSON.stringify(
  {
    declaration_id: "decl-2026-11-0288",
    model: "text-to-spectra",
    model_version: "3.2",
    prompt_version: "2.4",
    generated_at: "2026-11-26T16:40:00+08:00",
    batch_size: 340,
    seed: 20261126,
    source: "生成平台 A",
    fingerprint: "sha256:8a02…41f7",
  },
  null,
  2,
);
const EMPTY_LOG = JSON.stringify(
  {
    run_id: "run-9b77c41a",
    model: "text-to-spectra@3.2",
    prompt_version: "2.2",
    output_count: 340,
    seed: 20261126,
    fingerprint: "sha256:2d80…4a71",
  },
  null,
  2,
);
const EMPTY_EVIDENCE = JSON.stringify(
  {
    evidence_uri: "s3://evidence/gen/2026-11-26/",
    file_count: 340,
    fingerprint: "sha256:71ab…0c53",
    signed: true,
  },
  null,
  2,
);

export function GenConsistency() {
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | undefined>();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [datasetInput, setDatasetInput] = useState("");
  const [generationRef, setGenerationRef] = useState("");
  const [declaration, setDeclaration] = useState(EMPTY_DECLARATION);
  const [runLog, setRunLog] = useState(EMPTY_LOG);
  const [evidence, setEvidence] = useState(EMPTY_EVIDENCE);
  const [itemsText, setItemsText] = useState(
    "模型版本 | text-to-spectra@3.2 | text-to-spectra@3.2 | consistent | 版本号完全匹配\n生成条数 | 340 | 340 | consistent | 文件数 = 日志输出数\n提示词版本 | prompt@2.4 | prompt@2.2 | partial | 日志记录为 2.2，声明写 2.4",
  );
  const [verdict, setVerdict] = useState("partial");
  const [note, setNote] = useState("");
  const checks = useConsistencyChecks({ page, pageSize: PAGE_SIZE });
  const detail = useConsistencyCheck(selected);
  const create = useCreateConsistency();
  const confirm = useConfirmConsistency();

  useEffect(() => {
    if (!selected && checks.data?.items?.length) setSelected(checks.data.items?.[0]?.check_id);
  }, [selected, checks.data?.items]);

  const current = detail.data;
  const summary = useMemo(() => {
    const rows = checks.data?.items ?? [];
    return {
      total: checks.data?.total ?? 0,
      confirmed: rows.filter((row) => row.status === "confirmed").length,
      partial: rows.filter((row) => row.verdict === "partial").length,
      insufficient: rows.filter((row) => row.verdict === "insufficient").length,
    };
  }, [checks.data]);

  const doCreate = () => {
    const parsed = parseJsonObjects({ declaration, run_log: runLog, evidence });
    if (!parsed) return;
    const items = itemsText
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [item, declared, observed, rawVerdict, noteText] = line.split("|").map((part) => part.trim());
        const safeVerdict = ["consistent", "partial", "inconsistent", "insufficient"].includes(rawVerdict ?? "")
          ? (rawVerdict as string)
          : "insufficient";
        return {
          item: item ?? "",
          declared: declared ?? null,
          observed: observed ?? null,
          verdict: safeVerdict,
          note: noteText ?? null,
        };
      });
    create.mutate(
      {
        dataset_id: datasetInput.trim() || null,
        generation_ref: generationRef.trim() || null,
        declaration: parsed.declaration,
        run_log: parsed.run_log,
        evidence: parsed.evidence,
        items,
        verdict,
        note: note.trim() || null,
      },
      {
        onSuccess: (data) => {
          toast.success("核验记录已写入");
          setSelected(data.check_id);
          setDialogOpen(false);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "写入失败"),
      },
    );
  };

  const doConfirm = () => {
    if (!current) return;
    confirm.mutate(current.check_id, {
      onSuccess: () => toast.success("结论已确认"),
      onError: (error) => toast.error(error instanceof Error ? error.message : "确认失败"),
    });
  };

  const columns: DataColumn<ConsistencyCheck>[] = [
    {
      key: "check",
      header: "核验",
      render: (row) => (
        <button type="button" className="text-left" onClick={() => setSelected(row.check_id)}>
          <div className="mono text-[12px] font-medium">{row.check_id}</div>
          <div className="truncate text-[10px] text-muted-foreground">{row.generation_ref ?? row.dataset_id ?? "—"}</div>
        </button>
      ),
    },
    {
      key: "verdict",
      header: "结论",
      render: (row) => <Pill tone={(VERDICT_INFO[row.verdict] ?? { tone: "gray" }).tone}>{VERDICT_INFO[row.verdict]?.label ?? row.verdict}</Pill>,
    },
    { key: "status", header: "状态", render: (row) => <Pill tone={row.status === "confirmed" ? "ok" : "warn"}>{row.status === "confirmed" ? "已确认" : "待确认"}</Pill> },
    { key: "time", header: "时间", render: (row) => fmtDateTime(row.created_at) },
  ];

  const itemColumns: DataColumn<ConsistencyCheck["items"][number]>[] = [
    { key: "item", header: "核验项", render: (row) => row.item },
    { key: "declared", header: "声明值", render: (row) => <span className="mono text-[11px]">{row.declared ?? "—"}</span> },
    { key: "observed", header: "日志 / 证据值", render: (row) => <span className="mono text-[11px]">{row.observed ?? "—"}</span> },
    {
      key: "verdict",
      header: "判定",
      render: (row) => <Pill tone={(VERDICT_INFO[row.verdict] ?? { tone: "gray" }).tone}>{VERDICT_INFO[row.verdict]?.label ?? row.verdict}</Pill>,
    },
    { key: "note", header: "说明", render: (row) => <span className="block max-w-[320px] truncate" title={row.note ?? ""}>{row.note ?? "—"}</span> },
  ];

  const complete = Boolean(current?.declaration && Object.keys(current.declaration).length) &&
    Boolean(current?.run_log && Object.keys(current.run_log).length) &&
    Boolean(current?.evidence && Object.keys(current.evidence).length);

  return (
    <div className="p-5">
      <PageHeader
        icon={Link2}
        title="声明—日志—证据一致性核验"
        extras={<Pill tone="gray">P-12</Pill>}
        subtitle="AI 合成鉴定 / 一致性核验 · 三栏互证；任一类缺失时只能判“证据不足”"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => toast.info("导出内容包含三栏证据摘要与分项判定")}>
              导出
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialogOpen(true)}>
              <Plus />
              发起核验
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={Link2} tone="main" label="核验记录" value={fmtNum(summary.total)} />
        <StatCard icon={CheckCircle2} tone="ok" label="已确认" value={fmtNum(summary.confirmed)} />
        <StatCard icon={ShieldAlert} tone="warn" label="部分一致" value={fmtNum(summary.partial)} />
        <StatCard icon={FileSearch} tone="gray" label="证据不足" value={fmtNum(summary.insufficient)} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">核验记录</div>
          <DataTable
            columns={columns}
            rows={checks.data?.items ?? []}
            loading={checks.isLoading}
            rowKey={(row) => row.check_id}
            empty={<EmptyState icon={Link2} title="暂无核验" hint="发起核验并写入声明、日志、证据三栏" />}
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={checks.data?.total ?? 0} onPageChange={setPage} />}
          />
        </div>

        <div className="space-y-4">
          <div className="rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">齐备度</span>
              <Pill tone={complete ? "ok" : "err"}>{current ? (complete ? "3 / 3" : "证据不齐") : "—"}</Pill>
              <span className="flex-1" />
              {current && <Pill tone={(VERDICT_INFO[current.verdict] ?? { tone: "gray" }).tone}>{VERDICT_INFO[current.verdict]?.label ?? current.verdict}</Pill>}
            </div>
            {!current ? (
              <EmptyState icon={Link2} title="请选择核验记录" hint="从左侧选择或发起核验" />
            ) : (
              <div className="grid gap-3 p-4 lg:grid-cols-3">
                <EvidenceCard title="1 生成声明" data={current.declaration} />
                <EvidenceCard title="2 运行日志" data={current.run_log} />
                <EvidenceCard title="3 原始证据" data={current.evidence} />
              </div>
            )}
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">分项一致性判定</span>
              <span className="text-[11px] text-muted-foreground">声明值 vs 日志 / 证据值</span>
              <span className="flex-1" />
              {current && <Pill tone={(VERDICT_INFO[current.verdict] ?? { tone: "gray" }).tone}>{VERDICT_INFO[current.verdict]?.label ?? current.verdict}</Pill>}
            </div>
            <DataTable
              columns={itemColumns}
              rows={current?.items ?? []}
              loading={detail.isLoading}
              rowKey={(row, index) => `${row.item}-${index}`}
              empty={<EmptyState icon={Link2} title="暂无分项" hint="发起核验时按“项 | 声明值 | 日志值 | 判定 | 说明”逐行填写" />}
            />
          </div>

          <div className="rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">核验结论</span>
              <span className="flex-1" />
              <button type="button" className="btn btn-primary btn-sm" disabled={!current || current.status === "confirmed" || confirm.isPending} onClick={doConfirm}>
                {current?.status === "confirmed" ? "已确认" : confirm.isPending ? "确认中…" : "确认结论"}
              </button>
            </div>
            <div className="space-y-2 p-4 text-[12px]">
              <div className="text-muted-foreground">{current?.note || "未填写结论说明"}</div>
              <div className="rounded-md bg-gray-25 px-2 py-1.5 text-[11px] text-muted-foreground">
                “部分一致”将作为 AIU 维度扣分依据；结论变更后不会自动重算报告，需在报告页发起复算。
              </div>
            </div>
          </div>
        </div>
      </div>

      {dialogOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">发起一致性核验</div>
            <div className="grid gap-3 p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-[12px]">数据集 ID<input className="input mt-1 w-full" value={datasetInput} onChange={(e) => setDatasetInput(e.target.value)} placeholder="urn:mat:ds:steel:0042" /></label>
                <label className="text-[12px]">生成记录<input className="input mt-1 w-full" value={generationRef} onChange={(e) => setGenerationRef(e.target.value)} placeholder="gen-2026-12-0034" /></label>
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <JsonField label="生成声明 JSON" value={declaration} onChange={setDeclaration} />
                <JsonField label="运行日志 JSON" value={runLog} onChange={setRunLog} />
                <JsonField label="原始证据 JSON" value={evidence} onChange={setEvidence} />
              </div>
              <label className="text-[12px]">
                分项判定（每行：核验项 | 声明值 | 日志值 | 判定 | 说明）
                <textarea className="input mt-1 min-h-[96px] w-full font-mono text-[11px]" value={itemsText} onChange={(e) => setItemsText(e.target.value)} />
              </label>
              <div className="grid gap-3 sm:grid-cols-[180px_minmax(0,1fr)]">
                <label className="text-[12px]">综合结论
                  <select className="input mt-1 h-8 w-full" value={verdict} onChange={(e) => setVerdict(e.target.value)}>
                    <option value="consistent">一致</option>
                    <option value="partial">部分一致</option>
                    <option value="inconsistent">不一致</option>
                    <option value="insufficient">证据不足</option>
                  </select>
                </label>
                <label className="text-[12px]">结论说明<input className="input mt-1 w-full" value={note} onChange={(e) => setNote(e.target.value)} /></label>
              </div>
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setDialogOpen(false)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={create.isPending} onClick={doCreate}>{create.isPending ? "写入中…" : "写入核验记录"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function EvidenceCard({ title, data }: { title: string; data: Record<string, unknown> }) {
  const empty = !data || Object.keys(data).length === 0;
  return (
    <div className="rounded-lg border border-border">
      <div className="flex items-center justify-between border-b border-border px-3 py-2 text-[12px] font-semibold">
        <span>{title}</span>
        <Pill tone={empty ? "err" : "ok"}>{empty ? "缺失" : "已提交"}</Pill>
      </div>
      <pre className="max-h-[220px] overflow-auto p-3 text-[10.5px] leading-relaxed text-gray-700">{empty ? "未提供" : JSON.stringify(data, null, 2)}</pre>
    </div>
  );
}

function JsonField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="text-[12px]">
      {label}
      <textarea className="input mt-1 min-h-[160px] w-full font-mono text-[10.5px]" value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

function parseJsonObjects(input: { declaration: string; run_log: string; evidence: string }):
  | { declaration: Record<string, unknown>; run_log: Record<string, unknown>; evidence: Record<string, unknown> }
  | null {
  try {
    return {
      declaration: JSON.parse(input.declaration) as Record<string, unknown>,
      run_log: JSON.parse(input.run_log) as Record<string, unknown>,
      evidence: JSON.parse(input.evidence) as Record<string, unknown>,
    };
  } catch {
    toast.error("声明 / 日志 / 证据必须是合法 JSON");
    return null;
  }
}
