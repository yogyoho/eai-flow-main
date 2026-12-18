/**
 * MatEval 前端路由表（EAI-CUSTOM）。
 *
 * 38 个原型视图均接真实数据（工作台、榜单、溯源、生成合规、可靠性、复现性、
 * 价值评估、申诉仲裁、运营、配置治理），仅兜底 * 渲染 PlaceholderPage。
 * 路由全表见详细设计 §11.6。
 */
import { Route, Routes } from "react-router-dom";

import { AppShell } from "@/components/shell/AppShell";
import { RequirePermission } from "@/components/shell/RequirePermission";
import { ConfigIndicators } from "@/pages/config-indicators";
import { ConfigClauses } from "@/pages/config-clauses";
import { ConfigSamplingPlans } from "@/pages/config-sampling-plans";
import { ConfigPlugins } from "@/pages/config-plugins";
import { ValueWeights } from "@/pages/value-weights";
import { ValueBenchmarks } from "@/pages/value-benchmarks";
import { ValueBenchmarkDetail } from "@/pages/value-benchmark-detail";
import { ValueStability } from "@/pages/value-stability";
import { ModelRegistry } from "@/pages/model-registry";
import { ReportProvenance } from "@/pages/report-provenance";
import { AcceptanceDashboard } from "@/pages/ops-acceptance";
import { ConfigOperators } from "@/pages/config-operators";
import { ConfigProfiles } from "@/pages/config-profiles";
import { ConfigReferenceValues } from "@/pages/config-reference-values";
import { DatasetDetail } from "@/pages/dataset-detail";
import { Datasets } from "@/pages/datasets";
import { DisputeDetail } from "@/pages/dispute-detail";
import { Disputes } from "@/pages/disputes";
import { EvalReportDetail } from "@/pages/eval-report-detail";
import { EvalReports } from "@/pages/eval-reports";
import { EvalRecordResults } from "@/pages/eval-record-results";
import { EvalRecordsIndex } from "@/pages/eval-records-index";
import { EvalTaskDetail } from "@/pages/eval-task-detail";
import { EvalTasks } from "@/pages/eval-tasks";
import { DictItems } from "@/pages/dict-items";
import { GenAnomalies } from "@/pages/gen-anomalies";
import { GenAssays, GenAssayDetail } from "@/pages/gen-assays";
import { GenConsistency } from "@/pages/gen-consistency";
import { GenCorpus } from "@/pages/gen-corpus";
import { GenSplits } from "@/pages/gen-splits";
import { Robustness } from "@/pages/robustness";
import { TrainingBoard } from "@/pages/training-board";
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
import { ReproElements } from "@/pages/repro-elements";
import { ReviewDetail, Reviews } from "@/pages/reviews";
import { TraceCredentials } from "@/pages/trace-credentials";
import { TraceCrossChecks } from "@/pages/trace-cross-checks";
import { TraceEvents } from "@/pages/trace-events";
import { TraceLineage } from "@/pages/trace-lineage";
import { TraceProofs } from "@/pages/trace-proofs";
import { TraceVersions } from "@/pages/trace-versions";
import { SelfVerify } from "@/pages/self-verify";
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
        <Route path="/eval/launch" element={<Datasets />} />
        <Route path="/eval/records" element={<EvalRecordsIndex />} />
        <Route path="/eval/tasks" element={<EvalTasks />} />
        <Route path="/eval/tasks/:id" element={<EvalTaskDetail />} />
        <Route path="/eval/tasks/:id/records" element={<EvalRecordResults />} />
        <Route path="/eval/reports" element={<EvalReports />} />
        <Route path="/eval/reports/:id" element={<EvalReportDetail />} />
        <Route path="/reviews" element={<Reviews />} />
        <Route path="/reviews/:id" element={<ReviewDetail />} />

        {/* 导航页（真实接数据） */}
        <Route path="/leaderboard" element={<Leaderboard />} />
        <Route path="/trace/lineage" element={<TraceLineage />} />
        <Route path="/trace/events" element={<TraceEvents />} />
        <Route path="/trace/versions" element={<TraceVersions />} />
        <Route path="/trace/cross-checks" element={<TraceCrossChecks />} />
        <Route path="/trace/credentials" element={<TraceCredentials />} />
        <Route path="/trace/proofs" element={<TraceProofs />} />
        <Route path="/trace/self-verify" element={<SelfVerify />} />
        <Route path="/gen/assays" element={<GenAssays />} />
        <Route path="/gen/assays/:id" element={<GenAssayDetail />} />
        <Route path="/gen/corpus" element={<GenCorpus />} />
        <Route path="/gen/splits" element={<GenSplits />} />
        <Route path="/gen/anomalies" element={<GenAnomalies />} />
        <Route path="/gen/consistency" element={<GenConsistency />} />
        <Route path="/gen/robustness" element={<Robustness />} />
        <Route path="/rel/checks" element={<RelChecks />} />
        <Route path="/rel/checks/:id" element={<RelCheckDetail />} />
        <Route path="/repro/tasks" element={<ReproTasks />} />
        <Route path="/repro/tasks/:id" element={<ReproTaskDetail />} />
        <Route path="/repro/failures" element={<ReproTasks />} />
        <Route path="/repro/elements" element={<ReproElements />} />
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
        <Route path="/config/clauses" element={<ConfigClauses />} />
        <Route path="/config/sampling-plans" element={<ConfigSamplingPlans />} />
        <Route path="/config/plugins" element={<ConfigPlugins />} />
        <Route path="/value/weights" element={<ValueWeights />} />
        <Route path="/value/benchmarks" element={<ValueBenchmarks />} />
        <Route path="/value/benchmarks/:id" element={<ValueBenchmarkDetail />} />
        <Route path="/value/comparisons" element={<ValueBenchmarks />} />
        <Route path="/value/stability" element={<ValueStability />} />
        <Route path="/models" element={<ModelRegistry />} />
        <Route path="/models/training" element={<TrainingBoard />} />
        <Route path="/eval/reports/:id/provenance" element={<ReportProvenance />} />
        <Route path="/eval/provenance" element={<EvalReports />} />
        <Route path="/ops/acceptance" element={<AcceptanceDashboard />} />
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
