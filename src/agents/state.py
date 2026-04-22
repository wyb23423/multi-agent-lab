"""主图共享 state。

主图只关心 Supervisor 的决策和各 Agent 的输出汇总；
每个 Agent 子图内部的 state（messages / tool_calls / step）不污染这里。

并发相关：
    - agent_outputs 在一个 superstep 里可能被多个并行 Agent 同时更新，
      使用 `_merge_dict` reducer 做 shallow merge，避免覆盖丢失。
    - last_agent / last_agent_answer 在并发场景下会被覆盖为"其中某个"，
      不保证严格顺序；Supervisor 在并发完成后依靠 agent_outputs 完整看到所有结果。
    - step_count 使用 max reducer，确保多路汇合时不倒退。
"""
from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages


def _merge_dict(
    a: dict[str, str] | None, b: dict[str, str] | None
) -> dict[str, str]:
    """并发安全的字典合并：后者覆盖前者，用于 agent_outputs。"""
    return {**(a or {}), **(b or {})}


def _max_int(a: int | None, b: int | None) -> int:
    return max(a or 0, b or 0)


def _keep_latter(a: str | None, b: str | None) -> str:
    """并发写同一个字符串字段时，保留后到的那个；任意一个有值则返回它。

    这用于 `last_agent` / `last_agent_answer` 这类"纯提示用"字段：
    多路 Agent 在同一 superstep 并发完成时，Pregel 的 LastValue 通道
    会拒绝多个 write，必须显式声明 reducer。
    """
    if b is not None and b != "":
        return b
    return a or ""




class AgentState(TypedDict, total=False):
    # 会话标识
    session_id: str
    user_id: str

    # 最终对外的 messages（主图级别，通常只在 finalize 阶段 append）
    messages: Annotated[list[Any], add_messages]

    # 本次用户输入
    user_query: str

    # Supervisor 决策字段
    # next_agents: 本轮要并发调度的 Agent 列表（["researcher", "executor"]）
    #              空列表或仅包含 "end" 表示结束
    next_agents: list[str]
    reason: str

    # 所有 Agent 的输出（name → answer），并发合并
    agent_outputs: Annotated[dict[str, str], _merge_dict]

    # 最新完成的 Agent（并发下不保证严格顺序，仅作 UI 提示）
    last_agent: Annotated[str, _keep_latter]
    last_agent_answer: Annotated[str, _keep_latter]

    # Supervisor 在"所有可用路径都试过仍然信息不足"时写入的向用户追问文本。
    # finalize_node 检测到非空 → 直接用它作为 final_answer 返回给用户。
    #
    # 注：本轮内"当前信息缺口里已失败过的 Agent"**不**作为独立 state 字段保存，
    # 而是由 supervisor_node 每次从 agent_outputs 派生（详见 supervisor.agent）。
    # 这样 agent 被重试并成功后，其旧的缺口汇报被新产出覆盖，自动从"已尝试"
    # 集合中消失，天然支持同一轮内多个子任务重新搜索所有路径。
    supervisor_question: Annotated[str, _keep_latter]

    # 最终答案
    final_answer: str

    # 循环保护：多路汇合时取最大值
    step_count: Annotated[int, _max_int]
