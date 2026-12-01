/**
 * 评价任务详情（照原型 eval-task-detail.html 区块标记）。
 * GET /api/v1/eval/tasks/{id}（任务+阶段表+指标结果）；
 * 进行中的任务每 8 秒轮询刷新（queries/eval.ts）。
 */
import {
  Award,
  CircleCheck,
  FileText,
  Gauge,
  GitFork,
  ListChecks,
  PackageCheck,
  RefreshCw,
  Target,
  Timer,
} from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { GradeBadge, Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { useCrumb } from "@/components/shell/AppShell";
import {
  dataClassInfo,
  fmtConf,
  fmtDateTime,
  fmtDuration,
  fmtScore,
  gradeLabel,
  stageLabel,
  stageStatusInfo,
  taskStatusInfo,
  triggerLabel,
  verdictInfo,
} from "@/lib/format";
import { useEvalTask } from "@/queries/eval";
import type { EvalResult } from "@/queries/eval";

export function EvalTaskDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const query = useEvalTask(id);
  useCrumb("任务详情");

  const detail = query.data;
  const task = detail?.task;
  const stages = detail?.stages ?? [];
  const results = detail?.results ?? [];
  const status = taskStatusInfo(task?.status);
  const durationSeconds =
    task?.created_at && task?.finished_at
      ? Math.max(0, (new Date(task.finished_at).getTime() - new Date(task.created_at).getTime()) / 1000)
      : undefined;

  if (query.isLoading) {
    return (
      <div className="p-5">
        <div className="rounded-lg border border-border bg-card px-4 py-12 text-center text-[13px] text-muted-foreground">
          加载中…
        </div>
      </div>
    );
  }
  if (query.isError || !task) {
    return (
      <div className="p-5">
        <EmptyState
          icon={ListChecks}
          title="任务加载失败"
          hint={query.error instanceof Error ? query.error.message : "请稍后重试"}
        />
      </div>
    );
  }

  const completeCount = results.filter((r) => r.chain_complete).length;

  return (
    <div className="p-5">
      {/* 详情页头 */}
      <PageHeader
        icon={ListChecks}
        backTo="/eval/tasks"
        backLabel="返回任务列表"
        title="评价任务"
        extras={
          <>
            <Pill tone={status.tone}>{status.label}</Pill>
            {task.grade && <GradeBadge grade={task.limited ? "limited" : task.grade} />}
          </>
        }
        subtitle={
          <>
            {task.dataset_title ?? "—"} · {task.task_id} · {fmtDateTime(task.created_at)}
            {task.finished_at ? ` – ${fmtDateTime(task.finished_at)}` : ""} · {task.stage ?? "—"}
          </>
        }
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => toast.info("任务日志下载待接入")}>
              <FileText />
              下载日志
            </button>
            {task.report_id && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void navigate(`/eval/reports/${task.report_id}`)}
              >
                <FileText />
                查看报告
              </button>
            )}
          </>
        }
      />

      {/* 统计条 */}
      <StatRow>
        <StatCard icon={CircleCheck} tone={status.tone === "ok" ? "ok" : status.tone === "err" ? "err" : status.tone === "warn" ? "warn" : "gray"} label="状态" value={status.label} />
        <StatCard icon={Target} tone="main" label="总分" value={fmtScore(task.total_score ?? undefined)} />
        <StatCard icon={Award} tone="ok" label="等级" value={task.limited ? "受限" : gradeLabel(task.grade)} />
        <StatCard icon={Gauge} tone="info" label="置信度" value={fmtConf(task.confidence)} />
        <StatCard icon={Timer} tone="gray" label="耗时" value={fmtDuration(durationSeconds)} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          {/* 阶段时间线 */}
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <GitFork className="size-4 text-main-600" />
              <span className="text-sm font-semibold">阶段时间线</span>
              <span className="flex-1" />
              <span className="text-[12px] text-muted-foreground">共 {stages.length} 个阶段</span>
            </div>
            <div className="p-4">
              {stages.length === 0 ? (
                <EmptyState icon={GitFork} title="暂无阶段数据" hint="任务开始执行后在此展示各阶段状态与耗时" />
              ) : (
                <ol className="relative ml-3 border-l border-border">
                  {stages.map((stage, index) => {
                    const info = stageStatusInfo(stage.status);
                    const active = info.tone === "ok";
                    const last = index === stages.length - 1;
                    return (
                      <li key={`${stage.stage}-${index}`} className={`relative ml-5${last ? "" : " pb-5"}`}>
                        <span
                          className={`absolute top-1 -left-[27px] size-2.5 rounded-full ${
                            active ? "bg-main-600 ring-4 ring-main-50" : info.tone === "err" ? "bg-error-500" : "bg-gray-300"
                          }`}
                        />
                        <div className="text-[13px]">
                          <span className="font-semibold">{stageLabel(stage.stage)}</span>
                          <Pill tone={info.tone} className="ml-2">
                            {info.label}
                          </Pill>
                          {stage.error_code && (
                            <Pill tone="err" className="ml-1">
                              {stage.error_code}
                            </Pill>
                          )}
                          <span className="ml-2 text-muted-foreground">
                            {fmtDateTime(stage.started_at)}
                            {stage.duration_seconds !== undefined && stage.duration_seconds !== null
                              ? ` · ${fmtDuration(stage.duration_seconds)}`
                              : ""}
                          </span>
                        </div>
                        {stage.note && (
                          <div className="mt-0.5 text-[11px] text-muted-foreground">{stage.note}</div>
                        )}
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          </div>

          {/* 指标结果表 */}
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <Target className="size-4 text-main-600" />
              <span className="text-sm font-semibold">指标结果</span>
              <span className="text-[12px] text-muted-foreground">
                {results.length} 项 · 证据链完整 {completeCount}/{results.length}
              </span>
              <span className="flex-1" />
            </div>
            <ResultsTable results={results} />
          </div>
        </div>

        {/* 右侧栏 */}
        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold">任务信息</span>
              {task.dict_ver && <span className="mono ml-auto">{task.dict_ver}</span>}
            </div>
            <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
              <dt>触发方式</dt>
              <dd>{triggerLabel(task.trigger_type)}</dd>
              <dt>请求人</dt>
              <dd>{task.requested_by ?? "—"}</dd>
              <dt>数据集</dt>
              <dd>
                {task.dataset_id ? (
                  <button
                    type="button"
                    className="text-left text-main-600 hover:underline"
                    onClick={() => void navigate(`/datasets/${task.dataset_id}`)}
                  >
                    {task.dataset_title ?? task.dataset_id}
                  </button>
                ) : (
                  "—"
                )}
              </dd>
              <dt>节点</dt>
              <dd>{task.node_name ?? "—"}</dd>
              <dt>数据分级</dt>
              <dd>{dataClassInfo(task.data_class).label}</dd>
              <dt>数据指纹</dt>
              <dd className="mono break-all">{task.dataset_fingerprint ?? "—"}</dd>
              <dt>权重配置</dt>
              <dd className="mono break-all">
                {task.weight_profile_id
                  ? `${task.weight_profile_id}@${task.weight_profile_version ?? "—"}`
                  : "—"}
              </dd>
              <dt>评价维度</dt>
              <dd>
                <div className="flex flex-wrap gap-1">
                  {(task.scope ?? []).map((dim) => (
                    <Pill key={dim} tone="gray">
                      {dim}
                    </Pill>
                  ))}
                </div>
              </dd>
              <dt>幂等键</dt>
              <dd className="mono break-all">{task.idempotency_key ?? "—"}</dd>
              <dt>优先级</dt>
              <dd>{task.priority ?? "普通"}</dd>
            </dl>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">动作</div>
            <div className="space-y-2">
              {task.report_id ? (
                <button
                  type="button"
                  className="btn btn-primary w-full"
                  onClick={() => void navigate(`/eval/reports/${task.report_id}`)}
                >
                  <FileText />
                  查看报告
                </button>
              ) : (
                <button type="button" className="btn btn-primary w-full" disabled>
                  <FileText />
                  报告尚未生成
                </button>
              )}
              <button type="button" className="btn btn-outline w-full" onClick={() => void navigate("/trace/proofs")}>
                <PackageCheck />
                核验证据包
              </button>
              <button
                type="button"
                className="btn btn-outline w-full"
                onClick={() => void query.refetch()}
              >
                <RefreshCw />
                刷新任务状态
              </button>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}

function ResultsTable({ results }: { results: EvalResult[] }) {
  const columns: DataColumn<EvalResult>[] = [
    { key: "dim", header: "维度", render: (row) => <Pill tone="gray">{row.dim ?? "—"}</Pill> },
    {
      key: "indicator",
      header: "指标",
      render: (row) => (
        <div>
          <div className="font-medium">{row.indicator_id}</div>
          {row.indicator_version && <div className="text-[11px] text-muted-foreground">@{row.indicator_version}</div>}
        </div>
      ),
    },
    {
      key: "score",
      header: "得分",
      headerClassName: "text-right",
      className: "px-3 py-2 text-right",
      render: (row) =>
        row.na_flag || row.score === null || row.score === undefined ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          fmtScore(row.score)
        ),
    },
    {
      key: "verdict",
      header: "判定",
      render: (row) => {
        const info = verdictInfo(row.verdict);
        return <Pill tone={info.tone}>{row.na_flag ? "不可评" : info.label}</Pill>;
      },
    },
    {
      key: "chain",
      header: "证据链",
      render: (row) =>
        row.chain_complete === undefined ? (
          "—"
        ) : row.chain_complete ? (
          <Pill tone="ok">完整</Pill>
        ) : (
          <Pill tone="err">缺失</Pill>
        ),
    },
    {
      key: "rules",
      header: "命中规则",
      render: (row) =>
        row.rule_hits && row.rule_hits.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {row.rule_hits.map((rule) => (
              <Pill key={rule} tone="warn">
                {rule}
              </Pill>
            ))}
          </div>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={results}
      rowKey={(row, i) => `${row.indicator_id}-${i}`}
      empty={<EmptyState icon={Target} title="暂无指标结果" hint="任务完成指标计算后在此展示" />}
    />
  );
}
