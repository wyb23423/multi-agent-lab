"""FastAPI 入口。"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse

from src.app.orchestrator import ChatOrchestrator
from src.app.schemas import (
    ChatRequest,
    ChatResponse,
    IngestResponse,
    IngestTextRequest,
    SessionCreateRequest,
    SessionInfo,
    SessionRenameRequest,
    TruncateResponse,
)
from src.core.db import init_db
from src.core.logger import logger
from src.mcp_gateway.gateway import get_mcp_gateway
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
from src.memory.working import load_all
from src.rag.indexer import RagIndexer


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("启动中：建表 → 连接 MCP → 初始化 AgentRegistry")
    await init_db()
    try:
        await get_mcp_gateway().start()
    except Exception as e:
        logger.warning("MCP 启动异常（不致命）：{}", e)
    # 首次访问 registry 会触发所有 Agent 的 bootstrap；
    # 必须在 MCP 启动之后，Executor 才能拉到工具 schema
    from src.agents.registry import get_agent_registry
    get_agent_registry()
    yield
    try:
        await get_mcp_gateway().close()
    except Exception:
        pass


app = FastAPI(
    title="multi-agent-lab",
    version="0.1.0",
    lifespan=lifespan,
)

# 开发期允许前端跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_orch = ChatOrchestrator()


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


# ---------- Chat ----------


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    try:
        result = await _orch.run(
            user_id=req.user_id, session_id=req.session_id, query=req.query
        )
    except SessionOwnershipError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.exception("chat 失败")
        raise HTTPException(status_code=500, detail=str(e))
    return ChatResponse(**result)


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest):
    """SSE 流式对话。

    客户端可能收到的事件：
        event=token   data=JSON        形如 {"text": "...", "agent": "writer"}；
                                       text 是 LLM 的单次增量，agent 标识"谁在说"
        event=message data=结构化 JSON  与 history 接口返回的格式一致
        event=done    data=JSON        本轮终态（含 agents_involved / answer）
        event=error   data=str         异常
    """

    async def event_gen():
        try:
            async for ev in _orch.stream(
                user_id=req.user_id, session_id=req.session_id, query=req.query
            ):
                data = ev["data"]
                if not isinstance(data, str):
                    data = json.dumps(data, ensure_ascii=False)
                yield {"event": ev["event"], "data": data}
        except SessionOwnershipError as e:
            yield {"event": "error", "data": f"forbidden: {e}"}
        except Exception as e:
            logger.exception("stream 失败")
            yield {"event": "error", "data": str(e)}

    return EventSourceResponse(event_gen())


# ---------- Sessions ----------
#
# 多用户隔离策略（无登录、最小实现）：
#   - 所有会话相关接口都必须显式传 user_id
#   - 对已存在的 session 统一调用 assert_owner 做归属校验
#   - 跨用户访问 → 403 Forbidden
#   - session 不存在 → 404 Not Found


async def _guard(session_id: str, user_id: str) -> None:
    """会话归属保护：仅对已存在的 session 有意义。统一异常映射到 HTTPException。"""
    try:
        await assert_owner(session_id, user_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SessionOwnershipError as e:
        raise HTTPException(status_code=403, detail=str(e))


@app.get("/api/sessions")
async def api_list_sessions(user_id: str, limit: int = 200) -> dict:
    items = await list_sessions(user_id=user_id, limit=limit)
    return {"sessions": items}


@app.post("/api/sessions", response_model=SessionInfo)
async def api_create_session(req: SessionCreateRequest) -> SessionInfo:
    sid = req.session_id or new_session_id()
    try:
        await ensure_session(sid, user_id=req.user_id, title=req.title)
    except SessionOwnershipError as e:
        raise HTTPException(status_code=403, detail=str(e))
    info = await get_session(sid)
    if info is None:
        raise HTTPException(status_code=500, detail="create failed")
    return SessionInfo(**info)


@app.get("/api/sessions/{session_id}", response_model=SessionInfo)
async def api_get_session(session_id: str, user_id: str) -> SessionInfo:
    await _guard(session_id, user_id)
    info = await get_session(session_id)
    assert info is not None  # _guard 已确认存在
    return SessionInfo(**info)


@app.patch("/api/sessions/{session_id}", response_model=SessionInfo)
async def api_rename_session(
    session_id: str, user_id: str, req: SessionRenameRequest
) -> SessionInfo:
    await _guard(session_id, user_id)
    await rename_session(session_id, req.title)
    info = await get_session(session_id)
    assert info is not None
    return SessionInfo(**info)


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str, user_id: str) -> dict:
    await _guard(session_id, user_id)
    await delete_session(session_id)
    return {"ok": True}


@app.get("/api/sessions/{session_id}/history")
async def history(session_id: str, user_id: str, limit: int = 500) -> dict:
    """会话回放：按 id 升序返回全部结构化消息。

    前端按 `type` 字段分发到不同的渲染组件：
        text             → 用户/AI 的文字气泡（role 区分）
        action_execution → 工具调用卡片
        result           → 工具结果卡片
        agent_state      → Agent 状态迁移条
    """
    await _guard(session_id, user_id)
    rows = await load_all(session_id, limit)
    return {"session_id": session_id, "messages": rows}


@app.delete("/api/sessions/{session_id}/messages", response_model=TruncateResponse)
async def api_truncate(
    session_id: str, user_id: str, after_id: int
) -> TruncateResponse:
    """从 after_id（含）起物理删除后续消息。

    典型场景：用户点某条历史 user 消息上的"编辑"后，前端先调这个接口把
    从该条起的消息全部清掉，然后再用新文本调 /api/chat/stream 重新发起。
    """
    await _guard(session_id, user_id)
    if after_id <= 0:
        raise HTTPException(status_code=400, detail="after_id must be positive")
    n = await truncate_messages_after(session_id, after_id)
    return TruncateResponse(deleted=n)


# ---------- RAG ----------


@app.post("/api/rag/ingest", response_model=IngestResponse)
async def ingest(req: IngestTextRequest) -> IngestResponse:
    indexer = RagIndexer()
    n = await indexer.ingest_text(
        source=req.source, text=req.text, extra_meta=req.extra_meta
    )
    return IngestResponse(chunks=n)


# ---------- Agents ----------


@app.get("/api/agents")
async def list_agents() -> dict:
    """只暴露 Agent 的对外元信息；Agent 内部的 skill / tool 不对外暴露。"""
    from src.agents.registry import get_agent_registry
    reg = get_agent_registry()
    return {
        "agents": [
            {"name": a.name, "description": a.description} for a in reg.all()
        ]
    }
