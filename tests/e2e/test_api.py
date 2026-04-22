"""端到端 API 测试。

覆盖：
    - /health & /api/agents
    - 会话 CRUD（含多用户隔离 403/404）
    - /api/chat 单轮完成，DB 历史回放结构化消息
    - /api/chat/stream SSE：agent_state、text 结构化消息、token 流、done 事件
    - 编辑重发：/api/sessions/{id}/messages?after_id=N → 再次 /api/chat
    - Supervisor 并发路由多个 Agent，finalize 合并输出

`scripted_llm` / `stubbed_llm` / `test_client` 等 fixtures 以及 `_clean_tables`
的 override 全部由 tests/e2e/conftest.py 自动注入，这里不需要手动 import。
`parse_sse` 是普通函数，显式 import 使用。
"""
from __future__ import annotations

from tests.e2e.conftest import parse_sse

USER_A = "user-alpha"
USER_B = "user-beta"


# ------------------------------ 辅助 ------------------------------


def _create_session(client, user_id: str, title: str = "会话") -> str:
    r = client.post(
        "/api/sessions",
        json={"user_id": user_id, "title": title},
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _chat(client, user_id: str, session_id: str, query: str) -> dict:
    r = client.post(
        "/api/chat",
        json={"user_id": user_id, "session_id": session_id, "query": query},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _history(client, user_id: str, session_id: str) -> list[dict]:
    r = client.get(
        f"/api/sessions/{session_id}/history",
        params={"user_id": user_id},
    )
    assert r.status_code == 200, r.text
    return r.json()["messages"]


def _collect_stream(client, user_id: str, session_id: str, query: str):
    """发起 SSE 请求并收集事件列表。"""
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"user_id": user_id, "session_id": session_id, "query": query},
    ) as resp:
        assert resp.status_code == 200
        events = list(parse_sse(resp.iter_lines()))
    return events


# ------------------------------ 健康 / 元信息 ------------------------------


def test_health(test_client):
    r = test_client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_list_agents(test_client):
    r = test_client.get("/api/agents")
    assert r.status_code == 200
    names = {a["name"] for a in r.json()["agents"]}
    # 当前注册：researcher/writer/executor/chat
    assert {"chat", "writer", "researcher", "executor"}.issubset(names)


# ------------------------------ 会话 CRUD / 多用户隔离 ------------------------------


def test_session_crud_happy_path(test_client):
    sid = _create_session(test_client, USER_A, title="第一会话")

    # 列表
    r = test_client.get("/api/sessions", params={"user_id": USER_A})
    assert r.status_code == 200
    items = r.json()["sessions"]
    assert any(s["id"] == sid for s in items)

    # 详情
    r = test_client.get(f"/api/sessions/{sid}", params={"user_id": USER_A})
    assert r.status_code == 200
    assert r.json()["title"] == "第一会话"

    # 改名
    r = test_client.patch(
        f"/api/sessions/{sid}",
        params={"user_id": USER_A},
        json={"title": "改名后"},
    )
    assert r.status_code == 200
    assert r.json()["title"] == "改名后"

    # 删除
    r = test_client.delete(f"/api/sessions/{sid}", params={"user_id": USER_A})
    assert r.status_code == 200
    # 删后再取应为 404
    r = test_client.get(f"/api/sessions/{sid}", params={"user_id": USER_A})
    assert r.status_code == 404


def test_user_isolation_403(test_client):
    """A 用户创建的 session，B 用户访问一律 403。"""
    sid = _create_session(test_client, USER_A)

    r = test_client.get(f"/api/sessions/{sid}", params={"user_id": USER_B})
    assert r.status_code == 403

    r = test_client.get(
        f"/api/sessions/{sid}/history", params={"user_id": USER_B}
    )
    assert r.status_code == 403

    r = test_client.patch(
        f"/api/sessions/{sid}",
        params={"user_id": USER_B},
        json={"title": "hack"},
    )
    assert r.status_code == 403

    # list_sessions 按 user_id 过滤，B 看不到 A 的会话
    r = test_client.get("/api/sessions", params={"user_id": USER_B})
    assert r.status_code == 200
    assert all(s["id"] != sid for s in r.json()["sessions"])


def test_session_not_found_404(test_client):
    r = test_client.get(
        "/api/sessions/does-not-exist", params={"user_id": USER_A}
    )
    assert r.status_code == 404


# ------------------------------ 单轮对话（非流式）------------------------------


def test_chat_single_turn_persists_structured_messages(test_client):
    sid = _create_session(test_client, USER_A, title="t1")
    resp = _chat(test_client, USER_A, sid, "你好")

    # 返回体
    assert resp["session_id"] == sid
    assert "chat" in resp["agents_involved"]
    assert resp["answer"]  # fake chat 的回答是非空"你好，我在这里。"

    # 历史回放：至少应包含 user-text、assistant-text、agent_state（start/end/routing）
    msgs = _history(test_client, USER_A, sid)
    types = [m["type"] for m in msgs]
    assert types.count("text") >= 2  # user + assistant

    text_roles = [m["role"] for m in msgs if m["type"] == "text"]
    assert "user" in text_roles and "assistant" in text_roles

    # Agent 状态迁移
    states = [m for m in msgs if m["type"] == "agent_state"]
    phases = {m["meta"].get("phase") for m in states}
    assert {"routing", "start", "end"}.issubset(phases)


# ------------------------------ 流式对话 SSE ------------------------------


def test_chat_stream_emits_token_message_done(test_client):
    sid = _create_session(test_client, USER_A, title="stream")
    events = _collect_stream(test_client, USER_A, sid, "在吗")

    names = [e.event for e in events]
    assert "done" in names

    # 至少要有 message 事件（agent_state/text 结构化）
    msg_events = [e for e in events if e.event == "message"]
    assert len(msg_events) >= 3
    types = {e.json().get("type") for e in msg_events}
    assert "agent_state" in types
    assert "text" in types

    # 至少要有 token 事件（ScriptedChatModel 会拆成多段）
    token_events = [e for e in events if e.event == "token"]
    assert token_events, "未收到任何 token 事件"
    pieces = "".join(e.json()["text"] for e in token_events)
    assert pieces  # 拼起来应该等于 fake chat 的某次完整回答

    # done 事件带 answer + agents
    done = next(e for e in events if e.event == "done")
    payload = done.json()
    assert payload.get("answer")
    assert "chat" in payload.get("agents", [])


# ------------------------------ 编辑重发 ------------------------------


def test_truncate_and_resend(test_client):
    sid = _create_session(test_client, USER_A, title="edit")

    # 第一轮
    _chat(test_client, USER_A, sid, "第一版问题")
    msgs1 = _history(test_client, USER_A, sid)
    # 找到第一条 user text
    user_msg1 = next(m for m in msgs1 if m["type"] == "text" and m["role"] == "user")

    # 从第一条 user 消息起整段删除（含它自己）
    r = test_client.delete(
        f"/api/sessions/{sid}/messages",
        params={"user_id": USER_A, "after_id": user_msg1["id"]},
    )
    assert r.status_code == 200
    assert r.json()["deleted"] >= 2  # 至少把 user + assistant 都清掉

    # 清空后历史只剩 0 条（DB 层删除后）
    msgs_mid = _history(test_client, USER_A, sid)
    assert len(msgs_mid) == 0

    # 用新文本重发
    _chat(test_client, USER_A, sid, "第二版问题")
    msgs2 = _history(test_client, USER_A, sid)
    user_texts = [
        m["content"] for m in msgs2 if m["type"] == "text" and m["role"] == "user"
    ]
    # 旧版不该存在
    assert "第一版问题" not in user_texts
    assert "第二版问题" in user_texts


def test_truncate_requires_positive_after_id(test_client):
    sid = _create_session(test_client, USER_A)
    r = test_client.delete(
        f"/api/sessions/{sid}/messages",
        params={"user_id": USER_A, "after_id": 0},
    )
    assert r.status_code == 400

    r = test_client.delete(
        f"/api/sessions/{sid}/messages",
        params={"user_id": USER_B, "after_id": 1},
    )
    # 403（归属校验先跑）
    assert r.status_code == 403


# ------------------------------ Supervisor 并发多 Agent ------------------------------


def test_parallel_agents_merged(test_client, scripted_llm):
    """覆盖 supervisor 一次 fan-out 到多个 agent、finalize 合并输出。

    通过改写 scripted_llm 的 rules 让 supervisor 首次返回 ["chat", "writer"]。
    """
    # 只改 Supervisor 决策序列，其他规则保留
    scripted_llm.rules = [
        (
            "你是多 Agent 系统的 Supervisor",
            [
                '{"agents": ["chat", "writer"], "reason": "并发测试"}',
                '{"agents": [], "reason": "收尾"}',
                '{"agents": [], "reason": "收尾"}',
            ],
        ),
        ("你是 Chat Agent", ["【来自 chat】"]),
        ("你是 Writer Agent", ["【来自 writer】"]),
        ("你是 Researcher", ["不应被调用"]),
        ("你是 Executor", ["不应被调用"]),
        ("用不超过 12 个汉字", ["并发"]),
        ("记忆提取助手", ["[]"]),
    ]
    scripted_llm.indices = {}

    sid = _create_session(test_client, USER_A, title="并发")
    resp = _chat(test_client, USER_A, sid, "同时请 chat 和 writer 各说一句")

    assert set(resp["agents_involved"]) == {"chat", "writer"}
    # finalize 拼接两个 agent 的答案
    assert "【来自 chat】" in resp["answer"]
    assert "【来自 writer】" in resp["answer"]

    # 历史里应该能看到两个 agent 各自的 start/end 事件
    msgs = _history(test_client, USER_A, sid)
    involved = {
        m["meta"].get("agent")
        for m in msgs
        if m["type"] == "agent_state" and m["meta"].get("phase") == "start"
    }
    assert {"chat", "writer"}.issubset(involved)
