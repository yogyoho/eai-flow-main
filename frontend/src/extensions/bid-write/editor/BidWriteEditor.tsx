// EAI-CUSTOM 批廿六 M0——PM EditorView React 壳:useEffect 建观(SSR 安全)、
// 400ms 防抖 serialize 回调、undo/redo/serializeNow 命令柄(方案 §三/§六)。
"use client";

import { redo as redoCmd, undo as undoCmd } from "prosemirror-history";
import { type EditorState, type Transaction } from "prosemirror-state";
import { EditorView } from "prosemirror-view";
import {
  useCallback,
  forwardRef,
  useImperativeHandle,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  type ConstraintViolation,
  type PlaceholderSelectInfo,
} from "@/extensions/bid-write/editor/constraints";
import {
  applyAssertionStates,
  summarize,
  type AssertPayload,
  type AssertSummary,
} from "@/extensions/bid-write/editor/decor";
import { shouldScheduleDocChange } from "@/extensions/bid-write/editor/dispatchPolicy";
import { serializeDoc } from "@/extensions/bid-write/editor/doc";
import { findSectionPos } from "@/extensions/bid-write/editor/outline";
import { type PasteNotice } from "@/extensions/bid-write/editor/paste";
import {
  setPlaceholderValue,
  setPlaceholderVariable,
} from "@/extensions/bid-write/editor/placeholderOps";
import { type AstJsonNode } from "@/extensions/bid-write/editor/schema.gen";
import {
  createBidWriteEditorState,
  type OnProvenanceJump,
} from "@/extensions/bid-write/editor/state";

export interface BidWriteEditorFlags {
  canUndo: boolean;
  canRedo: boolean;
}

export interface BidWriteEditorHandle {
  undo(): void;
  redo(): void;
  serializeNow(): AstJsonNode | null;
  /** 滚动到正文目录项;key="all" 回顶部。找不到返回 false。 */
  scrollToSection(key: string): boolean;
  /** 批卅三 T1:执行表格行操作(加行/删行等 tableOps 事务);不可用返回 false。 */
  execTableOp(op: (state: EditorState) => Transaction | null): boolean;
  /**
   * 占位符填值(system 事务;slot 不存在/值空白返回 0 不猜)。
   * propagate=true=同变量全局替换(归一化标签+类型+同值/未填全命中),
   * 返回受影响原子数——「改一处漏 N-1 处」的废标隐患由此封堵。
   */
  fillPlaceholder(slotId: string, value: string, propagate?: boolean): number;
}

/** 断言执行器(批三十:云端文档走后端真执行器;演示文档走本地演示执行器)。
 *  null/抛错=校验未完成——绝不回退假绿。 */
export type AssertRunner = (
  ast: AstJsonNode,
) => AssertPayload | null | Promise<AssertPayload | null>;

interface BidWriteEditorProps {
  initialAst: AstJsonNode;
  /** 命令柄通道(next/dynamic 不转发 ref——撤销/重做/序列化/填槽必须走此回调,
   *  批卅六可用性修复;useImperativeHandle 保留供单测 ref mock)。 */
  onReady?: (handle: BidWriteEditorHandle) => void;
  onDocChange?: (ast: AstJsonNode, flags: BidWriteEditorFlags) => void;
  onViolation?: (violation: ConstraintViolation) => void;
  assertRunner?: AssertRunner;
  onAssert?: (summary: AssertSummary | null, error: boolean) => void;
  onProvenanceJump?: OnProvenanceJump;
  onPlaceholderSelect?: (info: PlaceholderSelectInfo) => void;
  onPasteSanitized?: (notice: PasteNotice) => void;
  debounceMs?: number;
  ariaLabel?: string;
  readOnly?: boolean;
}

export const BidWriteEditor = forwardRef<
  BidWriteEditorHandle,
  BidWriteEditorProps
>(function BidWriteEditor(
  {
    initialAst,
    onReady,
    onDocChange,
    onViolation,
    assertRunner,
    onAssert,
    onProvenanceJump,
  onPlaceholderSelect,
    onPasteSanitized,
    debounceMs = 400,
    ariaLabel = "投标正文编辑器",
    readOnly = false,
  },
  ref,
) {
  const placeRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const flashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 断言响应序号:防抖 + 网络乱序时只应用最后一次请求,旧响应不得覆盖新状态
  const assertSeqRef = useRef(0);
  // latest-ref:守卫/断言回调每渲染刷新,视图不因回调身份重建
  const onViolationRef = useRef(onViolation);
  onViolationRef.current = onViolation;
  const onDocChangeRef = useRef(onDocChange);
  onDocChangeRef.current = onDocChange;
  const assertRunnerRef = useRef(assertRunner);
  assertRunnerRef.current = assertRunner;
  const onAssertRef = useRef(onAssert);
  onAssertRef.current = onAssert;
  const onProvenanceJumpRef = useRef(onProvenanceJump);
  onProvenanceJumpRef.current = onProvenanceJump;
  const onPlaceholderSelectRef = useRef(onPlaceholderSelect);
  onPlaceholderSelectRef.current = onPlaceholderSelect;
  const onPasteSanitizedRef = useRef(onPasteSanitized);
  onPasteSanitizedRef.current = onPasteSanitized;
  const readOnlyRef = useRef(readOnly);
  readOnlyRef.current = readOnly;
  const [ready, setReady] = useState(false);
  // 批卅六:命令柄经 onReady 直交宿主(useImperativeHandle 同一函数,双通道同源)
  const buildHandle = useCallback((): BidWriteEditorHandle => {
    return {
      undo() {
        if (readOnlyRef.current) return;
        const view = viewRef.current;
        if (view) undoCmd(view.state, (tr) => view.dispatch(tr));
      },
      redo() {
        if (readOnlyRef.current) return;
        const view = viewRef.current;
        if (view) redoCmd(view.state, (tr) => view.dispatch(tr));
      },
      serializeNow() {
        const view = viewRef.current;
        return view ? serializeDoc(view.state.doc) : null;
      },
      scrollToSection(key: string) {
        const view = viewRef.current;
        if (!view) return false;
        if (key === "all") {
          view.dom.scrollIntoView({ behavior: "smooth", block: "start" });
          return true;
        }
        const pos = findSectionPos(view.state.doc, key);
        if (pos === null) return false;
        const dom = view.nodeDOM(pos);
        if (!(dom instanceof HTMLElement)) return false;
        dom.scrollIntoView({ behavior: "smooth", block: "start" });
        dom.classList.add("bwe-flash");
        if (flashTimerRef.current) clearTimeout(flashTimerRef.current);
        flashTimerRef.current = setTimeout(() => {
          dom.classList.remove("bwe-flash");
        }, 900);
        return true;
      },
      execTableOp(op: (state: EditorState) => Transaction | null) {
        if (readOnlyRef.current) return false;
        const view = viewRef.current;
        if (!view) return false;
        const tr = op(view.state);
        if (!tr) return false;
        view.dispatch(tr);
        return true;
      },
      fillPlaceholder(slotId: string, value: string, propagate = false) {
        if (readOnlyRef.current) return 0;
        const view = viewRef.current;
        if (!view) return 0;
        const applied = propagate
          ? setPlaceholderVariable(view.state, slotId, value)
          : (() => {
              const tr = setPlaceholderValue(view.state, slotId, value);
              return tr ? { tr, count: 1 } : null;
            })();
        if (!applied) return 0;
        view.dispatch(applied.tr);
        return applied.count;
      },
    };
  }, []);
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;

  // 断言侧信道(§六):serialize→runner→assert:apply 纯装饰回写;runner 抛错/
  // null → onAssert(null, true)=「校验未完成」——绝不默认放行。runner 可同步
  // (演示)或异步(后端真执行器);序号丢弃陈旧响应。
  const runAssert = (view: EditorView) => {
    const seq = ++assertSeqRef.current;
    const settle = (payload: AssertPayload | null, failed: boolean) => {
      if (seq !== assertSeqRef.current || viewRef.current !== view) return;
      if (payload) applyAssertionStates(view, payload);
      onAssertRef.current?.(
        payload ? summarize(payload) : null,
        failed || !payload,
      );
    };
    try {
      const maybe = assertRunnerRef.current
        ? assertRunnerRef.current(serializeDoc(view.state.doc))
        : null;
      if (
        maybe &&
        typeof (maybe as Promise<AssertPayload>).then === "function"
      ) {
        (maybe as Promise<AssertPayload | null>)
          .then((payload) => settle(payload, false))
          .catch(() => settle(null, true));
      } else {
        settle(maybe as AssertPayload | null, false);
      }
    } catch {
      settle(null, true);
    }
  };

  useEffect(() => {
    const place = placeRef.current;
    if (!place) return;
    const state = createBidWriteEditorState(initialAst, {
      onViolation: (v) => onViolationRef.current?.(v),
      onProvenanceJump: (hit) => onProvenanceJumpRef.current?.(hit),
      onPlaceholderSelect: (info) => onPlaceholderSelectRef.current?.(info),
      onPasteSanitized: (notice) => onPasteSanitizedRef.current?.(notice),
    });
    const view = new EditorView(place, {
      state,
      editable: () => !readOnlyRef.current,
      dispatchTransaction(tr: Transaction) {
        if (readOnlyRef.current) return;
        // 断言结果是纯装饰侧信道事务:只更新视图,不能再触发防抖序列化/
        // 再执行断言,否则「断言→装饰→调度→断言」会形成无限循环。
        view.updateState(view.state.apply(tr));
        if (!shouldScheduleDocChange(tr)) return;
        if (timerRef.current) clearTimeout(timerRef.current);
        timerRef.current = setTimeout(() => {
          onDocChangeRef.current?.(serializeDoc(view.state.doc), {
            canUndo: undoCmd(view.state, undefined),
            canRedo: redoCmd(view.state, undefined),
          });
          runAssert(view);
        }, debounceMs);
      },
    });
    viewRef.current = view;
    onReadyRef.current?.(buildHandle());
    runAssert(view);
    setReady(true);
    return () => {
      assertSeqRef.current += 1; // 卸载后到达的响应一律丢弃
      if (timerRef.current) clearTimeout(timerRef.current);
      if (flashTimerRef.current) clearTimeout(flashTimerRef.current);
      view.destroy();
      viewRef.current = null;
      setReady(false);
    };
    // initialAst 由父级 useMemo 钉住;变更即重建视图(M0 无外部写入通道)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialAst]);

  useEffect(() => {
    const view = viewRef.current;
    if (view) view.updateState(view.state);
  }, [readOnly]);

  useImperativeHandle(
    ref,
    buildHandle,
    [buildHandle],
  );

  return (
    <div
      ref={placeRef}
      className="bwe-editor"
      role="textbox"
      aria-multiline="true"
      aria-label={ariaLabel}
      aria-busy={!ready}
    />
  );
});
