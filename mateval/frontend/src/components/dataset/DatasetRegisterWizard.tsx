/**
 * 数据集注册（P-01 六要素分步表单的实际落地版）。
 *
 * 只提交后端已支持的字段：归属/模板映射、指纹与规模、权属与变更；
 * 指纹由调用方按 sha256 计算，页面不读取或上传原始数据文件。
 * 分步只是交互组织，服务端仍是一次 POST /trace/datasets + v1 版本。
 */
import { BadgeCheck, ChevronLeft, ChevronRight, Fingerprint } from "lucide-react";
import { useState } from "react";
import type { ChangeEvent } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Select } from "@/components/eui/select";
import { Pill } from "@/components/eui/pill";
import { useDictItems } from "@/queries/dict";
import { useRegisterDataset } from "@/queries/datasets";
import { useNodes } from "@/queries/ops";

const STEPS = ["归属与模板", "六要素", "数据与指纹", "权属与变更"] as const;

interface FormState {
  node_id: string;
  domain: string;
  title: string;
  data_class: string;
  template_ref: string;
  mapping_ref: string;
  source_subject: string;
  sample_object: string;
  instrument_software: string;
  generation_conditions: string;
  raw_record_ref: string;
  processing_version: string;
  fingerprint: string;
  record_count: string;
  size_bytes: string;
  snapshot_uri: string;
  source_system: string;
  license: string;
  external_ref: string;
  change_note: string;
}

const EMPTY_FORM: FormState = {
  node_id: "",
  domain: "",
  title: "",
  data_class: "internal",
  template_ref: "",
  mapping_ref: "",
  source_subject: "",
  sample_object: "",
  instrument_software: "",
  generation_conditions: "",
  raw_record_ref: "",
  processing_version: "",
  fingerprint: "",
  record_count: "",
  size_bytes: "",
  snapshot_uri: "",
  source_system: "",
  license: "",
  external_ref: "",
  change_note: "",
};

const FINGERPRINT_RE = /^sha256:[0-9a-f]{64}$/;

function StepBadge({ index, active, done }: { index: number; active: boolean; done: boolean }) {
  return (
    <span
      className={`grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold ${
        done ? "bg-success-50 text-success-700" : active ? "bg-main-600 text-white" : "bg-gray-100 text-gray-500"
      }`}
    >
      {done ? <BadgeCheck className="size-3.5" /> : index + 1}
    </span>
  );
}

export function DatasetRegisterWizard({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const mutation = useRegisterDataset();
  const nodes = useNodes({ page: 1, pageSize: 100 });
  const domainDict = useDictItems("domain");
  const classDict = useDictItems("data_class");
  const [step, setStep] = useState(0);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);

  const set = (key: keyof FormState) => (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((prev) => ({ ...prev, [key]: event.target.value }));

  const nodeOptions = [
    { value: "", label: "选择节点" },
    ...(nodes.data?.items ?? []).map((node) => ({ value: node.node_id, label: node.name ?? node.node_id })),
  ];
  const domainOptions = [
    { value: "", label: "选择领域" },
    ...(domainDict.data?.items ?? []).map((item) => ({ value: item.item_code, label: item.item_label })),
  ];
  const classOptions = [
    ...(classDict.data?.items ?? []).map((item) => ({ value: item.item_code, label: item.item_label })),
    ...(classDict.data?.items?.length
      ? []
      : [
          { value: "public", label: "公开" },
          { value: "internal", label: "内部" },
          { value: "high_value", label: "高值" },
        ]),
  ];
  const fingerprintValid = FINGERPRINT_RE.test(form.fingerprint.trim());

  const validateStep = (target: number): boolean => {
    if (target === 0) {
      if (!form.node_id) {
        toast.error("请选择接入节点");
        return false;
      }
      if (!form.domain) {
        toast.error("请选择领域");
        return false;
      }
    }
    if (target === 1) {
      const missing = [
        ["来源主体", form.source_subject],
        ["样品或计算对象", form.sample_object],
        ["仪器与软件", form.instrument_software],
        ["生成条件", form.generation_conditions],
        ["原始记录", form.raw_record_ref],
        ["处理版本", form.processing_version],
      ].filter(([, value]) => !(value ?? "").trim());
      if (missing.length > 0) {
        toast.error(`请补齐六要素：${missing.map(([label]) => label).join("、")}`);
        return false;
      }
    }
    if (target === 2) {
      if (!fingerprintValid) {
        toast.error("指纹需为 sha256: 加 64 位小写十六进制");
        return false;
      }
      if (form.record_count && !(Number(form.record_count) >= 0)) {
        toast.error("记录数必须是非负整数");
        return false;
      }
      if (form.size_bytes && !(Number(form.size_bytes) >= 0)) {
        toast.error("大小必须是非负整数");
        return false;
      }
    }
    return true;
  };

  const next = () => {
    if (!validateStep(step)) return;
    setStep((prev) => Math.min(STEPS.length - 1, prev + 1));
  };

  const submit = () => {
    if (!validateStep(0) || !validateStep(1) || !validateStep(2)) return;
    mutation.mutate(
      {
        node_id: form.node_id,
        domain: form.domain,
        title: form.title.trim() || null,
        template_ref: form.template_ref.trim() || null,
        mapping_ref: form.mapping_ref.trim() || null,
        data_class: form.data_class as "public" | "internal" | "high_value",
        fingerprint: form.fingerprint.trim(),
        record_count: form.record_count.trim() ? Number(form.record_count) : null,
        size_bytes: form.size_bytes.trim() ? Number(form.size_bytes) : null,
        snapshot_uri: form.snapshot_uri.trim() || null,
        source_system: form.source_system.trim() || null,
        source_subject: form.source_subject.trim() || null,
        sample_object: form.sample_object.trim() || null,
        instrument_software: form.instrument_software.trim() || null,
        generation_conditions: form.generation_conditions.trim() || null,
        raw_record_ref: form.raw_record_ref.trim() || null,
        processing_version: form.processing_version.trim() || null,
        license: form.license.trim() || null,
        external_ref: form.external_ref.trim() || null,
        change_note: form.change_note.trim() || null,
      },
      {
        onSuccess: (data) => {
          toast.success("数据集已注册，v1 版本与标识已签发");
          if (data.dataset_id) {
            void navigate(`/datasets/${data.dataset_id}`);
          } else {
            onClose();
          }
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : "注册失败"),
      },
    );
  };

  return (
    <div className="dialog">
      <div className="dialog-overlay" onClick={onClose} />
      <div className="dialog-content sm:max-w-3xl" role="dialog" aria-modal="true" aria-labelledby="dlg-register-title">
        <div className="dialog-header">
          <div className="dialog-title" id="dlg-register-title">
            注册数据集
          </div>
          <div className="dialog-description">
            六要素分步填报 · 标识按 urn:mat:ds:&lt;节点&gt;:&lt;领域&gt;:&lt;序号&gt; 签发 · 指纹重复会被拒绝。
          </div>
        </div>
        <div className="flex items-center gap-2 border-b border-border px-4 py-2">
          {STEPS.map((label, index) => (
            <div key={label} className="flex items-center gap-2">
              <StepBadge index={index} active={step === index} done={step > index} />
              <span className={`text-[12px] ${step === index ? "font-semibold text-gray-900" : "text-muted-foreground"}`}>
                {label}
              </span>
              {index < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-border" />}
            </div>
          ))}
          <span className="ml-auto">
            <Pill tone={fingerprintValid ? "ok" : "gray"}>{fingerprintValid ? "指纹已就绪" : "待填指纹"}</Pill>
          </span>
        </div>
        <div className="dialog-body eai-thin-scrollbar eai-dialog-body">
          {step === 0 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <div className="label mb-1 text-[12px]">接入节点 *</div>
                <Select ariaLabel="节点" value={form.node_id} onChange={(value) => setForm((prev) => ({ ...prev, node_id: value }))} options={nodeOptions} width="w-full" placeholder="选择节点" />
              </div>
              <div>
                <div className="label mb-1 text-[12px]">领域 *</div>
                <Select ariaLabel="领域" value={form.domain} onChange={(value) => setForm((prev) => ({ ...prev, domain: value }))} options={domainOptions} width="w-full" placeholder="选择领域" />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px]">数据集名称</label>
                <input className="input" placeholder="如：GH4169 高温合金 900℃ 持久性能数据集" value={form.title} onChange={set("title")} />
              </div>
              <div>
                <label className="mb-1 block text-[12px]">数据分级</label>
                <Select ariaLabel="数据分级" value={form.data_class} onChange={(value) => setForm((prev) => ({ ...prev, data_class: value }))} options={classOptions} width="w-full" />
              </div>
              <div>
                <label className="mb-1 block text-[12px]">课题 2 模板标识</label>
                <input className="input mono" placeholder="mat.steel.tpl.mechanical@1.2.0" value={form.template_ref} onChange={set("template_ref")} />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px]">字段映射标识</label>
                <input className="input mono" placeholder="mat.mapping.steel.mechanical@1.0" value={form.mapping_ref} onChange={set("mapping_ref")} />
                <div className="mt-1 text-[11px] text-muted-foreground">模板未绑定时不可评，但允许先注册后补映射；本页不伪造模板通过状态。</div>
              </div>
            </div>
          )}

          {step === 1 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                六要素是后续溯源、质量和价值结论的入口；任一为空不能提交。
              </div>
              <label className="text-[12px]">来源主体 *<input className="input mt-1 w-full" value={form.source_subject} onChange={set("source_subject")} placeholder="实验室 / 合作单位 / 公开来源" /></label>
              <label className="text-[12px]">样品或计算对象 *<input className="input mt-1 w-full" value={form.sample_object} onChange={set("sample_object")} placeholder="GH4169 试样 / VASP 计算对象" /></label>
              <label className="text-[12px]">仪器与软件 *<input className="input mt-1 w-full" value={form.instrument_software} onChange={set("instrument_software")} placeholder="TEM / VASP 6.4 / QE 7.2" /></label>
              <label className="text-[12px]">生成条件 *<input className="input mt-1 w-full" value={form.generation_conditions} onChange={set("generation_conditions")} placeholder="900℃/200MPa/100h 或计算参数摘要" /></label>
              <label className="text-[12px]">原始记录 *<input className="input mt-1 w-full" value={form.raw_record_ref} onChange={set("raw_record_ref")} placeholder="原始记录编号 / 对象存储 URI" /></label>
              <label className="text-[12px]">处理版本 *<input className="input mt-1 w-full" value={form.processing_version} onChange={set("processing_version")} placeholder="清洗/转换/标注流水线版本" /></label>
            </div>
          )}

          {step === 2 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px]">数据指纹 *</label>
                <input className="input mono" placeholder="sha256:…" value={form.fingerprint} onChange={set("fingerprint")} />
                <div className={`mt-1 text-[11px] ${form.fingerprint && !fingerprintValid ? "text-error-700" : "text-muted-foreground"}`}>
                  {form.fingerprint && !fingerprintValid
                    ? "格式不合法：需为 sha256: 加 64 位小写十六进制。"
                    : "指纹由调用方计算；页面只登记指纹与元数据，不接收原始数据文件。"}
                </div>
              </div>
              <div>
                <label className="mb-1 block text-[12px]">记录数</label>
                <input className="input tabular-nums" inputMode="numeric" placeholder="可选" value={form.record_count} onChange={set("record_count")} />
              </div>
              <div>
                <label className="mb-1 block text-[12px]">大小（字节）</label>
                <input className="input tabular-nums" inputMode="numeric" placeholder="可选" value={form.size_bytes} onChange={set("size_bytes")} />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px]">快照 URI（可选）</label>
                <input className="input mono" placeholder="oss://.../snapshot/v1.parquet" value={form.snapshot_uri} onChange={set("snapshot_uri")} />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px]">来源系统</label>
                <input className="input mono" placeholder="lab-lims / task2-validator / pipeline" value={form.source_system} onChange={set("source_system")} />
              </div>
              <div className="sm:col-span-2 rounded-lg bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
                高值数据只登记指纹与元数据；若后续需要上传快照，走数据快照接口并额外校验 mateval:highvalue。
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[12px]">许可</label>
                <input className="input" placeholder="CC BY 4.0 / 内部授权 / 受限" value={form.license} onChange={set("license")} />
              </div>
              <div>
                <label className="mb-1 block text-[12px]">外部引用</label>
                <input className="input mono" placeholder="外部登记号 / DOI / 项目号" value={form.external_ref} onChange={set("external_ref")} />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[12px]">变更/来源说明</label>
                <textarea
                  className="textarea h-24 w-full text-[13px]"
                  placeholder="来源、采集批次、处理步骤、许可限制或需要评审方注意的事项"
                  value={form.change_note}
                  onChange={set("change_note")}
                />
              </div>
              <div className="sm:col-span-2 rounded-lg border border-border bg-gray-25 px-3 py-2">
                <div className="mb-1 text-[12px] font-semibold">注册预览</div>
                <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)] text-[11px]">
                  <dt>节点</dt>
                  <dd className="mono">{form.node_id || "—"}</dd>
                  <dt>领域</dt>
                  <dd>{domainOptions.find((item) => item.value === form.domain)?.label ?? "—"}</dd>
                  <dt>指纹</dt>
                  <dd className="mono min-w-0 break-all">{fingerprintValid ? form.fingerprint.trim() : "待补/格式不正确"}</dd>
                  <dt>分级</dt>
                  <dd>{classOptions.find((item) => item.value === form.data_class)?.label ?? form.data_class}</dd>
                  <dt>初始版本</dt>
                  <dd>v1（由服务端签发）</dd>
                </dl>
              </div>
            </div>
          )}
        </div>
        <div className="dialog-footer">
          <button type="button" className="btn btn-outline" onClick={onClose}>
            取消
          </button>
          {step > 0 && (
            <button type="button" className="btn btn-outline" onClick={() => setStep((prev) => Math.max(0, prev - 1))}>
              <ChevronLeft className="size-3.5" />
              上一步
            </button>
          )}
          {step < STEPS.length - 1 ? (
            <button type="button" className="btn btn-primary" onClick={next}>
              下一步
              <ChevronRight className="size-3.5" />
            </button>
          ) : (
            <button type="button" className="btn btn-primary" disabled={mutation.isPending} onClick={submit}>
              <Fingerprint className="size-3.5" />
              {mutation.isPending ? "注册中…" : "确认注册"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
