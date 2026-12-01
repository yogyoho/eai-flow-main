/**
 * MatEval 前端路由表（EAI-CUSTOM）。
 *
 * 33 页原型均接真实数据（工作台、榜单、溯源、生成合规、可靠性、复现性、
 * 价值评估、申诉仲裁、运营、配置治理），仅兜底 * 渲染 PlaceholderPage。
 * 路由全表见详细设计 §11.6。
 */
import { Route, Routes } from "react-router-dom";

import { AppShell } from "@/components/shell/AppShell";
import { RequirePermission } from "@/components/shell/RequirePermission";
import { ConfigIndicators } from "@/pages/config-indicators";
import { ConfigOperators } from "@/pages/config-operators";
import { ConfigProfiles } from "@/pages/config-profiles";
import { ConfigReferenceValues } from "@/pages/config-reference-values";
import { DatasetDetail } from "@/pages/dataset-detail";
import { Datasets } from "@/pages/datasets";
import { DisputeDetail } from "@/pages/dispute-detail";
import { Disputes } from "@/pages/disputes";
import { EvalReportDetail } from "@/pages/eval-report-detail";
import { EvalReports } from "@/pages/eval-reports";
import { EvalTaskDetail } from "@/pages/eval-task-detail";
import { EvalTasks } from "@/pages/eval-tasks";
import { DictItems } from "@/pages/dict-items";
import { GenAssayDetail, GenAssays } from "@/pages/gen-assays";
import { Leaderboard } from "@/pages/leaderboard";
import { PlaceholderPage } from "@/pages/placeholder";
import { OpsAudit } from "@/pages/ops-audit";
import { OpsContributions } from "@/pages/ops-contributions";
import { OpsDashboardPage } from "@/pages/ops-dashboard";
import { OpsNodeDetail } from "@/pages/ops-node-detail";
import { OpsNodes } from "@/pages/ops-nodes";
import { OpsSchedules } from "@/pages/ops-schedules";
import { RelCheckDetail, RelChecks } from "@/pages/rel-checks";
import { ReproTaskDetail, ReproTasks } from "@/pages/repro-tasks";
import { ReviewDetail, Reviews } from "@/pages/reviews";
import { TraceCredentials } from "@/pages/trace-credentials";
import { TraceEvents } from "@/pages/trace-events";
import { TraceLineage } from "@/pages/trace-lineage";
import { TraceProofs } from "@/pages/trace-proofs";
import { ValueAssessmentDetail, ValueAssessments } from "@/pages/value-assessments";
import { Workbench } from "@/pages/workbench";

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route element={<RequirePermission />}>
        {/* 核心页面（真实接数据） */}
        <Route path="/" element={<Workbench />} />
        <Route path="/datasets" element={<Datasets />} />
        <Route path="/datasets/:id" element={<DatasetDetail />} />
        <Route path="/eval/tasks" element={<EvalTasks />} />
        <Route path="/eval/tasks/:id" element={<EvalTaskDetail />} />
        <Route path="/eval/reports" element={<EvalReports />} />
        <Route path="/eval/reports/:id" element={<EvalReportDetail />} />
        <Route path="/reviews" element={<Reviews />} />
        <Route path="/reviews/:id" element={<ReviewDetail />} />

        {/* 导航页（真实接数据） */}
        <Route path="/leaderboard" element={<Leaderboard />} />
        <Route path="/trace/lineage" element={<TraceLineage />} />
        <Route path="/trace/events" element={<TraceEvents />} />
        <Route path="/trace/credentials" element={<TraceCredentials />} />
        <Route path="/trace/proofs" element={<TraceProofs />} />
        <Route path="/gen/assays" element={<GenAssays />} />
        <Route path="/gen/assays/:id" element={<GenAssayDetail />} />
        <Route path="/rel/checks" element={<RelChecks />} />
        <Route path="/rel/checks/:id" element={<RelCheckDetail />} />
        <Route path="/repro/tasks" element={<ReproTasks />} />
        <Route path="/repro/tasks/:id" element={<ReproTaskDetail />} />
        <Route path="/value/assessments" element={<ValueAssessments />} />
        <Route path="/value/assessments/:id" element={<ValueAssessmentDetail />} />
        <Route path="/disputes" element={<Disputes />} />
        <Route path="/ops/nodes" element={<OpsNodes />} />
        <Route path="/ops/nodes/:id" element={<OpsNodeDetail />} />
        <Route path="/ops/contributions" element={<OpsContributions />} />
        <Route path="/ops/schedules" element={<OpsSchedules />} />
        <Route path="/ops/dashboard" element={<OpsDashboardPage />} />
        <Route path="/ops/audit" element={<OpsAudit />} />
        <Route path="/config/indicators" element={<ConfigIndicators />} />
        <Route path="/config/operators" element={<ConfigOperators />} />
        <Route path="/config/profiles" element={<ConfigProfiles />} />
        <Route path="/config/dict-items" element={<DictItems />} />
        <Route path="/config/reference-values" element={<ConfigReferenceValues />} />

        {/* 详情路由 */}
        <Route path="/disputes/:id" element={<DisputeDetail />} />

        {/* 兜底 */}
        <Route path="*" element={<PlaceholderPage title="页面不存在" />} />
        </Route>
      </Route>
    </Routes>
  );
}
