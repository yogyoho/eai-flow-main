"use client";

import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  ChevronRight,
  Info,
  RefreshCw,
  Sparkles,
  Undo2,
  Redo2,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  ApiError,
  assertTaskDocument,
  getTaskDocument,
  putTaskDocument,
} from "@/extensions/bid-write/api";
import { ApprovalPanel } from "@/extensions/bid-write/components/ApprovalPanel";
import { FormatProfileCard } from "@/extensions/bid-write/components/FormatProfileCard";
import {
  Badge,
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  Overlay,
  PageHead,
} from "@/extensions/bid-write/components/primitives";
import { STEP_BACK, WORKBENCH_COPY } from "@/extensions/bid-write/copy";
import {
  type AssertRunner,
  type BidWriteEditorFlags,
  type BidWriteEditorHandle,
} from "@/extensions/bid-write/editor/BidWriteEditor";
import {
  editorLocalAssert,
  type AssertSummary,
  type ProvenanceHit,
} from "@/extensions/bid-write/editor/decor";
import { astSections } from "@/extensions/bid-write/editor/outline";
import { type PasteNotice } from "@/extensions/bid-write/editor/paste";
import {
  astPlaceholders,
  sameVariableInfo,
} from "@/extensions/bid-write/editor/placeholders";
import {
  AST_SCHEMA_VERSION,
  type AstJsonNode,
} from "@/extensions/bid-write/editor/schema.gen";
import { addRowInSelection, deleteRowInSelection } from "@/extensions/bid-write/editor/tableOps";
import {
  formatDate,
  formatPercent,
  matrixClauseLabel,
  matrixStatusLabel,
  matrixStatusTone,
  matrixStrategyLabel,
  matrixSummary,
  projectTitle,
} from "@/extensions/bid-write/helpers";
import {
  useBidWriteGaps,
  useBidWriteMatrix,
  useSelectedWriteTask,
  useTaskMetrics,
} from "@/extensions/bid-write/hooks";
import {
  gapLibraryHref,
  rememberTaskPage,
  writeTaskHref,
} from "@/extensions/bid-write/nav";
import type { MatrixRowOut } from "@/extensions/bid-write/types";

export function workbenchSubtitle(projectName: string | null): string {
  return projectName
    ? `${projectName} · ${WORKBENCH_COPY.subtitle}`
    : WORKBENCH_COPY.subtitle;
}

export function fillItemLabel(label: string): string {
  return label.trim() === "" ? WORKBENCH_COPY.unnamedPlaceholder : label;
}

// EAI-CUSTOM 批廿六 M0——PM 编辑器仅客户端挂载(prosemirror-view 不进 SSR 包)
const BidWriteEditor = dynamic(
  () =>
    import("@/extensions/bid-write/editor/BidWriteEditor").then(
      (mod) => mod.BidWriteEditor,
    ),
  {
    ssr: false,
    loading: () => <LoadingBlock label="正在挂载正文编辑器…" />,
  },
);

function normalizeHeading(text: string): string {
  return text
    .replace(/^[一二三四五六七八九十百]+、/, "")
    .replace(/\s+/g, "")
    .toLowerCase();
}

function rowsForHeading(rows: MatrixRowOut[], title: string): MatrixRowOut[] {
  const target = normalizeHeading(title);
  if (!target) return [];
  return rows.filter((row) => {
    const section = normalizeHeading(row.target_section);
    return (
      Boolean(section) &&
      (section === target ||
        section.includes(target) ||
        target.includes(section))
    );
  });
}

export function WorkbenchView() {
  const { taskId, task, isLoading } = useSelectedWriteTask();
  const matrix = useBidWriteMatrix(taskId);
  const gaps = useBidWriteGaps(taskId);
  const metrics = useTaskMetrics(taskId);
  const [activeSection, setActiveSection] = useState<string>("all");

  // 批廿六 M0——编辑器接线:400ms 防抖回传;批廿八 M2——云端 AST 加载。
  // 生产面只允许编辑已从云端成功取回的正式正文;加载中/缺失/失败均不挂编辑器,
  // 避免演示样稿被当成正式正文保存并覆盖云端内容。
  const editorRef = useRef<BidWriteEditorHandle | null>(null);
  const [loadedAst, setLoadedAst] = useState<AstJsonNode | null>(null);
  const [docEpoch, setDocEpoch] = useState(0);
  const [docSource, setDocSource] = useState<
    "loading" | "cloud" | "missing" | "error"
  >("loading");
  const [docError, setDocError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  // 只有云端正文才走后端真执行器;没有正式正文时不挂编辑器,也不产生断言。
  const assertRunner = useMemo<AssertRunner>(() => {
    if (docSource === "cloud" && taskId) {
      return (ast) => assertTaskDocument(taskId, { ast });
    }
    return editorLocalAssert;
  }, [docSource, taskId]);
  const latestAstRef = useRef<AstJsonNode | null>(null);
  const [flags, setFlags] = useState<BidWriteEditorFlags>({
    canUndo: false,
    canRedo: false,
  });
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [currentAst, setCurrentAst] = useState<AstJsonNode | null>(null);
  const [approvalLocked, setApprovalLocked] = useState(false);
  // 批卅六——占位符填写面:点击正文占位符或待填清单「填写」→ Overlay 对话框
  // → fillPlaceholder(system 事务)→ 防抖回传 currentAst → 清单自动消账。
  const [fillDialog, setFillDialog] = useState<{
    slotId: string;
    label: string;
    section: string;
  } | null>(null);
  const [fillDraft, setFillDraft] = useState("");
  // 批卅六-b——全局替换勾选:签署日期/法定代表人等变量在文档中裂成 N 个独立
  // slot(实测日期 12 处、法定代表人 14 处),只填一个=改 1 漏 N-1。默认勾选。
  const [fillPropagate, setFillPropagate] = useState(true);
  const [assertSummary, setAssertSummary] = useState<AssertSummary | null>(
    null,
  );
  const [assertError, setAssertError] = useState(false);

  // 最近任务记忆：进入工作台后同步侧栏默认跳转；rememberTaskPage 内部幂等。
  useEffect(() => {
    if (taskId) {
      rememberTaskPage(taskId, "workbench");
    }
  }, [taskId]);

  // 云端文档加载:每次任务切换/重试先清空旧任务状态,再取正式正文。
  // 取不到正文时显示「尚未生成」空态,加载失败时显示可重试的错误态;
  // 两种情况都不挂编辑器、不允许保存,避免覆盖云端正文或串任务内容。
  useEffect(() => {
    if (!taskId) return;
    let alive = true;
    setLoadedAst(null);
    setCurrentAst(null);
    latestAstRef.current = null;
    setDocSource("loading");
    setDocError(null);
    setSavedAt(null);
    setDirty(false);
    setFlags({ canUndo: false, canRedo: false });
    setApprovalLocked(false);
    setFillDialog(null);
    setFillDraft("");
    setAssertSummary(null);
    setAssertError(false);
    getTaskDocument(taskId)
      .then((doc) => {
        if (!alive) return;
        if (doc.ast) {
          setLoadedAst(doc.ast);
          setCurrentAst(doc.ast);
          setDocSource("cloud");
          setSavedAt(
            doc.updated_at
              ? new Date(doc.updated_at).toLocaleTimeString("zh-CN", {
                  hour12: false,
                })
              : null,
          );
          setDocEpoch((e) => e + 1);
        } else {
          setDocSource("missing");
        }
      })
      .catch((error) => {
        if (!alive) return;
        setDocSource("error");
        setDocError(
          error instanceof ApiError ? error.message : "正文加载失败，请重试。",
        );
      });
    return () => {
      alive = false;
    };
  }, [taskId, reloadNonce]);

  // 断言状态栏(§六):SKIPPED 只进提示不算通过;runner 抛错=「校验未完成」
  const handleAssert = useCallback((s: AssertSummary | null, err: boolean) => {
    setAssertSummary(s);
    setAssertError(err);
  }, []);

  // 溯源跳转提示(3s 消退,Timer 跨次复用)
  const [provJump, setProvJump] = useState<string | null>(null);
  const provTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const handleProvJump = useCallback((hit: ProvenanceHit) => {
    setProvJump(`溯源跳转:${hit.clause_id} → ${hit.anchor || "锚点未登记"}`);
    if (provTimer.current) clearTimeout(provTimer.current);
    provTimer.current = setTimeout(() => setProvJump(null), 3000);
  }, []);
  useEffect(
    () => () => {
      if (provTimer.current) clearTimeout(provTimer.current);
    },
    [],
  );

  // 批廿七 M1——违规即时提示(3s 自动消退);Timer 跨次复用,卸载清算
  const [violation, setViolation] = useState<string | null>(null);
  // 批卅三 T3:首次引导条(localStorage 记忆已读;SSR 安全——惰性初始化在客户端)
  const [guideShown, setGuideShown] = useState<boolean>(false);
  useEffect(() => {
    try {
      setGuideShown(localStorage.getItem("bw_workbench_guide_read") === "1");
    } catch {
      setGuideShown(false);
    }
  }, []);
  const violationTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (violationTimer.current) clearTimeout(violationTimer.current);
    },
    [],
  );
  const handleViolation = useCallback((v: { message: string }) => {
    setViolation(v.message);
    if (violationTimer.current) clearTimeout(violationTimer.current);
    violationTimer.current = setTimeout(() => setViolation(null), 3000);
  }, []);

  // 批三十一 M5——粘贴清洗提示(3s 消退):成功提示剥离格式,拒绝提示改分段/目标结构
  const [pasteNotice, setPasteNotice] = useState<string | null>(null);
  const pasteTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (pasteTimer.current) clearTimeout(pasteTimer.current);
    },
    [],
  );
  const handlePasteSanitized = useCallback((notice: PasteNotice) => {
    let message: string;
    if (notice.rejected === "cross_block") {
      message = "跨段粘贴已拦截：请分段粘贴，避免替换章节结构。";
    } else if (notice.rejected === "unsupported") {
      message = "当前结构不支持直接粘贴：请粘贴到正文段落或表格文本格。";
    } else if (notice.rejected === "empty") {
      message = "剪贴板没有可粘贴文本。";
    } else {
      const format = notice.markupStripped ? "已去除外部格式，" : "";
      message = `已按纯文本粘贴 ${notice.lines} 段（${format}不写入外部标签/样式）。`;
    }
    setPasteNotice(message);
    if (pasteTimer.current) clearTimeout(pasteTimer.current);
    pasteTimer.current = setTimeout(() => setPasteNotice(null), 3000);
  }, []);

  // 批三十二——审批提示（3s 消退）；批准后锁定编辑器
  const [approvalNotice, setApprovalNotice] = useState<string | null>(null);
  const approvalTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (approvalTimer.current) clearTimeout(approvalTimer.current);
    },
    [],
  );
  const handleApprovalNotice = useCallback((message: string) => {
    setApprovalNotice(message);
    if (approvalTimer.current) clearTimeout(approvalTimer.current);
    approvalTimer.current = setTimeout(() => setApprovalNotice(null), 4000);
  }, []);
  const handleApprovalLocked = useCallback((locked: boolean) => {
    setApprovalLocked(locked);
  }, []);
  const handleApprovalSubmitted = useCallback(() => {
    setDirty(false);
    setSavedAt(new Date().toLocaleTimeString("zh-CN", { hour12: false }));
  }, []);

  // 有未保存修改时拦截浏览器关闭/刷新与站内链接跳转;
  // 用户确认离开才继续,避免切换任务/页面时静默丢掉编辑缓冲。
  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    const interceptLink = (event: MouseEvent) => {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey
      ) {
        return;
      }
      const target = event.target;
      const anchor =
        target instanceof Element
          ? target.closest<HTMLAnchorElement>("a[href]")
          : null;
      if (
        !anchor ||
        anchor.target === "_blank" ||
        anchor.hasAttribute("download")
      ) {
        return;
      }
      const href = anchor.getAttribute("href");
      if (!href || href.startsWith("#")) return;
      if (!window.confirm("正文有未保存修改，离开该页会丢失这些修改。确定离开吗？")) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("click", interceptLink, true);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      document.removeEventListener("click", interceptLink, true);
    };
  }, [dirty]);

  const resolveLatestAst = useCallback(() => {
    const editor = editorRef.current;
    const ast =
      editor && typeof editor.serializeNow === "function"
        ? editor.serializeNow()
        : null;
    return ast ?? latestAstRef.current ?? currentAst;
  }, [currentAst]);

  const handleDocChange = useCallback(
    (ast: AstJsonNode, f: BidWriteEditorFlags) => {
      if (docSource !== "cloud") return;
      latestAstRef.current = ast;
      setCurrentAst(ast);
      setFlags(f);
      setDirty(true);
    },
    [docSource],
  );
  const handleSave = useCallback(async () => {
    const editor = editorRef.current;
    // 防御:动态编辑器尚未挂载/测试替身无命令面时,退回最近一次回传的 AST。
    const ast =
      (editor && typeof editor.serializeNow === "function"
        ? editor.serializeNow()
        : null) ?? latestAstRef.current;
    // 守卫:正式正文未成功加载时禁止写入,避免用空文档/演示样稿覆盖云端内容。
    if (!ast || !taskId || saving || docSource !== "cloud") return;
    latestAstRef.current = ast;
    setSaving(true);
    try {
      const doc = await putTaskDocument(taskId, {
        ast,
        schema_version: AST_SCHEMA_VERSION,
      });
      setCurrentAst(ast);
      setDocSource("cloud");
      setDirty(false);
      setSavedAt(
        doc.updated_at
          ? new Date(doc.updated_at).toLocaleTimeString("zh-CN", {
              hour12: false,
            })
          : new Date().toLocaleTimeString("zh-CN", { hour12: false }),
      );
    } catch (e) {
      setViolation(e instanceof ApiError ? e.message : "保存失败,请重试");
      if (violationTimer.current) clearTimeout(violationTimer.current);
      violationTimer.current = setTimeout(() => setViolation(null), 3000);
    } finally {
      setSaving(false);
    }
  }, [taskId, saving, docSource]);

  /** 占位符填写提交:走编辑器 system 事务;成功提示必须带「记得保存」——
   *  填充只进编辑缓冲,云端落库靠保存/提交审批。 */
  const handleFillSubmit = useCallback(() => {
    const dialog = fillDialog;
    if (!dialog) return;
    if (docSource !== "cloud" || approvalLocked) {
      setViolation("正文未就绪或已锁定，未写入任何内容");
      if (violationTimer.current) clearTimeout(violationTimer.current);
      violationTimer.current = setTimeout(() => setViolation(null), 3000);
      return;
    }
    const value = fillDraft.trim();
    if (value === "") {
      setViolation("填写内容不能为空白");
      if (violationTimer.current) clearTimeout(violationTimer.current);
      violationTimer.current = setTimeout(() => setViolation(null), 3000);
      return;
    }
    const ok = editorRef.current?.fillPlaceholder?.(
      dialog.slotId,
      value,
      fillPropagate,
    );
    if (ok) {
      setFillDialog(null);
      setFillDraft("");
      setViolation(
        ok > 1
          ? `已填入「${dialog.label || "占位符"}」＝${value}（全局同步 ${ok} 处，记得保存）`
          : `已填入「${dialog.label || "占位符"}」＝${value}（记得保存）`,
      );
      if (violationTimer.current) clearTimeout(violationTimer.current);
      violationTimer.current = setTimeout(() => setViolation(null), 4000);
    } else {
      setViolation("填入失败：正文里找不到该占位符槽位");
      if (violationTimer.current) clearTimeout(violationTimer.current);
      violationTimer.current = setTimeout(() => setViolation(null), 3000);
    }
  }, [fillDialog, fillDraft, fillPropagate, docSource, approvalLocked]);

  const openFillDialog = useCallback(
    (slotId: string, label: string, value: string, section: string) => {
      if (docSource !== "cloud" || approvalLocked) return;
      setFillDraft(value);
      setFillPropagate(true); // 每次打开默认全局替换(变量语义的默认预期)
      setFillDialog({ slotId, label, section });
    },
    [docSource, approvalLocked],
  );

  // 同变量统计(勾选框文案):与 findVariableHits 同口径(归一化标签+类型+同值/未填)
  const fillSameVar = useMemo(
    () =>
      fillDialog
        ? sameVariableInfo(currentAst, fillDialog.slotId)
        : { label: "", total: 0 },
    [fillDialog, currentAst],
  );

  const rows = useMemo(() => matrix.data?.items ?? [], [matrix.data?.items]);
  const summary = useMemo(() => matrixSummary(rows), [rows]);
  const m = metrics.data?.metrics ?? null;

  const docSections = useMemo(
    () => (currentAst ? astSections(currentAst) : []),
    [currentAst],
  );
  const activeDocSection = useMemo(
    () => docSections.find((section) => section.key === activeSection) ?? null,
    [activeSection, docSections],
  );
  // 待填清单(数据源=最新编辑缓冲 AST;演示值非空=已填,不替用户判断真伪)
  const astFillItems = useMemo(() => astPlaceholders(currentAst), [currentAst]);
  const pendingFills = useMemo(
    () => astFillItems.filter((item) => item.value.trim() === ""),
    [astFillItems],
  );

  useEffect(() => {
    if (
      activeSection !== "all" &&
      !docSections.some((section) => section.key === activeSection)
    ) {
      setActiveSection("all");
    }
  }, [activeSection, docSections]);

  const matchedRows = useMemo(
    () =>
      activeDocSection ? rowsForHeading(rows, activeDocSection.title) : rows,
    [activeDocSection, rows],
  );
  const visibleRows = matchedRows.length > 0 ? matchedRows : rows;

  const activateSection = (key: string) => {
    setActiveSection(key);
    requestAnimationFrame(() => {
      const editor = editorRef.current;
      if (!editor || typeof editor.scrollToSection !== "function") return;
      if (!editor.scrollToSection(key)) {
        handleViolation({ message: "正文中未找到该章节，已保留当前视图。" });
      }
    });
  };

  const gapItems = gaps.data?.items ?? [];
  const noMaterial = gapItems.filter(
    (item) => item.material_state === "无对应素材",
  );
  const assertions = gaps.data?.assertions ?? null;

  return (
    <>
      <PageHead
        icon={BookOpen}
        title="④ 写作工作台"
        subtitle={
          task
            ? `${projectTitle(task)} · ${WORKBENCH_COPY.subtitle}`
            : WORKBENCH_COPY.subtitle
        }
        actions={
          <>
            {taskId && STEP_BACK.workbench && (
              <Link
                href={writeTaskHref(STEP_BACK.workbench, taskId)}
                className="btn btn-sm"
              >
                ← 上一步
              </Link>
            )}
            <Link
              href={
                taskId ? writeTaskHref("review", taskId) : "/bid-write/review"
              }
              className="btn btn-sm"
            >
              预审查
            </Link>
            <Link
              href={
                taskId
                  ? writeTaskHref("generate", taskId)
                  : "/bid-write/generate"
              }
              className="btn pri btn-sm"
            >
              生成配置
              <ArrowRight size={13} aria-hidden="true" />
            </Link>
          </>
        }
      />

      {isLoading ? (
        <LoadingBlock label="正在加载工作台…" />
      ) : !task ? (
        <EmptyState
          icon={BookOpen}
          title="还没有写作项目"
          description="先创建项目并完成响应矩阵确认，再进入工作台。"
          action={
            <Link href="/bid-write" className="btn pri">
              去项目列表
            </Link>
          }
        />
      ) : matrix.isLoading ? (
        <LoadingBlock label="正在加载响应矩阵…" />
      ) : matrix.error ? (
        <ErrorBlock
          error={matrix.error}
          onRetry={() => void matrix.refetch()}
        />
      ) : (
        <>
          {guideShown ? null : (
            <div className="banner info">
              <Info size={15} aria-hidden="true" />
              <span>
                {WORKBENCH_COPY.quickGuide}
              </span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  try {
                    localStorage.setItem("bw_workbench_guide_read", "1");
                  } catch {
                    /* 隐私模式等场景静默降级:本次会话仍显示 */
                  }
                  setGuideShown(true);
                }}
              >
                知道了
              </button>
            </div>
          )}

          {summary.blocked > 0 ? (
            <div className="banner bad">
              <AlertTriangle size={15} aria-hidden="true" />
              <span>
                <b>{summary.blocked} 条记录待人工核对：</b>
                生成前必须回到解析确认清零阻断，否则断言与导出门禁会拦截。
              </span>
            </div>
          ) : null}

          <FormatProfileCard taskId={taskId} />

          <div className="wb bw-mt">
            <aside className="card bw-outline">
              <div className="card-h">
                <h3>文档结构</h3>
                <span className="r">
                  <Badge tone="gray">{docSections.length} 节</Badge>
                </span>
              </div>
              <div className="card-b">
                <button
                  type="button"
                  className={`outline-item ${activeSection === "all" ? "on" : ""}`}
                  onClick={() => activateSection("all")}
                >
                  <span className="oi-t">全部正文</span>
                  <span className="cnt">{rows.length}</span>
                </button>
                {docSections.map((section) => {
                  const sectionRows = rowsForHeading(rows, section.title);
                  const blocked = sectionRows.filter(
                    (row) => row.status === "blocked",
                  ).length;
                  const emptySection = section.textLength === 0;
                  return (
                    <button
                      key={section.key}
                      type="button"
                      className={`outline-item ${activeSection === section.key ? "on" : ""}`}
                      onClick={() => activateSection(section.key)}
                    >
                      <span className="oi-t">{section.title}</span>
                      {emptySection ? (
                        <span className="oi-empty" title="本章暂无内容，可点击进入输入">
                          空
                        </span>
                      ) : null}
                      {blocked > 0 ? (
                        <span
                          className="oi-blocked"
                          title={`${blocked} 条阻断`}
                        >
                          {blocked}
                        </span>
                      ) : null}
                      {sectionRows.length > 0 ? (
                        <span className="cnt">{sectionRows.length}</span>
                      ) : null}
                    </button>
                  );
                })}
                {docSections.length === 0 ? (
                  <p className="bw-muted bw-pad-sm">
                    {docSource === "loading"
                      ? "正在加载正文结构…"
                      : docSource === "missing"
                        ? "尚未生成正文。请先在③生成配置生成正文。"
                        : docSource === "error"
                          ? "正文加载失败，结构暂不可用。"
                          : "正文还没有章节。请先在生成配置中生成正文，或保存一份包含 section 节点的云端文档。"}
                  </p>
                ) : null}
              </div>
              <div className="bw-outline-foot">
                {m ? (
                  <>
                    <span>
                      最近生成 <b>{formatDate(metrics.data?.run_at ?? null)}</b>
                    </span>
                    <Badge
                      tone={
                        m.d0_count > 0
                          ? "warn"
                          : m.assertion_pass_rate === null
                            ? "gray"
                            : "ok"
                      }
                    >
                      {WORKBENCH_COPY.assertionHealth(
                        m.d0_count,
                        formatPercent(m.assertion_pass_rate),
                      )}
                    </Badge>
                  </>
                ) : (
                  <>
                    <span>正文</span>
                    <Badge tone="gray">未生成</Badge>
                  </>
                )}
              </div>
            </aside>

            <section className="card bw-doc">
              <div className="card-h">
                <h3>{activeDocSection?.title ?? "全部正文"}</h3>
                <span className="r">
                  <Badge
                    tone={
                      docSource === "cloud"
                        ? "ok"
                        : docSource === "error"
                          ? "bad"
                          : docSource === "missing"
                            ? "warn"
                            : "gray"
                    }
                  >
                    {docSource === "cloud"
                      ? "云端文档"
                      : docSource === "loading"
                        ? "正文加载中"
                        : docSource === "missing"
                          ? "尚未生成正文"
                          : "正文加载失败"}
                  </Badge>
                  <Badge tone={summary.blocked > 0 ? "bad" : "ok"} dot>
                    {summary.blocked > 0
                      ? `${summary.blocked} 项阻断`
                      : "矩阵无阻断"}
                  </Badge>
                </span>
              </div>
              {docSource === "cloud" ? (
                <ApprovalPanel
                  taskId={taskId}
                  ast={currentAst}
                  cloudReady
                  onLockedChange={handleApprovalLocked}
                  onNotice={handleApprovalNotice}
                  resolveAst={resolveLatestAst}
                  onSubmitted={handleApprovalSubmitted}
                />
              ) : null}
              <div className="ed-toolbar">
                <button
                  type="button"
                  disabled={
                    !flags.canUndo || approvalLocked || docSource !== "cloud"
                  }
                  title="撤销（Ctrl+Z）"
                  onClick={() => editorRef.current?.undo()}
                >
                  <Undo2 size={14} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  disabled={
                    !flags.canRedo || approvalLocked || docSource !== "cloud"
                  }
                  title="重做（Ctrl+Y）"
                  onClick={() => editorRef.current?.redo()}
                >
                  <Redo2 size={14} aria-hidden="true" />
                </button>
                <span className="sep" />
                <button
                  type="button"
                  disabled={approvalLocked || docSource !== "cloud"}
                  title="表格加行（光标点在响应表/清单表内；价格表不支持）"
                  onClick={() => {
                    const ok = editorRef.current?.execTableOp(addRowInSelection) ?? false;
                    if (!ok) setViolation("表格加行不可用：请先把光标点进响应表/清单表的单元格内（价格表属报价面，不支持加行）");
                  }}
                >
                  ＋行
                </button>
                <button
                  type="button"
                  disabled={approvalLocked || docSource !== "cloud"}
                  title="表格删行（删除光标所在行；价格表不支持，表格至少保留一行）"
                  onClick={() => {
                    const ok = editorRef.current?.execTableOp(deleteRowInSelection) ?? false;
                    if (!ok) setViolation("表格删行不可用：光标需在响应表/清单表的行内，且表格至少保留一行（价格表不支持）");
                  }}
                >
                  －行
                </button>
                <span className="sep" />
                <button
                  type="button"
                  disabled={saving || approvalLocked || docSource !== "cloud"}
                  title={
                    approvalLocked
                      ? "正文已批准或审批中并锁定；驳回后方可继续编辑"
                      : docSource !== "cloud"
                        ? "正式正文未就绪，不能保存"
                        : "保存=写入云端正文存储"
                  }
                  onClick={() => void handleSave()}
                >
                  {saving ? "保存中…" : "保存"}
                </button>
                <button type="button" disabled title="重审接口尚未接入">
                  <RefreshCw size={14} aria-hidden="true" />
                  重审受影响断言
                </button>
                <span className="ed-spacer" />
                <button
                  type="button"
                  disabled
                  title="AI 建议需要生成正文与断言快照"
                >
                  <Sparkles size={14} aria-hidden="true" />
                  查看 AI 建议
                </button>
              </div>
              {violation ? (
                <div className="ed-notice" role="status">
                  {violation}
                </div>
              ) : null}
              {provJump ? (
                <div className="ed-notice" role="status">
                  {provJump}
                </div>
              ) : null}
              {pasteNotice ? (
                <div className="ed-notice" role="status">
                  {pasteNotice}
                </div>
              ) : null}
              {approvalNotice ? (
                <div className="ed-notice" role="status">
                  {approvalNotice}
                </div>
              ) : null}
              {activeDocSection?.textLength === 0 ? (
                <div className="ed-notice" role="status">
                  「{activeDocSection.title}
                  」本章暂无内容：把光标点进下方标题后的空白行直接输入（Enter
                  换行）；需要填的占位符见右侧「待填清单」。
                </div>
              ) : null}
              <div className="doc-body">
                {docSource === "cloud" && loadedAst ? (
                  <BidWriteEditor
                    key={docEpoch}
                    initialAst={loadedAst}
                    onReady={(handle) => {
                      editorRef.current = handle;
                    }}
                    onDocChange={handleDocChange}
                    onViolation={handleViolation}
                    assertRunner={assertRunner}
                    onAssert={handleAssert}
                    onProvenanceJump={handleProvJump}
                    onPlaceholderSelect={(info) =>
                      openFillDialog(
                        info.slotId,
                        info.label,
                        info.value,
                        activeDocSection?.title ?? "",
                      )
                    }
                    onPasteSanitized={handlePasteSanitized}
                    readOnly={approvalLocked}
                    ariaLabel="投标正文编辑器（云端文档）"
                  />
                ) : docSource === "loading" ? (
                  <LoadingBlock label="正在加载正式正文…" />
                ) : docSource === "missing" ? (
                  <div className="banner warn" role="status">
                    <AlertTriangle size={15} aria-hidden="true" />
                    <span>
                      <b>尚未生成正式正文。</b>
                      演示样稿不能作为正式投标文件保存；请先在③生成配置生成正文，再回到本页编辑。
                    </span>
                    {taskId ? (
                      <Link
                        href={writeTaskHref("generate", taskId)}
                        className="btn btn-sm"
                      >
                        去生成正文
                      </Link>
                    ) : null}
                  </div>
                ) : (
                  <div className="banner bad" role="status">
                    <AlertTriangle size={15} aria-hidden="true" />
                    <span>
                      <b>正式正文加载失败。</b>
                      {docError ?? "请检查网络后重试。"}
                      为避免覆盖云端正文，本页已禁用编辑和保存。
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => setReloadNonce((value) => value + 1)}
                    >
                      重新加载
                    </button>
                  </div>
                )}
                <div className="bw-doc-sub">
                  <b>响应矩阵底稿</b>
                  <span>
                    {visibleRows.length} 条要求
                    {activeDocSection && matchedRows.length === 0
                      ? "（该章节未绑定矩阵行，显示全部）"
                      : ""}
                  </span>
                </div>
                {visibleRows.length === 0 ? (
                  <p className="bw-muted">当前章节没有矩阵行。</p>
                ) : (
                  <div className="tbl-wrap">
                    <table className="tbl dense">
                      <thead>
                        <tr>
                          <th>条款</th>
                          <th>要求摘录</th>
                          <th>策略</th>
                          <th>状态</th>
                        </tr>
                      </thead>
                      <tbody>
                        {visibleRows.map((row) => (
                          <tr key={row.clause_id}>
                            <td className="mono bw-nowrap">{row.clause_id}</td>
                            <td>
                              <span
                                className="excerpt ellipsis"
                                title={row.requirement}
                              >
                                {row.requirement
                                  ? row.requirement
                                  : "（空要求）"}
                              </span>
                            </td>
                            <td className="bw-nowrap">
                              {matrixStrategyLabel(row.strategy)}
                              {row.star ? (
                                <span className="star"> ★</span>
                              ) : null}
                            </td>
                            <td>
                              <Badge tone={matrixStatusTone(row)} dot>
                                {matrixStatusLabel(row.status)}
                              </Badge>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>

            <aside className="bw-side">
              <div className="card">
                <div className="card-h">
                  <h3>待填清单</h3>
                  <span className="r">
                    <Badge
                      tone={
                        docSource !== "cloud"
                          ? "gray"
                          : pendingFills.length > 0
                            ? "warn"
                            : "ok"
                      }
                      dot
                    >
                      {docSource !== "cloud"
                        ? "待正文就绪"
                        : `待填 ${pendingFills.length} / ${astFillItems.length}`}
                    </Badge>
                  </span>
                </div>
                <div className="card-b">
                  {docSource === "loading" ? (
                    <p className="bw-muted">正在加载正式正文，待填清单稍后显示。</p>
                  ) : docSource === "missing" ? (
                    <p className="bw-muted">
                      尚未生成正式正文，因此没有可填写的占位符。请先完成③生成配置。
                    </p>
                  ) : docSource === "error" ? (
                    <p className="bw-muted">
                      正式正文加载失败，待填清单不可用；请先重新加载正文。
                    </p>
                  ) : pendingFills.length === 0 ? (
                    <p className="bw-muted">
                      占位符已全部填写。金额与总价请走③生成配置单价录入。
                    </p>
                  ) : (
                    <>
                      <ul className="bw-side-list">
                        {pendingFills.slice(0, 8).map((item) => (
                          <li
                            key={item.slotId || item.label}
                            className="bw-fill-item"
                          >
                            <span title={item.source || item.section}>
                              {fillItemLabel(item.label) ||
                                item.placeholderType ||
                                "未标注占位符"}
                            </span>
                            <button
                              type="button"
                              className="btn btn-sm soft"
                              disabled={approvalLocked || docSource !== "cloud"}
                              onClick={() =>
                                openFillDialog(
                                  item.slotId,
                                  item.label,
                                  item.value,
                                  item.section,
                                )
                              }
                            >
                              填写
                            </button>
                          </li>
                        ))}
                      </ul>
                      {pendingFills.length > 8 ? (
                        <p className="bw-muted bw-mt-sm">
                          另有 {pendingFills.length - 8} 项待填…
                        </p>
                      ) : null}
                    </>
                  )}
                </div>
              </div>

              <div className="card">
                <div className="card-h">
                  <h3>素材缺口</h3>
                  <span className="r">
                    <Badge tone={noMaterial.length > 0 ? "bad" : "ok"}>
                      {noMaterial.length} / {gapItems.length}
                    </Badge>
                  </span>
                </div>
                <div className="card-b">
                  {gaps.isLoading ? (
                    <LoadingBlock label="加载素材缺口…" />
                  ) : noMaterial.length === 0 ? (
                    <p className="bw-muted">没有待补素材。</p>
                  ) : (
                    <ul className="bw-side-list">
                      {noMaterial.slice(0, 8).map((item) => (
                        <li key={item.clause_id}>
                          <span className="mono">
                            {matrixClauseLabel(item.clause_id)}
                          </span>
                          <span title={item.requirement}>
                            {item.requirement}
                          </span>
                          {item.star ? <span className="star">★</span> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                  {noMaterial.length > 8 ? (
                    <p className="bw-muted bw-mt-sm">
                      另有 {noMaterial.length - 8} 条缺口…
                    </p>
                  ) : null}
                  {noMaterial.length > 0 ? (
                    <Link
                      href={gapLibraryHref(
                        noMaterial[0]?.requirement ?? "",
                        taskId,
                      )}
                      className="btn btn-sm soft bw-full bw-mt-sm"
                    >
                      去资质素材库补录
                    </Link>
                  ) : null}
                  <Link
                    href={
                      taskId
                        ? writeTaskHref("materials", taskId)
                        : "/bid-write/materials"
                    }
                    className="btn btn-sm soft bw-full"
                  >
                    查看全部缺口
                  </Link>
                </div>
              </div>

              <div className="card bw-mt">
                <div className="card-h">
                  <h3>预审查</h3>
                  <span className="r">
                    {assertions ? (
                      <Badge tone={assertions.blocked ? "bad" : "ok"} dot>
                        {assertions.blocked ? "阻断" : "通过"}
                      </Badge>
                    ) : (
                      <Badge tone="gray">未执行</Badge>
                    )}
                  </span>
                </div>
                <div className="card-b">
                  {assertions ? (
                    <>
                      <div className="bw-inline-facts bw-facts-col">
                        <span>
                          执行时间 <b>{formatDate(assertions.run_at)}</b>
                        </span>
                        <span>
                          待补 <b>{assertions.pending.length}</b> · 跳过{" "}
                          <b>{assertions.skipped.length}</b>
                        </span>
                      </div>
                      {assertions.pending.slice(0, 4).map((item) => (
                        <div className="bw-mini-item" key={item.assertion_id}>
                          <span className="mono">{item.assertion_id}</span>
                          <span>{item.message}</span>
                        </div>
                      ))}
                      {assertions.pending.length > 4 ? (
                        <p className="bw-muted">
                          另有 {assertions.pending.length - 4} 条待补…
                        </p>
                      ) : null}
                    </>
                  ) : (
                    <p className="bw-muted">
                      尚未执行断言。导出门禁在执行后才会给出明确判定。
                    </p>
                  )}
                  <Link
                    href={
                      taskId
                        ? writeTaskHref("review", taskId)
                        : "/bid-write/review"
                    }
                    className="btn btn-sm soft bw-full"
                  >
                    查看预审查
                  </Link>
                </div>
              </div>
            </aside>
          </div>

          <div className="statusbar">
            <span
              className={
                dirty || docSource !== "cloud" ? "dot-warn" : "dot-ok"
              }
            />
            <span>
              矩阵 {summary.total} 行 · 已确认 {summary.confirmed} · 阻断{" "}
              {summary.blocked}
            </span>
            <span className="sep" />
            <span>素材缺口 {noMaterial.length}</span>
            <span className="sep" />
            <span>
              预审查{" "}
              {assertions ? (assertions.blocked ? "阻断" : "可导出") : "未执行"}
            </span>
            <span className="sep" />
            {assertError ? (
              <span title="断言服务不可用——导出判定以预审查为准,不默认放行">
                校验未完成
              </span>
            ) : assertSummary ? (
              <span
                title={assertSummary.skipped
                  .map((s) => `${s.code}:${s.reason ?? ""}`)
                  .join(";")}
              >
                {WORKBENCH_COPY.submitChecks(
                  assertSummary.d0,
                  assertSummary.d1,
                  assertSummary.d2,
                )}
                {assertSummary.skipped.length > 0
                  ? ` · 因 ${assertSummary.skipped.map((s) => s.code).join("/")} 跳过 ${assertSummary.skipped.reduce((a, b) => a + b.count, 0)}(不算通过)`
                  : ""}
              </span>
            ) : (
              <span>校验待运行</span>
            )}
            <span className="sep" />
            <span>
              保存{" "}
              {dirty
                ? "有未保存修改"
                : savedAt ??
                  (docSource === "cloud"
                    ? "已加载"
                    : docSource === "loading"
                      ? "加载中…"
                      : "未就绪")}
            </span>
            {m ? (
              <>
                <span className="sep" />
                <span>
                  人工编辑占比 {formatPercent(m.manual_edit_ratio)} · 耗时{" "}
                  {(m.latency_ms / 1000).toFixed(1)}s
                </span>
              </>
            ) : null}
            <span className="grow" />
            {taskId ? (
              <Link
                href={writeTaskHref("export", taskId)}
                className="bw-inline-link"
              >
                去导出
                <ChevronRight size={12} aria-hidden="true" />
              </Link>
            ) : null}
          </div>

          <Overlay
            open={fillDialog !== null}
            title={`填写占位符${fillDialog?.label ? `：${fillDialog.label}` : ""}`}
            subtitle={
              fillDialog?.section
                ? `所在章节：${fillDialog.section}`
                : "填写写入编辑缓冲，点「保存」后落云端"
            }
            onClose={() => {
              setFillDialog(null);
              setFillDraft("");
            }}
            footer={
              <>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setFillDialog(null);
                    setFillDraft("");
                  }}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="btn pri"
                  disabled={
                    fillDraft.trim() === "" ||
                    approvalLocked ||
                    docSource !== "cloud"
                  }
                  onClick={handleFillSubmit}
                >
                  填入
                </button>
              </>
            }
          >
            <label className="field">
              <span>填写内容</span>
              <input
                className="inp"
                value={fillDraft}
                autoFocus
                aria-label="占位符填写内容"
                placeholder="如 2026-11-20 或 采购编号原文"
                onChange={(event) => setFillDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") handleFillSubmit();
                }}
              />
            </label>
            {fillSameVar.total > 1 ? (
              <label className="field bw-fill-propagate">
                <input
                  type="checkbox"
                  checked={fillPropagate}
                  aria-label="同步填充所有相同变量"
                  onChange={(event) => setFillPropagate(event.target.checked)}
                />
                <span>
                  全局替换：同步填充所有「{fillSameVar.label || "同变量"}
                  」占位符（含未填，共 {fillSameVar.total} 处）
                </span>
              </label>
            ) : null}
            <p className="bw-muted bw-mt-sm">
              金额与大写金额由报价内核计算，请走③生成配置录入单价后「重建正文」；
              此处填写适用于采购编号、日期等文本类槽位。
            </p>
          </Overlay>
        </>
      )}
    </>
  );
}
