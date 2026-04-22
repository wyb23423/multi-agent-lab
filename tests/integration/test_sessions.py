"""多用户隔离 + 会话管理。

覆盖：
    - ensure_session：首次创建 vs 跨用户复用被拒
    - list_sessions：只列出自己的
    - assert_owner：不存在 → LookupError；不归属 → SessionOwnershipError
    - rename / delete 的级联
    - truncate_messages_after 的行为 + summary 回退
"""
from __future__ import annotations

import pytest

from src.memory.sessions import (
    SessionOwnershipError,
    assert_owner,
    delete_session,
    ensure_session,
    get_session,
    list_sessions,
    new_session_id,
    rename_session,
    truncate_messages_after,
)
from src.memory.summary import upsert_summary
from src.memory.working import append_message, load_all


async def test_ensure_session_creates_and_bumps():
    sid = new_session_id()
    await ensure_session(sid, "u1", title="foo")
    info = await get_session(sid)
    assert info is not None
    assert info["user_id"] == "u1"
    assert info["title"] == "foo"

    # 第二次调用：同 user_id → 只 bump updated_at，不报错
    await ensure_session(sid, "u1")


async def test_ensure_session_cross_user_rejected():
    """跨用户访问同一个 session_id → 必须抛 SessionOwnershipError。"""
    sid = new_session_id()
    await ensure_session(sid, "u1")
    with pytest.raises(SessionOwnershipError):
        await ensure_session(sid, "u2")


async def test_list_sessions_isolated_by_user():
    await ensure_session(new_session_id(), "u1")
    await ensure_session(new_session_id(), "u1")
    await ensure_session(new_session_id(), "u2")

    u1_list = await list_sessions("u1")
    u2_list = await list_sessions("u2")
    u3_list = await list_sessions("u3")

    assert len(u1_list) == 2
    assert all(s["user_id"] == "u1" for s in u1_list)
    assert len(u2_list) == 1
    assert u3_list == []


async def test_assert_owner_variants():
    sid = new_session_id()
    await ensure_session(sid, "u1")

    info = await assert_owner(sid, "u1")
    assert info["id"] == sid

    with pytest.raises(LookupError):
        await assert_owner("not-exist", "u1")

    with pytest.raises(SessionOwnershipError):
        await assert_owner(sid, "u2")


async def test_rename_and_delete():
    sid = new_session_id()
    await ensure_session(sid, "u1")
    await rename_session(sid, "renamed")
    info = await get_session(sid)
    assert info and info["title"] == "renamed"

    await delete_session(sid)
    assert await get_session(sid) is None


async def test_delete_cascades_messages():
    """delete_session 必须把 messages / summaries 一并清掉。"""
    sid = new_session_id()
    await ensure_session(sid, "u1")
    await append_message(sid, role="user", content="hi")
    await append_message(sid, role="assistant", content="hello")
    assert len(await load_all(sid)) == 2

    await delete_session(sid)
    assert await load_all(sid) == []


async def test_truncate_messages_after():
    """truncate 删掉 >= after_id 的所有消息，保留更早的。"""
    sid = new_session_id()
    await ensure_session(sid, "u1")
    id1 = await append_message(sid, role="user", content="q1")
    id2 = await append_message(sid, role="assistant", content="a1")
    id3 = await append_message(sid, role="user", content="q2")
    assert id1 < id2 < id3

    deleted = await truncate_messages_after(sid, id2)
    assert deleted == 2  # id2 + id3

    remaining = await load_all(sid)
    assert len(remaining) == 1
    assert remaining[0]["id"] == id1


async def test_truncate_resets_summary_when_covered():
    """如果 summary 已覆盖到被删区域，必须清空 summary，让后续重新滚动。"""
    from src.memory.summary import get_summary

    sid = new_session_id()
    await ensure_session(sid, "u1")
    id1 = await append_message(sid, role="user", content="q1")
    id2 = await append_message(sid, role="assistant", content="a1")

    # 假装 summary 已经吃掉了 id1、id2
    await upsert_summary(sid, content="old summary", covered_until_msg_id=id2)
    content, _ = await get_summary(sid)
    assert content == "old summary"

    # 截掉 id1（含）之后 → summary 的覆盖点 id2 >= id1，应该被清
    await truncate_messages_after(sid, id1)
    content, covered = await get_summary(sid)
    assert content == "" and covered == 0


async def test_truncate_keeps_summary_when_not_covered():
    """如果 summary 的覆盖点早于截断点，说明摘要还安全，不该清。"""
    from src.memory.summary import get_summary

    sid = new_session_id()
    await ensure_session(sid, "u1")
    id1 = await append_message(sid, role="user", content="q1")
    id2 = await append_message(sid, role="assistant", content="a1")
    id3 = await append_message(sid, role="user", content="q2")

    # summary 只覆盖到 id1
    await upsert_summary(sid, content="safe summary", covered_until_msg_id=id1)

    # 截掉 id2 起，id3 也会被删；summary 覆盖点 id1 < id2，保留
    await truncate_messages_after(sid, id2)
    content, covered = await get_summary(sid)
    assert content == "safe summary"
    assert covered == id1
    assert id3  # 消除未使用警告
