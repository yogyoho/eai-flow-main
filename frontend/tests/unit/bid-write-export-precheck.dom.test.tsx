// 导出前置校验必须参与最终判决:矩阵/素材/审批全绿但 precheck.blocked=true 时,
// 页面必须显示未通过,并禁用交付包下载。
import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import type { PropsWithChildren } from "react";

import { ExportView } from "@/extensions/bid-write/components/ExportView";
import { gatesFromData } from "@/extensions/bid-write/helpers";

const precheckState: {
  blocked: boolean;
  reasons: string[];
  warnings: string[];
} = {
  blocked: true,
  reasons: ["SK-RT-001", "SK-PS-003"],
  warnings: [],
};

rs.mock("@/extensions/bid-write/hooks", () => ({
  useSelectedWriteTask: () => ({
    taskId: "t1",
    task: {
      id: "t1",
      biz_no: "BIZ-1",
      status: "matrix_ready",
      progress: {},
      error: null,
      project_name: "导出门禁回归",
      lot_name: null,
      tender_no: null,
      created_at: null,
      engine_meta: {},
    },
    tasks: [],
    isLoading: false,
    error: null,
  }),
  useBidWriteGaps: () => ({
    data: { items: [], assertions: null },
    error: null,
    isLoading: false,
  }),
  useDeliveryGates: () => ({
    gates: gatesFromData({
      matrixBlocked: 0,
      assertionsBlocked: false,
      noMaterialCount: 0,
      revisionApproved: true,
    }),
    blocked: false,
  }),
  useExportPrecheck: () => ({
    data: {
      blocked: precheckState.blocked,
      reasons: precheckState.reasons,
      watermark: null,
      schema_version: "0.3.0",
      assertion_counts: { D0: precheckState.blocked ? 2 : 0 },
      results: precheckState.warnings.map((message) => ({
        assertion_id: "SK-BL-005",
        status: "FAIL",
        level: "D1",
        blocks_export: false,
        message,
      })),
      metrics: null,
      l4: null,
    },
    error: null,
    isPending: false,
    isError: false,
    mutate: () => undefined,
    mutateAsync: async () => undefined,
    reset: () => undefined,
  }),
  useExportRevision: () => ({
    data: null,
    error: null,
    isPending: false,
    mutateAsync: async () => null,
  }),
  useTaskApproval: () => ({
    data: {
      revision: {
        id: "rev-1",
        revision_no: 2,
        status: "approved",
        doc_hash:
          "abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
        schema_version: "0.3.0",
        assertion_snapshot: { status: "ok", summary: { d0: 0 } },
        approval_instance_id: "inst-1",
        hash_ok: true,
        created_at: "2026-11-20T10:00:00Z",
        submitted_at: "2026-11-20T10:00:00Z",
        decided_at: "2026-11-20T11:00:00Z",
      },
      approval: null,
      revisions: [],
      is_owner: true,
    },
    error: null,
    isLoading: false,
  }),
  useTaskExports: () => ({
    data: { items: [] },
    error: null,
    isLoading: false,
  }),
}));

function wrapper({ children }: PropsWithChildren) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

afterEach(() => {
  cleanup();
  precheckState.blocked = true;
  precheckState.reasons = ["SK-RT-001", "SK-PS-003"];
  precheckState.warnings = [];
});

function exportButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", {
    name: /生成 DOCX 交付包/,
  });
}

describe("ExportView 导出前置校验", () => {
  it("前置校验阻断时不得显示通过，也不得放行交付包", () => {
    render(<ExportView />, { wrapper });
    expect(screen.getByText("交付门禁未通过")).toBeTruthy();
    expect(screen.getAllByText(/SK-RT-001；SK-PS-003/).length).toBeGreaterThan(
      0,
    );
    expect(exportButton().disabled).toBe(true);
  });

  it("前置校验通过且审批通过时才放行交付包", () => {
    precheckState.blocked = false;
    precheckState.reasons = [];
    render(<ExportView />, { wrapper });
    expect(screen.getByText("交付门禁通过")).toBeTruthy();
    expect(exportButton().disabled).toBe(false);
  });

  it("非阻断建议项失败要显示，但不误判为阻断", () => {
    precheckState.blocked = false;
    precheckState.reasons = [];
    precheckState.warnings = ["签署日期晚于投标截止时间"];
    render(<ExportView />, { wrapper });
    expect(screen.getAllByText(/建议项未通过/).length).toBeGreaterThan(0);
    expect(
      screen.getAllByText(/签署日期晚于投标截止时间/).length,
    ).toBeGreaterThan(0);
    expect(exportButton().disabled).toBe(false);
  });
});
