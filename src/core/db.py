"""SQLite 异步存储。

用 SQLAlchemy core + aiosqlite，避免引入 ORM 的复杂度。
负责：会话、消息、摘要、事实条目。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncConnection, create_async_engine

from src.config.settings import get_settings

metadata = MetaData()

# 会话
sessions = Table(
    "sessions",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(64), index=True),
    Column("title", String(200), default=""),
    Column("created_at", DateTime, server_default=func.now()),
    Column("updated_at", DateTime, server_default=func.now(), onupdate=func.now()),
)

# 消息（工作记忆 + 结构化事件的统一存储）
#
# 设计：一张表装四种消息类型，前端按 `type` 字段分发到 CopilotKit 的
# TextMessage / ActionExecutionMessage / ResultMessage / AgentStateMessage。
#
# type 取值：
#   - "text"             对话正文（role = user / assistant）
#   - "action_execution" 工具调用请求（meta 内含 agent / name / args / tool_call_id）
#   - "result"           工具执行结果（meta 内含 action_id / tool_call_id / name）
#   - "agent_state"      路由/进入/退出（meta 内含 agent / phase / reason）
#
# build_context 和 rollup_summary 只读 type="text" 的记录，不会被事件消息污染。
messages = Table(
    "messages",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("session_id", String(64), index=True),
    Column("type", String(32), default="text", index=True),
    Column("role", String(16), default=""),  # 仅 type=text 时有意义（user / assistant）
    Column("content", Text, default=""),
    Column("meta", Text, default=""),  # JSON：其他结构化字段
    Column("created_at", DateTime, server_default=func.now()),
)

# 滚动摘要（每个会话一条，持续覆盖）
summaries = Table(
    "summaries",
    metadata,
    Column("session_id", String(64), primary_key=True),
    Column("content", Text),
    Column("covered_until_msg_id", Integer, default=0),  # 覆盖到哪条 message.id
    Column("updated_at", DateTime, server_default=func.now(), onupdate=func.now()),
)

# 语义记忆（事实条目）
facts = Table(
    "facts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(64), index=True),
    Column("session_id", String(64), index=True, nullable=True),
    Column("kind", String(32)),  # preference / fact / todo / decision
    Column("content", Text),
    Column("created_at", DateTime, server_default=func.now()),
)


_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        s = get_settings()
        s.ensure_dirs()
        _engine = create_async_engine(
            f"sqlite+aiosqlite:///{s.sqlite_path}",
            echo=False,
            future=True,
        )
    return _engine


async def init_db() -> None:
    """首次启动建表。"""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all)


@asynccontextmanager
async def get_conn() -> AsyncIterator[AsyncConnection]:
    """取一个事务连接。"""
    engine = get_engine()
    async with engine.begin() as conn:
        yield conn
