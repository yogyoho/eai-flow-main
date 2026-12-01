"""Temporal Worker 入口（详细设计 §8.1）。

- MATEVAL_TEMPORAL_ENABLED=false（默认，本地/测试）：不连 Temporal，改为常驻运行
  平台内循环（事件出箱投递、卡死回收、物化视图与分区维护占位）——评价流水线由
  进程内驱动器执行（app/modules/eval/pipeline.py）。
- true：连接平台 Temporal（temporal:7233，default 命名空间），按 MATEVAL_WORKER_QUEUES
  注册任务队列与工作流/活动，并继续运行平台内循环。

启动重试：连不上每 5 秒重试（照 workflow 子系统惯例）。
"""

from __future__ import annotations

import asyncio
import logging
import signal

from app.config import get_settings

logger = logging.getLogger("mateval.worker")


async def _platform_loops(stop: asyncio.Event) -> None:
    """平台内常驻循环：出箱投递（每 3 秒）、卡死回收（每 5 分钟）、租约与工作流（每 60 秒）。"""
    from app.common.outbox import deliver_pending, reclaim_stale
    from app.db.engine import new_session
    from app.modules.ops.service import sync_workflow_disputes
    from app.modules.repro.lease import reap_expired

    last_reclaim = 0.0
    last_lease = 0.0
    last_workflow = 0.0
    while not stop.is_set():
        try:
            session = new_session()
            try:
                await deliver_pending(session)
                now = asyncio.get_event_loop().time()
                if now - last_reclaim > 300:
                    await reclaim_stale(session)
                    last_reclaim = now
                if now - last_lease > 60:
                    await reap_expired(session)
                    last_lease = now
                if now - last_workflow > 60 and get_settings().dispute_flow_mode == "workflow":
                    await sync_workflow_disputes(session)
                    last_workflow = now
            finally:
                await session.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("平台内循环异常：%s: %s", type(exc).__name__, exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=3.0)
        except TimeoutError:
            pass


async def _temporal_worker(stop: asyncio.Event) -> None:
    """连接平台 Temporal 并注册队列；队列清单来自 MATEVAL_WORKER_QUEUES。"""
    s = get_settings()
    from temporalio.client import Client
    from temporalio.runtime import Runtime
    from temporalio.worker import Worker

    from app.workflows.eval import EvalPipelineWorkflow
    from app.workflows.probe import ProbeWorkflow, probe_activity

    client = await Client.connect(s.temporal_url, namespace=s.temporal_namespace, runtime=Runtime(telemetry=None))
    logger.info("Temporal 已连接：%s@%s", s.temporal_url, s.temporal_namespace)
    queues = [q.strip() for q in s.worker_queues.split(",") if q.strip()]
    workers = [
        Worker(
            client,
            task_queue=queue,
            workflows=[EvalPipelineWorkflow, ProbeWorkflow] if queue == s.temporal_task_queue else [],
            activities=[probe_activity] if queue == s.temporal_task_queue else [],
            max_concurrent_activities=32 if queue == s.temporal_task_queue else 8,
            max_concurrent_workflow_tasks=64 if queue == s.temporal_task_queue else 8,
        )
        for queue in queues
    ]
    async with asyncio.TaskGroup() as tg:
        for worker in workers:
            tg.create_task(worker.run())
        tg.create_task(_wait_stop(stop))


async def _wait_stop(stop: asyncio.Event) -> None:
    await stop.wait()


async def main() -> None:
    s = get_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass
    tasks: list[asyncio.Task] = [asyncio.create_task(_platform_loops(stop))]
    if s.temporal_enabled:
        tasks.append(asyncio.create_task(_temporal_worker_with_retry(stop)))
    else:
        logger.info("Temporal 未启用（MATEVAL_TEMPORAL_ENABLED=0）：评价流水线走进程内驱动器，Worker 仅运行平台内循环")
    await stop.wait()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _temporal_worker_with_retry(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await _temporal_worker(stop)
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Temporal Worker 连接失败，5 秒后重试：%s: %s", type(exc).__name__, exc)
            await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=get_settings().log_level)
    asyncio.run(main())
