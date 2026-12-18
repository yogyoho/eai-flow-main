/**
 * P-14 泛化与鲁棒性报告（原型 p-14-robustness.html）。
 *
 * 干扰矩阵、噪声退化曲线、跨来源泛化与覆盖缺口；结论未确认不得对外引用。
 */
import { Activity, AlertTriangle, CheckCircle2, Download, FlaskConical, RefreshCw, TrendingDown } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable, TablePagination } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtPercent1, fmtScore } from "@/lib/format";
import {
  useConfirmRobustness,
  useCreateRobustness,
  useRobustnessReport,
  useRobustnessReports,
} from "@/queries/aiops";
import type { RobustnessReport, RobustnessRow } from "@/queries/aiops";

const PAGE_SIZE = 20;

const STATUS_INFO: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" | "info" }> = {
  draft: { label: "待确认", tone: "warn" },
  confirmed: { label: "已确认", tone: "ok" },
  coverage_incomplete: { label: "覆盖不完整", tone: "info" },
};

const ROW_STATUS: Record<string, { label: string; tone: "ok" | "warn" | "err" | "gray" }> = {
  stable: { label: "稳定", tone: "ok" },
  degraded: { label: "退化", tone: "warn" },
  severe: { label: "严重", tone: "err" },
  uncovered: { label: "未覆盖", tone: "gray" },
};

export function Robustness() {
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | undefined>();
  const reports = useRobustnessReports({ page, pageSize: PAGE_SIZE });
  const detail = useRobustnessReport(selected);
  const confirm = useConfirmRobustness();
  const create = useCreateRobustness();

  useEffect(() => {
    if (!selected && reports.data?.items?.length) setSelected(reports.data.items?.[0]?.report_id);
  }, [selected, reports.data?.items]);

  const current = detail.data;
  const rows = current?.rows ?? [];
  const baseline = current?.baseline_auc ?? null;
  const covered = current?.coverage?.covered ?? rows.filter((row) => row.auc != null).length;
  const total = current?.coverage?.total ?? rows.length;
  const gaps = current?.coverage?.gaps ?? rows.filter((row) => row.auc == null).map((row) => row.perturbation);

  const columns: DataColumn<RobustnessReport>[] = [
    {
      key: "report",
      header: "报告",
      render: (row) => (
        <button type="button" className="text-left" onClick={() => setSelected(row.report_id)}>
          <div className="mono text-[12px] font-medium">{row.report_id}</div>
          <div className="truncate text-[10px] text-muted-foreground">{row.model_ref}</div>
        </button>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (row) => <Pill tone={(STATUS_INFO[row.status] ?? { tone: "gray" }).tone}>{STATUS_INFO[row.status]?.label ?? row.status}</Pill>,
    },
    { key: "auc", header: "AUC", render: (row) => <span className="tabular-nums">{fmtScore(row.baseline_auc)}</span> },
    { key: "time", header: "生成", render: (row) => fmtDateTime(row.generated_at) },
  ];

  const matrixColumns: DataColumn<RobustnessRow>[] = [
    { key: "perturbation", header: "扰动", render: (row) => row.perturbation },
    { key: "strength", header: "强度", render: (row) => <span className="mono text-[11px]">{row.strength ?? "—"}</span> },
    { key: "auc", header: "AUC", render: (row) => <span className="tabular-nums">{fmtScore(row.auc)}</span> },
    { key: "f1", header: "F1", render: (row) => <span className="tabular-nums">{fmtScore(row.f1)}</span> },
    { key: "accuracy", header: "准确率", render: (row) => <span className="tabular-nums">{fmtScore(row.accuracy)}</span> },
    {
      key: "delta",
      header: "Δ AUC",
      render: (row) => {
        const delta = row.auc != null && baseline != null ? row.auc - baseline : null;
        return <span className={`tabular-nums ${delta != null && delta < -0.1 ? "font-semibold text-error-700" : ""}`}>{delta == null ? "—" : delta.toFixed(3)}</span>;
      },
    },
    {
      key: "status",
      header: "判定",
      render: (row) => <Pill tone={(ROW_STATUS[row.status] ?? { tone: "gray" }).tone}>{ROW_STATUS[row.status]?.label ?? row.status}</Pill>,
    },
  ];

  const curve = useMemo(() => buildCurve(rows), [rows]);

  const doRerun = () => {
    if (!current) return;
    create.mutate(
      {
        model_ref: current.model_ref,
        test_split_id: current.test_split_id,
        rows,
        conclusion: current.conclusion ?? null,
      },
      {
        onSuccess: (data) => {
          toast.success(`已生成新报告 ${data.report_id}`);
          setSelected(data.report_id);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "重跑失败"),
      },
    );
  };

  const doConfirm = () => {
    if (!current) return;
    confirm.mutate(current.report_id, {
      onSuccess: () => toast.success("结论已确认"),
      onError: (error) => toast.error(error instanceof Error ? error.message : "确认失败"),
    });
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={Activity}
        title="泛化与鲁棒性报告"
        extras={<Pill tone="gray">P-14</Pill>}
        subtitle={`AI 合成鉴定 / 鲁棒性 · 模型 ${current?.model_ref ?? "—"} · 测试集 ${current?.test_split_id ?? "—"}`}
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => toast.info("导出包含干扰矩阵、覆盖缺口与结论锚点")}>
              <Download />
              导出报告
            </button>
            <button type="button" className="btn btn-primary btn-sm" disabled={!current || create.isPending} onClick={doRerun}>
              <RefreshCw />
              {create.isPending ? "重跑中…" : "重跑测试"}
            </button>
          </>
        }
      />

      <StatRow>
        <StatCard icon={CheckCircle2} tone="ok" label="基线 AUC" value={fmtScore(baseline)} />
        <StatCard icon={TrendingDown} tone="warn" label="最差扰动 AUC" value={fmtScore(current?.worst_auc)} />
        <StatCard icon={AlertTriangle} tone="err" label="最大退化幅度" value={current?.max_degradation != null ? `−${fmtPercent1(current.max_degradation)}` : "—"} />
        <StatCard icon={FlaskConical} tone={gaps.length ? "warn" : "ok"} label="覆盖组合" value={`${covered} / ${total}`} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">报告版本</div>
          <DataTable
            columns={columns}
            rows={reports.data?.items ?? []}
            loading={reports.isLoading}
            rowKey={(row) => row.report_id}
            empty={<EmptyState icon={Activity} title="暂无鲁棒性报告" hint="选择模型与已冻结测试集后重跑测试" />}
            footer={<TablePagination page={page} pageSize={PAGE_SIZE} total={reports.data?.total ?? 0} onPageChange={setPage} />}
          />
        </div>

        <div className="space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">干扰矩阵</span>
              <span className="text-[11px] text-muted-foreground">灰显为未覆盖组合</span>
              <span className="flex-1" />
              {current && <Pill tone={(STATUS_INFO[current.status] ?? { tone: "gray" }).tone}>{STATUS_INFO[current.status]?.label ?? current.status}</Pill>}
            </div>
            <DataTable
              columns={matrixColumns}
              rows={rows}
              loading={detail.isLoading}
              rowKey={(row, index) => `${row.perturbation}-${index}`}
              empty={<EmptyState icon={Activity} title="请选择报告" hint="从左侧选择报告查看干扰矩阵" />}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-lg border border-border bg-card">
              <div className="border-b border-border px-4 py-2 text-[13px] font-semibold">噪声退化曲线</div>
              <div className="p-3">
                {curve.length < 2 ? (
                  <div className="py-8 text-center text-[12px] text-muted-foreground">高斯噪声点不足，无法绘制退化曲线</div>
                ) : (
                  <Curve points={curve} threshold={0.8} />
                )}
              </div>
            </section>

            <section className="rounded-lg border border-border bg-card">
              <div className="flex items-center gap-2 border-b border-border px-4 py-2">
                <span className="text-sm font-semibold">测试覆盖缺口</span>
                <Pill tone={gaps.length ? "warn" : "ok"}>{gaps.length} 组</Pill>
              </div>
              <div className="space-y-2 p-3 text-[12px]">
                {gaps.length === 0 ? (
                  <div className="text-muted-foreground">无未覆盖组合</div>
                ) : (
                  gaps.map((gap) => (
                    <div key={gap} className="flex items-center justify-between gap-2">
                      <span className="truncate">{gap}</span>
                      <span className="text-muted-foreground">补测</span>
                    </div>
                  ))
                )}
                <div className="border-t border-border pt-2 text-[11px] text-muted-foreground">补测完成后需重跑本报告，旧报告标记为“覆盖不完整”。</div>
              </div>
            </section>
          </div>

          <div className="rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <span className="text-sm font-semibold">自动生成结论</span>
              <span className="flex-1" />
              <button type="button" className="btn btn-primary btn-sm" disabled={!current || current.status === "confirmed" || confirm.isPending} onClick={doConfirm}>
                {current?.status === "confirmed" ? "已确认" : confirm.isPending ? "确认中…" : "确认结论"}
              </button>
            </div>
            <div className="space-y-2 p-4 text-[12px] leading-relaxed">
              <div className="text-gray-800">{current?.conclusion || "尚未生成结论；请重跑测试并核对矩阵数字。"}</div>
              <div className="rounded-md bg-gray-25 px-2 py-1.5 text-[11px] text-muted-foreground">
                本报告基于已冻结划分；划分变更后须重跑，不允许复用旧报告数字。未确认结论不得进入对外报告。
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function buildCurve(rows: RobustnessRow[]): Array<{ x: number; y: number; label: string }> {
  return rows
    .filter((row) => row.auc != null && /噪声|noise/i.test(row.perturbation))
    .map((row) => {
      const match = /([0-9]+(?:\.[0-9]+)?)/.exec(row.strength ?? "");
      return { x: match ? Number(match[1]) : 0, y: row.auc as number, label: row.perturbation };
    })
    .sort((a, b) => a.x - b.x);
}

function Curve({ points, threshold }: { points: Array<{ x: number; y: number }>; threshold: number }) {
  const width = 360;
  const height = 180;
  const maxX = Math.max(...points.map((point) => point.x)) || 0.1;
  const minY = Math.min(threshold - 0.05, ...points.map((point) => point.y));
  const maxY = Math.max(...points.map((point) => point.y), threshold + 0.02);
  const coords = points.map((point) => {
    const x = 36 + (point.x / maxX) * (width - 52);
    const y = 16 + ((maxY - point.y) / (maxY - minY)) * (height - 40);
    return { x, y };
  });
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img" aria-label="噪声退化曲线">
      <line x1={36} y1={height - 24} x2={width - 16} y2={height - 24} className="stroke-gray-300" />
      <line x1={36} y1={16} x2={36} y2={height - 24} className="stroke-gray-300" />
      <line x1={36} y1={16 + ((maxY - threshold) / (maxY - minY)) * (height - 40)} x2={width - 16} y2={16 + ((maxY - threshold) / (maxY - minY)) * (height - 40)} className="stroke-error-300" strokeDasharray="4 3" />
      <polyline points={coords.map((point) => `${point.x},${point.y}`).join(" ")} fill="none" className="stroke-main-600" strokeWidth={2} />
      {coords.map((point, index) => (
        <circle key={index} cx={point.x} cy={point.y} r={3} className="fill-main-600" />
      ))}
      <text x={width - 14} y={height - 8} textAnchor="end" className="fill-gray-500 text-[9px]">σ</text>
      <text x={4} y={16} className="fill-gray-500 text-[9px]">AUC</text>
    </svg>
  );
}
