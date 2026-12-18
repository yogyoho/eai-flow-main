"""MatEval ORM 模型集合：按 DDL 文档（课题1 -MatEval-数据库物理设计-EAI适配版）分域拆分。

import 本包即在 ``Base.metadata`` 上注册全部表（mev_mv_dataset_latest 为物化视图，
不建模型），供 ``Base.metadata.create_all``（SQLite 测试）与 alembic ``target_metadata`` 使用：

- meta.py    §3 配置与字典（4 表）
- lineage.py §4 溯源认证（7 表）
- eval.py    §5.1 评价（5 表）
- gen.py     §5.2 AI 生成鉴定（3 表）
- aiops.py   P-07/P-08/P-10/P-12/P-13/P-14 交付页（7 表）
- rel.py     §5.3 可靠性与复现（7 表）
- aiu.py     §5.4 AI 可用性依赖（1 表）
- value.py   §5.5 价值评估（4 表）
- ops.py     §6 运营（5 表）
- audit.py   §6 审计 + §7 存证链（5 表）
"""

from app.db.base import Base
from app.models.aiops import (
    MevGenAnomalyRegion,
    MevGenConsistencyCheck,
    MevGenCorpusSample,
    MevGenRobustnessReport,
    MevGenSplit,
    MevGenSplitGroup,
    MevTrainingJob,
)
from app.models.aiu import MevAiuDependency
from app.models.audit import (
    MevAuditLog,
    MevEventOutbox,
    MevIdempotency,
    MevProofAnchor,
    MevProofBundle,
    MevProofChain,
)
from app.models.data import MevDataSnapshot
from app.models.eval import (
    MevEvalReport,
    MevEvalTask,
    MevEvalTaskStage,
    MevIndicatorResult,
    MevRecordResult,
    MevReviewTask,
)
from app.models.gen import MevGenAssay, MevGenAssaySample, MevGenDetectorMetrics
from app.models.lineage import (
    MevCredential,
    MevDataset,
    MevDatasetVersion,
    MevLineageCrossCheck,
    MevLineageEdge,
    MevLineageNode,
    MevLineageProof,
    MevNodeRegistry,
    MevTermDictionary,
)
from app.models.meta import (
    MevConfigProfile,
    MevDictItem,
    MevDictRelease,
    MevIndicatorCard,
    MevOperator,
    MevSamplingPlan,
    MevSamplingRun,
)
from app.models.ops import (
    MevBatchSchedule,
    MevContribution,
    MevDispute,
    MevNotification,
    MevReevalPolicy,
)
from app.models.rel import (
    MevReferenceValue,
    MevRelCheck,
    MevRelViolation,
    MevReproDeviation,
    MevReproSnapshot,
    MevReproTask,
    MevUnitConversion,
)
from app.models.value import (
    MevEnablementFeedback,
    MevUsageEvent,
    MevValueAssessment,
    MevValueBenchmark,
)

__all__ = [
    "Base",
    "MevAiuDependency",
    "MevAuditLog",
    "MevBatchSchedule",
    "MevContribution",
    "MevDispute",
    "MevConfigProfile",
    "MevCredential",
    "MevDataset",
    "MevDatasetVersion",
    "MevDataSnapshot",
    "MevDictRelease",
    "MevDictItem",
    "MevEnablementFeedback",
    "MevEvalReport",
    "MevEvalTask",
    "MevEvalTaskStage",
    "MevEventOutbox",
    "MevGenAssay",
    "MevGenAssaySample",
    "MevGenAnomalyRegion",
    "MevGenConsistencyCheck",
    "MevGenCorpusSample",
    "MevGenDetectorMetrics",
    "MevGenRobustnessReport",
    "MevGenSplit",
    "MevGenSplitGroup",
    "MevTrainingJob",
    "MevIdempotency",
    "MevIndicatorCard",
    "MevIndicatorResult",
    "MevLineageCrossCheck",
    "MevLineageEdge",
    "MevLineageNode",
    "MevLineageProof",
    "MevNodeRegistry",
    "MevNotification",
    "MevOperator",
    "MevProofAnchor",
    "MevProofBundle",
    "MevProofChain",
    "MevReferenceValue",
    "MevReevalPolicy",
    "MevRelCheck",
    "MevRelViolation",
    "MevReproDeviation",
    "MevReproSnapshot",
    "MevReproTask",
    "MevRecordResult",
    "MevReviewTask",
    "MevSamplingPlan",
    "MevSamplingRun",
    "MevTermDictionary",
    "MevUnitConversion",
    "MevUsageEvent",
    "MevValueAssessment",
    "MevValueBenchmark",
]
