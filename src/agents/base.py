"""Agent 抽象基类与通用子图工厂。

核心设计：
    - 每个 Agent 是一个黑盒，拥有自己的子图、工具、skill、prompt
    - 上层（Supervisor、主图）只通过 `name / description / run()` 感知 Agent
    - 兄弟 Agent 之间完全不可见

子图结构（通用 ReAct）：
    START → think ──has tool calls?──→ act → think → ...
              │                        (循环 max_steps 次)
              └──no tool calls──→ END
"""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Annotated, Any, Awaitable, Callable, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from src.core.llm import get_chat_llm
from src.core.logger import logger
from src.memory.context_builder import build_context
from src.memory.events import (
    emit_action_execution,
    emit_agent_state,
    emit_result,
)


# 面向所有 Agent 的通用"信息不足如实汇报"指南。
# 由 BaseAgent._system_prompt() 自动拼到子类 prompt 末尾，
# 避免每个 agent prompt 重复抄写。
#
# 设计理由：单个 Agent 视角有限，不知道系统里还有哪些兄弟 Agent / 信息源可用；
# 对"是否真的要向用户追问"这种全局决策，应当统一由 Supervisor 做。
# 因此 Agent 只负责"如实汇报自己缺什么、已经尝试过什么"。
INFO_GAP_GUIDELINE = """

## 信息不足时的汇报规则（所有 Agent 通用）
如果用户的输入缺少完成任务所必需的关键信息（例如：写什么主题/受众/平台、操作哪个
文件、调用哪个系统等），而且你也无法通过自己可用的工具（RAG / memory / MCP 工具等）
补齐：

- 不要凭空编造或给出模糊敷衍的结果；
- 也不要自己直接向用户提问 —— 你看不到系统里还有哪些兄弟 Agent 可以补齐信息；
- 请把本次 answer 写成一段简短、结构化的"缺口汇报"，供 Supervisor 做全局决策，例如：

  ```
  [信息不足]
  缺少：<具体缺什么，逐条列出>
  已尝试：<你调用过的工具或检索动作，以及结果，简短说明；没尝试就写"无">
  建议：<如适用，建议调用哪个兄弟 Agent / 或直接向用户追问，可省略>
  ```

Supervisor 会根据你的汇报，继续路由其他 Agent 试图补齐，或在所有可能路径都试过之后
统一向用户追问，你不用担心这一步。
"""


class SubAgentState(TypedDict, total=False):
    """Agent 子图内部使用的 state，与主图 state 解耦。"""
    messages: Annotated[list[Any], add_messages]
    session_id: str
    user_id: str
    user_query: str
    step: int
    answer: str


# 工具分发器签名：async (tool_name, args, ctx) -> str
ToolDispatcher = Callable[[str, dict[str, Any], dict[str, Any]], Awaitable[str]]


def build_react_subgraph(
    *,
    agent_name: str,
    system_prompt: str,
    tool_schemas: list[dict[str, Any]],
    dispatch: ToolDispatcher,
    max_steps: int = 6,
    temperature: float = 0.3,
):
    """构造一个通用 ReAct 子图。

    tool_schemas 可以为空（此时 Agent 退化成"直接应答"型，无工具循环）。
    dispatch 负责执行具体工具并返回字符串输出。
    agent_name 用于工具调用/结果的结构化消息里标识发起者，便于前端按 Agent 分组展示。
    """

    async def think(state: SubAgentState) -> dict:
        """一步 LLM：根据 messages 做决策，可能要调工具，也可能直接答。

        首轮：由 `BaseAgent.run` 在进入子图前已经把组装好的 messages
        （含三层记忆）写入 state。这里只在 messages 为空时做最小兜底。
        """
        step = state.get("step", 0)
        msgs = state.get("messages") or []

        if not msgs:
            msgs = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=state.get("user_query", "")),
            ]

        llm = get_chat_llm(temperature=temperature)
        if tool_schemas:
            llm = llm.bind_tools(tool_schemas)
        ai: AIMessage = await llm.ainvoke(msgs)

        updates: dict[str, Any] = {"messages": [ai], "step": step + 1}
        if not ai.tool_calls:
            updates["answer"] = ai.content or ""
        return updates

    async def act(state: SubAgentState) -> dict:
        """执行上一轮 LLM 决定的 tool_calls。并发执行。

        每个 tool_call 会向前端发两条结构化事件：
          - 进入前：action_execution（拿到 action_id）
          - 完成后：result（引用 action_id）
        """
        last = state["messages"][-1]
        tool_calls = getattr(last, "tool_calls", None) or []
        session_id = state.get("session_id", "")
        ctx = {
            "user_id": state.get("user_id", "anonymous"),
            "session_id": session_id,
        }

        async def _run_one(tc):
            name = tc["name"]
            args = tc.get("args") or {}
            tool_call_id = tc["id"]

            action_id = await emit_action_execution(
                session_id=session_id,
                agent=agent_name,
                tool_call_id=tool_call_id,
                name=name,
                args=args,
            )
            try:
                output = await dispatch(name, args, ctx)
            except Exception as e:
                logger.exception("工具 {} 执行失败", name)
                output = f"[工具错误] {e}"
            await emit_result(
                session_id=session_id,
                agent=agent_name,
                tool_call_id=tool_call_id,
                action_id=action_id,
                name=name,
                content=str(output),
            )
            return ToolMessage(
                content=str(output), tool_call_id=tool_call_id, name=name
            )

        tool_msgs = await asyncio.gather(*[_run_one(tc) for tc in tool_calls])
        return {"messages": list(tool_msgs)}

    def _route(state: SubAgentState) -> str:
        """think 之后的路由：有工具调用 → act；否则 → END。"""
        if state.get("step", 0) >= max_steps:
            return END
        last = state["messages"][-1] if state.get("messages") else None
        if last is not None and getattr(last, "tool_calls", None):
            return "act"
        return END

    g = StateGraph(SubAgentState)
    g.add_node("think", think)
    g.add_node("act", act)
    g.add_edge(START, "think")
    g.add_conditional_edges("think", _route, {"act": "act", END: END})
    g.add_edge("act", "think")
    return g.compile()


class BaseAgent(ABC):
    """所有业务 Agent 的基类。

    子类必须提供：
        - name, description（给 Supervisor 看）
        - _build_subgraph() 返回 compiled graph

    主图节点入口是 `run(main_state)`，负责主/子 state 适配 + 输出收集。
    """

    name: str = ""
    description: str = ""

    def __init__(self) -> None:
        if not self.name or not self.description:
            raise ValueError(f"{self.__class__.__name__} 必须设置 name 和 description")
        self._subgraph = None

    @abstractmethod
    def _build_subgraph(self):
        """子类实现：用 build_react_subgraph(...) 或自定义 StateGraph。"""
        raise NotImplementedError

    def _system_prompt(self) -> str:
        """子类可 override，让 run() 在进入子图前能把 system_prompt 组合进上下文。

        默认实现从 `_build_subgraph` 时捕获 prompt。由于子图是惰性构建，
        我们这里约定：子类把 system_prompt 暴露成实例属性 `_prompt` 即可；
        没暴露就 fallback 到空字符串，子图 think 节点会自己兜底。

        所有 agent 自动追加 INFO_GAP_GUIDELINE，让"信息不足时如实汇报给
        Supervisor"成为系统级通用能力，不用在每份 prompt 里重复。
        """
        base = getattr(self, "_prompt", "") or ""
        return base + INFO_GAP_GUIDELINE

    @property
    def subgraph(self):
        if self._subgraph is None:
            self._subgraph = self._build_subgraph()
        return self._subgraph

    async def run(self, main_state: dict) -> dict:
        """Agent 主入口：被主图当作节点调用。

        关键：在进入子图前，调用 `build_context` 把三层记忆
        （最近原文 + 滚动摘要 + 语义记忆）组装进 messages。
        这样每个 Agent 都自动享有抗 token 溢出的上下文。
        """
        session_id = main_state.get("session_id", "")
        user_id = main_state.get("user_id", "anonymous")
        user_query = main_state.get("user_query", "")

        # 组装带记忆的 messages
        ctx_messages: list[Any] = []
        try:
            raw_ctx = await build_context(
                session_id=session_id,
                user_id=user_id,
                user_query=user_query,
                system_prompt=self._system_prompt(),
            )
            for m in raw_ctx:
                if m["role"] == "system":
                    ctx_messages.append(SystemMessage(content=m["content"]))
                elif m["role"] == "user":
                    ctx_messages.append(HumanMessage(content=m["content"]))
                elif m["role"] == "assistant":
                    ctx_messages.append(AIMessage(content=m["content"]))
        except Exception as e:
            # 记忆层出问题也不能把 agent 拖死，fallback 到仅 user_query
            logger.warning("build_context 失败，fallback: {}", e)
            if self._system_prompt():
                ctx_messages.append(SystemMessage(content=self._system_prompt()))
            ctx_messages.append(HumanMessage(content=user_query))

        sub_state: SubAgentState = {
            "messages": ctx_messages,
            "session_id": session_id,
            "user_id": user_id,
            "user_query": user_query,
            "step": 0,
        }

        await emit_agent_state(
            session_id=session_id, agent=self.name, phase="start"
        )
        try:
            result = await self.subgraph.ainvoke(sub_state)
        finally:
            await emit_agent_state(
                session_id=session_id, agent=self.name, phase="end"
            )

        answer = result.get("answer", "")
        logger.info("Agent [{}] 完成，answer 长度 {}", self.name, len(answer))

        # 只返回增量字典：agent_outputs 声明了 _merge_dict reducer，
        # 并发分支各自返回 {self.name: answer} 后会自动合并。
        # 同一 Agent 被重试：新的 answer 会覆盖旧的，
        # Supervisor 因此能从 agent_outputs 派生出"当前 gap 里已失败的 agent"集合。
        return {
            "agent_outputs": {self.name: answer},
            "last_agent": self.name,
            "last_agent_answer": answer,
        }
