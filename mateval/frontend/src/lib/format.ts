/**
 * 展示格式化与状态→色调映射（EAI-CUSTOM）。
 *
 * 色调映射依据详细设计 §11.7「状态与色彩映射」；后端状态值可能是
 * 英文码或中文，两套都收。缺字段统一回退 "—"（任务要求 dashboard 等接口字段缺失要兜底）。
 */

/** 千分位；空值 → "—"。 */
export function fmtNum(v: number | string | null | undefined): string {
  const n = typeof v === "string" ? Number(v) : v;
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return n.toLocaleString("en-US");
}

/** 分数（0.913 三位小数）；空值 → "—"。 */
export function fmtScore(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return Number(v).toFixed(3);
}

/** 置信度（0.95 两位小数）；空值 → "—"。 */
export function fmtConf(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return Number(v).toFixed(2);
}

/** 比例 → 百分比（0.47 → "47%"）；>1 视为已是百分数；空值 → "—"。 */
export function fmtPercent(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return `${Math.round(n <= 1 ? n * 100 : n)}%`;
}

/** 比例 → 一位小数百分比（0.8824 → "88.2%"），用于覆盖率 / 占比这类需要精度的口径。 */
export function fmtPercent1(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return `${(n <= 1 ? n * 100 : n).toFixed(1)}%`;
}

/** 报告展示号：report_id 已带 @vN 时原样返回，否则补版本后缀。 */
export function reportDisplayId(id: string | null | undefined, version?: string | null): string {
  if (!id) return "—";
  if (id.includes("@")) return id;
  return version ? `${id}@${version}` : id;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

/** "2026-11-27 09:42"；解析失败原样返回；空值 → "—"。 */
export function fmtDateTime(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return v;
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** "11-27 09:42"（工作台最近发布列表用）。 */
export function fmtShortTime(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return v;
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 耗时 "14:22"（分钟:秒）；输入秒数。 */
export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds) || seconds < 0) return "—";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${pad(s)}`;
}

/** 从任意对象按点路径取数（"datasets.total"），取不到返回 undefined。 */
export function pickNumber(obj: unknown, paths: string[]): number | undefined {
  for (const path of paths) {
    let cur: unknown = obj;
    for (const key of path.split(".")) {
      if (cur && typeof cur === "object" && key in (cur as Record<string, unknown>)) {
        cur = (cur as Record<string, unknown>)[key];
      } else {
        cur = undefined;
        break;
      }
    }
    const n = typeof cur === "string" ? Number(cur) : (cur as number | undefined);
    if (typeof n === "number" && !Number.isNaN(n)) return n;
  }
  return undefined;
}

/** 从任意对象取第一个存在的字符串字段。 */
export function pickString(obj: unknown, paths: string[]): string | undefined {
  for (const path of paths) {
    let cur: unknown = obj;
    for (const key of path.split(".")) {
      if (cur && typeof cur === "object" && key in (cur as Record<string, unknown>)) {
        cur = (cur as Record<string, unknown>)[key];
      } else {
        cur = undefined;
        break;
      }
    }
    if (typeof cur === "string" && cur) return cur;
  }
  return undefined;
}

// ── 领域 / 数据分级 ──────────────────────────────────────────────────────────

const DOMAIN_LABELS: Record<string, string> = {
  steel: "钢铁",
  nonferrous: "有色金属",
  inorganic: "无机非金属",
  fiber: "纤维复合材料",
  fiber_composite: "纤维复合材料",
  frontier: "前沿材料",
  polymer: "高分子",
  coating: "涂料涂层",
};

export function domainLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return DOMAIN_LABELS[v] ?? v;
}

export type PillTone = "gray" | "main" | "ok" | "warn" | "err" | "info";

const DATA_CLASS: Record<string, { label: string; tone: PillTone }> = {
  public: { label: "公开", tone: "gray" },
  internal: { label: "内部", tone: "info" },
  high_value: { label: "高值", tone: "err" },
  highvalue: { label: "高值", tone: "err" },
  restricted: { label: "高值", tone: "err" },
};

export function dataClassInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return DATA_CLASS[v.toLowerCase()] ?? { label: v, tone: "gray" };
}

// ── 任务 / 阶段 / 报告状态 ──────────────────────────────────────────────────

const TASK_STATUS: Record<string, { label: string; tone: PillTone }> = {
  succeeded: { label: "成功", tone: "ok" },
  success: { label: "成功", tone: "ok" },
  成功: { label: "成功", tone: "ok" },
  已完成: { label: "已完成", tone: "ok" },
  completed: { label: "已完成", tone: "ok" },
  running: { label: "进行中", tone: "main" },
  processing: { label: "进行中", tone: "main" },
  pending: { label: "排队中", tone: "gray" },
  进行中: { label: "进行中", tone: "main" },
  pending_review: { label: "待复核", tone: "warn" },
  waiting_review: { label: "待复核", tone: "warn" },
  review: { label: "待复核", tone: "warn" },
  待复核: { label: "待复核", tone: "warn" },
  suspended: { label: "已挂起", tone: "warn" },
  paused: { label: "已挂起", tone: "warn" },
  已挂起: { label: "已挂起", tone: "warn" },
  挂起: { label: "已挂起", tone: "warn" },
  failed: { label: "失败", tone: "err" },
  失败: { label: "失败", tone: "err" },
  cancelled: { label: "已取消", tone: "gray" },
  canceled: { label: "已取消", tone: "gray" },
  已取消: { label: "已取消", tone: "gray" },
  取消: { label: "已取消", tone: "gray" },
  timeout: { label: "超时", tone: "err" },
  超时: { label: "超时", tone: "err" },
};

export function taskStatusInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return TASK_STATUS[v.toLowerCase()] ?? TASK_STATUS[v] ?? { label: v, tone: "gray" };
}

const TRIGGER_LABELS: Record<string, string> = {
  manual: "手动",
  手动: "手动",
  ingestion: "入库",
  ingest: "入库",
  on_register: "入库",
  入库: "入库",
  schedule: "定期",
  scheduled: "定期",
  periodic: "定期",
  定期: "定期",
  repro: "复现",
  复现: "复现",
  recompute: "复算",
  复算: "复算",
  appeal: "申诉",
  dispute: "申诉",
  申诉: "申诉",
};

export function triggerLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return TRIGGER_LABELS[v.toLowerCase()] ?? TRIGGER_LABELS[v] ?? v;
}

const STAGE_LABELS: Record<string, string> = {
  prepare: "准备",
  evidence: "证据采集",
  compute: "指标计算",
  gate: "门控判定",
  aggregate: "聚合",
  explain: "解释生成",
  review: "人工复核",
  publish: "发布",
};

export function stageLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return STAGE_LABELS[v.toLowerCase()] ?? STAGE_LABELS[v] ?? v;
}

const STAGE_STATUS: Record<string, { label: string; tone: PillTone }> = {
  done: { label: "完成", tone: "ok" },
  succeeded: { label: "完成", tone: "ok" },
  completed: { label: "完成", tone: "ok" },
  完成: { label: "完成", tone: "ok" },
  approved: { label: "通过", tone: "ok" },
  通过: { label: "通过", tone: "ok" },
  published: { label: "已发布", tone: "ok" },
  running: { label: "进行中", tone: "main" },
  进行中: { label: "进行中", tone: "main" },
  failed: { label: "失败", tone: "err" },
  失败: { label: "失败", tone: "err" },
  pending: { label: "等待", tone: "gray" },
  waiting: { label: "等待", tone: "gray" },
  等待: { label: "等待", tone: "gray" },
  skipped: { label: "跳过", tone: "gray" },
  跳过: { label: "跳过", tone: "gray" },
};

export function stageStatusInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return STAGE_STATUS[v.toLowerCase()] ?? STAGE_STATUS[v] ?? { label: v, tone: "gray" };
}

const REPORT_STATUS: Record<string, { label: string; tone: PillTone }> = {
  draft: { label: "草稿", tone: "gray" },
  草稿: { label: "草稿", tone: "gray" },
  in_review: { label: "复核中", tone: "warn" },
  reviewing: { label: "复核中", tone: "warn" },
  复核中: { label: "复核中", tone: "warn" },
  rejected: { label: "已驳回", tone: "err" },
  已驳回: { label: "已驳回", tone: "err" },
  ready: { label: "可发布", tone: "info" },
  publishable: { label: "可发布", tone: "info" },
  可发布: { label: "可发布", tone: "info" },
  published: { label: "已发布", tone: "ok" },
  已发布: { label: "已发布", tone: "ok" },
  生效: { label: "生效", tone: "ok" },
  superseded: { label: "已被替代", tone: "gray" },
  已被替代: { label: "已被替代", tone: "gray" },
  disputed: { label: "申诉中", tone: "warn" },
  申诉中: { label: "申诉中", tone: "warn" },
};

export function reportStatusInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return REPORT_STATUS[v.toLowerCase()] ?? REPORT_STATUS[v] ?? { label: v, tone: "gray" };
}

/** 等级 → 徽标色调：A ok / B main / C warn / D err / 受限 gray（§11.7）。 */
export function gradeTone(grade: string | null | undefined): PillTone {
  switch ((grade ?? "").toUpperCase()) {
    case "A":
      return "ok";
    case "B":
      return "main";
    case "C":
      return "warn";
    case "D":
      return "err";
    default:
      return "gray";
  }
}

/** 等级显示文本：limited → 受限。 */
export function gradeLabel(grade: string | null | undefined): string {
  if (!grade) return "—";
  const v = grade.toLowerCase();
  if (v === "limited" || v === "受限") return "受限";
  return grade.toUpperCase();
}

const VERDICT: Record<string, { label: string; tone: PillTone }> = {
  excellent: { label: "优", tone: "ok" },
  优: { label: "优", tone: "ok" },
  good: { label: "良", tone: "main" },
  良: { label: "良", tone: "main" },
  pass: { label: "合格", tone: "info" },
  qualified: { label: "合格", tone: "info" },
  合格: { label: "合格", tone: "info" },
  fail: { label: "不合格", tone: "err" },
  不合格: { label: "不合格", tone: "err" },
  na: { label: "不可评", tone: "gray" },
  not_applicable: { label: "不可评", tone: "gray" },
  不可评: { label: "不可评", tone: "gray" },
};

export function verdictInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return VERDICT[v.toLowerCase()] ?? VERDICT[v] ?? { label: v, tone: "gray" };
}

// ── 复核任务 / 节点 / 审计 ──────────────────────────────────────────────────

const REVIEW_KIND: Record<string, { label: string; tone: PillTone }> = {
  eval_sample: { label: "评价抽样", tone: "main" },
  gate_hit: { label: "门控命中", tone: "err" },
  low_confidence: { label: "低置信", tone: "warn" },
  gen_assay: { label: "鉴定复核", tone: "info" },
  publish_approval: { label: "发布审批", tone: "main" },
  recompute_check: { label: "复算抽检", tone: "gray" },
  arbitration: { label: "争议仲裁", tone: "info" },
};

export function reviewKindInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return REVIEW_KIND[v.toLowerCase()] ?? { label: v, tone: "gray" };
}

const REVIEW_STATUS: Record<string, { label: string; tone: PillTone }> = {
  pending: { label: "待处理", tone: "warn" },
  assigned: { label: "已认领", tone: "main" },
  decided: { label: "已复核", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  closed: { label: "已关闭", tone: "gray" },
  overdue: { label: "已超时", tone: "err" },
};

export function reviewStatusInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return REVIEW_STATUS[v.toLowerCase()] ?? { label: v, tone: "gray" };
}

/** SLA 剩余：返回 { text, tone, overdue }，用于复核队列倒计时。 */
export function slaRemaining(due: string | null | undefined): { text: string; tone: PillTone; overdue: boolean } {
  if (!due) return { text: "—", tone: "gray", overdue: false };
  const ms = new Date(due).getTime() - Date.now();
  if (Number.isNaN(ms)) return { text: "—", tone: "gray", overdue: false };
  const overdue = ms < 0;
  const totalMinutes = Math.floor(Math.abs(ms) / 60000);
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  const text = days > 0 ? `${days} 天 ${hours} 小时` : hours > 0 ? `${hours} 小时 ${minutes} 分` : `${minutes} 分`;
  if (overdue) return { text: `超时 ${text}`, tone: "err", overdue: true };
  return { text, tone: totalMinutes < 12 * 60 ? "warn" : "gray", overdue: false };
}

const NODE_KIND: Record<string, string> = {
  center: "中心节点",
  node: "分节点",
};

export function nodeKindLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return NODE_KIND[v.toLowerCase()] ?? v;
}

const AUDIT_ACTOR: Record<string, string> = {
  user: "用户",
  system: "系统",
  node: "节点",
  service: "服务",
};

export function auditActorLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return AUDIT_ACTOR[v.toLowerCase()] ?? v;
}

// ── 鉴定 / 复现 / 价值 ──────────────────────────────────────────────────────

const GEN_VERDICT: Record<string, { label: string; tone: PillTone }> = {
  no_sign: { label: "无合成迹象", tone: "ok" },
  suspected: { label: "疑似合成", tone: "warn" },
  likely: { label: "较可能合成", tone: "err" },
  generated: { label: "判定合成", tone: "err" },
  uncertain: { label: "不确定", tone: "gray" },
  conflict: { label: "结论冲突", tone: "warn" },
  failed: { label: "鉴定失败", tone: "err" },
};

export function genVerdictInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return GEN_VERDICT[v.toLowerCase()] ?? { label: v, tone: "gray" };
}

const GEN_REVIEW: Record<string, { label: string; tone: PillTone }> = {
  pending: { label: "待复核", tone: "warn" },
  approved: { label: "已复核", tone: "ok" },
  rejected: { label: "已驳回", tone: "err" },
  confirmed: { label: "已确认冲突", tone: "err" },
  done: { label: "复核已完成", tone: "ok" },
  conflict: { label: "冲突待裁定", tone: "err" },
  not_required: { label: "无需复核", tone: "gray" },
};

export function genReviewInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return GEN_REVIEW[v.toLowerCase()] ?? { label: v, tone: "gray" };
}

const SCENARIO_LABELS: Record<string, string> = {
  training: "模型训练",
  trading: "数据交易",
  regulation: "监管评估",
};

export function scenarioLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return SCENARIO_LABELS[v.toLowerCase()] ?? v;
}

const VALUE_DIM_LABELS: Record<string, string> = {
  scarcity: "稀缺性",
  demand: "需求热度",
  coverage: "覆盖度",
  reuse: "复用度",
  enablement: "赋能成效",
  rights: "权益清晰度",
  economy: "经济参考值",
};

/** 价值评估七维展示名（后端 dims/attribution 的 dimension 键）。 */
export function valueDimLabel(v: string | null | undefined): string {
  if (!v) return "—";
  return VALUE_DIM_LABELS[v.toLowerCase()] ?? v;
}

const VALUE_STATUS: Record<string, { label: string; tone: PillTone }> = {
  completed: { label: "已完成", tone: "ok" },
  succeeded: { label: "已完成", tone: "ok" },
  running: { label: "计算中", tone: "main" },
  pending: { label: "排队中", tone: "gray" },
  failed: { label: "失败", tone: "err" },
  not_evaluable: { label: "不可评", tone: "gray" },
};

export function valueStatusInfo(v: string | null | undefined): { label: string; tone: PillTone } {
  if (!v) return { label: "—", tone: "gray" };
  return VALUE_STATUS[v.toLowerCase()] ?? { label: v, tone: "gray" };
}

const DIM_LABELS: Record<string, string> = {
  TRU: "溯源可信",
  REL: "可靠性",
  AIU: "可用性",
  REP: "复现性",
  GEN: "生成合规",
  DOC: "文档完备",
};

export function dimLabel(v: string | null | undefined): string {
  if (!v) return "—";
  const key = v.toUpperCase();
  return DIM_LABELS[key] ? `${key} ${DIM_LABELS[key]}` : v;
}

export const SCOPE_DIMS = ["TRU", "REL", "AIU", "GEN", "REP"] as const;

/** 等级分布条目的展示名（工作台等级分布卡）。 */
export function gradeDistLabel(key: string): string {
  switch (key) {
    case "A":
      return "A 级（≥ 0.90）";
    case "B":
      return "B 级（≥ 0.75）";
    case "C":
      return "C 级（≥ 0.60）";
    case "D":
      return "D 级";
    case "limited":
      return "评价受限";
    default:
      return key;
  }
}

/** 等级分布条颜色（工作台等级分布卡，照原型）。 */
export function gradeDistColor(key: string): string {
  switch (key) {
    case "A":
      return "bg-success-500";
    case "B":
      return "bg-main-500";
    case "C":
      return "bg-warn-700";
    case "D":
      return "bg-error-500";
    default:
      return "bg-gray-300";
  }
}
