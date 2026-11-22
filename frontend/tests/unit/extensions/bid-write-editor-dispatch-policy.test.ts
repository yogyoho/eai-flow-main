// 回归:断言装饰事务不得再次进入「序列化→断言」防抖调度,否则会无限循环。
import { describe, expect, it } from "@rstest/core";
import { TextSelection } from "prosemirror-state";

import { assertionTr } from "@/extensions/bid-write/editor/decor";
import { demoWorkbenchAst } from "@/extensions/bid-write/editor/demo";
import { shouldScheduleDocChange } from "@/extensions/bid-write/editor/dispatchPolicy";
import { createBidWriteEditorState } from "@/extensions/bid-write/editor/state";

function state() {
  return createBidWriteEditorState(demoWorkbenchAst());
}

describe("shouldScheduleDocChange", () => {
  it("文档内容变化需要回传并重新断言", () => {
    const current = state();
    const tr = current.tr.insertText("用户编辑", 1);
    expect(shouldScheduleDocChange(tr)).toBe(true);
  });

  it("纯选择事务不回传", () => {
    const current = state();
    const tr = current.tr.setSelection(
      TextSelection.create(current.doc, 1),
    );
    expect(shouldScheduleDocChange(tr)).toBe(false);
  });

  it("断言装饰事务不回传(切断无限断言循环)", () => {
    const current = state();
    const tr = assertionTr(current, {
      states: {},
      skipped: [],
      run_at: "2026-11-22T00:00:00Z",
    });
    expect(shouldScheduleDocChange(tr)).toBe(false);
  });
});
