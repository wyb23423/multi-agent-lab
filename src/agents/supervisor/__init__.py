"""Supervisor agent 包。

Supervisor 与其他业务 Agent 不同：
  - 它的输出是结构化路由决策（JSON），不是给用户的答案
  - 它不在 AgentRegistry 里注册（它是调度者而非被调度者）
  - 它不使用 ReAct 子图（只是一次 LLM 决策调用）

但从代码组织上，它仍然是一个"Agent"：有自己的 prompt、有独立的目录。
所以放在 src/agents/supervisor/ 下，与其他 Agent 保持一致的布局。
"""
from src.agents.supervisor.agent import supervisor_node

__all__ = ["supervisor_node"]
