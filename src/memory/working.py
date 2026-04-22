"""工作记忆：保留最近 N 轮原文消息。

统一存储在 messages 表，按 `type` 字段区分：
    - text             对话正文（参与上下文拼装）
    - action_execution 工具调用记录（不参与上下文，仅用于前端回放）
    - result           工具结果（同上）
    - agent_state      Agent 路由/进入/退出（同上）

对 LLM 可见的历史只取 type="text"；对前端回放暴露全部 type。
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from sqlalchemy import desc, insert, select

from src.core.db import get_conn, messages


async def append_message(
    session_id: str,
    role: str,
    content: str,
    meta: dict[str, Any] | None = None,
    msg_type: str = "text",
) -> int:
    """追加一条消息，返回 message id。

    默认 msg_type="text"，保持旧调用方兼容。
    结构化事件建议通过 `src.memory.events.emit_*` 系列函数写入，不要直接调本函数。
    """
    async with get_conn() as conn:
        result = await conn.execute(
            insert(messages).values(
                session_id=session_id,
                type=msg_type,
                role=role,
                content=content,
                meta=json.dumps(meta or {}, ensure_ascii=False),
            )
        )
        return int(result.inserted_primary_key[0])


async def load_recent(
    session_id: str,
    limit: int,
    types: Iterable[str] | None = ("text",),
) -> list[dict[str, Any]]:
    """按时间倒序取最近 N 条，再正序返回。

    默认只返回 type="text"，供 build_context / rollup_summary 使用。
    如需返回全部（含 action/result/agent_state），传 types=None。
    """
    async with get_conn() as conn:
        stmt = (
            select(messages)
            .where(messages.c.session_id == session_id)
        )
        if types is not None:
            stmt = stmt.where(messages.c.type.in_(list(types)))
        stmt = stmt.order_by(desc(messages.c.id)).limit(limit)
        rows = (await conn.execute(stmt)).mappings().all()
    rows = list(reversed(rows))
    return [_row_to_dict(r) for r in rows]


async def load_older(
    session_id: str,
    before_id: int,
    limit: int = 100,
    types: Iterable[str] | None = ("text",),
) -> list[dict[str, Any]]:
    """拿到比 before_id 更早的 text 消息（升序），用于生成摘要。"""
    async with get_conn() as conn:
        stmt = (
            select(messages)
            .where(messages.c.session_id == session_id)
            .where(messages.c.id < before_id)
        )
        if types is not None:
            stmt = stmt.where(messages.c.type.in_(list(types)))
        stmt = stmt.order_by(messages.c.id).limit(limit)
        rows = (await conn.execute(stmt)).mappings().all()
    return [
        {"id": r["id"], "role": r["role"], "content": r["content"]} for r in rows
    ]


async def load_all(
    session_id: str, limit: int = 500
) -> list[dict[str, Any]]:
    """回放用：按时间升序取全部类型的消息，直接给前端。"""
    async with get_conn() as conn:
        stmt = (
            select(messages)
            .where(messages.c.session_id == session_id)
            .order_by(messages.c.id)
            .limit(limit)
        )
        rows = (await conn.execute(stmt)).mappings().all()
    return [_row_to_dict(r) for r in rows]


def _row_to_dict(r) -> dict[str, Any]:
    return {
        "id": r["id"],
        "type": r["type"] or "text",
        "role": r["role"] or "",
        "content": r["content"] or "",
        "meta": json.loads(r["meta"] or "{}"),
        "created_at": r["created_at"].isoformat() if r["created_at"] else None,
    }
