/**
 * P-23 价值权重与分级配置（照原型 p-23-value-weights.html）。
 *
 * 复用配置集 value_weight：七维权重和必须 = 1；影响预演走服务端历史评估重算。
 */
import { Calculator, GitCompareArrows, Layers, ListChecks, Percent, Save, Send, SlidersHorizontal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtNum, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import {
  useConfigProfiles,
  useCreateConfigProfile,
  useProfileAction,
} from "@/queries/evalconfig";
import { usePreviewValueWeights } from "@/queries/value-chain";

const DIMS = [
  { key: "scarcity", label: "稀缺性", hint: "供给稀缺程度" },
  { key: "demand", label: "需求热度", hint: "下载 / 引用 / 复用事件" },
  { key: "coverage", label: "覆盖度", hint: "材料体系 × 性能组合" },
  { key: "reuse", label: "复用性", hint: "复用与训练任务计数" },
  { key: "enablement", label: "赋能成效", hint: "模型增益 / 周期缩短" },
  { key: "rights_clarity", label: "权益清晰度", hint: "许可与凭证有效性" },
  { key: "econ_ref", label: "经济参考值", hint: "成本 / 收益参考" },
] as const;

type DimKey = (typeof DIMS)[number]["key"];

type PresetName = "training" | "trading";

const PRESETS: Record<PresetName, Record<DimKey, number>> = {
  training: {
    scarcity: 0.1,
    demand: 0.15,
    coverage: 0.15,
    reuse: 0.1,
    enablement: 0.3,
    rights_clarity: 0.1,
    econ_ref: 0.1,
  },
  trading: {
    scarcity: 0.15,
    demand: 0.2,
    coverage: 0.1,
    reuse: 0.15,
    enablement: 0.1,
    rights_clarity: 0.15,
    econ_ref: 0.15,
  },
};

const DEFAULT_THRESHOLDS = { A: 0.85, B: 0.72, C: 0.6, D: 0 };

const STATUS_INFO: Record<string, { label: string; tone: "gray" | "ok" | "warn" | "err" | "info" }> = {
  draft: { label: "草稿", tone: "gray" },
  pending: { label: "待审批", tone: "warn" },
  published: { label: "已发布", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  deprecated: { label: "已弃用", tone: "gray" },
};

export function ValueWeights() {
  const { can } = usePermissions();
  const profiles = useConfigProfiles({ page: 1, pageSize: 50, profileType: "value_weight" });
  const create = useCreateConfigProfile();
  const action = useProfileAction();
  const previewMut = usePreviewValueWeights();

  const [scenario, setScenario] = useState("training");
  const [weights, setWeights] = useState<Record<DimKey, number>>({ ...PRESETS.training });
  const [thresholds, setThresholds] = useState<Record<string, number>>({ ...DEFAULT_THRESHOLDS });
  const [profileId, setProfileId] = useState("mev.value_weight.training");
  const [version, setVersion] = useState("1.1.0");
  const [changeNote, setChangeNote] = useState("");
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof previewMut.mutateAsync>> | null>(null);
  const [initialized, setInitialized] = useState(false);

  const latestPublished = useMemo(
    () => (profiles.data?.items ?? []).find((item) => item.status === "published" || item.status === "pending"),
    [profiles.data],
  );

  useEffect(() => {
    if (initialized || !profiles.data) return;
    const base = (profiles.data.items ?? []).find((item) => item.status === "published");
    if (base?.payload) {
      const payload = base.payload as Record<string, number | Record<string, number>>;
      const next = { ...PRESETS.training };
      for (const dim of DIMS) {
        const value = payload[dim.key];
        if (typeof value === "number") next[dim.key] = value;
      }
      setWeights(next);
      if (payload.thresholds && typeof payload.thresholds === "object") {
        setThresholds({ ...DEFAULT_THRESHOLDS, ...(payload.thresholds as Record<string, number>) });
      }
      setProfileId(base.profile_id ?? "mev.value_weight.training");
    }
    setInitialized(true);
  }, [profiles.data, initialized]);

  const weightSum = DIMS.reduce((total, dim) => total + (weights[dim.key] ?? 0), 0);
  const balanced = Math.abs(weightSum - 1) < 1e-6;

  const setWeight = (key: DimKey, value: number) => setWeights((prev) => ({ ...prev, [key]: value }));
  const setThreshold = (key: string, value: number) => setThresholds((prev) => ({ ...prev, [key]: value }));

  const applyPreset = (name: PresetName) => {
    setWeights({ ...PRESETS[name] });
    setPreview(null);
    toast.success(`已套用${name === "training" ? "训练" : "交易"}用预设权重（和 = 1.00），保存后生效`);
  };

  const runPreview = () => {
    if (!balanced) {
      toast.error("七维权重之和必须等于 1.00");
      return;
    }
    previewMut.mutate(
      { weights: { ...weights }, thresholds: { ...thresholds }, scenario },
      {
        onSuccess: (data) => {
          setPreview(data);
          toast.success(`预演完成：样本 ${data.sample_size}，等级变化 ${fmtPercent(data.change_ratio)}`);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "预演失败"),
      },
    );
  };

  const saveDraft = () => {
    if (!balanced) {
      toast.error("七维权重之和必须等于 1.00");
      return;
    }
    if (preview?.requires_reason && !changeNote.trim()) {
      toast.error("等级变化超过 20%，请填写调整理由");
      return;
    }
    create.mutate(
      {
        profile_type: "value_weight",
        profile_id: profileId.trim(),
        version: version.trim(),
        scenario,
        payload: { ...weights, thresholds: { ...thresholds } },
        change_note: changeNote.trim() || undefined,
      },
      {
        onSuccess: (data) => {
          toast.success(`新版本 ${data.profile_id}@${data.version} 已保存为草稿`);
          setPreview(null);
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "保存失败"),
      },
    );
  };

  const doAction = (name: "submit" | "approve") => {
    if (!latestPublished) return;
    action.mutate(
      { action: name, profileId: latestPublished.profile_id, version: latestPublished.version },
      {
        onSuccess: () => toast.success(name === "submit" ? "已提交审批" : "配置已发布"),
        onError: (error) => toast.error(error instanceof Error ? error.message : "操作失败"),
      },
    );
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={SlidersHorizontal}
        title="价值权重与分级配置"
        subtitle={`价值评估 / 场景 ${scenario === "training" ? "训练用" : "交易用"} · 七维权重之和必须等于 1.00`}
        extras={<Pill tone="gray">P-23</Pill>}
        actions={
          <>
            {can("mateval:config") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={runPreview}>
                <Calculator />
                影响预演
              </button>
            )}
            {can("mateval:config") && (
              <button type="button" className="btn btn-outline btn-sm" disabled={create.isPending} onClick={saveDraft}>
                <Save />
                保存为新版本
              </button>
            )}
            {latestPublished?.status === "draft" && can("mateval:config") && (
              <button type="button" className="btn btn-outline btn-sm" onClick={() => doAction("submit")}>
                <Send />
                提交审批
              </button>
            )}
            {latestPublished?.status === "pending" && can("mateval:approve") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => doAction("approve")}>
                发布配置
              </button>
            )}
          </>
        }
      />

      <div className="alert-bar alert-bar-info mb-4">
        <Calculator className="size-4" />
        <span>
          价值分按七维权重加权求和；权重和不为 <b>1.00</b> 时禁止保存。门槛调整后需运行影响预演，等级变化比例超过{" "}
          <b>20%</b> 时要求填写调整理由。
        </span>
        <span className="ml-auto shrink-0">
          <Pill tone="gray">{latestPublished ? `${latestPublished.profile_id}@${latestPublished.version}` : "未加载配置"}</Pill>
        </span>
      </div>

      <StatRow>
        <StatCard icon={Percent} tone={balanced ? "ok" : "err"} label="七维权重和" value={weightSum.toFixed(2)} />
        <StatCard icon={SlidersHorizontal} tone="main" label="维度已配置" value={`${DIMS.length} / ${DIMS.length}`} />
        <StatCard icon={Calculator} tone="warn" label="预演等级变化" value={preview ? fmtPercent(preview.change_ratio) : "—"} />
        <StatCard icon={GitCompareArrows} tone="info" label="升级 / 降级" value={preview ? `${preview.upgrades} / ${preview.downgrades}` : "—"} />
        <StatCard icon={Layers} tone="gray" label="预演样本" value={preview ? fmtNum(preview.sample_size) : "—"} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <SlidersHorizontal className="size-4 text-main-600" />
              <span className="text-sm font-semibold">七维权重</span>
              <span className="text-[11px] text-muted-foreground">拖动滑块调整，右侧同步显示占比</span>
              <span className="flex-1" />
              <Pill tone={balanced ? "ok" : "err"}>{balanced ? "和 = 1.00 可保存" : `当前和 = ${weightSum.toFixed(2)}`}</Pill>
            </div>
            <div className="p-4">
              {!balanced && (
                <div className="alert-bar alert-bar-err mb-4">
                  <Percent className="size-4" />
                  <span>
                    <b>权重和不为 1.00</b>：请调整各维权重至总和 1.00，保存与预演按钮不可用。
                  </span>
                </div>
              )}
              <div className="space-y-3.5">
                {DIMS.map((dim) => (
                  <div key={dim.key}>
                    <div className="mb-1 flex items-center gap-2">
                      <span className="text-[13px]">{dim.label}</span>
                      <span className="mono text-[10.5px] text-gray-500">{dim.key}</span>
                      <span className="hidden text-[11px] text-muted-foreground md:inline">{dim.hint}</span>
                      <span className="flex-1" />
                      <span className="text-[13px] font-semibold tabular-nums text-main-600">
                        {fmtPercent(weights[dim.key])}
                      </span>
                    </div>
                    <input
                      type="range"
                      className="w-full accent-main-600"
                      min={0}
                      max={1}
                      step={0.01}
                      value={weights[dim.key]}
                      aria-label={`${dim.label}权重`}
                      onChange={(event) => {
                        setWeight(dim.key, Number(event.target.value));
                        setPreview(null);
                      }}
                    />
                  </div>
                ))}
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3">
                <button type="button" className="btn btn-outline btn-sm" onClick={() => applyPreset("training")}>
                  套用训练用预设
                </button>
                <button type="button" className="btn btn-outline btn-sm" onClick={() => applyPreset("trading")}>
                  套用交易用预设
                </button>
                <span className="flex-1" />
                <span className="text-[11px] text-muted-foreground">N/A 维度按剩余维度重归一化</span>
              </div>
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex items-center gap-2 border-b border-border px-4 py-2">
              <ListChecks className="size-4 text-main-600" />
              <span className="text-sm font-semibold">分级门槛</span>
              <span className="text-[11px] text-muted-foreground">价值分档位与对外可用性</span>
              <span className="flex-1" />
              <Pill tone="gray">A / B / C / D</Pill>
            </div>
            <div className="p-4">
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border bg-gray-25">
                    <th className="w-20 px-3 py-2 text-left text-xs font-medium text-muted-foreground">等级</th>
                    <th className="w-28 px-3 py-2 text-left text-xs font-medium text-muted-foreground">分数下限</th>
                    <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">必要附加条件</th>
                    <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground">对外可用</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    { grade: "A", note: "无门控命中；稳定性一致率 ≥ 90%", open: "可" },
                    { grade: "B", note: "无硬门控命中；质量分 ≥ 0.75 且 DOC ≥ 0.60", open: "可" },
                    { grade: "C", note: "存在可用性限制，需披露", open: "受限" },
                    { grade: "D", note: "不满足最低价值门槛", open: "不可" },
                  ].map((row) => (
                    <tr key={row.grade} className="border-b border-border last:border-0">
                      <td className="px-3 py-2">
                        <Pill tone={row.grade === "A" ? "ok" : row.grade === "B" ? "main" : row.grade === "C" ? "warn" : "err"}>
                          {row.grade}
                        </Pill>
                      </td>
                      <td className="px-3 py-2">
                        <input
                          className="input h-7 w-[88px] tabular-nums"
                          value={thresholds[row.grade]}
                          aria-label={`${row.grade} 级分数下限`}
                          onChange={(event) => {
                            setThreshold(row.grade, Number(event.target.value));
                            setPreview(null);
                          }}
                        />
                      </td>
                      <td className="px-3 py-2 text-muted-foreground">{row.note}</td>
                      <td className="px-3 py-2">
                        <Pill tone={row.open === "可" ? "ok" : row.open === "受限" ? "warn" : "gray"}>{row.open}</Pill>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-3 text-[13px] font-semibold">版本与发布</div>
            <div className="space-y-3">
              <label className="space-y-1.5">
                <span className="label text-[13px]">配置集标识</span>
                <input className="input mono w-full" value={profileId} onChange={(event) => setProfileId(event.target.value)} />
              </label>
              <label className="space-y-1.5">
                <span className="label text-[13px]">新版本号</span>
                <input className="input mono w-full" value={version} onChange={(event) => setVersion(event.target.value)} />
              </label>
              <label className="space-y-1.5">
                <span className="label text-[13px]">场景</span>
                <Select
                  ariaLabel="价值场景"
                  value={scenario}
                  onChange={(value) => {
                    setScenario(value);
                    setWeights({ ...(PRESETS[value as PresetName] ?? PRESETS.training) });
                    setProfileId(`mev.value_weight.${value}`);
                    setPreview(null);
                  }}
                  options={[
                    { value: "training", label: "训练用" },
                    { value: "trading", label: "交易用" },
                    { value: "regulation", label: "监管用" },
                  ]}
                  width="w-full"
                />
              </label>
              <label className="space-y-1.5">
                <span className="label text-[13px]">
                  调整理由{(preview?.requires_reason ?? false) && <span className="text-error-700"> *</span>}
                </span>
                <textarea
                  className="input min-h-[64px] w-full"
                  placeholder="等级变化超过 20% 时必填"
                  value={changeNote}
                  onChange={(event) => setChangeNote(event.target.value)}
                />
              </label>
            </div>
            {latestPublished && (
              <dl className="desc-grid mt-3 grid-cols-[88px_minmax(0,1fr)] border-t border-border pt-3">
                <dt>当前版本</dt>
                <dd className="mono">{latestPublished.version}</dd>
                <dt>状态</dt>
                <dd>
                  <Pill tone={STATUS_INFO[latestPublished.status ?? ""]?.tone ?? "gray"}>
                    {STATUS_INFO[latestPublished.status ?? ""]?.label ?? latestPublished.status}
                  </Pill>
                </dd>
                <dt>更新时间</dt>
                <dd className="tabular-nums">{fmtDateTime(latestPublished.updated_at)}</dd>
              </dl>
            )}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 text-[13px] font-semibold">影响预演</div>
            {preview ? (
              <div className="space-y-2 text-[13px]">
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">预演样本</span>
                  <span className="tabular-nums">{fmtNum(preview.sample_size)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">等级变化</span>
                  <span className="tabular-nums">{fmtPercent(preview.change_ratio)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">升级 / 降级</span>
                  <span className="tabular-nums">
                    {preview.upgrades} / {preview.downgrades}
                  </span>
                </div>
                {preview.requires_reason && (
                  <div className="alert-bar alert-bar-warn !mb-0">
                    <Calculator className="size-4" />
                    <span>等级变化超过 20%，必须填写调整理由后才能保存。</span>
                  </div>
                )}
                {preview.note && <div className="text-[11px] text-muted-foreground">{preview.note}</div>}
              </div>
            ) : (
              <div className="text-[12px] text-muted-foreground">调整权重与门槛后点击「影响预演」，按历史评估样本重算等级变化。</div>
            )}
          </div>

          <div className="alert-bar alert-bar-info !mb-0">
            <Layers className="size-4" />
            <span>发布后冻结；任务与报告锁定其使用的权重版本，修改必须新增版本。</span>
          </div>
        </aside>
      </div>
    </div>
  );
}
