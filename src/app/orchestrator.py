"""对话编排门面。

对外接口（run / stream）保持稳定，内部要点：
    - user 输入由 emit_text 写库并派发 SSE message 事件
    - assistant 最终答由 finalize_node 负责落库（本文件不再重复 append）
    - stream：透传 LLM token + 透传自定义 message 事件
"""
from __future__ import annotations

import asyncio
import uuid
from typing import AsyncIterator

from langgraph.errors import GraphRecursionError

from src.agents.graph import get_graph
from src.agents.state import AgentState
from src.config.settings import get_settings
from src.core.logger import logger
from src.core.tokenizer import count_tokens
from src.memory.events import emit_text
from src.memory.semantic import SemanticMemory
from src.memory.sessions import ensure_session, get_session, rename_session
from src.memory.summary import get_summary, rollup_summary, upsert_summary
from src.memory.working import load_older, load_recent


SUMMARY_TRIGGER_TOKENS = 4000  # 工作记忆超过此阈值就触发一次滚动摘要

# 主图中的"框架节点"集合：这些节点的 token 流不应直接透传给用户
# （Supervisor 的 JSON 决策、finalize 的回写都不是真正的"答案"）
_FRAMEWORK_NODES = {"supervisor", "finalize"}

# 友好兜底：递归超限时给用户的回复文案
_RECURSION_FALLBACK = (
    "本轮流程因为 agent 之间反复传递控制权而超出了最大步数限制，已自动终止。"
    "你可以换个问法、或把需求拆成更小的具体任务再试一次。"
)


def _graph_config(session_id: str) -> dict:
    """统一的 LangGraph 运行配置。

    - thread_id 每轮独立，避免 MemorySaver 跨轮次污染（跨轮次的"记忆"
      由 build_context 从 DB 提供，不依赖 checkpoint）。
    - recursion_limit 与 agent_max_steps 对齐；supervisor 节点里按
      step_count 自我 kill 是"软阈值"，这里是 LangGraph 的硬阈值，
      正常不应该触发；触发时会 raise GraphRecursionError 被 run/stream
      捕获并降级成兜底文案。
    """
    return {
        "configurable": {"thread_id": f"{session_id}:{uuid.uuid4().hex[:8]}"},
        "recursion_limit": max(25, get_settings().agent_max_steps * 2 + 5),
    }


def _initial_state(session_id: str, user_id: str, query: str) -> AgentState:
    """构造本轮对话的初始 state。

    所有"本轮累积"字段都在这里显式归零：
      - agent_outputs / tried_agents 只在本轮的 graph.ainvoke 内累积，
        下一轮对话会再次从空白开始（thread_id 也会换新 uuid）
      - supervisor_question 默认为空串，只有 supervisor 决定向用户追问时才写入
    """
    return {
        "session_id": session_id,
        "user_id": user_id,
        "user_query": query,
        "messages": [],
        "agent_outputs": {},
        "tried_agents": [],
        "supervisor_question": "",
        "step_count": 0,
    }


class ChatOrchestrator:
    def __init__(self) -> None:
        self.graph = get_graph()

    async def run(
        self, *, user_id: str, session_id: str, query: str
    ) -> dict:
        await ensure_session(session_id, user_id)
        await emit_text(session_id=session_id, role="user", content=query)

        config = _graph_config(session_id)
        try:
            final_state = await self.graph.ainvoke(
                _initial_state(session_id, user_id, query), config=config
            )
        except GraphRecursionError:
            logger.warning("GraphRecursionError：已降级兜底")
            await emit_text(
                session_id=session_id,
                role="assistant",
                content=_RECURSION_FALLBACK,
                meta={"error": "recursion_limit"},
            )
            return {
                "session_id": session_id,
                "answer": _RECURSION_FALLBACK,
                "steps": get_settings().agent_max_steps,
                "agents_involved": [],
            }

        answer = final_state.get("final_answer", "") or ""
        agent_outputs = final_state.get("agent_outputs", {}) or {}
        steps = final_state.get("step_count", 0)
        agents_involved = list(agent_outputs.keys())

        # assistant 正文已由 finalize_node 写入数据库，此处不再重复

        asyncio.create_task(self._post_processing(
            user_id=user_id,
            session_id=session_id,
            user_query=query,
            assistant_answer=answer,
        ))

        return {
            "session_id": session_id,
            "answer": answer,
            "steps": steps,
            "agents_involved": agents_involved,
        }

    async def stream(
        self, *, user_id: str, session_id: str, query: str
    ) -> AsyncIterator[dict]:
        """SSE 流式。事件分三类：
            message — 结构化消息（text / action_execution / result / agent_state）
            token   — LLM 逐字流（仅 type=text/assistant 的逐字打字机效果）
            done    — 结束，带 final answer
        """
        await ensure_session(session_id, user_id)
        await emit_text(session_id=session_id, role="user", content=query)

        config = _graph_config(session_id)
        agents_involved: list[str] = []

        try:
            async for event in self.graph.astream_events(
                _initial_state(session_id, user_id, query),
                config=config,
                version="v2",
            ):
                kind = event["event"]
                meta = event.get("metadata") or {}

                # 1) 结构化消息（agent_state / action_execution / result / text-assistant）
                #    由 src.memory.events 的 emit_* 通过 adispatch_custom_event 派发
                if kind == "on_custom_event" and event.get("name") == "message":
                    payload = event.get("data") or {}
                    yield {"event": "message", "data": payload}
                    if payload.get("type") == "agent_state":
                        m = payload.get("meta") or {}
                        if m.get("phase") == "start":
                            ag = m.get("agent", "")
                            if ag and ag not in agents_involved:
                                agents_involved.append(ag)
                    continue

                # 2) LLM 逐字流
                if kind == "on_chat_model_stream":
                    node_name = meta.get("langgraph_node", "")
                    if node_name in _FRAMEWORK_NODES:
                        continue
                    ns = meta.get("checkpoint_ns", "") or ""
                    owner_agent = ns.split(":", 1)[0] if ns else ""
                    chunk = event["data"]["chunk"]
                    text = getattr(chunk, "content", "") or ""
                    if not text:
                        continue
                    yield {
                        "event": "token",
                        "data": {"text": text, "agent": owner_agent},
                    }
        except GraphRecursionError:
            logger.warning("GraphRecursionError：流式已降级兜底")
            # 1) 写库
            await emit_text(
                session_id=session_id,
                role="assistant",
                content=_RECURSION_FALLBACK,
                meta={"error": "recursion_limit"},
            )
            # 2) 推一条 message 让前端能立刻渲染
            yield {
                "event": "message",
                "data": {
                    "type": "text",
                    "role": "assistant",
                    "content": _RECURSION_FALLBACK,
                    "meta": {"error": "recursion_limit"},
                },
            }
            yield {
                "event": "done",
                "data": {
                    "answer": _RECURSION_FALLBACK,
                    "agents": agents_involved,
                    "error": "recursion_limit",
                },
            }
            return

        # 收尾：从 checkpoint 拿 final_answer
        try:
            snapshot = await self.graph.aget_state(config)
            answer = snapshot.values.get("final_answer", "") if snapshot else ""
        except Exception as e:
            logger.warning("读取 final_answer 失败: {}", e)
            answer = ""

        asyncio.create_task(self._post_processing(
            user_id=user_id,
            session_id=session_id,
            user_query=query,
            assistant_answer=answer,
        ))

        yield {"event": "done", "data": {"answer": answer, "agents": agents_involved}}

    async def _post_processing(
        self, *, user_id: str, session_id: str,
        user_query: str, assistant_answer: str,
    ) -> None:
        try:
            await self._maybe_rollup_summary(session_id)
        except Exception as e:
            logger.exception("滚动摘要失败: {}", e)
        try:
            mem = SemanticMemory()
            turn_text = f"[user] {user_query}\n[assistant] {assistant_answer}"
            await mem.extract_and_store(user_id, session_id, turn_text)
        except Exception as e:
            logger.exception("事实抽取失败: {}", e)
        try:
            await self._maybe_autotitle(
                session_id=session_id, user_query=user_query
            )
        except Exception as e:
            logger.exception("自动标题失败: {}", e)

    async def _maybe_autotitle(self, *, session_id: str, user_query: str) -> None:
        """仅在会话 title 为空时触发一次，LLM 基于首轮 user_query 起标题。"""
        sess = await get_session(session_id)
        if not sess or sess.get("title"):
            return
        from src.core.llm import get_chat_llm
        llm = get_chat_llm(temperature=0.0)
        resp = await llm.ainvoke(
            f"用不超过 12 个汉字给下面这句话起一个会话标题，只输出标题本身，"
            f"不要引号、不要解释：\n{user_query}"
        )
        title = (resp.content or "").strip().replace("\n", " ")[:50]
        if title:
            await rename_session(session_id, title)

    async def _maybe_rollup_summary(self, session_id: str) -> None:
        s = get_settings()
        recent = await load_recent(session_id, s.memory_recent_turns * 4)
        if not recent:
            return
        total_tokens = sum(count_tokens(m["content"], s.llm_model) for m in recent)
        if total_tokens < SUMMARY_TRIGGER_TOKENS:
            return

        keep = s.memory_recent_turns * 2
        if len(recent) <= keep:
            return
        cutoff_msg_id = recent[-keep]["id"]
        older = await load_older(session_id, before_id=cutoff_msg_id, limit=200)
        if not older:
            return
        old_summary, covered = await get_summary(session_id)
        new_summary = await rollup_summary(session_id, older, old_summary)
        max_covered = max((m["id"] for m in older), default=covered)
        await upsert_summary(session_id, new_summary, max_covered)
        logger.info("已更新会话 {} 的滚动摘要，覆盖至 msg_id={}", session_id, max_covered)


