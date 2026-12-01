"""MatEval 评价引擎（可信度评价）：任务、进程内流水线、内置算子、门控、聚合与报告。

对外路由：app.modules.engine.routers.router（前缀 /api/v1/eval）。
缺省执行路径为进程内驱动器 pipeline.start(task_id)；Temporal 启用时先尝试工作流。
"""

from app.modules.engine import aggregate, gates, operators, pipeline, schemas, service

__all__ = [
    "aggregate",
    "gates",
    "operators",
    "pipeline",
    "schemas",
    "service",
]

from app.modules.engine.service import create_task_internal as create_task  # noqa: E402,F401
