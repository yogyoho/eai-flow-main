/**
 * P-08 划分配置与泄漏校验（原型 p-08-split-config.html）。
 *
 * 组分布矩阵按 group_key × split_type 展示；任一组跨集即阻止冻结。
 */
import { AlertTriangle, CheckCircle2, FlaskConical, Grid3X3, Lock, RefreshCw, Shuffle, Wand2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum, fmtPercent1 } from "@/lib/format";
import {
  useCheckSplit,
  useFreezeSplit,
  useGenerateSplit,
  useMoveSplitGroup,
  useSplit,
  useSplits,
} from "@/queries/aiops";
import type { SplitItem } from "@/queries/aiops";

const CORPUS_ID = "corpus-sem-2026Q4";
const PAGE_SIZE = 20;

type MatrixRow = Record<string, string | number>;

const STATUS_INFO: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" | "info" }> = {
  draft: { label: "待校验", tone: "warn" },
  checked: { label: "校验通过", tone: "info" },
  frozen: { label: "已冻结", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
};

export function GenSplits() {
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | undefined>();
  const [generateOpen, setGenerateOpen] = useState(false);
  const [freezeOpen, setFreezeOpen] = useState(false);
  const [proofNo, setProofNo] = useState("");
  const [ratios, setRatios] = useState({ train: 0.7, calib: 0.15, test: 0.15 });
  const [seed, setSeed] = useState("20261215");
  const [minPerStratum, setMinPerStratum] = useState(30);
  const [groupKeys, setGroupKeys] = useState("label,batch,source");
  const splits = useSplits({ corpusId: CORPUS_ID, page, pageSize: PAGE_SIZE });
  const detail = useSplit(selected);
  const generate = useGenerateSplit();
  const check = useCheckSplit();
  const freeze = useFreezeSplit();
  const move = useMoveSplitGroup();

  useEffect(() => {
    if (!selected && splits.data?.items?.length) setSelected(splits.data.items?.[0]?.split_id);
  }, [selected, splits.data?.items]);

  const current = detail.data;
  const result = current?.check_result ?? {};
  const total = result.total ?? current?.sample_count ?? 0;
  const dist = result.distribution ?? {};
  const violations = result.violations ?? [];
  const smallGroups = result.small_groups ?? [];

  const matrixRows = useMemo<MatrixRow[]>(() => current?.matrix ?? [], [current?.matrix]);

  const statusInfo = STATUS_INFO[current?.status ?? ""] ?? { label: current?.status ?? "—", tone: "gray" as const };

  const doGenerate = () => {
    const sum = ratios.train + ratios.calib + ratios.test;
    if (Math.abs(sum - 1) > 0.001) {
      toast.error("划分比例之和必须为 1.00");
      return;
    }
    generate.mutate(
      {
        corpus_id: CORPUS_ID,
        group_keys: groupKeys.split(",").map((item) => item.trim()).filter(Boolean),
        ratios,
        seed,
        min_per_stratum: minPerStratum,
      },
      {
        onSuccess: (data) => {
          toast.success(`已生成划分 v${data.version}`);
          setSelected(data.split_id);
          setGenerateOpen(false);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "生成失败"),
      },
    );
  };

  const doCheck = () => {
    if (!current) return;
    check.mutate(current.split_id, {
      onSuccess: (data) => {
        const count = data.check_result?.violation_count ?? 0;
        toast[count > 0 ? "warning" : "success"](count > 0 ? `发现 ${count} 组跨集违规` : "泄漏校验通过");
      },
      onError: (error) => toast.error(error instanceof Error ? error.message : "校验失败"),
    });
  };

  const doFreeze = () => {
    if (!current) return;
    if (!proofNo.trim()) {
      toast.error("请填写泄漏校验证明号");
      return;
    }
    freeze.mutate(
      { splitId: current.split_id, proofNo: proofNo.trim() },
      {
        onSuccess: () => {
          toast.success("划分已冻结");
          setFreezeOpen(false);
          setProofNo("");
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "冻结失败"),
      },
    );
  };

  const doMove = (groupKey: string) => {
    if (!current) return;
    move.mutate(
      { splitId: current.split_id, groupKey, target: "train", proofNo: proofNo.trim() || undefined },
      {
        onSuccess: (data) => {
          toast.success(`已整组迁回 train，新版本 v${data.version}`);
          setSelected(data.split_id);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "迁移失败"),
      },
    );
  };

  const listColumns: DataColumn<SplitItem>[] = [
    {
      key: "split",
      header: "划分版本",
      render: (row) => (
        <button type="button" className="text-left" onClick={() => setSelected(row.split_id)}>
          <div className="mono text-[12px] font-medium">{row.split_id}</div>
          <div className="text-[10px] text-muted-foreground">v{row.version} · {fmtDateTime(row.created_at)}</div>
        </button>
      ),
    },
    { key: "samples", header: "样本数", render: (row) => <span className="tabular-nums">{fmtNum(row.sample_count)}</span> },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={(STATUS_INFO[row.status] ?? { tone: "gray" }).tone}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>,
    },
    {
      key: "check",
      header: "泄漏校验",
      render: (row) => {
        const count = row.check_result?.violation_count ?? 0;
        return count > 0 ? <Pill tone="err">{count} 组违规</Pill> : <Pill tone="ok">通过</Pill>;
      },
    },
    { key: "frozen", header: "冻结证明", render: (row) => <span className="mono text-[11px]">{row.proof_no ?? "—"}</span> },
  ];

  const matrixColumns: DataColumn<MatrixRow>[] = [
    { key: "group", header: "group_key", render: (row) => <span className="mono text-[11px]">{String(row.group_key)}</span> },
    ...(["train", "calib", "test"] as const).map((type) => ({
      key: type,
      header: type,
      render: (row: MatrixRow) => <span className="tabular-nums">{fmtNum(Number(row[type] ?? 0))}</span>,
    })),
    {
      key: "check",
      header: "校验",
      render: (row) => {
        const count = ["train", "calib", "test"].filter((type) => Number(row[type] ?? 0) > 0).length;
        if (count > 1) return <Pill tone="err">跨集违规</Pill>;
        const sum = ["train", "calib", "test"].reduce((acc, type) => acc + Number(row[type] ?? 0), 0);
        if (sum < (current?.min_per_stratum ?? 30)) return <Pill tone="warn">样本不足</Pill>;
        return <Pill tone="ok">合规</Pill>;
      },
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Grid3X3}
        title="划分配置与泄漏校验"
        extras={<Pill tone="gray">P-08</Pill>}
        subtitle={`AI 合成鉴定 / 样本库 ${CORPUS_ID} · 防同源泄漏从事后门控前移为划分时硬阻断`}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setGenerateOpen(true)}>
              <Wand2 />
              生成划分
            </button>
            <button type="button" className="btn btn-outline btn-sm" disabled={!current || check.isPending} onClick={doCheck}>
              <RefreshCw />
              {check.isPending ? "校验中…" : "泄漏校验"}
            </button>
            <button type="button" className="btn btn-primary btn-sm" disabled={!current || current.status === "frozen"} onClick={() => setFreezeOpen(true)}>
              <Lock />
              冻结
            </button>
          </>
        }
      />

      {violations.length > 0 && (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-error-200 bg-error-50 px-3 py-2 text-[12px] text-error-700">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>
            冻结被阻断：检测到 {violations.length} 组跨集违规（涉及 {result.violation_samples ?? 0} 条样本），必须整组迁回后才能冻结。
            冻结后本样本库所有写接口返回 409。
          </span>
        </div>
      )}

      <StatRow>
        <StatCard icon={Grid3X3} tone="main" label="样本总数" value={fmtNum(total)} />
        <StatCard icon={CheckCircle2} tone="ok" label="train" value={`${fmtNum(dist.train ?? 0)} · ${fmtPercent1(total ? (dist.train ?? 0) / total : null)}`} />
        <StatCard icon={Shuffle} tone="info" label="calib / test" value={`${fmtNum(dist.calib)} / ${fmtNum(dist.test)}`} />
        <StatCard icon={AlertTriangle} tone={violations.length ? "err" : "ok"} label="跨集违规" value={`${violations.length} 组`} />
        <StatCard icon={FlaskConical} tone={smallGroups.length ? "warn" : "gray"} label="样本不足 30" value={`${smallGroups.length} 组`} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">划分版本</div>
          <DataTable
            columns={listColumns}
            rows={splits.data?.items ?? []}
            loading={splits.isLoading}
            rowKey={(row) => row.split_id}
            empty={<EmptyState icon={Grid3X3} title="暂无划分" hint="先导入样本库，再生成划分" />}
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={splits.data?.total ?? 0} onPageChange={setPage} />}
          />
        </div>

        <div className="space-y-4">
          <div className="rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">当前划分</span>
              {current && <Pill tone="gray">{current.split_id}</Pill>}
              {current && <Pill tone={statusInfo.tone}>{statusInfo.label}</Pill>}
              <span className="flex-1" />
              {current?.frozen_at && <span className="text-[11px] text-muted-foreground">冻结于 {fmtDateTime(current.frozen_at)}</span>}
            </div>
            {!current ? (
              <EmptyState icon={Grid3X3} title="请选择划分版本" hint="从左侧选择或生成新划分" />
            ) : (
              <div className="grid gap-3 p-4 text-[12px] sm:grid-cols-4">
                <Meta label="样本数" value={fmtNum(current.sample_count)} />
                <Meta label="排除受限" value={fmtNum(current.excluded_restricted)} />
                <Meta label="合并重复指纹" value={fmtNum(current.merged_duplicates)} />
                <Meta label="min_per_stratum" value={fmtNum(current.min_per_stratum)} />
                <Meta label="随机种子" value={current.seed ?? "—"} />
                <Meta label="分层维度" value={(current.group_keys ?? []).join(" / ") || "—"} />
                <Meta label="证明号" value={current.proof_no ?? "—"} />
                <Meta label="比例" value={`${current.ratios.train ?? 0} / ${current.ratios.calib ?? 0} / ${current.ratios.test ?? 0}`} />
              </div>
            )}
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">组分布矩阵</span>
              <span className="text-[11px] text-muted-foreground">group_key × split_type</span>
              <span className="flex-1" />
              <Pill tone={violations.length ? "err" : "ok"}>{violations.length ? `${violations.length} 组违规` : "无跨集违规"}</Pill>
            </div>
            <DataTable
              columns={matrixColumns}
              rows={matrixRows}
              loading={detail.isLoading}
              rowKey={(row) => String(row.group_key)}
              empty={<EmptyState icon={Grid3X3} title="暂无组分布" hint="生成划分后展示每个 group_key 的分布" />}
            />
          </div>

          <div className="rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">违规清单</span>
              <Pill tone={violations.length ? "err" : "ok"}>{violations.length} 组</Pill>
              <span className="flex-1" />
              <span className="text-[11px] text-muted-foreground">仅允许整组迁移，禁止单样本跨集</span>
            </div>
            <div className="divide-y divide-border">
              {violations.length === 0 ? (
                <div className="px-4 py-4 text-[12px] text-muted-foreground">无跨集违规；样本不足组可在冻结时注明例外。</div>
              ) : (
                violations.map((item) => (
                  <div key={item.group_key} className="flex flex-wrap items-center gap-2 px-4 py-2 text-[12px]">
                    <span className="mono min-w-0 flex-1 truncate">{item.group_key}</span>
                    <span className="text-muted-foreground">
                      {Object.entries(item.distribution).map(([type, count]) => `${type} ${count}`).join(" / ")}
                    </span>
                    <span className="tabular-nums">{item.samples} 条</span>
                    <button type="button" className="btn btn-outline btn-sm" disabled={move.isPending} onClick={() => doMove(item.group_key)}>
                      迁回 train
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>

      {generateOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">生成划分</div>
            <div className="grid gap-3 p-4 sm:grid-cols-3">
              <label className="text-[12px]">train<input className="input mt-1 w-full" type="number" step="0.01" value={ratios.train} onChange={(e) => setRatios((prev) => ({ ...prev, train: Number(e.target.value) }))} /></label>
              <label className="text-[12px]">calib<input className="input mt-1 w-full" type="number" step="0.01" value={ratios.calib} onChange={(e) => setRatios((prev) => ({ ...prev, calib: Number(e.target.value) }))} /></label>
              <label className="text-[12px]">test<input className="input mt-1 w-full" type="number" step="0.01" value={ratios.test} onChange={(e) => setRatios((prev) => ({ ...prev, test: Number(e.target.value) }))} /></label>
              <label className="text-[12px] sm:col-span-2">分层维度（逗号分隔）<input className="input mt-1 w-full" value={groupKeys} onChange={(e) => setGroupKeys(e.target.value)} /></label>
              <label className="text-[12px]">min_per_stratum<input className="input mt-1 w-full" type="number" value={minPerStratum} onChange={(e) => setMinPerStratum(Number(e.target.value))} /></label>
              <label className="text-[12px] sm:col-span-3">随机种子<input className="input mt-1 w-full" value={seed} onChange={(e) => setSeed(e.target.value)} /></label>
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setGenerateOpen(false)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={generate.isPending} onClick={doGenerate}>{generate.isPending ? "生成中…" : "生成"}</button>
            </div>
          </div>
        </div>
      )}

      {freezeOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-md rounded-xl border border-border bg-card shadow-xl">
            <div className="border-b border-border px-4 py-3 text-[13px] font-semibold">冻结划分</div>
            <div className="space-y-3 p-4 text-[12px]">
              <p className="text-muted-foreground">冻结后本样本库所有写接口返回 409；下游只读冻结版本。</p>
              <label>泄漏校验证明号 *<input className="input mt-1 w-full" value={proofNo} onChange={(e) => setProofNo(e.target.value)} placeholder="LV-2026-12-15-003" /></label>
              {violations.length > 0 && <div className="rounded-md bg-error-50 px-2 py-1.5 text-error-700">仍有 {violations.length} 组跨集违规，冻结会被服务端拒绝。</div>}
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setFreezeOpen(false)}>取消</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={freeze.isPending} onClick={doFreeze}>{freeze.isPending ? "冻结中…" : "确认冻结"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return <div><div className="text-[10px] text-muted-foreground">{label}</div><div className="truncate font-medium">{value}</div></div>;
}
