"""E2E 测试夹具（自动对 tests/e2e/** 生效）。

提供：
    - scripted_llm:  可按需覆盖 rules 的假 LLM 实例
    - stubbed_llm:   把假 LLM 注入所有使用方 + 屏蔽语义记忆（autouse=False）
    - test_client:   启动 FastAPI 并进入 lifespan 的 TestClient
    - SseEvent / parse_sse: 简易 SSE 解析助手，供测试直接 import

并覆盖父 conftest 的 `_clean_tables`：
    父 fixture 在 pytest-asyncio 的 loop 上清表，会和 TestClient 的 portal
    loop 争抢 aiosqlite 连接，累积几轮后必现 "database is locked"。
    E2E 里每个测试都用独立 session_id，本来就不需要跨测试清表。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterable, Iterator

import pytest

from tests.e2e._fake_llm import ScriptedChatModel


# ---------------- autouse override：关闭父级清表 ----------------


@pytest.fixture(autouse=True)
def _clean_tables():  # noqa: F811 -- 主动覆盖 tests/conftest.py 的同名 fixture
    yield


# ---------------- SSE 解析 ----------------


@dataclass
class SseEvent:
    event: str
    data: str

    def json(self) -> dict:
        return json.loads(self.data)


def parse_sse(lines: Iterable[str]) -> Iterator[SseEvent]:
    """按 SSE 规范把 iter_lines() 输出解析成事件。仅支持单行 data。"""
    event = "message"
    data_buf: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r")
        if line == "":
            if data_buf:
                yield SseEvent(event=event, data="\n".join(data_buf))
                data_buf = []
            event = "message"
            continue
        if line.startswith(":"):  # SSE 注释/心跳
            continue
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_buf.append(line[len("data:") :].lstrip())
    if data_buf:
        yield SseEvent(event=event, data="\n".join(data_buf))


# ---------------- 假 LLM 的默认脚本 ----------------
#
# 覆盖"一轮 chat 闲聊"的全部 LLM 调用点。每条 rule 的 responses 按顺序
# 递增，末尾停留 → Supervisor 第二次进来自动拿到 "end"。

DEFAULT_RULES: list[tuple[str, list[str]]] = [
    (
        "你是多 Agent 系统的 Supervisor",
        [
            '{"agents": ["chat"], "reason": "闲聊"}',
            '{"agents": [], "reason": "已完成"}',
            '{"agents": [], "reason": "已完成"}',
        ],
    ),
    ("你是 Chat Agent", ["你好，我在这里。"]),
    ("你是 Writer Agent", ["这是一段示例稿件。"]),
    ("你是 Researcher", ["检索结果摘要。"]),
    ("你是 Executor", ["执行完成。"]),
    ("用不超过 12 个汉字", ["测试会话"]),
    ("记忆提取助手", ["[]"]),
    ("对话摘要", ["（测试摘要）"]),
]


# ---------------- Fixtures ----------------


@pytest.fixture
def scripted_llm() -> ScriptedChatModel:
    """每个测试独立的假 LLM。测试里可以直接改它的 rules 重写脚本。"""
    return ScriptedChatModel(rules=list(DEFAULT_RULES))


@pytest.fixture
def stubbed_llm(monkeypatch, scripted_llm):
    """把项目里所有 `get_chat_llm` 指向假 LLM，并屏蔽语义记忆。

    必须 monkeypatch 到 **使用方模块**（`from src.core.llm import get_chat_llm`
    已把函数对象绑到各使用方本地名），否则 patch 不生效。
    """

    def _factory(*_a, **_kw):
        return scripted_llm

    import src.agents.base as base_mod
    import src.agents.supervisor.agent as sup_mod
    import src.core.llm as llm_mod
    import src.memory.semantic as sem_mod
    import src.memory.summary as sum_mod

    monkeypatch.setattr(base_mod, "get_chat_llm", _factory)
    monkeypatch.setattr(sup_mod, "get_chat_llm", _factory)
    monkeypatch.setattr(sem_mod, "get_chat_llm", _factory)
    monkeypatch.setattr(sum_mod, "get_chat_llm", _factory)
    # orchestrator 里是 "from src.core.llm import get_chat_llm" 局部 import，
    # 所以只需 patch src.core.llm 本身就能命中 _maybe_autotitle
    monkeypatch.setattr(llm_mod, "get_chat_llm", _factory)

    async def _empty_search(*_a, **_kw):
        return []

    async def _noop_extract(*_a, **_kw):
        return []

    monkeypatch.setattr(
        "src.memory.semantic.SemanticMemory.search", _empty_search
    )
    monkeypatch.setattr(
        "src.memory.semantic.SemanticMemory.extract_and_store", _noop_extract
    )

    return scripted_llm


def _reset_engine() -> None:
    """把 `src.core.db._engine` 清掉。

    aiosqlite 的连接绑定在创建它的 event loop 上；
    如果跨 loop 复用（pytest-asyncio 的 loop ↔ TestClient 的 portal loop）
    多轮测试后必现 'database is locked'。
    因此每次进入 TestClient 前 + 退出后都手工 reset，确保 engine
    只由 lifespan 内部那个 loop 拥有。
    """
    import asyncio

    import src.core.db as db_mod

    engine = db_mod._engine
    db_mod._engine = None
    if engine is None:
        return
    try:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(engine.dispose())
        finally:
            loop.close()
    except Exception:
        pass


@pytest.fixture
def test_client(stubbed_llm):
    """启动 FastAPI 应用并进入 lifespan 的 TestClient。"""
    from fastapi.testclient import TestClient

    from src.app.main import app

    _reset_engine()
    with TestClient(app) as client:
        yield client
    _reset_engine()
