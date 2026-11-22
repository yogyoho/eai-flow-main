import { describe, expect, it } from "@rstest/core";

import { gatesFromData } from "@/extensions/bid-write/helpers";

describe("bid-write delivery gates", () => {
  it("renders four passing cards when every source has no blocking state", () => {
    const gates = gatesFromData({
      matrixBlocked: 0,
      assertionsBlocked: false,
      noMaterialCount: 0,
      revisionApproved: true,
    });

    expect(gates.map((gate) => gate.key)).toEqual([
      "matrix",
      "assertions",
      "materials",
      "revision",
    ]);
    expect(gates.map((gate) => gate.label)).toEqual([
      "响应矩阵核对",
      "最近一次预审查",
      "素材缺口检查",
      "正式正文审批",
    ]);
    expect(gates.map((gate) => gate.state)).toEqual([
      "pass",
      "pass",
      "pass",
      "pass",
    ]);
    expect(gates.map((gate) => gate.detail)).toEqual([
      "响应矩阵无阻断行",
      "最近一次生成时检查通过（当前正文以导出前置校验为准）",
      "素材全部有佐证",
      "正文已批准",
    ]);
  });

  it("marks blocking counts and approval states as failures", () => {
    const gates = gatesFromData({
      matrixBlocked: 3,
      assertionsBlocked: true,
      noMaterialCount: 2,
      revisionApproved: false,
    });

    expect(gates.map((gate) => gate.state)).toEqual([
      "fail",
      "fail",
      "fail",
      "fail",
    ]);
    expect(gates.map((gate) => gate.detail)).toEqual([
      "3 行待人工核对",
      "最近一次生成时存在阻断",
      "2 条要求无对应素材",
      "正文待审批",
    ]);
  });

  it("keeps loading data honest as unknown", () => {
    const gates = gatesFromData({
      matrixBlocked: null,
      assertionsBlocked: null,
      noMaterialCount: null,
      revisionApproved: null,
    });

    expect(gates.map((gate) => gate.state)).toEqual([
      "unknown",
      "unknown",
      "unknown",
      "unknown",
    ]);
    expect(
      gates.every((gate) => gate.detail === "暂无数据"),
    ).toBe(true);
  });

  it("renders a mixed checklist without turning absent data into failure", () => {
    const gates = gatesFromData({
      matrixBlocked: 1,
      assertionsBlocked: null,
      noMaterialCount: 0,
      revisionApproved: false,
    });

    expect(gates.map((gate) => [gate.key, gate.state])).toEqual([
      ["matrix", "fail"],
      ["assertions", "unknown"],
      ["materials", "pass"],
      ["revision", "fail"],
    ]);
  });
});
