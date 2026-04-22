"""会话管理：sessions 表的读写封装。

外层约定：同一个 session_id 下所有消息、摘要、facts 都归属于它。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any


def _utcnow() -> datetime:
    """Python 3.12 起 datetime.utcnow 弃用，这里统一输出 tz-aware UTC。"""
    return datetime.now(timezone.utc)

from sqlalchemy import delete, desc, insert, select, update

from src.core.db import facts, get_conn, messages, sessions, summaries


def new_session_id() -> str:
    return uuid.uuid4().hex


async def ensure_session(
    session_id: str, user_id: str, title: str = ""
) -> None:
    """如果 session 不存在就插入；存在则校验归属后更新 updated_at。

    如果已存在的 session 归属其他 user_id → 抛 SessionOwnershipError；
    这是多用户隔离的关键保护：任何路径调用 ensure_session 都先过归属校验。
    """
    async with get_conn() as conn:
        row = (
            await conn.execute(
                select(sessions.c.id, sessions.c.user_id).where(
                    sessions.c.id == session_id
                )
            )
        ).first()
        if row is None:
            await conn.execute(
                insert(sessions).values(
                    id=session_id,
                    user_id=user_id,
                    title=title,
                )
            )
        else:
            existing_user = row[1]
            if existing_user and existing_user != user_id:
                raise SessionOwnershipError(
                    f"session '{session_id}' belongs to '{existing_user}', "
                    f"not '{user_id}'"
                )
            await conn.execute(
                update(sessions)
                .where(sessions.c.id == session_id)
                .values(updated_at=_utcnow())
            )


async def list_sessions(user_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """列出某用户的会话，按 updated_at 倒序。"""
    async with get_conn() as conn:
        stmt = (
            select(sessions)
            .where(sessions.c.user_id == user_id)
            .order_by(desc(sessions.c.updated_at))
            .limit(limit)
        )
        rows = (await conn.execute(stmt)).mappings().all()
    return [
        {
            "id": r["id"],
            "user_id": r["user_id"],
            "title": r["title"] or "",
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
        }
        for r in rows
    ]


async def get_session(session_id: str) -> dict[str, Any] | None:
    async with get_conn() as conn:
        row = (
            await conn.execute(
                select(sessions).where(sessions.c.id == session_id)
            )
        ).mappings().first()
    if not row:
        return None
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "title": row["title"] or "",
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


class SessionOwnershipError(PermissionError):
    """会话不属于当前 user_id。"""


async def assert_owner(session_id: str, user_id: str) -> dict[str, Any]:
    """确保 session 存在且归属 user_id；否则抛错。

    返回 session 行（字典）以便调用方复用。
    - 不存在 → LookupError
    - 存在但 user_id 不匹配 → SessionOwnershipError
    """
    info = await get_session(session_id)
    if info is None:
        raise LookupError(f"session '{session_id}' not found")
    if info["user_id"] != user_id:
        raise SessionOwnershipError(
            f"session '{session_id}' does not belong to user '{user_id}'"
        )
    return info


async def rename_session(session_id: str, title: str) -> None:
    async with get_conn() as conn:
        await conn.execute(
            update(sessions)
            .where(sessions.c.id == session_id)
            .values(title=title, updated_at=_utcnow())
        )


async def delete_session(session_id: str) -> None:
    """彻底删除：messages / summaries / facts(本 session) / sessions 行。

    注意：user_id 级别的 facts（session_id=None）不会被删。
    """
    async with get_conn() as conn:
        await conn.execute(delete(messages).where(messages.c.session_id == session_id))
        await conn.execute(delete(summaries).where(summaries.c.session_id == session_id))
        await conn.execute(delete(facts).where(facts.c.session_id == session_id))
        await conn.execute(delete(sessions).where(sessions.c.id == session_id))


async def truncate_messages_after(session_id: str, after_id: int) -> int:
    """删除 session 下 id >= after_id 的所有消息（结构化消息和文本消息一并处理）。

    返回被删除的行数。
    副作用：
        - 如果 summaries.covered_until_msg_id >= after_id，说明摘要已经
          涵盖了被删掉的历史，这时直接把该 session 的 summary 清空，
          让后续 orchestrator 需要时从头重建。
    """
    async with get_conn() as conn:
        # 先看看 summary 是否需要重置
        s_row = (
            await conn.execute(
                select(summaries).where(summaries.c.session_id == session_id)
            )
        ).mappings().first()
        if s_row and (s_row["covered_until_msg_id"] or 0) >= after_id:
            await conn.execute(
                delete(summaries).where(summaries.c.session_id == session_id)
            )

        result = await conn.execute(
            delete(messages)
            .where(messages.c.session_id == session_id)
            .where(messages.c.id >= after_id)
        )
        # 顺手 bump session 的 updated_at
        await conn.execute(
            update(sessions)
            .where(sessions.c.id == session_id)
            .values(updated_at=_utcnow())
        )
        return int(result.rowcount or 0)
