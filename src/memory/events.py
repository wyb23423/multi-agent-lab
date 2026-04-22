"""结构化消息事件写入层。

把"写库"和"推 SSE"合并成一次调用，确保两个渠道的消息内容严格一致：
    - 写入 messages 表（长期持久化，供 /history 回放）
    - 通过 LangChain 的 adispatch_custom_event 派发一个名为 "message" 的事件，
      orchestrator.stream 能从 astream_events("v2") 的 on_custom_event 捕获到并
      以 SSE event="message" 推给前端。

消息 shape 对齐 CopilotKit：
    - text              { id, type, role, content, meta, created_at }
    - action_execution  { id, type, meta:{ agent, tool_call_id, name, args }, ... }
    - result            { id, type, meta:{ agent, tool_call_id, action_id, name }, content }
    - agent_state       { id, type, meta:{ agent, phase, reason } }

非流式（run）场景下，adispatch_custom_event 的派发会被 LangGraph 忽略（没人消费），
但写库依旧生效，`/history` 仍然能拿到完整列表。
"""
from __future__ import annotations

from typing import Any

from langchain_core.callbacks.manager import adispatch_custom_event

from src.core.logger import logger
from src.memory.working import append_message


# ---------- 内部：统一写库 + 派发 ----------

async def _emit(
    *,
    session_id: str,
    msg_type: str,
    role: str = "",
    content: str = "",
    meta: dict[str, Any] | None = None,
) -> int:
    """写库 + 派发 custom event。返回 message id。"""
    msg_id = await append_message(
        session_id=session_id,
        role=role,
        content=content,
        meta=meta,
        msg_type=msg_type,
    )
    payload = {
        "id": msg_id,
        "type": msg_type,
        "role": role,
        "content": content,
        "meta": meta or {},
    }
    try:
        await adispatch_custom_event("message", payload)
    except Exception as e:
        # 非流式入口下这里本来就没人消费；LangChain 在没有 callback manager 时会抛，
        # 吃掉即可，不影响写库。
        logger.debug("dispatch_custom_event 无消费者或异常：{}", e)
    return msg_id


# ---------- 对外 API ----------

async def emit_text(
    *,
    session_id: str,
    role: str,
    content: str,
    meta: dict[str, Any] | None = None,
) -> int:
    """写一条对话正文消息（user / assistant）。"""
    return await _emit(
        session_id=session_id,
        msg_type="text",
        role=role,
        content=content,
        meta=meta,
    )


async def emit_agent_state(
    *,
    session_id: str,
    agent: str,
    phase: str,           # "routing" | "start" | "end"
    reason: str = "",
) -> int:
    """写一条 Agent 状态迁移消息。

    - routing：supervisor 作出路由决策时（agent 是决定要去的 Agent 名或 "end"）
    - start  ：某个 Agent 的子图即将开始
    - end    ：某个 Agent 的子图已完成
    """
    return await _emit(
        session_id=session_id,
        msg_type="agent_state",
        meta={"agent": agent, "phase": phase, "reason": reason},
    )


async def emit_action_execution(
    *,
    session_id: str,
    agent: str,
    tool_call_id: str,
    name: str,
    args: dict[str, Any],
) -> int:
    """写一条工具调用请求。返回 message id（作为 result 的 action_id 引用）。"""
    return await _emit(
        session_id=session_id,
        msg_type="action_execution",
        meta={
            "agent": agent,
            "tool_call_id": tool_call_id,
            "name": name,
            "args": args,
        },
    )


async def emit_result(
    *,
    session_id: str,
    agent: str,
    tool_call_id: str,
    action_id: int,
    name: str,
    content: str,
) -> int:
    """写一条工具执行结果。content 放原始工具输出字符串。"""
    return await _emit(
        session_id=session_id,
        msg_type="result",
        content=content,
        meta={
            "agent": agent,
            "tool_call_id": tool_call_id,
            "action_id": action_id,
            "name": name,
        },
    )
