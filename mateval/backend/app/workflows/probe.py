"""连通性探针：队列与 Worker 装配的冒烟用例（照 workflow 子系统惯例）。"""

from __future__ import annotations

from datetime import timedelta

from temporalio import activity, workflow

with workflow.unsafe.imports_passed_through():
    pass


@activity.defn
async def probe_activity(message: str) -> str:
    return f"probe:{message}"


@workflow.defn(name="MatevalProbeWorkflow")
class ProbeWorkflow:
    @workflow.run
    async def run(self, payload: dict | None = None) -> dict:
        message = str((payload or {}).get("message", "ok"))
        result = await workflow.execute_activity(
            probe_activity,
            message,
            start_to_close_timeout=timedelta(seconds=5),
        )
        return {
            "status": "ok",
            "message": message,
            "activity_result": result,
            "workflow_id": workflow.info().workflow_id,
        }
