"""Agent 注册表。

Supervisor 和主图只通过这里获取 Agent 列表，完全不感知内部实现。
新增 Agent 只需在 `_bootstrap()` 里 `register(MyAgent())` 一次。
"""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.core.logger import logger


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        if agent.name in self._agents:
            raise ValueError(f"Agent 名称重复：{agent.name}")
        self._agents[agent.name] = agent
        logger.info("注册 Agent: {} - {}", agent.name, agent.description)

    def get(self, name: str) -> BaseAgent | None:
        return self._agents.get(name)

    def names(self) -> list[str]:
        return list(self._agents.keys())

    def all(self) -> list[BaseAgent]:
        return list(self._agents.values())

    def catalog(self) -> str:
        """给 Supervisor prompt 用的 Agent 清单。"""
        if not self._agents:
            return "（无可用 Agent）"
        return "\n".join(f"- {a.name}: {a.description}" for a in self._agents.values())


_registry: AgentRegistry | None = None


def get_agent_registry() -> AgentRegistry:
    """获取全局注册表（单例）。首次访问时自动 bootstrap。"""
    global _registry
    if _registry is None:
        _registry = AgentRegistry()
        _bootstrap(_registry)
    return _registry


def _bootstrap(reg: AgentRegistry) -> None:
    """在这里注册所有 Agent。加新 Agent 就加一行。"""
    # 延迟 import 避免循环依赖
    from src.agents.chat.agent import ChatAgent
    from src.agents.executor.agent import ExecutorAgent
    from src.agents.researcher.agent import ResearcherAgent
    from src.agents.writer.agent import WriterAgent

    reg.register(ResearcherAgent())
    reg.register(WriterAgent())
    reg.register(ExecutorAgent())
    reg.register(ChatAgent())
