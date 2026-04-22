"""主图：Supervisor ↔ 各 Agent（动态注册）→ finalize → END。

流程：
    START → supervisor → (一个或多个 agent 并发 | finalize)
    每个 agent 跑完回到 supervisor，多个并发分支会在 supervisor 入口 barrier 汇合。
    supervisor 返回空列表 → finalize → END

并发：
    supervisor 输出 next_agents: list[str]。主图的条件路由函数返回一个
    `list[str]` 或 `list[Send]`，LangGraph 会并发分发到这些节点。
"""
from __future__ import annotations

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Send

from src.agents.registry import get_agent_registry
from src.agents.state import AgentState
from src.agents.supervisor import supervisor_node
from src.memory.events import emit_text


async def finalize_node(state: AgentState) -> dict:
    """生成 final_answer 并落库。

    优先级：
        0) supervisor_question 非空 → Supervisor 已经决定"所有路径都试过仍
           信息不足，请用户补充"。直接用它作为最终答案，不汇总 agent_outputs
           （子 Agent 的"缺口汇报"对用户来说是噪声，这里只呈现 Supervisor
           统一整理后的追问）。
        1) 只有一个 Agent 产出 → 用它
        2) 多个 Agent 产出 → 按"并行结果汇总"的格式拼接
           （典型场景：supervisor 最后一轮并发了 writer + critic 并直接收尾）
        3) 空产出 → 友好兜底
    """
    outputs = state.get("agent_outputs") or {}
    question = (state.get("supervisor_question") or "").strip()

    meta: dict = {
        "agents_involved": list(outputs.keys()),
        "last_agent": state.get("last_agent", ""),
    }

    if question:
        answer = question
        meta["awaiting_user"] = True
    elif len(outputs) == 1:
        answer = next(iter(outputs.values()))
    elif len(outputs) > 1:
        # last_agent 表示最新完成的那个，放最前；其他按名字排序附后
        last = state.get("last_agent", "")
        order = [last] + sorted(k for k in outputs if k != last)
        parts = [f"【{k}】\n{outputs[k]}" for k in order if k in outputs]
        answer = "\n\n".join(parts)
    else:
        answer = state.get("last_agent_answer") or "（本次流程未产生任何答案，请尝试重新描述你的需求）"

    await emit_text(
        session_id=state.get("session_id", ""),
        role="assistant",
        content=answer,
        meta=meta,
    )

    return {
        "final_answer": answer,
        "messages": [AIMessage(content=answer)],
    }


def _make_route(agent_names: list[str]):
    """生成 supervisor 之后的条件路由函数。

    返回 list[Send]：LangGraph 会把这些作为并发分支分发到对应的 Agent 节点，
    每个分支独立执行直到它的下游 edge 汇回 supervisor。
    """
    valid = set(agent_names)

    def route(state: AgentState):
        nxt_list = state.get("next_agents") or []
        targets = [n for n in nxt_list if n in valid]
        if not targets:
            return "finalize"
        # 每个分支都把完整的 state 传给对应 Agent 节点，
        # 所以 BaseAgent.run 在并发分支里看到的 session_id/user_id/user_query 是一致的。
        return [Send(name, state) for name in targets]

    return route


def build_graph():
    reg = get_agent_registry()
    agent_names = reg.names()

    g = StateGraph(AgentState)
    g.add_node("supervisor", supervisor_node)
    g.add_node("finalize", finalize_node)

    for agent in reg.all():
        # 把 BaseAgent.run 作为节点函数绑定
        g.add_node(agent.name, agent.run)

    g.set_entry_point("supervisor")

    # supervisor → (一个或多个 agent 并发 | finalize)
    route = _make_route(agent_names)
    # path_map 允许 LangGraph 把 "finalize" 字符串解析到 finalize 节点，
    # 同时也兼容返回 list[Send] 的情况（Send 自带目标节点名）。
    path_map = {name: name for name in agent_names}
    path_map["finalize"] = "finalize"
    g.add_conditional_edges("supervisor", route, path_map)

    # 每个 agent 跑完回到 supervisor；多路并发会在 supervisor 处汇合 barrier
    for name in agent_names:
        g.add_edge(name, "supervisor")

    g.add_edge("finalize", END)

    checkpointer = MemorySaver()
    return g.compile(checkpointer=checkpointer)


_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph
