"""工作记忆：多类型消息的读写与过滤。

messages 表用一张大表装四种类型：
    text / action_execution / result / agent_state

    - load_recent 默认只取 text（喂给 LLM 的上下文）
    - load_all 取全部（供前端 /history 回放）
    - load_older 也默认 text
"""
from __future__ import annotations

from src.memory.working import append_message, load_all, load_older, load_recent


async def test_append_and_load_recent_defaults_to_text_only():
    sid = "s-text-filter"
    await append_message(sid, role="user", content="q1")
    await append_message(sid, role="assistant", content="a1")
    # 非 text 类型，不该出现在默认 load_recent 里
    await append_message(
        sid, role="", content="", meta={"agent": "writer", "name": "t"},
        msg_type="action_execution",
    )
    await append_message(
        sid, role="", content="tool-out", meta={"name": "t"},
        msg_type="result",
    )

    recent = await load_recent(sid, limit=10)
    assert len(recent) == 2
    assert [m["role"] for m in recent] == ["user", "assistant"]


async def test_load_all_returns_every_type_in_order():
    sid = "s-all-types"
    ids = []
    ids.append(await append_message(sid, role="user", content="q1"))
    ids.append(
        await append_message(
            sid, role="", content="", meta={"phase": "start", "agent": "writer"},
            msg_type="agent_state",
        )
    )
    ids.append(
        await append_message(
            sid, role="", content="", meta={"name": "t", "args": {}},
            msg_type="action_execution",
        )
    )
    ids.append(
        await append_message(
            sid, role="", content="r", meta={"name": "t"}, msg_type="result"
        )
    )
    ids.append(await append_message(sid, role="assistant", content="a1"))

    rows = await load_all(sid, limit=50)
    assert [r["id"] for r in rows] == ids
    assert [r["type"] for r in rows] == [
        "text", "agent_state", "action_execution", "result", "text"
    ]


async def test_load_recent_limit_and_order():
    """limit 取的是最近 N 条，返回顺序按时间正序。"""
    sid = "s-limit"
    ids = []
    for i in range(5):
        ids.append(await append_message(sid, role="user", content=f"q{i}"))

    recent = await load_recent(sid, limit=3)
    assert len(recent) == 3
    assert [r["content"] for r in recent] == ["q2", "q3", "q4"]


async def test_load_older_strict_lt_and_text_only():
    """load_older 取严格 < before_id 的 text 消息；不返回 action/result。"""
    sid = "s-older"
    i1 = await append_message(sid, role="user", content="q1")
    i2 = await append_message(sid, role="assistant", content="a1")
    i3 = await append_message(sid, role="user", content="q2")
    # 夹一条非 text，确认被过滤
    await append_message(
        sid, role="", content="", meta={}, msg_type="agent_state"
    )

    older = await load_older(sid, before_id=i3)
    assert [m["id"] for m in older] == [i1, i2]


async def test_sessions_do_not_leak_across():
    """不同 session_id 的消息互不可见。"""
    await append_message("s-a", role="user", content="only in a")
    await append_message("s-b", role="user", content="only in b")
    assert len(await load_recent("s-a", 10)) == 1
    assert len(await load_recent("s-b", 10)) == 1
    assert (await load_recent("s-a", 10))[0]["content"] == "only in a"
