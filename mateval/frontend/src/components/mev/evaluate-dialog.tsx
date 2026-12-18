/**
 * 发起评价弹窗（数据集列表 / 数据集详情共用）。
 * 标记照原型 dlg-evaluate 区块；提交 POST /api/mateval/eval/tasks
 * 体 {dataset_id, scope:[五维], trigger:"manual"}，成功后跳任务详情。
 */
import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useNavigate } from "react-router-dom";

import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { SCOPE_DIMS } from "@/lib/format";
import type { DatasetItem } from "@/queries/datasets";
import { useCreateEvalTask } from "@/queries/eval";
import { usePublishedSamplingPlans } from "@/queries/sampling";

export interface EvaluateDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 已选定数据集（行内"评价"入口）。 */
  dataset?: DatasetItem | null;
  /** 未选定时的候选（页头入口：取当前页数据集）。 */
  candidates?: DatasetItem[];
}

export function EvaluateDialog({ open, onOpenChange, dataset, candidates }: EvaluateDialogProps) {
  const navigate = useNavigate();
  const createTask = useCreateEvalTask();
  const publishedPlans = usePublishedSamplingPlans();
  const [selectedId, setSelectedId] = useState("");
  const [scope, setScope] = useState<string[]>([...SCOPE_DIMS]);
  const [samplingKey, setSamplingKey] = useState("");

  useEffect(() => {
    if (open) {
      setSelectedId(dataset?.dataset_id ?? candidates?.[0]?.dataset_id ?? "");
      setScope([...SCOPE_DIMS]);
      setSamplingKey("");
    }
  }, [open, dataset, candidates]);

  if (!open) return null;

  const submit = () => {
    if (!selectedId) {
      toast.error("请先选择数据集");
      return;
    }
    if (scope.length === 0) {
      toast.error("至少选择一个评价维度");
      return;
    }
    createTask.mutate(
      {
        dataset_id: selectedId,
        scope,
        trigger: "manual",
        ...(samplingKey
          ? {
              sampling_plan_id: samplingKey.slice(0, samplingKey.indexOf("@")),
              sampling_plan_version: samplingKey.slice(samplingKey.indexOf("@") + 1),
            }
          : {}),
      },
      {
        onSuccess: (data) => {
          const taskId = data?.task_id ?? data?.id;
          toast.success("评价任务已创建");
          onOpenChange(false);
          if (taskId) void navigate(`/eval/tasks/${taskId}`);
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "创建评价任务失败");
        },
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={() => onOpenChange(false)} />
      <div className="dialog-content" role="dialog" aria-modal="true" aria-labelledby="dlg-evaluate-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-evaluate-title">
            发起评价
          </div>
          <div className="dialog-description">
            任务会锁定数据指纹与配置版本；同一数据集同时只允许一个进行中的任务。
          </div>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          {!dataset && candidates && candidates.length > 0 && (
            <div className="space-y-1.5">
              <div className="label text-[13px]">数据集</div>
              <Select
                ariaLabel="数据集"
                value={selectedId}
                onChange={setSelectedId}
                options={candidates.map((item) => ({ value: item.dataset_id, label: `${item.title} · ${item.dataset_id}` }))}
                width="w-full"
              />
            </div>
          )}
          <dl className="desc-grid">
            <dt>数据集</dt>
            <dd className="min-w-0 break-words">
              {dataset
                ? dataset.title
                : (candidates?.find((item) => item.dataset_id === selectedId)?.title ?? (selectedId || "—"))}
            </dd>
            <dt>触发方式</dt>
            <dd>手动</dd>
            <dt>评价维度</dt>
            <dd className="flex flex-wrap gap-x-4 gap-y-1.5">
              {SCOPE_DIMS.map((dim) => (
                <label key={dim} className="flex items-center gap-1">
                  <input
                    type="checkbox"
                    className="checkbox size-3.5"
                    checked={scope.includes(dim)}
                    onChange={() =>
                      setScope((prev) => (prev.includes(dim) ? prev.filter((d) => d !== dim) : [...prev, dim]))
                    }
                  />
                  <span className="pill pill-gray">{dim}</span>
                </label>
              ))}
            </dd>
            <dt>抽样方案</dt>
            <dd>
              {(publishedPlans.data ?? []).length > 0 ? (
                <div className="space-y-1">
                  <Select
                    ariaLabel="抽样方案"
                    value={samplingKey}
                    onChange={setSamplingKey}
                    options={[
                      { value: "", label: "不绑定抽样方案" },
                      ...(publishedPlans.data ?? []).map((plan) => ({
                        value: `${plan.plan_id}@${plan.version}`,
                        label: `${plan.name} · ${plan.plan_id}@${plan.version}`,
                      })),
                    ]}
                    width="w-full"
                  />
                  <div className="text-[11px] text-muted-foreground">
                    仅已发布方案可选；任务锁定所选版本，报告记录实际使用的方案。
                  </div>
                </div>
              ) : (
                <span className="text-[12px] text-muted-foreground">
                  暂无已发布抽样方案（{publishedPlans.isLoading ? "加载中…" : "先在规则治理 / 抽样方案中审核发布"}）
                </span>
              )}
            </dd>
          </dl>
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={() => onOpenChange(false)}>
            取消
          </button>
          <button type="button" className="btn btn-primary" disabled={createTask.isPending} onClick={submit}>
            {createTask.isPending ? "创建中…" : "创建任务"}
          </button>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon-sm absolute top-2 right-2"
          onClick={() => onOpenChange(false)}
          aria-label="关闭"
        >
          <X />
        </button>
      </div>
    </div>
  );
}

/** 维度胶囊组（列表"范围"列复用）。 */
export function ScopePills({ scope }: { scope?: string[] }) {
  if (!scope || scope.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="flex gap-1">
      {scope.map((dim) => (
        <Pill key={dim} tone="gray">
          {dim}
        </Pill>
      ))}
    </div>
  );
}
