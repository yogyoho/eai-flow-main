"""SQLAlchemy 声明基类。

模型按 DDL 文档（课题1 -MatEval-数据库物理设计）逐表定义：
- 数组列（scope、gate_hits 等）统一用 JSON（PG 上 JSONB）——与迁移保持一致，便于 ORM 与测试；
- UUID 主键列用 sa.Uuid（SQLite 存 CHAR(32)，PG 存原生 UUID）；
- 事实表（指标结果、血缘边、审计等）在迁移里带 PG 分区与触发器，模型层不表达分区。
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
