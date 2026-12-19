/**
 * 血缘图（照原型 trace-lineage.html）。
 *
 * GET /api/mateval/trace/lineage/graph?root_id&direction&depth
 * 返回 { root, nodes[{key,label,sub,tone}], edges[{source,target,broken}], completeness }
 *
 * 后端按递归 CTE 展开；页面用 BFS 分层做确定性布局，不做力导向，避免长图抖动。
 */
import { GitBranch, PackageCheck, Search, Upload } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { EmptyState } from "@/components/eui/empty-state";
import { PageHeader } from "@/components/eui/page-header";
import { Pill } from "@/components/eui/pill";
import { Select } from "@/components/eui/select";
import { fmtNum } from "@/lib/format";
import { usePermissions } from "@/lib/permissions";
import { useLineageGraph } from "@/queries/trace";
import type { LineageEdgeItem, LineageGraphData, LineageNodeItem } from "@/queries/trace";
import { LineageReportDialog } from "@/pages/trace-events";

const NODE_W = 184;
const NODE_H = 62;
const COL_W = 224;
const ROW_GAP = 86;

const DIRECTION_OPTIONS = [
  { value: "both", label: "双向" },
  { value: "upstream", label: "上游" },
  { value: "downstream", label: "下游" },
];

const DEPTH_OPTIONS = [1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: String(n) }));

const TONE_COLORS: Record<string, { border: string; bg: string; icon: string }> = {
  in: { border: "#1d4ed8", bg: "#eff6ff", icon: "#1d4ed8" },
  trans: { border: "#7c3aed", bg: "#f5f3ff", icon: "#7c3aed" },
  out: { border: "#059669", bg: "#ecfdf5", icon: "#059669" },
  warn: { border: "#b45309", bg: "#fffbeb", icon: "#b45309" },
};

const EVENT_LABELS: Record<string, string> = {
  collect: "采集 collect",
  extract: "提取 extract",
  clean: "清洗 clean",
  crop: "裁剪 crop",
  denoise: "去噪 denoise",
  parse: "解析 parse",
  transform: "转换 transform",
  annotate: "标注 annotate",
  evaluate: "评价 evaluate",
  authorize: "授权 authorize",
  publish: "发布 publish",
};

interface LayoutNode extends LineageNodeItem {
  x: number;
  y: number;
  level: number;
}

function computeLayout(data: LineageGraphData | undefined): { nodes: LayoutNode[]; width: number; height: number } {
  const nodes = data?.nodes ?? [];
  const edges = data?.edges ?? [];
  if (nodes.length === 0) return { nodes: [], width: 0, height: 0 };

  const adjacency = new Map<string, string[]>();
  for (const edge of edges) {
    adjacency.set(edge.source, [...(adjacency.get(edge.source) ?? []), edge.target]);
    adjacency.set(edge.target, [...(adjacency.get(edge.target) ?? []), edge.source]);
  }

  const levels = new Map<string, number>();
  const root = data?.root;
  if (root) {
    levels.set(root, 0);
    const queue = [root];
    while (queue.length > 0) {
      const current = queue.shift() as string;
      const level = levels.get(current) ?? 0;
      for (const next of adjacency.get(current) ?? []) {
        if (!levels.has(next)) {
          levels.set(next, level + 1);
          queue.push(next);
        }
      }
    }
  }

  const perLevel = new Map<number, LineageNodeItem[]>();
  for (const node of nodes) {
    const level = levels.get(node.key) ?? 0;
    perLevel.set(level, [...(perLevel.get(level) ?? []), node]);
  }

  const maxLevel = Math.max(0, ...perLevel.keys());
  const layoutNodes: LayoutNode[] = [];
  for (const [level, group] of [...perLevel.entries()].sort((a, b) => a[0] - b[0])) {
    group.forEach((node, index) => {
      layoutNodes.push({
        ...node,
        level,
        x: 16 + level * COL_W,
        y: 24 + index * ROW_GAP,
      });
    });
  }
  const maxCount = Math.max(...[...perLevel.values()].map((group) => group.length), 1);
  return {
    nodes: layoutNodes,
    width: 32 + (maxLevel + 1) * COL_W,
    height: 48 + maxCount * ROW_GAP,
  };
}

function NodeBox({
  node,
  selected,
  onSelect,
}: {
  node: LayoutNode;
  selected: boolean;
  onSelect: () => void;
}) {
  const tone = TONE_COLORS[node.tone ?? "in"] ?? { border: "#1d4ed8", bg: "#eff6ff", icon: "#1d4ed8" };
  return (
    <button
      type="button"
      onClick={onSelect}
      className={`absolute flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition-shadow ${
        selected ? "ring-2 ring-main-500 ring-offset-1" : "hover:shadow-md"
      }`}
      style={{
        left: node.x,
        top: node.y,
        width: NODE_W,
        height: NODE_H,
        borderColor: tone.border,
        backgroundColor: tone.bg,
      }}
    >
      <span
        className="flex size-7 shrink-0 items-center justify-center rounded-md bg-white/70"
        style={{ color: tone.icon }}
      >
        <GitBranch className="size-4" />
      </span>
      <span className="min-w-0">
        <span className="block truncate text-[12.5px] font-medium text-gray-900">{node.label ?? node.key}</span>
        <span className="block truncate text-[11px] text-gray-500">{node.sub ?? ""}</span>
      </span>
    </button>
  );
}

export function TraceLineage() {
  const navigate = useNavigate();
  const { can } = usePermissions();
  const [params] = useSearchParams();
  const [rootInput, setRootInput] = useState(params.get("root_id") ?? "");
  const [direction, setDirection] = useState("both");
  const [depth, setDepth] = useState("3");
  const [showBroken, setShowBroken] = useState(true);
  const [appliedRoot, setAppliedRoot] = useState(params.get("root_id") ?? "");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [reportOpen, setReportOpen] = useState(false);

  const query = useLineageGraph(appliedRoot || undefined, direction, Number(depth));
  const data = query.data;
  const layout = useMemo(() => computeLayout(data), [data]);

  const rootNode = (data?.nodes ?? []).find((node) => node.key === data?.root);
  const selectedNode = layout.nodes.find((node) => node.key === selectedKey) ?? layout.nodes.find((node) => node.key === data?.root);
  const completeness = data?.completeness;
  const present = completeness?.present ?? [];
  const missing = completeness?.missing ?? [];
  const brokenEdges = (data?.edges ?? []).filter((edge) => edge.broken).length;

  const positionOf = (key: string) => layout.nodes.find((node) => node.key === key);

  const visibleEdges: Array<LineageEdgeItem & { x1: number; y1: number; x2: number; y2: number }> = [];
  for (const edge of data?.edges ?? []) {
    if (!showBroken && edge.broken) continue;
    const source = positionOf(edge.source);
    const target = positionOf(edge.target);
    if (!source || !target) continue;
    visibleEdges.push({
      ...edge,
      x1: source.x + NODE_W / 2,
      y1: source.y + NODE_H / 2,
      x2: target.x + NODE_W / 2,
      y2: target.y + NODE_H / 2,
    });
  }

  const apply = () => {
    setSelectedKey(null);
    setAppliedRoot(rootInput.trim());
  };

  return (
    <div className="p-5">
      <PageHeader
        icon={GitBranch}
        title="血缘图"
        subtitle="溯源认证 / 数据集上下游追溯与关键事件齐备度"
        actions={
          <>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() =>
                void navigate(`/trace/proofs${appliedRoot ? `?target_type=dataset&target_id=${encodeURIComponent(appliedRoot)}` : ""}`)
              }
            >
              <PackageCheck />
              生成证据包
            </button>
            {can("mateval:trace") && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setReportOpen(true)}>
                <Upload />
                上报血缘事件
              </button>
            )}
          </>
        }
      />

      <div className="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted-foreground">数据集：</span>
          <input
            className="input w-[340px]"
            placeholder="数据集标识，如 urn:mat:ds:..."
            value={rootInput}
            onChange={(e) => setRootInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply();
            }}
          />
          <span className="text-[13px] text-muted-foreground">方向：</span>
          <Select ariaLabel="追溯方向" value={direction} onChange={setDirection} options={DIRECTION_OPTIONS} width="w-[110px]" />
          <span className="text-[13px] text-muted-foreground">深度：</span>
          <Select ariaLabel="追溯深度" value={depth} onChange={setDepth} options={DEPTH_OPTIONS} width="w-[90px]" />
          <button type="button" className="btn btn-primary h-8" onClick={apply}>
            <Search className="size-3.5" />
            查询
          </button>
          <label className="ml-auto flex items-center gap-1.5 text-[13px] text-muted-foreground">
            <input
              type="checkbox"
              className="checkbox size-3.5"
              checked={showBroken}
              onChange={(e) => setShowBroken(e.target.checked)}
            />
            显示断点边
          </label>
        </div>
      </div>

      {!appliedRoot ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={GitBranch}
            title="输入数据集标识查看血缘"
            hint="血缘图按数据集为根节点展开；可指定方向与深度"
          />
        </div>
      ) : query.isLoading ? (
        <div className="rounded-lg border border-border bg-card p-6 text-[13px] text-muted-foreground">加载中…</div>
      ) : query.isError ? (
        <div className="rounded-lg border border-border bg-card">
          <EmptyState
            icon={GitBranch}
            title="血缘图加载失败"
            hint={query.error instanceof Error ? query.error.message : "请检查数据集标识后重试"}
          />
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-w-0 overflow-hidden rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
              <div className="text-[13px] font-semibold">血缘图</div>
              <span className="text-[12px] text-muted-foreground">
                节点 {layout.nodes.length} · 边 {(data?.edges ?? []).length}
              </span>
              <span className="flex-1" />
              {[
                { color: "#1d4ed8", label: "采集 / 来源" },
                { color: "#7c3aed", label: "加工 / 转换" },
                { color: "#059669", label: "数据集 / 产出" },
                { color: "#b45309", label: "人工补录" },
              ].map((legend) => (
                <span key={legend.label} className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
                  <span className="inline-block size-2 rounded-sm" style={{ backgroundColor: legend.color }} />
                  {legend.label}
                </span>
              ))}
            </div>
            <div className="eai-thin-scrollbar max-h-[560px] overflow-auto">
              <div className="relative" style={{ width: layout.width, height: layout.height }}>
                <svg
                  className="pointer-events-none absolute inset-0 h-full w-full"
                  viewBox={`0 0 ${layout.width} ${layout.height}`}
                  aria-hidden="true"
                >
                  <defs>
                    <marker
                      id="lineage-arrow"
                      viewBox="0 0 10 10"
                      refX="9"
                      refY="5"
                      markerWidth="6"
                      markerHeight="6"
                      orient="auto-start-reverse"
                    >
                      <path d="M 0 0 L 10 5 L 0 10 z" fill="#9ca3af" />
                    </marker>
                  </defs>
                  {visibleEdges.map((edge, index) => (
                    <line
                      key={`${edge.source}-${edge.target}-${index}`}
                      x1={edge.x1}
                      y1={edge.y1}
                      x2={edge.x2}
                      y2={edge.y2}
                      stroke={edge.broken ? "#dc2626" : "#9ca3af"}
                      strokeWidth={edge.broken ? 2 : 1.4}
                      strokeDasharray={edge.broken ? "5 4" : undefined}
                      markerEnd="url(#lineage-arrow)"
                    />
                  ))}
                </svg>
                {layout.nodes.map((node) => (
                  <NodeBox
                    key={node.key}
                    node={node}
                    selected={selectedNode?.key === node.key}
                    onSelect={() => setSelectedKey(node.key)}
                  />
                ))}
              </div>
            </div>
          </div>

          <aside className="space-y-4">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <div className="min-w-0">
                  <div className="truncate text-[13px] font-semibold">{selectedNode?.label ?? rootNode?.label ?? "—"}</div>
                  <div className="truncate text-[11px] text-muted-foreground">{selectedNode?.sub ?? rootNode?.sub ?? ""}</div>
                </div>
                {selectedNode?.key === data?.root && <Pill tone="ok" >根节点</Pill>}
              </div>
              <dl className="desc-grid grid-cols-[88px_minmax(0,1fr)]">
                <dt>节点键</dt>
                <dd className="mono min-w-0 break-all">{selectedNode?.key ?? "—"}</dd>
                <dt>层级</dt>
                <dd className="tabular-nums">{selectedNode ? `第 ${selectedNode.level} 层` : "—"}</dd>
                <dt>事件数</dt>
                <dd className="tabular-nums">{(data?.edges ?? []).length}</dd>
                <dt>断点边</dt>
                <dd className="tabular-nums">{brokenEdges}</dd>
              </dl>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 flex items-center gap-2">
                <span className="text-[13px] font-semibold">关键事件齐备度</span>
                <Pill tone={(completeness?.score ?? 0) >= 0.8 ? "ok" : "warn"}>
                  {completeness?.score === undefined ? "—" : completeness.score.toFixed(2)}
                </Pill>
              </div>
              <div className="space-y-1.5 text-[13px]">
                {Object.entries(EVENT_LABELS).map(([key, label]) => {
                  const has = present.includes(key);
                  const lacks = missing.includes(key);
                  return (
                    <div key={key} className="flex items-center justify-between">
                      <span className="flex items-center gap-2">
                        <span
                          className={`inline-block size-1.5 rounded-full ${
                            has ? "bg-success-600" : lacks ? "bg-warn-600" : "bg-gray-300"
                          }`}
                        />
                        {label}
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        {has ? "已具备" : lacks ? "缺失" : "不要求"}
                      </span>
                    </div>
                  );
                })}
              </div>
              <div className="mt-3 border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
                人工补录事件权重减半；输入指纹与上游输出指纹不衔接会标记断点，计入 TRU-04 扣分。
              </div>
            </div>

            <div className="rounded-lg border border-border bg-card p-4">
              <div className="mb-3 text-[13px] font-semibold">影响面</div>
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="text-[11px] text-muted-foreground">节点</div>
                  <div className="text-lg font-bold tabular-nums">{fmtNum(layout.nodes.length)}</div>
                </div>
                <div className="rounded-lg border border-border bg-gray-25 p-3">
                  <div className="text-[11px] text-muted-foreground">边</div>
                  <div className="text-lg font-bold tabular-nums">{fmtNum((data?.edges ?? []).length)}</div>
                </div>
              </div>
              <div className="mt-3 flex gap-2">
                <button type="button" className="btn btn-outline btn-sm flex-1" onClick={() => void navigate("/trace/events")}>
                  事件清单
                </button>
                <button type="button" className="btn btn-outline btn-sm flex-1" onClick={() => void navigate("/trace/proofs")}>
                  存证核验
                </button>
              </div>
            </div>
          </aside>
        </div>
      )}

      {reportOpen && <LineageReportDialog onClose={() => setReportOpen(false)} />}
    </div>
  );
}
