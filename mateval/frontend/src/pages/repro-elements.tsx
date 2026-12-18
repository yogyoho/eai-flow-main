/**
 * P-16 复现要素填报（契约见
 * docs/designs/2026-12-16-mateval-p16-repro-elements-contract.md）。
 *
 * 通用八要素 + 模板专属必填；完备率与服务端同口径，命令缺失上限 0.59。
 */
import { CheckCircle2, Database, FileJson, Gauge, ListChecks, Repeat2, Save, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { DataTable } from "@/components/eui/data-table";
import type { DataColumn } from "@/components/eui/data-table";
import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { StatCard, StatRow } from "@/components/eui/stat";
import { fmtDateTime, fmtPercent } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useDatasets } from "@/queries/datasets";
import { useCreateReproSnapshot, useReproSnapshots } from "@/queries/modules";
import type { ReproSnapshotItem } from "@/queries/modules";

type TemplateRef = "general@1.0" | "vasp@2.1" | "qe@1.4";

interface ElementDef {
  key: string;
  label: string;
  hint?: string;
}

interface ElementState {
  present: boolean;
  value: string;
  uri: string;
  fingerprint: string;
  note: string;
}

const GENERAL: ElementDef[] = [
  { key: "composition", label: "配方成分" },
  { key: "process_parameters", label: "工艺参数" },
  { key: "test_standard", label: "测试标准" },
  { key: "instrument_calibration", label: "仪器与校准" },
  { key: "scripts_code", label: "脚本与代码" },
  { key: "random_seed", label: "随机种子" },
  { key: "software_versions", label: "软件版本" },
  { key: "data_snapshot", label: "数据快照" },
];

const TEMPLATE_FIELDS: Record<TemplateRef, ElementDef[]> = {
  "general@1.0": [],
  "vasp@2.1": [
    { key: "vasp_encut", label: "截断能 ENCUT (eV)", hint: "建议不低于赝势推荐值 1.3 倍" },
    { key: "vasp_kpoints", label: "k 点网格" },
    { key: "vasp_pseudopotential", label: "赝势" },
    { key: "vasp_ediff", label: "收敛判据 EDIFF" },
    { key: "vasp_imaginary_frequency", label: "虚频检查" },
    { key: "vasp_command", label: "执行命令", hint: "关键项：缺失时完备率上限 0.59" },
  ],
  "qe@1.4": [
    { key: "qe_ecutwfc", label: "平面波截断 ECUTWFC (Ry)" },
    { key: "qe_ecutrho", label: "电荷密度截断 ECUTRHO (Ry)" },
    { key: "qe_kpoints", label: "k 点网格" },
    { key: "qe_pseudopotential", label: "赝势" },
    { key: "qe_conv_thr", label: "收敛阈值 conv_thr" },
    { key: "qe_command", label: "执行命令", hint: "关键项：缺失时完备率上限 0.59" },
  ],
};

const CRITICAL_KEYS = new Set(["vasp_command", "qe_command"]);

const TEMPLATE_OPTIONS = [
  { value: "general@1.0", label: "通用模板" },
  { value: "vasp@2.1", label: "VASP 计算模板" },
  { value: "qe@1.4", label: "QE 计算模板" },
];

interface MetadataDef {
  key: string;
  label: string;
  hint: string;
  /** 由填报人补充；其余由服务端按数据集/模板/会话事实回填（客户端同名键会被覆盖）。 */
  editable?: boolean;
  placeholder?: string;
}

/**
 * 快照头元数据 8 项（对齐原型 P-16「通用八要素 + 元数据 = 16 项」）：
 * 通用模板 16 项、VASP/QE 再加模板专属 6 项（22 项）。
 */
const METADATA: MetadataDef[] = [
  { key: "meta_dataset_id", label: "数据集标识", hint: "按提交的数据集标识回填" },
  { key: "meta_dataset_fingerprint", label: "数据集指纹", hint: "服务端取数据集当前版本指纹" },
  { key: "meta_template_ref", label: "模板标识", hint: "随模板页签变化" },
  { key: "meta_data_class", label: "数据密级", hint: "服务端取数据集密级" },
  { key: "meta_bundle_fingerprint", label: "要素包指纹", hint: "提交时按数据集 + 模板 + 要素内容计算" },
  { key: "meta_owner", label: "登记人", hint: "当前登录用户" },
  {
    key: "meta_image_ref",
    label: "环境镜像",
    hint: "复算镜像 tag 或 sha256 digest，缺失会使环境无法原样重建",
    editable: true,
    placeholder: "mateval-repro-python:3.12.7-r1",
  },
  {
    key: "meta_env_uri",
    label: "环境说明 URI",
    hint: "依赖清单 / 环境描述对象",
    editable: true,
    placeholder: "mev/repro/env.yaml",
  },
];

const ALL_LABELS: Record<string, string> = Object.fromEntries(
  [
    ...GENERAL,
    ...TEMPLATE_FIELDS["vasp@2.1"],
    ...TEMPLATE_FIELDS["qe@1.4"],
    ...METADATA.map((item) => ({ key: item.key, label: item.label })),
  ].map((item) => [item.key, item.label]),
);

const emptyElement = (): ElementState => ({ present: false, value: "", uri: "", fingerprint: "", note: "" });

function initialState(): Record<string, ElementState> {
  const state: Record<string, ElementState> = {};
  for (const item of [...GENERAL, ...TEMPLATE_FIELDS["vasp@2.1"], ...TEMPLATE_FIELDS["qe@1.4"]]) {
    state[item.key] = emptyElement();
  }
  return state;
}

function isCritical(key: string): boolean {
  return CRITICAL_KEYS.has(key);
}

export function ReproElements() {
  const navigate = useNavigate();
  const { me } = usePermissions();
  const datasets = useDatasets({ page: 1, pageSize: 200 });
  const [datasetId, setDatasetId] = useState("");
  const [datasetInput, setDatasetInput] = useState("");
  const [template, setTemplate] = useState<TemplateRef>("general@1.0");
  const [form, setForm] = useState<Record<string, ElementState>>(initialState);
  const [imageRef, setImageRef] = useState("");
  const [envUri, setEnvUri] = useState("");
  const [page, setPage] = useState(1);
  const [lastSnapshotId, setLastSnapshotId] = useState<string | null>(null);
  const snapshots = useReproSnapshots({ page, pageSize: 10, datasetId: datasetId || undefined });
  const create = useCreateReproSnapshot();

  const targetDatasetId = datasetInput.trim();
  const selectedDataset = datasets.data?.items.find((item) => item.dataset_id === targetDatasetId);
  /**
   * 元数据 8 项：前 6 项由服务端按数据集/模板/会话事实回填（成功提交即成立，前端只展示），
   * 后 2 项由填报人申报；与服务端 `_metadata_elements` 同口径，实时完备率不受列表缓存影响。
   */
  const metadataValues: Record<string, { value: string; present: boolean }> = {
    meta_dataset_id: { value: targetDatasetId || "—", present: Boolean(targetDatasetId) },
    meta_dataset_fingerprint: {
      value: selectedDataset?.fingerprint || (targetDatasetId ? "（按数据集当前指纹回填）" : "—"),
      present: Boolean(targetDatasetId),
    },
    meta_template_ref: { value: template, present: true },
    meta_data_class: {
      value: selectedDataset?.data_class || (targetDatasetId ? "（按数据集密级回填）" : "—"),
      present: Boolean(targetDatasetId),
    },
    meta_bundle_fingerprint: {
      value: targetDatasetId ? "（提交时服务端计算）" : "—",
      present: Boolean(targetDatasetId),
    },
    meta_owner: { value: me.fullName || me.userId || "当前登录用户", present: true },
    meta_image_ref: { value: imageRef.trim() || "—", present: Boolean(imageRef.trim()) },
    meta_env_uri: { value: envUri.trim() || "—", present: Boolean(envUri.trim()) },
  };

  const contentRequired = useMemo(
    () => [...GENERAL.map((item) => item.key), ...TEMPLATE_FIELDS[template].map((item) => item.key)],
    [template],
  );
  const metadataKeys = useMemo(() => METADATA.map((item) => item.key), []);
  const required = useMemo(() => [...contentRequired, ...metadataKeys], [contentRequired, metadataKeys]);
  const presentKeys = required.filter((key) =>
    key.startsWith("meta_") ? Boolean(metadataValues[key]?.present) : Boolean(form[key]?.present),
  );
  const metadataPresent = metadataKeys.filter((key) => metadataValues[key]?.present).length;
  const missing = required.filter((key) => !presentKeys.includes(key));
  const criticalMissing = missing.filter(isCritical);
  const rawCompleteness = required.length > 0 ? presentKeys.length / required.length : 0;
  const roundedCompleteness = Math.round(rawCompleteness * 10000) / 10000;
  const completeness = criticalMissing.length > 0 ? Math.min(roundedCompleteness, 0.59) : roundedCompleteness;

  /** 每个要素另有 URI / 指纹 / 备注三个选填输入。 */
  const optionalTotal = contentRequired.length * 3;
  const optionalFilled = contentRequired.reduce((sum, key) => {
    const item = form[key];
    if (!item) return sum;
    return sum + (item.uri.trim() ? 1 : 0) + (item.fingerprint.trim() ? 1 : 0) + (item.note.trim() ? 1 : 0);
  }, 0);

  /** 与提交体同构，便于提交前核对实际落库内容；元数据 6 项自动回填字段不在此重复。 */
  const elementsPreview: Record<string, Record<string, string | boolean>> = {};
  for (const key of contentRequired) {
    const item = form[key] ?? emptyElement();
    const body: Record<string, string | boolean> = { present: item.present };
    if (item.value.trim()) body.value = item.value.trim();
    if (item.uri.trim()) body.uri = item.uri.trim();
    if (item.fingerprint.trim()) body.fingerprint = item.fingerprint.trim();
    if (item.note.trim()) body.note = item.note.trim();
    elementsPreview[key] = body;
  }
  for (const item of METADATA) {
    if (!item.editable) continue;
    const entry = metadataValues[item.key];
    if (entry?.present) elementsPreview[item.key] = { present: true, value: entry.value };
  }
  const previewPayload = {
    dataset_id: targetDatasetId || null,
    template_ref: template,
    image_ref: imageRef.trim() || null,
    env_uri: envUri.trim() || null,
    script_uri: form.scripts_code?.uri.trim() || null,
    random_seed: form.random_seed?.value.trim() || null,
    elements: elementsPreview,
  };

  const setElement = (key: string, patch: Partial<ElementState>) => {
    setForm((prev) => ({ ...prev, [key]: { ...(prev[key] ?? emptyElement()), ...patch } }));
  };

  const loadSnapshot = (snapshot: ReproSnapshotItem) => {
    setDatasetId(snapshot.dataset_id);
    setDatasetInput(snapshot.dataset_id);
    setImageRef(snapshot.image_ref ?? "");
    setEnvUri(snapshot.env_uri ?? "");
    const templateRef = (snapshot.template_ref ?? "general@1.0") as TemplateRef;
    if (!TEMPLATE_FIELDS[templateRef]) return;
    setTemplate(templateRef);
    const next = initialState();
    for (const [key, raw] of Object.entries(snapshot.elements ?? {})) {
      next[key] = {
        present: Boolean(raw.present),
        value: raw.value ?? "",
        uri: raw.uri ?? "",
        fingerprint: raw.fingerprint ?? "",
        note: raw.note ?? "",
      };
    }
    setForm(next);
  };

  const submit = () => {
    const id = datasetInput.trim();
    if (!id) {
      toast.error("先填写并加载数据集标识");
      return;
    }
    if (!datasetId || datasetId !== id) {
      setDatasetId(id);
    }
    const elements: Record<string, { present: boolean; uri?: string | null; fingerprint?: string | null; note?: string | null; value?: string | null }> = {};
    for (const key of contentRequired) {
      const item = form[key] ?? emptyElement();
      elements[key] = {
        present: item.present,
        value: item.value.trim() || null,
        uri: item.uri.trim() || null,
        fingerprint: item.fingerprint.trim() || null,
        note: item.note.trim() || null,
      };
    }
    create.mutate(
      {
        dataset_id: id,
        template_ref: template,
        elements,
        image_ref: imageRef.trim() || null,
        env_uri: envUri.trim() || null,
        script_uri: form.scripts_code?.uri.trim() || null,
        random_seed: form.random_seed?.value.trim() || null,
      },
      {
        onSuccess: (data) => {
          setLastSnapshotId(data.snapshot_id);
          setDatasetId(id);
          toast.success(`复现要素快照已登记：${data.snapshot_id}`);
          void snapshots.refetch();
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "提交快照失败"),
      },
    );
  };

  const columns: DataColumn<ReproSnapshotItem>[] = [
    {
      key: "id",
      header: "快照",
      render: (row) => <span className="mono text-[11px]">{row.snapshot_id}</span>,
    },
    {
      key: "template",
      header: "模板",
      render: (row) => <Pill tone="gray">{row.template_ref ?? "general@1.0"}</Pill>,
    },
    {
      key: "completeness",
      header: "完备率",
      render: (row) => (
        <div className="flex items-center gap-2">
          <div className="h-2 w-[72px] overflow-hidden rounded-full bg-muted">
            <div
              className={`h-full rounded-full ${(row.completeness ?? 0) >= 0.6 ? "bg-success-500" : "bg-warn-700"}`}
              style={{ width: `${Math.round((row.completeness ?? 0) * 100)}%` }}
            />
          </div>
          <span className="tabular-nums text-[11px]">{fmtPercent(row.completeness ?? 0)}</span>
        </div>
      ),
    },
    {
      key: "missing",
      header: "缺失项",
      render: (row) => (
        <span className="text-[11px] text-muted-foreground">
          {(row.missing_elements ?? []).length > 0
            ? (row.missing_elements ?? []).map((key) => ALL_LABELS[key] ?? key).join("、")
            : "无"}
        </span>
      ),
    },
    { key: "created", header: "登记时间", render: (row) => <span className="tabular-nums text-[11px]">{fmtDateTime(row.created_at)}</span> },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <button type="button" className="btn btn-ghost btn-text" onClick={() => loadSnapshot(row)}>
          回填
        </button>
      ),
    },
  ];

  return (
    <div className="p-5">
      <PageHeader
        icon={Repeat2}
        title="复现要素填报"
        subtitle="可靠性复现 / 通用八要素 8 + 元数据 8 = 16 项必填（VASP/QE 再加模板专属 6 项）· 完备率低于阈值时 REP 不可评"
        actions={
          <>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => navigate("/repro/tasks")}>
              去复现任务
            </button>
            <button type="button" className="btn btn-primary btn-sm" disabled={create.isPending} onClick={submit}>
              <Save />
              {create.isPending ? "提交中…" : "提交要素快照"}
            </button>
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input mono w-[360px]"
            placeholder="urn:mat:ds:..."
            list="repro-dataset-options"
            value={datasetInput}
            onChange={(event) => setDatasetInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                setDatasetId(datasetInput.trim());
                setPage(1);
              }
            }}
          />
          <datalist id="repro-dataset-options">
            {(datasets.data?.items ?? []).map((item) => (
              <option key={item.dataset_id} value={item.dataset_id}>
                {item.title ?? item.dataset_id}
              </option>
            ))}
          </datalist>
          <button
            type="button"
            className="btn btn-primary h-8"
            onClick={() => {
              setDatasetId(datasetInput.trim());
              setPage(1);
            }}
          >
            加载快照
          </button>
          <span className="ml-auto">
            <Pill tone={completeness >= 0.6 ? "ok" : "warn"}>实时完备率 {fmtPercent(completeness)}</Pill>
          </span>
        </div>
      </div>

      <div className="mb-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
          <Repeat2 className="size-4 text-main-600" />
          <span className="text-[13px] font-semibold">复现模板</span>
          <span className="text-[11px] text-muted-foreground">
            必填 = 通用八要素 8 + 元数据 8 + 模板专属（通用 0 / VASP 6 / QE 6）；切换模板不覆盖已填值
          </span>
          <span className="flex-1" />
          <Pill tone="gray">当前 {template}</Pill>
        </div>
        <div className="flex items-center gap-1 overflow-x-auto px-2">
          {TEMPLATE_OPTIONS.map((option) => {
            const fields = TEMPLATE_FIELDS[option.value as TemplateRef];
            const active = template === option.value;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() => setTemplate(option.value as TemplateRef)}
                className={`-mb-px inline-flex h-9 shrink-0 items-center gap-1.5 border-b-2 px-3.5 text-[13px] ${
                  active
                    ? "border-main-600 font-semibold text-main-600"
                    : "border-transparent text-muted-foreground hover:text-gray-900"
                }`}
              >
                {option.label}
                <span className="tabular-nums text-[11px] text-muted-foreground">
                  {GENERAL.length + METADATA.length + fields.length} 项
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <StatRow>
        <StatCard icon={Gauge} tone={completeness >= 0.6 ? "ok" : "warn"} label="要素完备率" value={fmtPercent(completeness)} />
        <StatCard icon={CheckCircle2} tone="main" label="已填必填项" value={`${presentKeys.length}/${required.length}`} />
        <StatCard icon={ShieldAlert} tone={criticalMissing.length > 0 ? "err" : "ok"} label="关键命令" value={criticalMissing.length > 0 ? "缺失" : "齐备"} />
        <StatCard icon={Database} tone="info" label="元数据" value={`${metadataPresent}/8`} />
        <StatCard icon={Repeat2} tone="gray" label="最近快照" value={fmtDateTime(snapshots.data?.items?.[0]?.created_at)} />
      </StatRow>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <ListChecks className="size-4 text-main-600" />
              <span className="text-sm font-semibold">通用八要素</span>
              <span className="text-[11px] text-muted-foreground">所有模板共用；缺任意一项都会拉低完备率</span>
              <span className="flex-1" />
              <Pill tone="gray">{GENERAL.filter((item) => form[item.key]?.present).length} / 8</Pill>
            </div>
            <div className="grid gap-3 p-4 md:grid-cols-2">
              {GENERAL.map((item) => {
                const state = form[item.key] ?? emptyElement();
                return (
                  <div key={item.key} className="rounded-lg border border-border px-3 py-2.5">
                    <div className="flex items-center gap-2">
                      <span className="text-[12.5px] font-medium">{item.label}</span>
                      <label className="ml-auto flex items-center gap-1.5 text-[11px] text-muted-foreground">
                        <input
                          type="checkbox"
                          className="checkbox size-3.5"
                          checked={state.present}
                          onChange={(event) => setElement(item.key, { present: event.target.checked })}
                        />
                        已填
                      </label>
                    </div>
                    <input
                      className="input mono mt-1.5 h-7 w-full text-[11px]"
                      placeholder="值 / 说明"
                      value={state.value}
                      onChange={(event) => setElement(item.key, { value: event.target.value })}
                    />
                    <input
                      className="input mono mt-1.5 h-7 w-full text-[11px]"
                      placeholder="URI / 指纹（可选）"
                      value={state.uri}
                      onChange={(event) => setElement(item.key, { uri: event.target.value })}
                    />
                  </div>
                );
              })}
            </div>
          </div>

          {TEMPLATE_FIELDS[template].length > 0 && (
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
                <ShieldAlert className="size-4 text-main-600" />
                <span className="text-sm font-semibold">模板专属必填项</span>
                <span className="text-[11px] text-muted-foreground">{template}</span>
                <span className="flex-1" />
                <Pill tone={criticalMissing.length > 0 ? "warn" : "ok"}>
                  {criticalMissing.length > 0 ? "执行命令缺失" : "关键项齐备"}
                </Pill>
              </div>
              <div className="grid gap-3 p-4 md:grid-cols-2">
                {TEMPLATE_FIELDS[template].map((item) => {
                  const state = form[item.key] ?? emptyElement();
                  return (
                    <div key={item.key} className="rounded-lg border border-border px-3 py-2.5">
                      <div className="flex items-center gap-2">
                        <span className="text-[12.5px] font-medium">
                          {item.label}
                          {isCritical(item.key) && <span className="ml-1 text-error-700">*</span>}
                        </span>
                        <label className="ml-auto flex items-center gap-1.5 text-[11px] text-muted-foreground">
                          <input
                            type="checkbox"
                            className="checkbox size-3.5"
                            checked={state.present}
                            onChange={(event) => setElement(item.key, { present: event.target.checked })}
                          />
                          已填
                        </label>
                      </div>
                      <input
                        className="input mono mt-1.5 h-7 w-full text-[11px]"
                        placeholder="参数值 / 命令"
                        value={state.value}
                        onChange={(event) => setElement(item.key, { value: event.target.value })}
                      />
                      {item.hint && <div className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{item.hint}</div>}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
              <Database className="size-4 text-main-600" />
              <span className="text-sm font-semibold">快照元数据</span>
              <span className="text-[11px] text-muted-foreground">8 项：前 6 项服务端按事实回填，环境镜像 / 环境说明 URI 由填报人补充</span>
              <span className="flex-1" />
              <Pill tone={metadataPresent === METADATA.length ? "ok" : "warn"}>{metadataPresent} / 8</Pill>
            </div>
            <div className="divide-y divide-border">
              {METADATA.map((item) => {
                const entry = metadataValues[item.key] ?? { value: "—", present: false };
                return (
                  <div key={item.key} className="flex flex-wrap items-center gap-2 px-4 py-2">
                    <div className="w-[168px] shrink-0">
                      <div className="text-[12.5px] font-medium">{item.label}</div>
                      <div className="text-[11px] leading-tight text-muted-foreground">{item.hint}</div>
                    </div>
                    {item.editable ? (
                      <input
                        className="input mono h-7 min-w-[180px] flex-1 text-[11px]"
                        placeholder={item.placeholder}
                        value={item.key === "meta_image_ref" ? imageRef : envUri}
                        onChange={(event) =>
                          item.key === "meta_image_ref" ? setImageRef(event.target.value) : setEnvUri(event.target.value)
                        }
                      />
                    ) : (
                      <span className="mono min-w-0 flex-1 truncate text-[11px] text-gray-700" title={entry.value}>
                        {entry.value}
                      </span>
                    )}
                    <Pill tone={entry.present ? "ok" : "warn"}>{entry.present ? "已填" : "未填"}</Pill>
                  </div>
                );
              })}
            </div>
            <div className="border-t border-border bg-gray-25 px-4 py-2 text-[11px] leading-relaxed text-muted-foreground">
              元数据计入必填（通用模板 16 项 / VASP、QE 22 项）；客户端提交的同名 meta_* 键会被服务端事实覆盖。
            </div>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 flex items-center gap-2">
              <Gauge className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">完备率</span>
              <Pill tone={completeness >= 0.6 ? "ok" : "warn"}>{fmtPercent(completeness)}</Pill>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-muted">
              <div className={`h-full rounded-full ${completeness >= 0.6 ? "bg-success-500" : "bg-warn-700"}`} style={{ width: `${Math.round(completeness * 100)}%` }} />
            </div>
            <div className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
              完备率低于 0.60 时 REP 维度提示不可评；关键命令缺失时服务端将完备率上限压到 0.59。
            </div>
            {missing.length > 0 && (
              <div className="mt-2 text-[11px] leading-relaxed text-warn-700">
                缺失：{missing.map((key) => ALL_LABELS[key] ?? key).join("、")}
              </div>
            )}
            <dl className="mt-3 space-y-1.5 border-t border-border pt-2.5 text-[11px]">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted-foreground">必填 {required.length} 项（通用 8 + 元数据 8 + 模板专属 {TEMPLATE_FIELDS[template].length}）</dt>
                <dd className="tabular-nums font-medium">{presentKeys.length} 已填</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted-foreground">通用八要素</dt>
                <dd className="tabular-nums font-medium">
                  {GENERAL.filter((item) => form[item.key]?.present).length} / 8
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted-foreground">快照元数据</dt>
                <dd className="tabular-nums font-medium">{metadataPresent} / 8</dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted-foreground">选填 {optionalTotal} 项（URI / 指纹 / 备注）</dt>
                <dd className="tabular-nums font-medium">{optionalFilled} 已填</dd>
              </div>
            </dl>
            {lastSnapshotId && (
              <div className="mt-2 rounded-lg bg-success-50 px-2.5 py-2 text-[11px] text-success-700">
                最近登记：<span className="mono">{lastSnapshotId}</span>
              </div>
            )}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 flex items-center gap-2">
              <FileJson className="size-4 text-main-600" />
              <span className="text-[13px] font-semibold">快照预览</span>
              <span className="flex-1" />
              <span className="text-[11px] text-muted-foreground">提交内容</span>
            </div>
            <pre className="eai-thin-scrollbar max-h-[240px] overflow-auto rounded-lg bg-gray-25 p-2.5 text-[10.5px] leading-relaxed">
              {JSON.stringify(previewPayload, null, 2)}
            </pre>
            <div className="mt-1.5 text-[11px] leading-relaxed text-muted-foreground">
              仅提交当前模板的要素字段与已填选填项；未填字段不写空值，6 项自动元数据由服务端回填。
            </div>
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 text-[13px] font-semibold">说明</div>
            <ul className="space-y-1.5 text-[11px] leading-relaxed text-muted-foreground">
              <li>通用八要素为所有模板共用；模板专属字段只追加、不替换。</li>
              <li>快照元数据 8 项计入必填：6 项由服务端回填，环境镜像 / 环境说明 URI 由填报人补充。</li>
              <li>提交后快照冻结；修改请重新登记新快照。</li>
              <li>快照完备率不修改已有评价结果，只用于后续复现任务准入。</li>
            </ul>
          </div>
        </aside>
      </div>

      <div className="mt-4 overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
          <Repeat2 className="size-4 text-main-600" />
          <span className="text-sm font-semibold">最近快照</span>
          <span className="text-[11px] text-muted-foreground">按数据集范围过滤</span>
          <span className="flex-1" />
          <span className="text-[11px] text-muted-foreground">{datasetId || "未选择数据集"}</span>
        </div>
        <DataTable
          columns={columns}
          rows={snapshots.data?.items ?? []}
          loading={snapshots.isLoading}
          rowKey={(row) => row.snapshot_id}
          empty={
            snapshots.isError ? (
              <EmptyState
                icon={Repeat2}
                title="快照列表加载失败"
                hint={snapshots.error instanceof Error ? snapshots.error.message : "请稍后重试。"}
              />
            ) : (
              <EmptyState icon={Repeat2} title="暂无复现快照" hint="填写要素并提交后，在此查看完备率与缺失项。" />
            )
          }
        />
      </div>
    </div>
  );
}
